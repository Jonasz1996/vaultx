"""Instellingen > Integraties: Authentik-API, ntfy en HIBP in VaultX zelf instellen (standalone,
zonder env-bestand of ClusterForge). Enkel voor instantiebeheerders."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import plugins
from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.deadline import TEST_TIMEOUT, TestTimeout, within
from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import _
from app.core.security import open_secret
from app.models import NpmConnection, Organization
from app.services import ntfy, push_relay
from app.services.authentik_client import AuthentikClient
from app.services.integrations import IntegrationService
from app.services.npm_client import NPMClient, NPMError, normalize_base_url
from app.services.principal import Principal

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _admin(p: Principal) -> None:
    if not p.is_admin:
        raise PermissionDeniedError(_("Only an instance administrator changes the integrations"))


class IntegrationsUpdate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict, description="New values per key")
    clear: list[str] = Field(
        default_factory=list, description="Keys that follow the env variable (or the default) again"
    )


@router.get("", summary="Integration settings (secrets only as 'set')")
async def get_integrations(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    _admin(p)
    return {"groups": await IntegrationService(db, settings).overview()}


@router.put("", summary="Save integration settings (encrypted in the database)")
async def put_integrations(
    body: IntegrationsUpdate, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    _admin(p)
    svc = IntegrationService(db, settings)
    changed = await svc.update(p.actor, p.user.id, body.values, body.clear)
    return {"changed": changed, "groups": await svc.overview()}


class AuthentikTest(BaseModel):
    url: str | None = Field(None, max_length=2048, description="Empty = the stored URL")
    token: str | None = Field(None, max_length=4096, description="Empty = the stored token")


@router.post("/authentik/test", summary="Test the connection with the Authentik API")
async def test_authentik(
    body: AuthentikTest, request: Request, p: CurrentPrincipal, settings: SettingsDep
) -> dict:
    _admin(p)
    url = (body.url or "").strip().rstrip("/") or settings.authentik_base_url
    token = (body.token or "").strip() or (
        settings.authentik_api_token.get_secret_value() if settings.authentik_api_token else ""
    )
    if not token:
        return {"ok": False, "message": _("No API token set")}
    factory = getattr(request.app.state, "authentik_client_factory", None)
    if factory is not None and not body.url and not body.token:
        client = factory()
    else:
        client = AuthentikClient(
            url,
            token,
            verify_tls=settings.authentik_verify_tls,
            timeout=min(settings.authentik_http_timeout_seconds, TEST_TIMEOUT - 2),
            transport=getattr(request.app.state, "authentik_test_transport", None),
        )

    async def run() -> tuple[list, str | None]:
        async with client:
            return await client.outposts(), await client.version()

    try:
        limit = getattr(request.app.state, "test_timeout", TEST_TIMEOUT)
        outposts, version = await within(run(), url, limit)
    except TestTimeout as exc:
        return {"ok": False, "message": exc.message}
    except Exception as exc:  # noqa: BLE001
        msg = getattr(exc, "message", None) or type(exc).__name__
        return {"ok": False, "message": f"{url}: {msg}"}
    return {
        "ok": True,
        "message": _("Connected to {url}", url=url)
        + (f" (Authentik {version})" if version else "")
        + _(": token valid, {value} proxy outpost(s).", value=len(outposts)),
    }


class NtfyTest(BaseModel):
    url: str | None = Field(None, max_length=2048, description="Empty = the stored server")
    token: str | None = Field(None, max_length=4096, description="Empty = the stored token")
    topic: str | None = Field(None, max_length=64, description="Empty = the stored topic")


@router.post(
    "/ntfy/test",
    summary="Send a test notification to ntfy",
    dependencies=[Depends(plugins.require("ntfy"))],
)
async def test_ntfy(body: NtfyTest, request: Request, p: CurrentPrincipal, settings: SettingsDep) -> dict:
    _admin(p)
    url = (body.url or "").strip() or None
    token = (body.token or "").strip() or None
    if url and token is None and settings.ntfy_token is not None:
        # Het bewaarde token gaat enkel naar de bewaarde server, nooit naar een ander adres dat
        # iemand in het formulier typt (een geheim komt nooit terug, ook niet zo).
        saved = urlsplit((settings.ntfy_url or ntfy.DEFAULT_URL).strip()).netloc.lower()
        if urlsplit(url).netloc.lower() != saved:
            token = ""
    try:
        target = ntfy.resolve_target(settings, url=url, token=token, topic=(body.topic or "").strip() or None)
    except ntfy.NtfyError as exc:
        if token == "":
            return {
                "ok": False,
                "message": _("Different address than stored: also fill in the token to test"),
            }
        return {"ok": False, "message": exc.message}
    msg = ntfy.Message(
        _("Test notification from VaultX"),
        _("VaultX notifications arrive here. Sent from Settings > Integrations."),
        ntfy.DEFAULT,
        ("white_check_mark",),
        "/instellingen/integraties",
    )
    try:
        await within(
            ntfy.send(settings, msg, to=target, transport=getattr(request.app.state, "ntfy_transport", None)),
            target.topic_url,
            getattr(request.app.state, "test_timeout", TEST_TIMEOUT),
        )
    except TestTimeout as exc:
        return {"ok": False, "message": exc.message}
    except ntfy.NtfyError as exc:
        return {"ok": False, "message": exc.message}
    how = _("with token") if target.token else _("without token")
    return {
        "ok": True,
        "message": _(
            "Test notification sent to topic {topic} on {base} ({how}). Look in your ntfy app.",
            topic=target.topic,
            base=target.base,
            how=how,
        ),
    }


class PushTest(BaseModel):
    region: int | None = Field(None, description="Empty = the stored region (1 US, 2 EU)")
    installation_id: str | None = Field(None, max_length=64, description="Empty = the stored id")
    installation_key: str | None = Field(None, max_length=4096, description="Empty = the stored key")


@router.post(
    "/push/test",
    summary="Check installation id and key at the Bitwarden push relay",
    dependencies=[Depends(plugins.require("push"))],
)
async def test_push(body: PushTest, request: Request, p: CurrentPrincipal, settings: SettingsDep) -> dict:
    _admin(p)
    iid = (body.installation_id or "").strip() or None
    key = (body.installation_key or "").strip() or None
    region = body.region if body.region in push_relay.REGIONS else None
    if key is None and (
        (iid and iid.lower() != (settings.push_installation_id or "").lower())
        or (region and region != settings.push_region)
    ):
        # De bewaarde sleutel gaat enkel mee met de bewaarde id en regio (een geheim komt nooit terug).
        return {"ok": False, "message": _("Different id or region than stored: also fill in the key to test")}
    cfg = push_relay.make_config(settings, installation_id=iid, installation_key=key, region=region)
    if cfg is None:
        return {"ok": False, "message": _("Fill in an installation id (like 00000000-0000-…) and a key")}

    async def run() -> str:
        async with httpx.AsyncClient(timeout=push_relay.TIMEOUT, transport=push_relay.TRANSPORT) as client:
            return await push_relay.fetch_token(client, cfg, cached=False)

    try:
        await within(run(), cfg.identity_uri, getattr(request.app.state, "test_timeout", TEST_TIMEOUT))
    except TestTimeout as exc:
        return {"ok": False, "message": exc.message}
    except push_relay.RelayError as exc:
        return {"ok": False, "message": exc.message}
    return {
        "ok": True,
        "message": _(
            (
                "Bitwarden ({region_label}) accepts the installation id and key. Log out and "
                "back in to the Bitwarden app on your phone, then it registers for push "
                "notifications."
            ),
            region_label=cfg.region_label,
        ),
    }


@router.get("/npm", summary="NPM connections (without passwords)")
async def list_npm(p: CurrentPrincipal, db: DbSession) -> dict:
    _admin(p)
    rows = (
        await db.execute(
            select(NpmConnection, Organization.name)
            .join(Organization, Organization.id == NpmConnection.organization_id)
            .order_by(Organization.name, NpmConnection.name)
        )
    ).all()
    return {
        "connections": [
            {
                "id": str(c.id),
                "organization_id": str(c.organization_id),
                "organization": org,
                "name": c.name,
                "base_url": c.base_url,
                "identity": c.identity,
                "enabled": c.enabled,
                "write_enabled": c.write_enabled,
                "npm_version": c.npm_version,
                "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
                "last_sync_status": c.last_sync_status,
                "last_sync_error": c.last_sync_error,
            }
            for c, org in rows
        ]
    }


class NpmTest(BaseModel):
    connection_id: UUID | None = Field(None, description="Test a saved connection")
    base_url: str | None = Field(None, max_length=2048, description="Or new details, not saved yet")
    identity: str | None = Field(None, max_length=320)
    secret: str | None = Field(None, max_length=1024)
    verify_tls: bool = True


@router.post("/npm/test", summary="Test signing in to NPM (saved connection or new details)")
async def test_npm(
    body: NpmTest, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    _admin(p)
    if body.connection_id:
        conn = await db.get(NpmConnection, body.connection_id)
        if conn is None:
            raise NotFoundError(_("Connection not found"))
        try:
            secret = open_secret(
                settings.secret_key.get_secret_value(), conn.secret_ciphertext, f"npm:{conn.id}"
            )
        except Exception:  # noqa: BLE001 - InvalidTag: andere VAULTX_SECRET_KEY
            return {
                "ok": False,
                "message": _("The stored password can't be decrypted. Fill it in again."),
            }
        identity = conn.identity
    else:
        if not (body.base_url and body.identity and body.secret):
            raise InvalidOperationError(_("Fill in the NPM URL, email address and password"))
        try:
            url = normalize_base_url(body.base_url)
        except NPMError as exc:
            return {"ok": False, "message": exc.message}
        conn = NpmConnection(id=uuid4(), base_url=url, verify_tls=body.verify_tls, identity=body.identity)
        identity, secret = body.identity, body.secret
    # Een losse kopie: na de rollback mag niets meer uit de database laden.
    conn = NpmConnection(id=conn.id, base_url=conn.base_url, verify_tls=conn.verify_tls, identity=identity)
    await db.rollback()  # geen open transactie tijdens het netwerkverkeer
    factory = getattr(request.app.state, "npm_client_factory", None) or (
        lambda c: NPMClient(c.base_url, verify_tls=c.verify_tls, timeout=TEST_TIMEOUT - 2)
    )

    async def run() -> tuple[str | None, int]:
        async with factory(conn) as client:
            await client.login(identity, secret)
            return await client.version(), len(await client.proxy_hosts())

    try:
        version, hosts = await within(
            run(), conn.base_url, getattr(request.app.state, "test_timeout", TEST_TIMEOUT)
        )
    except TestTimeout as exc:
        return {"ok": False, "message": exc.message}
    except NPMError as exc:
        return {"ok": False, "message": exc.message}
    return {
        "ok": True,
        "message": _(
            "Signed in to {base_url} (NPM {value}): {hosts} proxy host(s) visible for {identity}.",
            base_url=conn.base_url,
            value=version or _("unknown version"),
            hosts=hosts,
            identity=identity,
        ),
    }
