"""Backlog 278: wie meldt zich al lang niet meer aan bij Authentik? Enkel voor instantiebeheerders, enkel
lezen."""

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_inactive import AuthentikInactiveOut
from app.services.authentik_inactive import AuthentikInactiveService

router = APIRouter(prefix="/authentik-inactive", tags=["authentik"])


@router.get(
    "",
    response_model=AuthentikInactiveOut,
    summary="Actieve Authentik-gebruikers zonder aanmelding in 90 dagen (of nooit)",
)
async def authentik_inactive(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> AuthentikInactiveOut:
    svc = AuthentikInactiveService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    return AuthentikInactiveOut(**await svc.overview(p))
