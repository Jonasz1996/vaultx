"""Backlog 213: tokens in Authentik die nooit verlopen. Enkel voor instantiebeheerders, enkel lezen."""

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_tokens import AuthentikTokensOut
from app.services.authentik_tokens import AuthentikTokensService

router = APIRouter(prefix="/authentik-tokens", tags=["authentik"])


@router.get(
    "",
    response_model=AuthentikTokensOut,
    summary="API tokens and app passwords in Authentik that never expire",
)
async def authentik_tokens(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> AuthentikTokensOut:
    svc = AuthentikTokensService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    return AuthentikTokensOut(**await svc.overview(p))
