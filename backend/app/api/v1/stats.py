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
    summary="Statistieken voor een dashboard (alleen tellingen, nooit inhoud)",
    description=(
        "Werkt met een API-sleutel (`Authorization: Bearer vxk_...`) of de gewone login. "
        "Een instantiebeheerder krijgt cijfers over heel VaultX (`scope: instance`), "
        "een gewone gebruiker enkel over zichzelf (`scope: user`)."
    ),
)
async def stats(p: StatsPrincipal, db: DbSession, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await StatsService(db).collect(p)


@router.get("/me/api-keys", response_model=list[ApiKeyOut], summary="Mijn API-sleutels")
async def list_api_keys(p: CurrentPrincipal, db: DbSession) -> list[ApiKey]:
    return await ApiKeyService(db).list(p)


@router.post(
    "/me/api-keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    summary="API-sleutel aanmaken; de sleutel staat enkel in dit antwoord",
)
async def create_api_key(body: ApiKeyIn, p: CurrentPrincipal, db: DbSession) -> ApiKeyCreated:
    key, token = await ApiKeyService(db).create(p, body.name, body.expires_in_days)
    return ApiKeyCreated(key=ApiKeyOut.model_validate(key), token=token)


@router.delete(
    "/me/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, summary="API-sleutel intrekken"
)
async def revoke_api_key(key_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await ApiKeyService(db).revoke(p, key_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/health/details",
    summary="Dezelfde controles als `python -m app.cli doctor --json` (enkel instantiebeheerders)",
    description=(
        "Voor ClusterForge of een monitor: database, migraties, instellingen, Authentik, NPM en "
        "API-sleutels van deze node. Met een API-sleutel van een instantiebeheerder of de gewone "
        "login. 200 als er geen fout is (`ready: true`, waarschuwingen mogen), anders 503. "
        "Geheimen staan nooit in het antwoord. Met `only=media-sync,npm` enkel die controles "
        "(zoals `doctor --only`); de database wordt altijd geprobeerd."
    ),
)
async def health_details(
    p: StatsPrincipal,
    db: DbSession,
    settings: SettingsDep,
    request: Request,
    only: Annotated[str | None, Query(max_length=200, description="Komma-lijst van controles")] = None,
) -> JSONResponse:
    if not p.is_admin:
        raise PermissionDeniedError("Enkel instantiebeheerders zien de controles van de node.")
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
    summary="Preflight vóór een update met een bundel van de nieuwe commit (enkel instantiebeheerders)",
    description=(
        "Zoals `python -m app.cli preflight <map> --json`, maar zonder SSH naar een node: stuur een "
        "tar of tar.gz van de nieuwe commit als body (`Content-Type: application/gzip`). Genoeg is "
        "`git archive <commit> CHANGELOG.md backend/requirements.txt backend/app/__init__.py "
        "backend/alembic/versions` (zonder CHANGELOG.md geen `changelog` in het antwoord). "
        "Migraties worden gelezen, niet uitgevoerd. Antwoord volgt `docs/contract/preflight.schema.json`; "
        "422 als het geen VaultX-bundel is. Wijzigt niets."
    ),
)
async def health_preflight(p: StatsPrincipal, db: DbSession, request: Request) -> JSONResponse:
    import asyncio

    from sqlalchemy import text as sql

    from app.services import preflight as pf

    if not p.is_admin:
        raise PermissionDeniedError("Enkel instantiebeheerders mogen een preflight vragen.")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > pf.MAX_BUNDLE:
            raise InvalidOperationError("Bundel te groot (max. 50 MB): stuur enkel backend/ (zie de uitleg).")
    if not data:
        raise InvalidOperationError("Lege body: stuur een tar(.gz) van de nieuwe commit.")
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
    summary="Metrics in Prometheus-formaat (enkel instantiebeheerders)",
    description=(
        "Voor Prometheus, ClusterForge of Uptime Kuma: gebruikers, sessies, kluisitems, gedeelde "
        "kluizen, NPM-sync, LDAP-outpost, migratiestand en verzoeken van deze node. Met een "
        "API-sleutel van een instantiebeheerder (`Authorization: Bearer vxk_...`). Nooit inhoud."
    ),
    response_class=PlainTextResponse,
)
async def metrics(p: StatsPrincipal, db: DbSession) -> PlainTextResponse:
    if not p.is_admin:
        raise PermissionDeniedError("Enkel instantiebeheerders zien de metrics.")
    return PlainTextResponse(
        await render_metrics(db),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
