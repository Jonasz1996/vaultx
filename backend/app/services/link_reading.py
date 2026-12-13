"""Leeslijst in Links (backlog 258, plugin links-leeslijst).

Zoals Pocket en Wallabag: een link op *Later lezen* zetten, een weergave *Leeslijst* met wat je nog niet las
(wat je het laatst erop zette eerst) en *Gelezen* met wat je al las. Een link is ook vanzelf gelezen als je
zijn leesbare kopie tot het einde leest (dat beslist de browser; hij zet dan ``read``).

Twee tijdstippen op de link: ``read_later_at`` (leeg = niet op de leeslijst) en ``read_at`` (leeg = nog niet
gelezen). Op de leeslijst = ``read_later_at`` gezet en ``read_at`` leeg. Opnieuw op *Later lezen* zetten
maakt een gelezen link weer ongelezen. Enkel een bulkactie komt in de auditlog (zoals de andere bulkacties):
lezen is geen beheer.

Met de plugin uit blijft alles bewaard, maar toont de API het niet en verandert er niets.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.models import Link
from app.repositories.links import reading_where

PLUGIN = "links-leeslijst"


def active() -> bool:
    """Staat de plugin aan? Uit = geen leeslijst tonen of wijzigen (wat erop staat, blijft bewaard)."""
    return plugins.is_enabled(PLUGIN)


def on_list(link: Link) -> bool:
    """Staat de link op de leeslijst (op Later lezen gezet en nog niet gelezen)?"""
    return link.read_later_at is not None and link.read_at is None


def apply(link: Link, *, later: bool | None = None, read: bool | None = None, now: datetime) -> bool:
    """De leesstand van een link zetten; geeft of er iets veranderde. Eerst ``later``, dan ``read``.

    - ``later=True``: op de leeslijst (ook een gelezen link: die wordt weer ongelezen). Stond hij er al
      op, dan blijft het oude tijdstip (zijn plaats in de lijst).
    - ``later=False``: van de leeslijst (gelezen of niet blijft zoals het was).
    - ``read=True``: gelezen (een gelezen link houdt zijn eerste tijdstip).
    - ``read=False``: ongelezen; stond hij op de leeslijst, dan staat hij er weer op.
    """
    changed = False
    if later is True and not on_list(link):
        link.read_later_at, link.read_at = now, None
        changed = True
    elif later is False and link.read_later_at is not None:
        link.read_later_at = None
        changed = True
    if read is True and link.read_at is None:
        link.read_at = now
        changed = True
    elif read is False and link.read_at is not None:
        link.read_at = None
        changed = True
    return changed


def merged(links: list[Link]) -> tuple[datetime | None, datetime | None]:
    """De leesstand van links die samengaan (plugin links-dubbels): wat je het laatst deed, telt. Op de
    leeslijst gezet na het lezen van een van de andere = weer ongelezen."""
    later = max((link.read_later_at for link in links if link.read_later_at), default=None)
    read = max((link.read_at for link in links if link.read_at), default=None)
    if later and read and read < later:
        read = None
    return later, read


async def summary(db: AsyncSession, user_id: UUID) -> dict[str, int]:
    """Hoeveel links op de leeslijst staan en hoeveel je al las: één query."""
    later, read = (
        await db.execute(
            select(
                func.count().filter(reading_where("later")),
                func.count().filter(reading_where("read")),
            ).where(Link.user_id == user_id)
        )
    ).one()
    return {"later": int(later), "read": int(read)}
