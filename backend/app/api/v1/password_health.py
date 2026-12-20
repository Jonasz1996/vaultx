from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import InvalidOperationError
from app.core.i18n import _
from app.services import hibp, leaks

router = APIRouter(prefix="/password-health", tags=["vault"])


@router.get(
    "/pwned/{prefix}",
    response_class=PlainTextResponse,
    summary="Leaked passwords: HIBP hashes with this prefix (k-anonymity, 5 characters)",
)
async def pwned_range(prefix: str, p: CurrentPrincipal, settings: SettingsDep) -> PlainTextResponse:
    if not settings.hibp_enabled:
        raise InvalidOperationError(_("Looking up leaked passwords is off (see Integrations)."))
    body = await hibp.range_for(prefix)
    return PlainTextResponse(body, headers={"Cache-Control": "private, max-age=3600"})


class LeaksIn(BaseModel):
    # Enkel ids van items, nooit een wachtwoord, hash of aantal.
    items: list[UUID] = Field(default_factory=list, max_length=leaks.MAX_ITEMS)
    passwords: int = Field(0, ge=0, le=1_000_000)


@router.get("/leaks", summary="Which vault items were leaked at the last check; whether a new one may run")
async def leaks_current(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    return await leaks.current(db, settings, p.user.id)


@router.put(
    "/leaks",
    summary="Result of a full check in the web vault: these items are leaked (only ids)",
)
async def leaks_report(body: LeaksIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    if not settings.hibp_enabled:
        raise InvalidOperationError(_("Looking up leaked passwords is off (see Integrations)."))
    return await leaks.report(db, settings, p.user, body.items, body.passwords)
