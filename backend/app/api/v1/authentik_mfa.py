"""Backlog 200: wie in Authentik heeft geen tweede factor? Backlog 228: welke apps vragen er geen?
Enkel voor instantiebeheerders, enkel lezen."""

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_mfa import AuthentikAppMfaOut, AuthentikMfaOut
from app.services.authentik_mfa import AuthentikMfaService

router = APIRouter(prefix="/authentik-mfa", tags=["authentik"])


@router.get("", response_model=AuthentikMfaOut, summary="Active Authentik users without a second factor")
async def authentik_mfa(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> AuthentikMfaOut:
    svc = AuthentikMfaService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    return AuthentikMfaOut(**await svc.overview(p))


@router.get(
    "/apps",
    response_model=AuthentikAppMfaOut,
    summary="Does the authentication flow per app in Authentik ask for a second factor?",
)
async def authentik_app_mfa(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> AuthentikAppMfaOut:
    svc = AuthentikMfaService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    return AuthentikAppMfaOut(**await svc.apps(p))
