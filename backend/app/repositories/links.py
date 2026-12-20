from typing import Any, Literal
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    Text,
    case,
    cast,
    delete,
    func,
    literal,
    literal_column,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.orm import undefer

from app.models import Link, LinkArchive, LinkCheck, LinkCollection, LinkHighlight, LinkTag, link_tag_map
from app.repositories.base import Repository

# Backlog 206: zoeken in de tekst van een pagina met PostgreSQL full-text (migratie 0068: GIN-index
# ix_links_text_fts en de functie vaultx_links_with_text). Configuratie "simple": geen stamwoorden en
# geen stopwoorden, want pagina's zijn Nederlands, Engels of iets anders. Enkel de eerste
# TEXT_SEARCH_CHARS tekens (hetzelfde getal als in de migratie).
TEXT_SEARCH_CHARS = 100_000
TEXT_SEARCH_CONFIG = literal_column("'simple'::regconfig")
# Het stukje tekst rond een treffer (ts_headline). De treffers staan tussen twee
# stuurtekens die in de tekst zelf niet kunnen voorkomen (ze worden eerst weggehaald).
SNIPPET_START, SNIPPET_STOP = "\x02", "\x03"
FRAGMENT_DELIMITER = " … "
HEADLINE_OPTIONS = (
    f'StartSel="{SNIPPET_START}", StopSel="{SNIPPET_STOP}", MaxWords=30, MinWords=12, '
    f'MaxFragments=2, FragmentDelimiter="{FRAGMENT_DELIMITER}"'
)
# Zoveel tekens van het begin en het einde van de tekst, om te zien of het stukje daar begint of eindigt.
SNIPPET_EDGE = 400
# Zoveel woorden per zoekterm in de tekst, hoogstens ("a-b-c" geeft a, b, c en a-b-c).
MAX_LEXEMES = 16

# Plugin links-leeslijst (backlog 258): de leeslijst (op Later lezen gezet en nog niet gelezen) of gelezen.
ReadingView = Literal["later", "read"]


def reading_where(view: ReadingView) -> ColumnElement[bool]:
    """De voorwaarde voor een weergave: ``later`` = de leeslijst, ``read`` = gelezen."""
    if view == "later":
        return Link.read_later_at.is_not(None) & Link.read_at.is_(None)
    return Link.read_at.is_not(None)


def reading_order(view: ReadingView) -> Any:
    """Waarop Nieuwste en Oudste eerst sorteren in een weergave: wanneer de link op de leeslijst kwam, of
    wanneer je hem las."""
    return Link.read_later_at if view == "later" else Link.read_at


class LinkCollectionRepository(Repository[LinkCollection]):
    model = LinkCollection

    async def for_user(self, user_id: UUID) -> list[LinkCollection]:
        rows = await self.db.scalars(
            select(LinkCollection).where(LinkCollection.user_id == user_id).order_by(LinkCollection.name)
        )
        return list(rows)

    async def owned(self, user_id: UUID, collection_id: UUID) -> LinkCollection | None:
        return await self.db.scalar(
            select(LinkCollection).where(
                LinkCollection.id == collection_id, LinkCollection.user_id == user_id
            )
        )

    async def link_counts(self, user_id: UUID) -> dict[UUID | None, int]:
        rows = await self.db.execute(
            select(Link.collection_id, func.count())
            .where(Link.user_id == user_id)
            .group_by(Link.collection_id)
        )
        return {cid: int(n) for cid, n in rows}


class LinkTagRepository(Repository[LinkTag]):
    model = LinkTag

    async def with_counts(self, user_id: UUID) -> list[tuple[LinkTag, int]]:
        rows = await self.db.execute(
            select(LinkTag, func.count(link_tag_map.c.link_id))
            .outerjoin(link_tag_map, link_tag_map.c.tag_id == LinkTag.id)
            .where(LinkTag.user_id == user_id)
            .group_by(LinkTag.id)
            .order_by(func.lower(LinkTag.name))
        )
        return [(t, int(n)) for t, n in rows]

    async def owned(self, user_id: UUID, tag_id: UUID) -> LinkTag | None:
        return await self.db.scalar(select(LinkTag).where(LinkTag.id == tag_id, LinkTag.user_id == user_id))

    async def by_names(self, user_id: UUID, names: list[str]) -> dict[str, LinkTag]:
        if not names:
            return {}
        rows = await self.db.scalars(
            select(LinkTag).where(LinkTag.user_id == user_id, LinkTag.name.in_(names))
        )
        return {t.name: t for t in rows}

    async def links_with(self, tag_id: UUID) -> list[Link]:
        rows = await self.db.scalars(
            select(Link)
            .join(link_tag_map, link_tag_map.c.link_id == Link.id)
            .where(link_tag_map.c.tag_id == tag_id)
        )
        return list(rows)


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _lexeme(word: str) -> str:
    """Een woord als tsquery: tussen aanhalingstekens (zoals de syntaxis van PostgreSQL het wil) en
    als voorvoegsel, zodat "dedup" ook "deduplicatie" vindt. Eén letter of cijfer enkel exact: als
    voorvoegsel zou dat bijna elke pagina vinden."""
    quoted = "'" + word.replace("\\", "\\\\").replace("'", "''") + "'"
    return quoted + ":*" if len(word) >= 2 else quoted


def tsquery_all(lexemes: list[str]) -> str:
    """Alle woorden moeten in de tekst staan (één zoekterm, bv. "e-mail")."""
    return " & ".join(_lexeme(w) for w in lexemes)


def tsquery_any(lexemes: list[str]) -> str:
    """Eender welk woord (om alle treffers in het stukje tekst aan te duiden)."""
    return " | ".join(_lexeme(w) for w in lexemes)


def _tsquery(tsquery: str) -> ColumnElement[Any]:
    return cast(literal(tsquery, Text), TSQUERY)


def text_matches(tsquery: str) -> ColumnElement[bool]:
    """Staat de zoekterm in de tekst van de pagina? Via vaultx_links_with_text (migratie 0068), die
    altijd de GIN-index neemt: zelf zou PostgreSQL bij een veelvoorkomend woord de tekst van elke link
    opnieuw ontleden. De functie geeft links van alle gebruikers; de zoekopdracht houdt het bij die
    van de gebruiker."""
    return Link.id.in_(select(func.vaultx_links_with_text(_tsquery(tsquery))))


class LinkRepository(Repository[Link]):
    model = Link

    async def owned(self, user_id: UUID, link_id: UUID) -> Link | None:
        return await self.db.scalar(select(Link).where(Link.id == link_id, Link.user_id == user_id))

    async def owned_many(self, user_id: UUID, ids: list[UUID]) -> list[Link]:
        """De links met die id's die van deze gebruiker zijn (backlog 210), met tags en archieven
        (zonder inhoud: die en de tekst van de pagina laden pas als iemand ze vraagt)."""
        if not ids:
            return []
        stmt = select(Link).where(Link.user_id == user_id, Link.id.in_(ids))
        return list((await self.db.scalars(stmt)).all())

    async def delete_many(self, user_id: UUID, ids: list[UUID]) -> int:
        """In één statement; archieven, tags en wachtende kopieën gaan mee via ON DELETE CASCADE."""
        if not ids:
            return 0
        stmt = delete(Link).where(Link.user_id == user_id, Link.id.in_(ids))
        result = await self.db.execute(stmt.execution_options(synchronize_session=False))
        return int(result.rowcount or 0)

    async def by_urls(self, user_id: UUID, exact: str, bases: list[str], limit: int) -> list[dict[str, Any]]:
        """Backlog 211: de links van deze gebruiker die zonder hun #-deel een van ``bases`` zijn (VaultX
        Invuller vraagt of een pagina al in Links staat). Exact ``exact`` eerst, dan de nieuwste. Twee
        queries; geen archieven of tekst."""
        if not bases:
            return []
        rows = (
            await self.db.execute(
                select(
                    Link.id,
                    Link.url,
                    Link.name,
                    Link.description,
                    Link.collection_id,
                    Link.pinned,
                    Link.created_at,
                )
                .where(Link.user_id == user_id, func.split_part(Link.url, "#", 1).in_(bases))
                .order_by((Link.url == exact).desc(), Link.created_at.desc(), Link.id)
                .limit(limit)
            )
        ).all()
        if not rows:
            return []
        tags: dict[UUID, list[str]] = {}
        for link_id, name in await self.db.execute(
            select(link_tag_map.c.link_id, LinkTag.name)
            .join(LinkTag, LinkTag.id == link_tag_map.c.tag_id)
            .where(link_tag_map.c.link_id.in_([r.id for r in rows]))
            .order_by(func.lower(LinkTag.name))
        ):
            tags.setdefault(link_id, []).append(name)
        return [{**r._asdict(), "tags": tags.get(r.id, [])} for r in rows]

    async def quick(self, user_id: UUID, limit: int) -> tuple[list[dict[str, Any]], bool]:
        """Id, titel, adres, collectie, vastgepind en tags van de nieuwste ``limit`` links, voor de
        snelkiezer: twee queries, hoeveel links of tags er ook zijn (geen archieven of tekst)."""
        # Een bewaard bestand (geen adres, backlog 253) opent als zijn archief: pdf of screenshot.
        file_kind = (
            select(func.min(LinkArchive.kind))
            .where(LinkArchive.link_id == Link.id, LinkArchive.kind.in_(("pdf", "screenshot")))
            .correlate(Link)
            .scalar_subquery()
        )
        rows = (
            await self.db.execute(
                select(
                    Link.id,
                    Link.name,
                    Link.url,
                    Link.collection_id,
                    Link.pinned,
                    case((Link.url == "", file_kind), else_=None).label("file"),
                )
                .where(Link.user_id == user_id)
                .order_by(Link.created_at.desc(), Link.id)
                .limit(limit + 1)
            )
        ).all()
        tags: dict[UUID, list[str]] = {}
        for link_id, name in await self.db.execute(
            select(link_tag_map.c.link_id, LinkTag.name)
            .join(LinkTag, LinkTag.id == link_tag_map.c.tag_id)
            .where(LinkTag.user_id == user_id)
            .order_by(func.lower(LinkTag.name))
        ):
            tags.setdefault(link_id, []).append(name)
        items = [
            {
                "id": r.id,
                "name": r.name,
                "url": r.url,
                "collection_id": r.collection_id,
                "pinned": r.pinned,
                "tags": tags.get(r.id, []),
                "file": r.file,
            }
            for r in rows[:limit]
        ]
        return items, len(rows) > limit

    def search(
        self,
        user_id: UUID,
        *,
        q: str | None = None,
        collection_id: UUID | None = None,
        unsorted: bool = False,
        tag: str | None = None,
        pinned: bool | None = None,
        broken: bool = False,
        reading: ReadingView | None = None,
        sort: str = "newest",
        text_queries: dict[str, str] | None = None,
        highlights: bool = False,
    ) -> Select:
        """Elk woord van ``q`` moet ergens staan: in de titel, het adres, de beschrijving of een tag
        (een stuk van een woord volstaat), of in de tekst van de pagina (``text_queries``: de tsquery
        per woord, uit text_terms; daar telt het begin van een woord, backlog 206). Met ``highlights``
        (plugin links-markeringen aan, backlog 244) telt ook de tekst of notitie van een markering.
        ``reading`` (plugin links-leeslijst, backlog 258): enkel de leeslijst (``later``) of wat je las
        (``read``); Nieuwste en Oudste eerst gaan dan op wanneer je hem erop zette of las."""
        stmt = select(Link).where(Link.user_id == user_id)
        if collection_id is not None:
            stmt = stmt.where(Link.collection_id == collection_id)
        elif unsorted:
            stmt = stmt.where(Link.collection_id.is_(None))
        if pinned is not None:
            stmt = stmt.where(Link.pinned.is_(pinned))
        if broken:  # backlog 215: plugin links-controle
            stmt = stmt.where(Link.id.in_(select(LinkCheck.link_id).where(LinkCheck.status == "kapot")))
        if reading is not None:
            stmt = stmt.where(reading_where(reading))
        if tag:
            stmt = stmt.where(
                Link.id.in_(
                    select(link_tag_map.c.link_id)
                    .join(LinkTag, LinkTag.id == link_tag_map.c.tag_id)
                    .where(LinkTag.user_id == user_id, LinkTag.name == tag)
                )
            )
        for word in (q or "").split():
            pattern = _like(word)
            where = [
                Link.name.ilike(pattern),
                Link.url.ilike(pattern),
                Link.description.ilike(pattern),
                Link.id.in_(
                    select(link_tag_map.c.link_id)
                    .join(LinkTag, LinkTag.id == link_tag_map.c.tag_id)
                    .where(LinkTag.user_id == user_id, LinkTag.name.ilike(pattern))
                ),
            ]
            tsquery = (text_queries or {}).get(word)
            if tsquery:
                where.append(text_matches(tsquery))
            if highlights:
                where.append(
                    Link.id.in_(
                        select(LinkHighlight.link_id).where(
                            LinkHighlight.user_id == user_id,
                            or_(LinkHighlight.text.ilike(pattern), LinkHighlight.note.ilike(pattern)),
                        )
                    )
                )
            stmt = stmt.where(or_(*where))
        when = Link.created_at if reading is None else reading_order(reading)
        order = {
            "newest": (when.desc(), Link.id),
            "oldest": (when.asc(), Link.id),
            "name": (func.lower(Link.name).asc(), Link.id),
            "name_desc": (func.lower(Link.name).desc(), Link.id),
            # Plugin links-bladwijzerbalk: de volgorde op de balk (wat geen plaats heeft, daarna op datum).
            "bar": (Link.position.asc().nulls_last(), Link.created_at.asc(), Link.id),
        }[sort]
        return stmt.order_by(*order)

    async def text_terms(self, words: list[str]) -> list[list[str]]:
        """De woorden van elke zoekterm zoals PostgreSQL ze in de tekst van een pagina ziet: dezelfde
        parser als de index, dus "vaultx.example.com" blijft één woord en "e-mail" wordt e, e-mail en
        mail. Eén query voor alle zoektermen."""
        if not words:
            return []
        row = (
            await self.db.execute(
                select(*[func.tsvector_to_array(func.to_tsvector(TEXT_SEARCH_CONFIG, w)) for w in words])
            )
        ).one()
        return [list(lexemes or [])[:MAX_LEXEMES] for lexemes in row]

    async def snippets(self, link_ids: list[UUID], tsquery: str) -> dict[UUID, tuple[str, str, str]]:
        """Per link het stukje tekst rond de treffers (ts_headline, met SNIPPET_START/STOP rond elke
        treffer), met het begin en het einde van de tekst (om te zien of het stukje daar begint of
        eindigt). Enkel links waarvan de tekst een treffer heeft (via de index): ts_headline ontleedt
        de hele tekst. Eén query voor de hele pagina."""
        if not link_ids:
            return {}
        column = Link.__table__.c.text_content
        source = func.translate(func.left(column, TEXT_SEARCH_CHARS), SNIPPET_START + SNIPPET_STOP, "")
        headline = func.ts_headline(TEXT_SEARCH_CONFIG, source, _tsquery(tsquery), HEADLINE_OPTIONS)
        head, tail = func.left(column, SNIPPET_EDGE), func.right(column, SNIPPET_EDGE)
        rows = await self.db.execute(
            select(Link.id, headline, head, tail).where(Link.id.in_(link_ids), text_matches(tsquery))
        )
        return {row[0]: (row[1], row[2], row[3]) for row in rows if row[1] and SNIPPET_START in row[1]}

    async def in_collection(self, user_id: UUID, collection_id: UUID | None) -> list[Link]:
        cond = Link.collection_id.is_(None) if collection_id is None else Link.collection_id == collection_id
        return list(await self.db.scalars(select(Link).where(Link.user_id == user_id, cond)))

    async def export_rows(self, user_id: UUID) -> list[dict[str, Any]]:
        """Alle links voor de export, oudste eerst: twee queries, hoeveel links er ook zijn (backlog 242).
        Via de ORM laadde elke 500 links nog eens hun tags en archieven (47 queries voor 10.000 links)."""
        rows = (
            await self.db.execute(
                select(
                    Link.id,
                    Link.url,
                    Link.name,
                    Link.description,
                    Link.collection_id,
                    Link.pinned,
                    Link.created_at,
                    Link.read_later_at,
                    Link.read_at,
                )
                .where(Link.user_id == user_id)
                .order_by(Link.created_at, Link.id)
            )
        ).all()
        tags: dict[UUID, list[str]] = {}
        for link_id, name in await self.db.execute(
            select(link_tag_map.c.link_id, LinkTag.name)
            .join(LinkTag, LinkTag.id == link_tag_map.c.tag_id)
            .where(LinkTag.user_id == user_id)
            .order_by(LinkTag.name)  # zoals Link.tags
        ):
            tags.setdefault(link_id, []).append(name)
        return [{**r._asdict(), "tags": tags.get(r.id, [])} for r in rows]

    async def all_for_user(self, user_id: UUID, *, with_text: bool = False) -> list[Link]:
        stmt = select(Link).where(Link.user_id == user_id).order_by(Link.created_at, Link.id)
        if with_text:
            stmt = stmt.options(undefer(Link.text_content))
        rows = await self.db.scalars(stmt)
        return list(rows)

    async def archive(self, link_id: UUID, kind: str) -> LinkArchive | None:
        return await self.db.scalar(
            select(LinkArchive)
            .where(LinkArchive.link_id == link_id, LinkArchive.kind == kind)
            .options(undefer(LinkArchive.data))
        )
