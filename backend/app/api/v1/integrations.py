"""Instellingen > Integraties: Authentik-API, ntfy en HIBP in VaultX zelf instellen (standalone,
zonder env-bestand of ClusterForge). Enkel voor instantiebeheerders."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import PermissionDeniedError
from app.services import ntfy
from app.services.authentik_client import AuthentikClient
from app.services.integrations import IntegrationService
from app.services.principal import Principal

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _admin(p: Principal) -> None:
    if not p.is_admin:
        raise PermissionDeniedError("Enkel een instantiebeheerder wijzigt de integraties")


class IntegrationsUpdate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict, description="Nieuwe waarden per sleutel")
    clear: list[str] = Field(
        default_factory=list, description="Sleutels die terug de env-variabele (of de standaard) volgen"
    )


@router.get("", summary="Integratie-instellingen (geheimen enkel als 'ingesteld')")
async def get_integrations(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    _admin(p)
    return {"groups": await IntegrationService(db, settings).overview()}


@router.put("", summary="Integratie-instellingen opslaan (versleuteld in de database)")
async def put_integrations(
    body: IntegrationsUpdate, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    _admin(p)
    svc = IntegrationService(db, settings)
    changed = await svc.update(p.actor, p.user.id, body.values, body.clear)
    return {"changed": changed, "groups": await svc.overview()}


class AuthentikTest(BaseModel):
    url: str | None = Field(None, max_length=2048, description="Leeg = de opgeslagen URL")
    token: str | None = Field(None, max_length=4096, description="Leeg = het opgeslagen token")


@router.post("/authentik/test", summary="Verbinding met de Authentik-API testen")
async def test_authentik(
    body: AuthentikTest, request: Request, p: CurrentPrincipal, settings: SettingsDep
) -> dict:
    _admin(p)
    url = (body.url or "").strip().rstrip("/") or settings.authentik_base_url
    token = (body.token or "").strip() or (
        settings.authentik_api_token.get_secret_value() if settings.authentik_api_token else ""
    )
    if not token:
        return {"ok": False, "message": "Geen API-token ingesteld"}
    factory = getattr(request.app.state, "authentik_client_factory", None)
    if factory is not None and not body.url and not body.token:
        client = factory()
    else:
        client = AuthentikClient(
            url,
            token,
            verify_tls=settings.authentik_verify_tls,
            timeout=settings.authentik_http_timeout_seconds,
            transport=getattr(request.app.state, "authentik_test_transport", None),
        )
    try:
        async with client:
            outposts = await client.outposts()
            version = await client.version()
    except Exception as exc:  # noqa: BLE001
        msg = getattr(exc, "message", None) or type(exc).__name__
        return {"ok": False, "message": f"{url}: {msg}"}
    return {
        "ok": True,
        "message": f"Verbonden met {url}"
        + (f" (Authentik {version})" if version else "")
        + f": token geldig, {len(outposts)} proxy-outpost(s).",
    }


class NtfyTest(BaseModel):
    url: str | None = Field(None, max_length=2048)
    token: str | None = Field(None, max_length=4096)


@router.post("/ntfy/test", summary="Een testmelding naar ntfy sturen")
async def test_ntfy(body: NtfyTest, request: Request, p: CurrentPrincipal, settings: SettingsDep) -> dict:
    _admin(p)
    try:
        await ntfy.send(
            settings,
            "VaultX: testmelding",
            "Deze melding komt uit VaultX > Instellingen > Integraties.",
            tags=("white_check_mark",),
            url=(body.url or "").strip() or None,
            token=(body.token or "").strip() or None,
            transport=getattr(request.app.state, "ntfy_transport", None),
        )
    except ntfy.NtfyError as exc:
        return {"ok": False, "message": exc.message}
    return {"ok": True, "message": "Testmelding verstuurd. Kijk in je ntfy-app."}
