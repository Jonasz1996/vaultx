"""Links, collecties en tags (fase 10): een bladwijzerbeheerder zoals Linkwarden.

Alles is per gebruiker; een collectie delen via een geheime link kan met de plugin links-delen
(app/services/link_shares.py). Gewone bewerkingen van een link komen niet in de auditlog (net als
bij notities), aanmaken, verwijderen, collecties, tags en importeren wel.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.models import Link, LinkArchive, LinkCollection, LinkHighlight, LinkTag
from app.repositories import LinkCollectionRepository, LinkRepository, LinkTagRepository
from app.repositories.links import (
    FRAGMENT_DELIMITER,
    SNIPPET_START,
    SNIPPET_STOP,
    tsquery_all,
    tsquery_any,
)
from app.schemas.links import MAX_TAGS, CollectionIn, CollectionUpdate, LinkBulk, LinkIn, LinkUpdate
from app.services import link_archive, link_check, link_highlights, link_reading
from app.services.audit import AuditService
from app.services.principal import Actor, Principal

ARCHIVE_KINDS = ("screenshot", "pdf", "readable", "page", "preview")
# Zoveel links geeft de snelkiezer (Ctrl+O) hoogstens mee; daarboven de nieuwste.
QUICK_MAX = 5000
# Backlog 210: zoveel hosts hoogstens in de auditregel van een bulkverwijdering.
BULK_AUDIT_HOSTS = 50
# Backlog 211: zoveel links hoogstens als VaultX Invuller vraagt of een pagina al in Links staat.
LOOKUP_MAX = 5
# Zoveel tags (de meest gebruikte) geeft VaultX de Invuller als suggesties.
INVULLER_TAGS = 500
# Backlog 206: het stukje tekst rond een treffer, hoogstens zoveel tekens.
SNIPPET_MAX = 320
_MARKS = re.compile(f"([{SNIPPET_START}{SNIPPET_STOP}])")
_SPACE = re.compile(r"\s+")


def _reading_export(link: dict[str, Any], on: bool) -> dict[str, str]:
    """De leesstand van een link in de export (plugin links-leeslijst, backlog 258): enkel wat gezet is."""
    if not on:
        return {}
    return {key: link[key].isoformat() for key in ("read_later_at", "read_at") if link[key] is not None}


def _host(url: str) -> str:
    """Enkel de host voor de auditlog; een adres dat urlsplit niet leest, ingekort."""
    if not url:
        return _("(file)")  # een bewaard bestand, backlog 253
    try:
        return urlsplit(url).hostname or url[:100]
    except ValueError:
        return url[:100]


def url_variants(url: str) -> list[str]:
    """Backlog 211: de adressen zonder #-deel die als "dezelfde pagina" tellen, dat van ``url`` eerst:
    met of zonder / op het einde van het pad. Geen andere host, poort, schema of hoofdletters:
    https://a/X en https://a/x kunnen twee pagina's zijn."""
    base = url.strip().split("#", 1)[0]
    out: dict[str, None] = {base: None}
    try:
        s = urlsplit(base)
    except ValueError:
        return list(out)
    if s.scheme and s.netloc:
        toggled = s.path[:-1] if s.path.endswith("/") else s.path + "/"
        for path in ("", "/") if s.path in ("", "/") else (toggled,):
            out.setdefault(urlunsplit((s.scheme, s.netloc, path, s.query, "")), None)
    return list(out)


def _norm(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def snippet_parts(
    headline: str, head: str = "", tail: str = "", limit: int = SNIPPET_MAX
) -> list[tuple[str, bool]]:
    """De uitvoer van ts_headline als stukken (tekst, treffer?), witruimte samengevoegd en hoogstens
    ``limit`` tekens. Gewone tekst, geen HTML: de webinterface zet treffers zelf in <mark>. "…" vooraan
    of achteraan als het stukje niet aan het begin (``head``) of einde (``tail``) van de tekst staat."""
    parts: list[tuple[str, bool]] = []

    def add(text: str, hit: bool) -> None:
        if parts and parts[-1][1] == hit:
            parts[-1] = (parts[-1][0] + text, hit)
        else:
            parts.append((text, hit))

    plain = _MARKS.sub("", headline)
    fragments = [_norm(f) for f in plain.split(FRAGMENT_DELIMITER)]
    if fragments[0] and not _norm(head).startswith(fragments[0][:200]):
        add("… ", False)
    used, hit, full = 0, False, False
    for piece in _MARKS.split(headline):
        if piece in (SNIPPET_START, SNIPPET_STOP):
            hit = piece == SNIPPET_START
            continue
        text = _SPACE.sub(" ", piece)
        if not used:
            text = text.lstrip()
        if not text:
            continue
        full = used + len(text) > limit
        if full:
            # Afkappen tussen twee woorden, niet in een woord.
            room = max(0, limit - used)
            cut = text[:room]
            if text[room : room + 1] not in ("", " ") and " " in cut:
                cut = cut[: cut.rfind(" ")]
            text = cut.rstrip() + "…"
        used += len(text)
        add(text, hit)
        if full:
            break
    if not used:
        return []
    parts[-1] = (parts[-1][0].rstrip(), parts[-1][1])
    if not full and fragments[-1] and not _norm(tail).endswith(fragments[-1][-200:]):
        add(" …", False)
    return parts


class LinksService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.collections_repo = LinkCollectionRepository(db)
        self.tags_repo = LinkTagRepository(db)
        self.links = LinkRepository(db)

    async def _audit(self, actor: Actor, action: str, target_type: str, target_id: Any, **details) -> None:
        await AuditService(self.db).record(
            action, actor, target_type=target_type, target_id=target_id, details=details or None
        )

    # Collecties

    async def _collection(self, p: Principal, collection_id: UUID) -> LinkCollection:
        c = await self.collections_repo.owned(p.user.id, collection_id)
        if c is None:
            raise NotFoundError(_("Collection not found"))
        return c

    async def collections(self, p: Principal) -> tuple[list[LinkCollection], dict[UUID | None, int]]:
        return (
            await self.collections_repo.for_user(p.user.id),
            await self.collections_repo.link_counts(p.user.id),
        )

    async def collection_list(self, p: Principal) -> list[LinkCollection]:
        """Mijn collecties op naam, zonder het aantal links (VaultX Invuller, backlog 211)."""
        return await self.collections_repo.for_user(p.user.id)

    async def create_collection(self, p: Principal, data: CollectionIn) -> LinkCollection:
        if data.parent_id is not None:
            await self._collection(p, data.parent_id)
        c = self.collections_repo.add(
            LinkCollection(
                user_id=p.user.id,
                parent_id=data.parent_id,
                name=data.name.strip(),
                description=data.description,
                color=data.color,
            )
        )
        await self.db.flush()
        await self._audit(p.actor, "links.collection.create", "link_collection", c.id, name=c.name)
        await self.db.commit()
        return c

    async def update_collection(
        self, p: Principal, collection_id: UUID, data: CollectionUpdate
    ) -> LinkCollection:
        c = await self._collection(p, collection_id)
        if "parent_id" in data.model_fields_set and data.parent_id != c.parent_id:
            if data.parent_id is not None:
                # Niet in zichzelf of in een eigen subcollectie hangen.
                all_cols = {x.id: x for x in await self.collections_repo.for_user(p.user.id)}
                node = all_cols.get(data.parent_id)
                if node is None:
                    raise NotFoundError(_("Parent collection not found"))
                while node is not None:
                    if node.id == c.id:
                        raise InvalidOperationError(_("A collection can't go into itself or a subcollection"))
                    node = all_cols.get(node.parent_id) if node.parent_id else None
            c.parent_id = data.parent_id
        if data.name is not None:
            c.name = data.name.strip()
        if data.description is not None:
            c.description = data.description
        if data.color is not None:
            c.color = data.color
        c.updated_at = datetime.now(UTC)
        await self.db.commit()
        return c

    async def delete_collection(self, p: Principal, collection_id: UUID) -> None:
        c = await self._collection(p, collection_id)
        await self._audit(p.actor, "links.collection.delete", "link_collection", c.id, name=c.name)
        await self.collections_repo.delete(c)
        await self.db.commit()

    # Tags

    async def tags(self, p: Principal) -> list[tuple[LinkTag, int]]:
        return await self.tags_repo.with_counts(p.user.id)

    async def resolve_tags(self, user_id: UUID, names: list[str], cache: dict[str, LinkTag] | None = None):
        """Bestaande tags opzoeken en ontbrekende aanmaken. Geeft (tags, aantal nieuw)."""
        cache = cache if cache is not None else {}
        missing = [n for n in names if n not in cache]
        cache.update(await self.tags_repo.by_names(user_id, missing))
        created = 0
        for n in names:
            if n not in cache:
                cache[n] = self.tags_repo.add(LinkTag(user_id=user_id, name=n, created_at=datetime.now(UTC)))
                created += 1
        return [cache[n] for n in names], created

    async def _tag(self, p: Principal, tag_id: UUID) -> LinkTag:
        t = await self.tags_repo.owned(p.user.id, tag_id)
        if t is None:
            raise NotFoundError(_("Tag not found"))
        return t

    async def rename_tag(self, p: Principal, tag_id: UUID, name: str) -> LinkTag:
        """Hernoemen; bestaat de nieuwe naam al, dan worden beide tags samengevoegd."""
        tag = await self._tag(p, tag_id)
        name = " ".join(name.split()).lstrip("#")
        if not name:
            raise InvalidOperationError(_("Empty tag name"))
        if name == tag.name:
            return tag
        other = (await self.tags_repo.by_names(p.user.id, [name])).get(name)
        old = tag.name
        if other is None:
            tag.name = name
            result = tag
        else:
            for link in await self.tags_repo.links_with(tag.id):
                if other not in link.tags:
                    link.tags.append(other)
                link.tags.remove(tag)
            await self.db.flush()
            await self.tags_repo.delete(tag)
            result = other
        await self._audit(p.actor, "links.tag.rename", "link_tag", result.id, old=old, new=name)
        await self.db.commit()
        return result

    async def delete_tag(self, p: Principal, tag_id: UUID) -> None:
        tag = await self._tag(p, tag_id)
        await self._audit(p.actor, "links.tag.delete", "link_tag", tag.id, name=tag.name)
        await self.tags_repo.delete(tag)
        await self.db.commit()

    # Links

    async def _link(self, p: Principal, link_id: UUID) -> Link:
        link = await self.links.owned(p.user.id, link_id)
        if link is None:
            raise NotFoundError(_("Link not found"))
        return link

    async def search(
        self, p: Principal, *, limit: int, offset: int, q: str | None = None, **filters: Any
    ) -> tuple[list[Link], int, dict[UUID, list[tuple[str, bool]]]]:
        """Een pagina links, het totaal en (bij een zoekterm) per link het stukje tekst rond de
        treffers in de tekst van de pagina (backlog 206)."""
        words = (q or "").split()
        lexemes = await self.links.text_terms(words)
        text_queries = {word: tsquery_all(found) for word, found in zip(words, lexemes, strict=True) if found}
        stmt = self.links.search(
            p.user.id, q=q, text_queries=text_queries, highlights=link_highlights.active(), **filters
        )
        items, total = await self.links.page(stmt, limit=limit, offset=offset)
        every = sorted({lexeme for found in lexemes for lexeme in found})
        snippets: dict[UUID, list[tuple[str, bool]]] = {}
        if items and every:
            found = await self.links.snippets([i.id for i in items], tsquery_any(every))
            for link_id, (headline, head, tail) in found.items():
                if parts := snippet_parts(headline, head, tail):
                    snippets[link_id] = parts
        return items, total, snippets

    async def get(self, p: Principal, link_id: UUID) -> Link:
        return await self._link(p, link_id)

    async def quick(self, p: Principal) -> tuple[list[dict[str, Any]], bool]:
        """Alle links compact voor de snelkiezer (Ctrl+O, backlog 170); hoogstens QUICK_MAX."""
        return await self.links.quick(p.user.id, QUICK_MAX)

    async def lookup(self, p: Principal, url: str) -> list[dict[str, Any]]:
        """Backlog 211: staat dit adres al in Links? Hoogstens LOOKUP_MAX links, het exacte adres
        eerst; ``exact`` is False als het enkel in een / op het einde of het #-deel verschilt (ook
        een bewaarde link met een ander #-deel is dezelfde pagina)."""
        url = url.strip()
        hits = await self.links.by_urls(p.user.id, url, url_variants(url), LOOKUP_MAX)
        return [{**h, "exact": h["url"] == url} for h in hits]

    async def popular_tags(self, p: Principal, limit: int = INVULLER_TAGS) -> list[str]:
        """De namen van de meest gebruikte tags (dan op naam), als suggesties in VaultX Invuller."""
        ranked = sorted(
            await self.tags_repo.with_counts(p.user.id), key=lambda tn: (-tn[1], tn[0].name.lower())
        )
        return [t.name for t, _unused in ranked[:limit]]

    async def create(self, p: Principal, data: LinkIn, *, via: str | None = None) -> Link:
        if data.collection_id is not None:
            await self._collection(p, data.collection_id)
        tags, _unused = await self.resolve_tags(p.user.id, data.tags)
        now = datetime.now(UTC)
        link = self.links.add(
            Link(
                user_id=p.user.id,
                collection_id=data.collection_id,
                url=data.url,
                name=data.name.strip(),
                description=data.description,
                pinned=data.pinned,
                source="manual",
                created_at=now,
                updated_at=now,
                # Plugin links-leeslijst (backlog 258): Link toevoegen > Later lezen.
                read_later_at=now if data.read_later and link_reading.active() else None,
                tags=tags,
                archives=[],
            )
        )
        await self.db.flush()
        extra = {"via": via} if via else {}
        await self._audit(p.actor, "links.link.create", "link", link.id, url=link.url, **extra)
        # Plugin links-archief: een leesbare kopie bewaren als de gebruiker dat voor nieuwe links wil.
        await link_archive.queue_new(self.db, p.user.id, [link], "zelf")
        await self.db.commit()
        return link

    async def update(self, p: Principal, link_id: UUID, data: LinkUpdate) -> Link:
        link = await self._link(p, link_id)
        if "collection_id" in data.model_fields_set and data.collection_id != link.collection_id:
            if data.collection_id is not None:
                await self._collection(p, data.collection_id)
            link.collection_id = data.collection_id
        if data.url is not None and data.url != link.url:
            link.url = data.url
            await link_check.reset(self.db, link.id)  # plugin links-controle: opnieuw nakijken
        if data.name is not None:
            link.name = data.name.strip()
        if data.description is not None:
            link.description = data.description
        if data.pinned is not None:
            link.pinned = data.pinned
        if data.tags is not None:
            link.tags, _unused = await self.resolve_tags(p.user.id, data.tags)
        link.updated_at = datetime.now(UTC)
        await self.db.commit()
        return link

    async def bulk(self, p: Principal, data: LinkBulk) -> int:
        """Backlog 210: meerdere links tegelijk. Alles of niets: is één id niet (meer) van jou, dan
        verandert er niets. Geeft hoeveel links echt veranderden; één regel in de auditlog."""
        ids = list(dict.fromkeys(data.ids))
        links = await self.links.owned_many(p.user.id, ids)
        if len(links) != len(ids):
            missing = len(ids) - len(links)
            raise NotFoundError(
                _(
                    "{missing} of the {value} links not found; nothing was changed",
                    missing=missing,
                    value=len(ids),
                )
            )
        now = datetime.now(UTC)
        details: dict[str, Any] = {"actie": data.action, "aantal": len(links)}
        changed = 0
        if data.action == "move":
            details["collectie"] = None
            if data.collection_id is not None:
                details["collectie"] = (await self._collection(p, data.collection_id)).name
            for link in links:
                if link.collection_id != data.collection_id:
                    link.collection_id = data.collection_id
                    link.updated_at = now
                    changed += 1
        elif data.action == "tag":
            details["tags"] = data.tags
            tags, _unused = await self.resolve_tags(p.user.id, data.tags)
            for link in links:
                have = {t.name for t in link.tags}
                new = [t for t in tags if t.name not in have]
                if not new:
                    continue
                if len(link.tags) + len(new) > MAX_TAGS:
                    raise InvalidOperationError(
                        _(
                            "A link may have at most {MAX_TAGS} tags ({value}); nothing was changed",
                            MAX_TAGS=MAX_TAGS,
                            value=link.name or link.url,
                        )
                    )
                link.tags = [*link.tags, *new]
                link.updated_at = now
                changed += 1
        elif data.action == "untag":
            details["tags"] = data.tags
            drop = set(data.tags)
            for link in links:
                keep = [t for t in link.tags if t.name not in drop]
                if len(keep) != len(link.tags):
                    link.tags = keep
                    link.updated_at = now
                    changed += 1
        elif data.action in ("pin", "unpin"):
            want = data.action == "pin"
            for link in links:
                if link.pinned != want:
                    link.pinned = want
                    link.updated_at = now
                    changed += 1
        elif data.action in ("later", "read"):
            # Plugin links-leeslijst (backlog 258).
            if not link_reading.active():
                raise InvalidOperationError(_("The reading list is off (Settings > Plugins)"))
            later = True if data.action == "later" else None
            read = True if data.action == "read" else None
            for link in links:
                if link_reading.apply(link, later=later, read=read, now=now):
                    changed += 1
        else:  # delete
            hosts = sorted({_host(link.url) for link in links})
            details["hosts"] = hosts[:BULK_AUDIT_HOSTS]
            if len(hosts) > BULK_AUDIT_HOSTS:
                details["hosts_meer"] = len(hosts) - BULK_AUDIT_HOSTS
            changed = await self.links.delete_many(p.user.id, ids)
        details["gewijzigd"] = changed
        await self._audit(p.actor, "links.bulk", "link", None, **details)
        await self.db.commit()
        return changed

    async def delete(self, p: Principal, link_id: UUID) -> None:
        link = await self._link(p, link_id)
        await self._audit(p.actor, "links.link.delete", "link", link.id, url=link.url)
        await self.links.delete(link)
        await self.db.commit()

    async def archive(self, p: Principal, link_id: UUID, kind: str) -> tuple[Link, LinkArchive]:
        link = await self._link(p, link_id)
        a = await self.links.archive(link.id, kind)
        if a is None:
            raise NotFoundError(_("This archive doesn't exist for this link"))
        return link, a

    async def export(self, p: Principal) -> dict[str, Any]:
        cols = await self.collections_repo.for_user(p.user.id)
        links = await self.links.export_rows(p.user.id)
        marks = await self._export_highlights(p.user.id)
        reading = link_reading.active()  # plugin links-leeslijst (backlog 258)
        return {
            "format": "vaultx-links",
            "version": 1,
            "exported_at": datetime.now(UTC).isoformat(),
            "collections": [
                {
                    "id": str(c.id),
                    "parent_id": str(c.parent_id) if c.parent_id else None,
                    "name": c.name,
                    "description": c.description,
                    "color": c.color,
                    "created_at": c.created_at.isoformat(),
                }
                for c in cols
            ],
            "links": [
                {
                    "url": link["url"],
                    "name": link["name"],
                    "description": link["description"],
                    "collection_id": str(link["collection_id"]) if link["collection_id"] else None,
                    "tags": link["tags"],
                    "pinned": link["pinned"],
                    "created_at": link["created_at"].isoformat(),
                    **_reading_export(link, reading),
                    **({"highlights": marks[link["id"]]} if link["id"] in marks else {}),
                }
                for link in links
            ],
        }

    async def _export_highlights(self, user_id: UUID) -> dict[UUID, list[dict[str, Any]]]:
        """Markeringen per link voor de export (plugin links-markeringen, backlog 243): één query, niets
        als de plugin uit staat."""
        if not link_highlights.active():
            return {}
        out: dict[UUID, list[dict[str, Any]]] = {}
        for h in await self.db.scalars(
            select(LinkHighlight)
            .where(LinkHighlight.user_id == user_id)
            .order_by(LinkHighlight.link_id, LinkHighlight.start, LinkHighlight.created_at)
        ):
            out.setdefault(h.link_id, []).append(
                {
                    "text": h.text,
                    "prefix": h.prefix,
                    "suffix": h.suffix,
                    "start": h.start,
                    "color": h.color,
                    "note": h.note,
                    "created_at": h.created_at.isoformat(),
                }
            )
        return out
