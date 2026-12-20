"""Backlog 227: een herstellink van Authentik voor een gebruiker. Enkel voor instantiebeheerders."""

from fastapi import APIRouter, Path, Query, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_recovery import RecoveryLink, RecoveryStatus, RecoveryUser
from app.services.authentik_recovery import AuthentikRecoveryService

router = APIRouter(prefix="/authentik-recovery", tags=["authentik"])


def _service(request: Request, db: DbSession, settings: SettingsDep) -> AuthentikRecoveryService:
    return AuthentikRecoveryService(
        db, settings, getattr(request.app.state, "authentik_client_factory", None)
    )


@router.get(
    "", response_model=RecoveryStatus, summary=("Can Authentik create a recovery link (recovery flow)?")
)
async def recovery_status(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> RecoveryStatus:
    return RecoveryStatus(**await _service(request, db, settings).status(p))


@router.get("/users", response_model=list[RecoveryUser], summary="Search users in Authentik")
async def recovery_users(
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    search: str = Query(min_length=1, max_length=100),
) -> list[RecoveryUser]:
    return [RecoveryUser(**u) for u in await _service(request, db, settings).search(p, search.strip())]


@router.post(
    "/users/{user_pk}",
    response_model=RecoveryLink,
    summary="Create a one-time recovery link (only in this answer, stored nowhere)",
)
async def recovery_link(
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    user_pk: int = Path(ge=1, le=2**31 - 1),
) -> RecoveryLink:
    return RecoveryLink(**await _service(request, db, settings).create(p, user_pk))
