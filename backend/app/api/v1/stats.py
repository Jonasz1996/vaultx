"""Lees-API voor dashboards: statistieken over VaultX, met een persoonlijke API-sleutel."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, model_validator

from app.api.deps import CurrentPrincipal, DbSession, MetaDep, OIDCDep, SettingsDep, current_principal
from app.core.errors import InvalidOperationError, PermissionDeniedError
from app.core.i18n import _
from app.models import ApiKey
from app.repositories import MembershipRepository
from app.schemas.common import ORMModel
from app.services.api_keys import (
    DEFAULT_EXPIRES_DAYS,
    MAX_EXPIRES_DAYS,
    ApiKeyService,
    key_warnings,
    looks_like_api_key,
)
from app.services.doctor import parse_only, report, run_checks
from app.services.metrics import render as render_metrics
from app.services.principal import Principal
from app.services.stats import StatsService

router = APIRouter(tags=["stats"])


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    # Verplicht sinds punt 6 (30/11): elke nieuwe sleutel verloopt.
    expires_in_days: int = Field(DEFAULT_EXPIRES_DAYS, ge=1, le=MAX_EXPIRES_DAYS)


class ApiKeyOut(ORMModel):
    id: UUID
    name: str
    prefix: str
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    last_used_ip: str | None
    # Bv. "geen vervaldatum", "nooit gebruikt": de webinterface en `doctor` tonen dit.
    warnings: list[str] = []

    @model_validator(mode="wrap")
    @classmethod
    def _with_warnings(cls, data: Any, handler: Any) -> ApiKeyOut:
        out = handler(data)
        if isinstance(data, ApiKey):
            out.warnings = key_warnings(data)
        return out


class ApiKeyCreated(BaseModel):
    key: ApiKeyOut
    # Enkel nu zichtbaar; VaultX bewaart alleen een hash.
    token: str


async def stats_principal(
    request: Request, db: DbSession, settings: SettingsDep, oidc: OIDCDep, meta: MetaDep
) -> Principal:
    """Een API-sleutel ("Authorization: Bearer vxk_..."), anders de gewone login (webinterface)."""
    authz = request.headers.get("authorization", "")
    token = authz[7:].strip() if authz.lower().startswith("bearer ") else ""
    if looks_like_api_key(token):
        user = await ApiKeyService(db).authenticate(token, meta)
        memberships = await MembershipRepository(db).for_user(user.id)
        return Principal.build(user, memberships, auth_method="api_key", meta=meta)
    return await current_principal(request, db, settings, oidc, meta)


StatsPrincipal = Annotated[Principal, Depends(stats_principal)]


@router.get(
    "/stats",
    summary="Statistics for a dashboard (only counts, never content)",
    description=(
        "Works with an API key (`Authorization: Bearer vxk_...`) or the normal login. An instance "
        "administrator gets figures about all of VaultX (`scope: instance`), a normal user only "
        "about themselves (`scope: user`)."
    ),
)
async def stats(p: StatsPrincipal, db: DbSession, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await StatsService(db).collect(p)


@router.get("/me/api-keys", response_model=list[ApiKeyOut], summary="My API keys")
async def list_api_keys(p: CurrentPrincipal, db: DbSession) -> list[ApiKey]:
    return await ApiKeyService(db).list(p)


@router.post(
    "/me/api-keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create an API key; the key is only in this answer",
)
async def create_api_key(body: ApiKeyIn, p: CurrentPrincipal, db: DbSession) -> ApiKeyCreated:
    key, token = await ApiKeyService(db).create(p, body.name, body.expires_in_days)
    return ApiKeyCreated(key=ApiKeyOut.model_validate(key), token=token)


@router.delete("/me/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke API key")
async def revoke_api_key(key_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await ApiKeyService(db).revoke(p, key_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/health/details",
    summary="The same checks as `python -m app.cli doctor --json` (instance administrators only)",
    description=(
        "For ClusterForge or a monitor: database, migrations, settings, Authentik, NPM and API keys "
        "of this node. With an API key of an instance administrator or the normal login. 200 if "
        "there's no error (`ready: true`, warnings allowed), otherwise 503. Secrets are never in the "
        "answer. With `only=media-sync,npm` only those checks (like `doctor --only`); the database "
        "is always tried."
    ),
)
async def health_details(
    p: StatsPrincipal,
    db: DbSession,
    settings: SettingsDep,
    request: Request,
    only: Annotated[str | None, Query(max_length=200, description="Comma list of checks")] = None,
) -> JSONResponse:
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see the node's checks."))
    try:
        wanted = parse_only(only)
    except ValueError as exc:
        raise InvalidOperationError(str(exc)) from exc
    state = request.app.state
    findings = await run_checks(
        db,
        settings,
        authentik_factory=getattr(state, "authentik_client_factory", None),
        npm_factory=getattr(state, "npm_client_factory", None),
        ldap_factory=getattr(state, "ldap_connection_factory", None),
        only=wanted,
    )
    body = report(findings)
    return JSONResponse(
        body, status_code=200 if body["ready"] else 503, headers={"Cache-Control": "no-store"}
    )


@router.post(
    "/health/preflight",
    summary="Preflight before an update with a bundle of the new commit (instance administrators only)",
    description=(
        "Like `python -m app.cli preflight <folder> --json`, but without SSH to a node: send a tar "
        "or tar.gz of the new commit as body (`Content-Type: application/gzip`). Enough is `git "
        "archive <commit> CHANGELOG.md backend/requirements.txt backend/app/__init__.py "
        "backend/alembic/versions` (without CHANGELOG.md no `changelog` in the answer). Migrations "
        "are read, not run. The answer follows `docs/contract/preflight.schema.json`; 422 if it's "
        "not a VaultX bundle. Changes nothing."
    ),
)
async def health_preflight(p: StatsPrincipal, db: DbSession, request: Request) -> JSONResponse:
    import asyncio

    from sqlalchemy import text as sql

    from app.services import preflight as pf

    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators may request a preflight."))
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > pf.MAX_BUNDLE:
            raise InvalidOperationError(
                _("Bundle too big (max. 50 MB): send only backend/ (see the explanation).")
            )
    if not data:
        raise InvalidOperationError(_("Empty body: send a tar(.gz) of the new commit."))
    heads = {r[0] for r in (await db.execute(sql("SELECT version_num FROM alembic_version"))).all()}

    def run() -> dict[str, Any]:
        with pf.unpack_bundle(bytes(data)) as root:
            return pf.compare(root, db_heads=heads, static=True)

    try:
        body = await asyncio.to_thread(run)
    except pf.PreflightError as exc:
        raise InvalidOperationError(str(exc)) from exc
    pf.apply_counts(body, await pf.count_rows(db, pf.scan_targets(body)))  # backlog 216
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@router.get(
    "/metrics",
    summary="Metrics in Prometheus format (instance administrators only)",
    description=(
        "For Prometheus, ClusterForge or Uptime Kuma: users, sessions, vault items, shared vaults, "
        "NPM sync, LDAP outpost, migration state and requests of this node. With an API key of an "
        "instance administrator (`Authorization: Bearer vxk_...`). Never content."
    ),
    response_class=PlainTextResponse,
)
async def metrics(p: StatsPrincipal, db: DbSession) -> PlainTextResponse:
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see the metrics."))
    return PlainTextResponse(
        await render_metrics(db),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
