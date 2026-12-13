"""Backlog 237: mislukte aanmeldingen per IP-adres en gebruikersnaam in Authentik. Enkel voor
instantiebeheerders; een score wissen komt in de auditlog."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_reputation import AuthentikReputationOut, ReputationOut
from app.services.authentik_reputation import AuthentikReputationService

router = APIRouter(prefix="/authentik-reputation", tags=["authentik"])


def _service(request: Request, db: DbSession, settings: SettingsDep) -> AuthentikReputationService:
    return AuthentikReputationService(
        db, settings, getattr(request.app.state, "authentik_client_factory", None)
    )


@router.get(
    "",
    response_model=AuthentikReputationOut,
    summary="Negatieve reputatiescores in Authentik (mislukte aanmeldingen per IP en gebruikersnaam)",
)
async def authentik_reputation(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> AuthentikReputationOut:
    return AuthentikReputationOut(**await _service(request, db, settings).overview(p))


@router.delete(
    "/{score_uuid}",
    response_model=ReputationOut,
    summary="Eén reputatiescore in Authentik wissen (begint weer bij 0)",
)
async def clear_authentik_reputation(
    score_uuid: UUID, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> ReputationOut:
    return ReputationOut(**await _service(request, db, settings).clear(p, str(score_uuid)))
