"""Backlog 212: actieve sessies in Authentik bekijken en afmelden. Enkel voor instantiebeheerders."""

from uuid import UUID

from fastapi import APIRouter, Path, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_sessions import AuthentikSessionsOut, SessionsEnded
from app.services.authentik_sessions import AuthentikSessionsService

router = APIRouter(prefix="/authentik-sessions", tags=["authentik"])


def _service(request: Request, db: DbSession, settings: SettingsDep) -> AuthentikSessionsService:
    return AuthentikSessionsService(
        db, settings, getattr(request.app.state, "authentik_client_factory", None)
    )


@router.get("", response_model=AuthentikSessionsOut, summary="Actieve sessies in Authentik, per gebruiker")
async def authentik_sessions(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> AuthentikSessionsOut:
    return AuthentikSessionsOut(**await _service(request, db, settings).overview(p))


@router.delete(
    "/{session_uuid}", response_model=SessionsEnded, summary="Eén sessie in Authentik beëindigen (afmelden)"
)
async def end_authentik_session(
    session_uuid: UUID, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> SessionsEnded:
    ended = await _service(request, db, settings).end_session(p, str(session_uuid))
    return SessionsEnded(ended=ended)


@router.post(
    "/users/{user_pk}/logout",
    response_model=SessionsEnded,
    summary="Alle sessies van één gebruiker in Authentik beëindigen",
)
async def end_authentik_user_sessions(
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    user_pk: int = Path(ge=1, le=2**31 - 1),
) -> SessionsEnded:
    ended = await _service(request, db, settings).end_user_sessions(p, user_pk)
    return SessionsEnded(ended=ended)
