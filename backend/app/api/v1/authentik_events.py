"""Authentik-gebeurtenissen (N5): mislukte logins en geweigerde toegang, enkel voor beheerders."""

from fastapi import APIRouter, Query, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_events import AuthentikEventsOut
from app.services.authentik_events import AuthentikEventService

router = APIRouter(prefix="/authentik-events", tags=["authentik"])


@router.get(
    "", response_model=AuthentikEventsOut, summary="Mislukte logins en geweigerde toegang in Authentik"
)
async def authentik_events(
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    hours: int = Query(24, ge=1, le=168, description="Venster in uren (max. 7 dagen)"),
) -> AuthentikEventsOut:
    svc = AuthentikEventService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    return AuthentikEventsOut(**await svc.summary(p, hours))
