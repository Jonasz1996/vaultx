"""Backlog 200: wie in Authentik heeft geen tweede factor? Enkel voor instantiebeheerders, enkel lezen."""

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_mfa import AuthentikMfaOut
from app.services.authentik_mfa import AuthentikMfaService

router = APIRouter(prefix="/authentik-mfa", tags=["authentik"])


@router.get("", response_model=AuthentikMfaOut, summary="Actieve Authentik-gebruikers zonder tweede factor")
async def authentik_mfa(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> AuthentikMfaOut:
    svc = AuthentikMfaService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    return AuthentikMfaOut(**await svc.overview(p))
