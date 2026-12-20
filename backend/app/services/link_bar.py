"""Bladwijzerbalk als collectie in Links (plugin links-bladwijzerbalk).

VaultX Invuller houdt de bladwijzerbalk van de browser gelijk met één collectie in Links, de
*balkcollectie* (``LinkCollection.browser_bar``). Een map op de balk is een subcollectie, een
bladwijzer een link; ``position`` bewaart de volgorde in een map, waarin submappen en links door
elkaar staan. Wat in de webinterface verandert (een link toevoegen, hernoemen, verplaatsen of
verwijderen in die collectie), ziet de browser bij zijn volgende ronde, en omgekeerd.

De boom heeft dezelfde vorm als die van het VaultX-profiel (extension/lib/profile.js):

    map        { "t": "titel", "c": [...] }
    bladwijzer { "t": "titel", "u": "https://..." }

Samenvoegen gebeurt in de extensie (drieweg, met wat ze de vorige keer met VaultX afsprak). De
server geeft de boom met een *revisie*: een hash van de boom zoals hij nu in de database staat. Zo
verandert de revisie ook als iemand in de webinterface iets aanpast, zonder elke bewerking van een
link te moeten volgen. ``PUT`` met een oude revisie geeft 409: de extensie haalt de boom opnieuw op en
voegt opnieuw samen.

Bij het toepassen blijft van een link die er al was alles staan wat niet in de boom zit (tags,
beschrijving, leesbare kopieën, markeringen, leesstand). Een bladwijzer die naar een andere map
verhuisde of hernoemd werd, is dezelfde link als het adres gelijk bleef. Links zonder adres (een
bestand, plugin links-bestanden) toont de balk niet en laat ze staan.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import lazyload

from app.core.errors import ConflictError
from app.core.i18n import N_, _
from app.models import Link, LinkCollection
from app.services.audit import AuditService
from app.services.principal import Principal

# De naam van een nieuwe balkcollectie, in de taal van de gebruiker (hernoemen kan in Links).
DEFAULT_NAME = N_("Bookmarks bar")
# Zoveel hosts hoogstens in de auditregel.
AUDIT_HOSTS = 20


@dataclass
class _Folder:
    col: LinkCollection
    # (soort, rij) in de volgorde van de balk; soort = "d" (map) of "l" (link).
    children: list[tuple[str, Any]] = field(default_factory=list)


def _order(row: Any) -> tuple:
    return (row.position is None, row.position or 0, row.created_at, str(row.id))


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def revision_of(collection_id: UUID | None, tree: list[dict[str, Any]]) -> str:
    raw = json.dumps([str(collection_id or ""), tree], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


class LinkBarService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _bar(self, user_id: UUID, *, lock: bool = False) -> LinkCollection | None:
        stmt = select(LinkCollection).where(
            LinkCollection.user_id == user_id, LinkCollection.browser_bar.is_(True)
        )
        if lock:
            stmt = stmt.with_for_update()
        return await self.db.scalar(stmt)

    async def _load(self, bar: LinkCollection) -> _Folder:
        """De balkcollectie met al haar subcollecties en links, als boom in de volgorde van de balk."""
        cols = list(
            await self.db.scalars(select(LinkCollection).where(LinkCollection.user_id == bar.user_id))
        )
        by_parent: dict[UUID | None, list[LinkCollection]] = defaultdict(list)
        for c in cols:
            by_parent[c.parent_id].append(c)
        folders: dict[UUID, _Folder] = {}
        stack = [bar]
        while stack:
            c = stack.pop()
            folders[c.id] = _Folder(c)
            stack.extend(by_parent.get(c.id, []))
        links = list(
            await self.db.scalars(
                select(Link)
                .where(Link.user_id == bar.user_id, Link.collection_id.in_(list(folders)))
                .options(lazyload(Link.tags), lazyload(Link.archives))
            )
        )
        rows: dict[UUID, list[tuple[str, Any]]] = defaultdict(list)
        for c in folders.values():
            if c.col.id != bar.id:
                rows[c.col.parent_id].append(("d", c.col))
        for link in links:
            if link.url:  # een bestand zonder adres hoort niet op de balk
                rows[link.collection_id].append(("l", link))
        for fid, f in folders.items():
            f.children = sorted(rows.get(fid, []), key=lambda x: _order(x[1]))
        self._folders = folders
        return folders[bar.id]

    def _tree(self, folder: _Folder) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for kind, row in folder.children:
            if kind == "d":
                out.append({"t": row.name, "c": self._tree(self._folders[row.id])})
            else:
                out.append({"t": row.name, "u": row.url})
        return out

    async def state(self, p: Principal) -> dict[str, Any]:
        bar = await self._bar(p.user.id)
        if bar is None:
            return {"collection_id": None, "name": None, "revision": revision_of(None, []), "tree": []}
        tree = self._tree(await self._load(bar))
        return {
            "collection_id": bar.id,
            "name": bar.name,
            "revision": revision_of(bar.id, tree),
            "tree": tree,
        }

    async def put(self, p: Principal, base_revision: str, tree: list[dict[str, Any]]) -> dict[str, Any]:
        """De balk in Links gelijkzetten met ``tree``. 409 als base_revision niet de huidige is."""
        user_id = p.user.id
        bar = await self._bar(user_id, lock=True)
        current = self._tree(await self._load(bar)) if bar else []
        if base_revision != revision_of(bar.id if bar else None, current):
            raise ConflictError(_("The bookmarks bar in Links changed; fetch it again first"))
        created = bar is None
        if bar is None:
            bar = LinkCollection(user_id=user_id, name=_(DEFAULT_NAME), browser_bar=True)
            self.db.add(bar)
            try:
                await self.db.flush()
            except IntegrityError as exc:  # een andere browser maakte ze net aan
                await self.db.rollback()
                raise ConflictError(_("The bookmarks bar in Links changed; fetch it again first")) from exc
            self._folders = {bar.id: _Folder(bar)}
        stats = _Stats()
        if tree != current:
            await self._apply(bar, tree, stats)
        if created or stats.added or stats.removed or stats.folders:
            await AuditService(self.db).record(
                "links.bar.sync",
                p.actor,
                target_type="link_collection",
                target_id=bar.id,
                details={
                    "added": stats.added,
                    "removed": stats.removed,
                    "moved": stats.moved,
                    "folders": stats.folders,
                    "hosts": sorted(stats.hosts)[:AUDIT_HOSTS],
                },
            )
        await self.db.commit()
        return await self.state(p)

    async def _apply(self, bar: LinkCollection, tree: list[dict[str, Any]], stats: _Stats) -> None:
        now = datetime.now(UTC)
        folders = self._folders
        # Wat er nu staat, per map met de sleutel van de extensie (soort, titel, adres, volgnummer).
        existing: dict[UUID, dict[tuple, Any]] = {}
        for fid, f in folders.items():
            seen: dict[tuple, int] = defaultdict(int)
            keyed: dict[tuple, Any] = {}
            for kind, row in f.children:
                k = ("d", row.name) if kind == "d" else ("l", row.name, row.url)
                keyed[(*k, seen[k])] = row
                seen[k] += 1
            existing[fid] = keyed
        # Eerste ronde: wat op dezelfde plaats blijft (zelfde map, titel en adres).
        found: dict[int, Any] = {}  # id(knoop) -> bestaande rij
        used: set[UUID] = {bar.id}

        def match(fid: UUID | None, nodes: list[dict[str, Any]]) -> None:
            seen: dict[tuple, int] = defaultdict(int)
            for n in nodes:
                k = ("d", n["t"]) if "c" in n else ("l", n["t"], n["u"])
                row = existing.get(fid, {}).get((*k, seen[k])) if fid else None
                seen[k] += 1
                if row is not None:
                    found[id(n)] = row
                    used.add(row.id)
                if "c" in n:
                    match(row.id if row is not None else None, n["c"])

        match(bar.id, tree)
        # Wat overblijft, kan elders terugkomen: een link op zijn adres (hernoemd of verhuisd), een
        # map op haar naam. Zo blijven tags, kopieën en markeringen bij de link.
        spare_links: dict[str, list[Link]] = defaultdict(list)
        spare_dirs: dict[str, list[LinkCollection]] = defaultdict(list)
        for f in folders.values():
            for kind, row in f.children:
                if row.id not in used:
                    (spare_dirs[row.name] if kind == "d" else spare_links[row.url]).append(row)

        # Tweede ronde, van boven naar beneden: elke map bestaat voor haar inhoud aan de beurt is.
        async def place(parent: UUID, nodes: list[dict[str, Any]]) -> None:
            for i, n in enumerate(nodes):
                row = found.get(id(n))
                if "c" in n:
                    if row is None and spare_dirs.get(n["t"]):
                        row = spare_dirs[n["t"]].pop(0)
                        stats.moved += 1
                    if row is None:
                        row = LinkCollection(
                            user_id=bar.user_id,
                            parent_id=parent,
                            name=n["t"],
                            position=i,
                            created_at=now,
                            updated_at=now,
                        )
                        self.db.add(row)
                        stats.folders += 1
                    elif (row.parent_id, row.position, row.name) != (parent, i, n["t"]):
                        row.parent_id, row.position, row.name = parent, i, n["t"]
                        row.updated_at = now
                    await self.db.flush()
                    await place(row.id, n["c"])
                    continue
                if row is None and spare_links.get(n["u"]):
                    row = spare_links[n["u"]].pop(0)
                    stats.moved += 1
                if row is None:
                    self.db.add(
                        Link(
                            user_id=bar.user_id,
                            collection_id=parent,
                            url=n["u"],
                            name=n["t"],
                            source="bookmarks",
                            position=i,
                            created_at=now,
                            updated_at=now,
                            tags=[],
                            archives=[],
                        )
                    )
                    stats.added += 1
                    stats.hosts.add(_host(n["u"]))
                elif (row.collection_id, row.position, row.name) != (parent, i, n["t"]):
                    row.collection_id, row.position, row.name = parent, i, n["t"]
                    row.updated_at = now

        await place(bar.id, tree)
        await self.db.flush()
        # Wat niet meer op de balk staat, gaat weg. Een bestand (link zonder adres) in een map die
        # verdwijnt, komt op de balk zelf: dat heeft de browser nooit gezien, dus ook niet weggehaald.
        gone_links = [x.id for rows in spare_links.values() for x in rows]
        for rows in spare_links.values():
            for x in rows:
                stats.hosts.add(_host(x.url))
        stats.removed += len(gone_links)
        gone_dirs = [x.id for rows in spare_dirs.values() for x in rows]
        stats.folders += len(gone_dirs)
        if gone_links:
            await self.db.execute(
                delete(Link).where(Link.id.in_(gone_links)).execution_options(synchronize_session=False)
            )
        if gone_dirs:
            await self.db.execute(
                update(Link)
                .where(Link.collection_id.in_(gone_dirs), Link.url == "")
                .values(collection_id=bar.id)
                .execution_options(synchronize_session=False)
            )
            await self.db.execute(
                delete(LinkCollection)
                .where(LinkCollection.id.in_(gone_dirs))
                .execution_options(synchronize_session=False)
            )


@dataclass
class _Stats:
    added: int = 0
    removed: int = 0
    moved: int = 0
    folders: int = 0
    hosts: set[str] = field(default_factory=set)
