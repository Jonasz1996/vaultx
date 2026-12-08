from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import InvalidOperationError
from app.services import hibp, leaks

router = APIRouter(prefix="/password-health", tags=["vault"])


@router.get(
    "/pwned/{prefix}",
    response_class=PlainTextResponse,
    summary="Gelekte wachtwoorden: HIBP-hashes met dit begin (k-anonimiteit, 5 tekens)",
)
async def pwned_range(prefix: str, p: CurrentPrincipal, settings: SettingsDep) -> PlainTextResponse:
    if not settings.hibp_enabled:
        raise InvalidOperationError("Het opzoeken van gelekte wachtwoorden staat uit (zie Integraties).")
    body = await hibp.range_for(prefix)
    return PlainTextResponse(body, headers={"Cache-Control": "private, max-age=3600"})


class LeaksIn(BaseModel):
    # Enkel ids van items, nooit een wachtwoord, hash of aantal.
    items: list[UUID] = Field(default_factory=list, max_length=leaks.MAX_ITEMS)
    passwords: int = Field(0, ge=0, le=1_000_000)


@router.get("/leaks", summary="Welke kluisitems bij de laatste controle gelekt waren; of er een nieuwe mag")
async def leaks_current(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    return await leaks.current(db, settings, p.user.id)


@router.put(
    "/leaks",
    summary="Resultaat van een volledige controle in de webkluis: deze items zijn gelekt (enkel ids)",
)
async def leaks_report(body: LeaksIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    if not settings.hibp_enabled:
        raise InvalidOperationError("Het opzoeken van gelekte wachtwoorden staat uit (zie Integraties).")
    return await leaks.report(db, settings, p.user, body.items, body.passwords)
