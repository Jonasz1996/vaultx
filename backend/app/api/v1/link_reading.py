"""Backlog 258 (plugin links-leeslijst): links op de leeslijst zetten en gelezen.

De lijst zelf is ``GET /links?reading=later`` (of ``read``); zie app/services/link_reading.py.
"""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.links import _links_out
from app.schemas.links import LinkOut, LinkReadingIn, LinkReadingSummary
from app.services import link_reading
from app.services.links import LinksService

router = APIRouter(prefix="/links", tags=["links"])


@router.get("/reading", response_model=LinkReadingSummary, summary="Hoeveel links op de leeslijst staan")
async def reading_summary(p: CurrentPrincipal, db: DbSession) -> LinkReadingSummary:
    return LinkReadingSummary(**await link_reading.summary(db, p.user.id))


@router.put(
    "/{link_id}/reading", response_model=LinkOut, summary="Op de leeslijst zetten, gelezen of ongelezen"
)
async def set_reading(link_id: UUID, body: LinkReadingIn, p: CurrentPrincipal, db: DbSession) -> LinkOut:
    """`later`: true = op de leeslijst (een gelezen link wordt weer ongelezen; stond hij er al op, dan houdt
    hij zijn plaats), false = van de leeslijst. `read`: true = gelezen (de browser zet dat ook als je de
    leesbare kopie tot het einde leest), false = ongelezen (stond hij op de leeslijst, dan staat hij er
    weer op). De auditlog krijgt niets: lezen is geen beheer."""
    link = await LinksService(db).get(p, link_id)
    if link_reading.apply(link, later=body.later, read=body.read, now=datetime.now(UTC)):
        await db.commit()
    return (await _links_out(db, [link]))[0]
