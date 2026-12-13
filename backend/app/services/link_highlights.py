"""Markeringen in de leesbare kopie van Links (backlog 240, plugin links-markeringen).

Zoals de highlights van Linkwarden: in de leesbare kopie van een link tekst selecteren en markeren, met
een kleur en een notitie. Per link een lijst, en zoeken in alle markeringen (tekst, notitie en de titel of
het adres van de link). VaultX bewaart het gemarkeerde stuk zelf, met wat ervoor en erna staat en waar het
ongeveer stond: de browser zoekt het daarmee terug in de kopie. Staat het er niet meer (de kopie werd
vernieuwd), dan blijft de markering in de lijst staan, met die opmerking.

Zoals de rest van Links ziet de server deze tekst gewoon (Links is niet end-to-end versleuteld).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.errors import InvalidOperationError, NotFoundError
from app.models import Link, LinkArchive, LinkHighlight
from app.repositories.links import _like
from app.schemas.link_highlights import HighlightFound, HighlightIn, HighlightOut, HighlightPatch
from app.services.principal import Principal

PLUGIN = "links-markeringen"
# Zoveel markeringen hoogstens per link.
MAX_PER_LINK = 500


def active() -> bool:
    """Staat de plugin aan? Uit = geen markeringen tonen (ze blijven bewaard)."""
    return plugins.is_enabled(PLUGIN)


async def counts(db: AsyncSession, link_ids: list[UUID]) -> dict[UUID, int]:
    """Hoeveel markeringen elke link heeft: één query voor een hele bladzijde, niets met de plugin uit."""
    if not link_ids or not active():
        return {}
    rows = await db.execute(
        select(LinkHighlight.link_id, func.count())
        .where(LinkHighlight.link_id.in_(link_ids))
        .group_by(LinkHighlight.link_id)
    )
    return {link_id: n for link_id, n in rows}


def _out(h: LinkHighlight) -> HighlightOut:
    return HighlightOut(
        id=h.id,
        link_id=h.link_id,
        color=h.color,  # type: ignore[arg-type]
        text=h.text,
        prefix=h.prefix,
        suffix=h.suffix,
        start=h.start,
        note=h.note,
        created_at=h.created_at,
        updated_at=h.updated_at,
    )


class LinkHighlights:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _link(self, p: Principal, link_id: UUID) -> Link:
        link = await self.db.scalar(select(Link).where(Link.id == link_id, Link.user_id == p.user.id))
        if link is None:
            raise NotFoundError("Link niet gevonden")
        return link

    async def _own(self, p: Principal, highlight_id: UUID) -> LinkHighlight:
        h = await self.db.scalar(
            select(LinkHighlight).where(LinkHighlight.id == highlight_id, LinkHighlight.user_id == p.user.id)
        )
        if h is None:
            raise NotFoundError("Markering niet gevonden")
        return h

    async def for_link(self, p: Principal, link_id: UUID) -> list[HighlightOut]:
        """De markeringen van één link, in de volgorde van de tekst."""
        await self._link(p, link_id)
        rows = await self.db.scalars(
            select(LinkHighlight)
            .where(LinkHighlight.link_id == link_id, LinkHighlight.user_id == p.user.id)
            .order_by(LinkHighlight.start, LinkHighlight.created_at)
        )
        return [_out(h) for h in rows]

    async def create(self, p: Principal, link_id: UUID, body: HighlightIn) -> HighlightOut:
        await self._link(p, link_id)
        count = await self.db.scalar(
            select(func.count()).where(LinkHighlight.link_id == link_id, LinkHighlight.user_id == p.user.id)
        )
        if (count or 0) >= MAX_PER_LINK:
            raise InvalidOperationError(f"Een link heeft hoogstens {MAX_PER_LINK} markeringen")
        h = LinkHighlight(
            user_id=p.user.id,
            link_id=link_id,
            color=body.color,
            text=body.text,
            prefix=body.prefix,
            suffix=body.suffix,
            start=body.start,
            note=body.note.strip(),
        )
        self.db.add(h)
        await self.db.commit()
        await self.db.refresh(h)
        return _out(h)

    async def update(self, p: Principal, highlight_id: UUID, body: HighlightPatch) -> HighlightOut:
        h = await self._own(p, highlight_id)
        if body.color is not None:
            h.color = body.color
        if body.note is not None:
            h.note = body.note.strip()
        await self.db.commit()
        await self.db.refresh(h)
        return _out(h)

    async def delete(self, p: Principal, highlight_id: UUID) -> None:
        h = await self._own(p, highlight_id)
        await self.db.delete(h)
        await self.db.commit()

    async def search(
        self, p: Principal, *, q: str | None, color: str | None, limit: int, offset: int
    ) -> tuple[list[HighlightFound], int]:
        """Alle markeringen, de nieuwste eerst. Elk woord van ``q`` moet ergens staan: in de gemarkeerde
        tekst, de notitie, of de titel of het adres van de link (een stuk van een woord volstaat)."""
        has_copy = exists().where(LinkArchive.link_id == Link.id, LinkArchive.kind == "readable")
        stmt = (
            select(LinkHighlight, Link.name, Link.url, has_copy.label("has_copy"))
            .join(Link, Link.id == LinkHighlight.link_id)
            .where(LinkHighlight.user_id == p.user.id)
        )
        if color:
            stmt = stmt.where(LinkHighlight.color == color)
        for word in (q or "").split():
            pattern = _like(word)
            stmt = stmt.where(
                or_(
                    LinkHighlight.text.ilike(pattern),
                    LinkHighlight.note.ilike(pattern),
                    Link.name.ilike(pattern),
                    Link.url.ilike(pattern),
                )
            )
        total = await self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = await self.db.execute(
            stmt.order_by(LinkHighlight.created_at.desc(), LinkHighlight.id).limit(limit).offset(offset)
        )
        items = [
            HighlightFound(**_out(h).model_dump(), link_name=name or "", link_url=url, link_has_copy=copy)
            for h, name, url, copy in rows
        ]
        return items, total
