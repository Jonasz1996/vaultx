"""RSS-feeds als OPML importeren en exporteren (backlog 272, plugin ``links-rss``).

**Exporteren**: al je feeds in één OPML-bestand (2.0), per collectie een map, zodat een andere lezer
(Miniflux, FreshRSS, Feedly, NetNewsWire, ...) ze kan overnemen. Een feedadres bevat soms een persoonlijke
sleutel: het bestand is voor jezelf, de auditlog telt enkel.

**Importeren**: de OPML van een andere lezer. Elke feed komt in de collectie die je kiest; met *mappen als
collecties* wordt elke map uit het bestand een subcollectie daaronder (een bestaande met dezelfde naam
wordt hergebruikt). VaultX haalt de feeds niet meteen op: ze staan klaar voor de volgende ronde (binnen 5
minuten), en de eerste keer komen enkel de 5 nieuwste items, zoals bij *Volgen*. Een feed die je in die
collectie al volgt, een adres dat geen http(s) is en wat boven het maximum van 100 feeds valt, slaat
VaultX over, met de reden. XML met eigen entiteiten wordt geweigerd (geen XML-bommen).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.models import LinkCollection, LinkFeed
from app.schemas.links import MAX_URL
from app.services.audit import AuditService
from app.services.link_feeds import MAX_FEEDS_PER_USER
from app.services.principal import Principal

MAX_OPML_BYTES = 1024 * 1024
MAX_OUTLINES = 2000
MAX_DEPTH = 5
_ENTITY = re.compile(r"<!entity", re.IGNORECASE)


@dataclass
class OpmlFeed:
    url: str
    name: str
    folders: list[str] = field(default_factory=list)


def _attr(el: ET.Element, name: str) -> str:
    """Attribuut zonder op hoofdletters te letten (xmlUrl, xmlurl, XMLURL ...)."""
    want = name.lower()
    for key, value in el.attrib.items():
        if key.lower() == want:
            return str(value).strip()
    return ""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_opml(text: str) -> list[OpmlFeed]:
    """De feeds uit een OPML-bestand, met de mappen erboven (hoogstens 5 diep, 2000 regels)."""
    if len(text.encode()) > MAX_OPML_BYTES:
        raise InvalidOperationError(_("The OPML file is bigger than 1 MB"))
    if _ENTITY.search(text):
        raise InvalidOperationError(_("This OPML file uses its own XML entities; VaultX doesn't accept that"))
    try:
        root = ET.fromstring(text.lstrip("\ufeff").encode())  # noqa: S314 - entiteiten hierboven geweigerd
    except ET.ParseError as exc:
        raise InvalidOperationError(_("This is not a valid OPML file: {exc}", exc=exc)) from None
    if _local(root.tag) != "opml":
        raise InvalidOperationError(_("This is not an OPML file (no <opml> at the top)"))
    body = next((c for c in root if _local(c.tag) == "body"), None)
    if body is None:
        raise InvalidOperationError(_("This OPML file has no <body>"))
    feeds: list[OpmlFeed] = []
    count = 0

    def walk(el: ET.Element, folders: list[str]) -> None:
        nonlocal count
        for child in el:
            if _local(child.tag) != "outline":
                continue
            count += 1
            if count > MAX_OUTLINES:
                raise InvalidOperationError(
                    _("This OPML file has more than {MAX_OUTLINES} lines", MAX_OUTLINES=MAX_OUTLINES)
                )
            name = _attr(child, "title") or _attr(child, "text")
            url = _attr(child, "xmlUrl")
            if url:
                feeds.append(OpmlFeed(url=url, name=name[:255], folders=list(folders)))
            elif len(folders) < MAX_DEPTH:
                walk(child, [*folders, name[:255]] if name else folders)
            else:
                walk(child, folders)

    walk(body, [])
    return feeds


def _check_url(url: str) -> str | None:
    """Waarom een adres niet kan, of None."""
    if len(url) > MAX_URL:
        return _("address too long")
    if url.split(":", 1)[0].lower() not in {"http", "https"} or "://" not in url:
        return _("no http(s) address")
    return None


def _outline(parent: ET.Element, **attrs: str) -> ET.Element:
    return ET.SubElement(parent, "outline", {k: v for k, v in attrs.items() if v})


def build_opml(collections: list[LinkCollection], feeds: list[LinkFeed], now: datetime) -> str:
    """OPML 2.0: per collectie (met haar pad, bv. "Nieuws / Tech") een map met haar feeds."""
    by_id = {c.id: c for c in collections}

    def path(c: LinkCollection) -> str:
        names, node, seen = [], c, set()
        while node is not None and node.id not in seen:
            seen.add(node.id)
            names.append(node.name)
            node = by_id.get(node.parent_id) if node.parent_id else None
        return " / ".join(reversed(names))

    root = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(root, "head")
    ET.SubElement(head, "title").text = _("Feeds from VaultX")
    ET.SubElement(head, "dateCreated").text = format_datetime(now)
    body = ET.SubElement(root, "body")
    groups: dict[str, list[LinkFeed]] = {}
    for f in feeds:
        col = by_id.get(f.collection_id)
        groups.setdefault(path(col) if col else "", []).append(f)
    for folder in sorted(groups, key=str.lower):
        parent = _outline(body, text=folder, title=folder) if folder else body
        for f in sorted(groups[folder], key=lambda x: (x.name.lower(), x.url)):
            name = f.name or f.url
            _outline(parent, type="rss", text=name, title=name, xmlUrl=f.url)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


class LinkOpml:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def export(self, p: Principal) -> tuple[str, int]:
        cols = list(await self.db.scalars(select(LinkCollection).where(LinkCollection.user_id == p.user.id)))
        feeds = list(await self.db.scalars(select(LinkFeed).where(LinkFeed.user_id == p.user.id)))
        text = build_opml(cols, feeds, datetime.now(UTC))
        await AuditService(self.db).record(
            "links.feed.export", p.actor, target_type="link_feed", details={"feeds": len(feeds)}
        )
        await self.db.commit()
        return text, len(feeds)

    async def import_(self, p: Principal, text: str, collection_id: Any, *, folders: bool) -> dict[str, Any]:
        parent = await self.db.scalar(
            select(LinkCollection).where(
                LinkCollection.id == collection_id, LinkCollection.user_id == p.user.id
            )
        )
        if parent is None:
            raise NotFoundError(_("Collection not found"))
        found = parse_opml(text)
        if not found:
            raise InvalidOperationError(_("This OPML file contains no feeds (no lines with xmlUrl)"))
        cols = list(await self.db.scalars(select(LinkCollection).where(LinkCollection.user_id == p.user.id)))
        by_name = {(c.parent_id, c.name.strip().lower()): c for c in cols}
        followed = {
            (cid, url)
            for cid, url in (
                await self.db.execute(
                    select(LinkFeed.collection_id, LinkFeed.url).where(LinkFeed.user_id == p.user.id)
                )
            ).all()
        }
        count = await self.db.scalar(
            select(func.count()).select_from(LinkFeed).where(LinkFeed.user_id == p.user.id)
        )
        room = MAX_FEEDS_PER_USER - (count or 0)
        now = datetime.now(UTC)
        added = 0
        created_cols = 0
        skipped: list[dict[str, str]] = []

        async def target(path: list[str], *, create: bool) -> LinkCollection | None:
            """De collectie voor een map uit het bestand; zonder ``create`` None als ze nog niet bestaat."""
            nonlocal created_cols
            node = parent
            for name in path if folders else []:
                key = (node.id, name.strip().lower())
                col = by_name.get(key)
                if col is None:
                    if not create:
                        return None
                    col = LinkCollection(
                        user_id=p.user.id,
                        parent_id=node.id,
                        name=name.strip(),
                        description="",
                        color=parent.color,
                    )
                    self.db.add(col)
                    await self.db.flush()
                    by_name[key] = col
                    created_cols += 1
                node = col
            return node

        for item in found:
            label = item.name or item.url
            why = _check_url(item.url)
            if why:
                skipped.append({"name": label, "reason": why})
                continue
            known = await target(item.folders, create=False)
            if known is not None and (known.id, item.url) in followed:
                skipped.append(
                    {"name": label, "reason": _("you already follow it in {name}", name=known.name)}
                )
                continue
            if added >= room:
                skipped.append(
                    {
                        "name": label,
                        "reason": _(
                            "more than {MAX_FEEDS_PER_USER} feeds", MAX_FEEDS_PER_USER=MAX_FEEDS_PER_USER
                        ),
                    }
                )
                continue
            col = known or await target(item.folders, create=True)
            assert col is not None
            self.db.add(
                LinkFeed(
                    user_id=p.user.id,
                    collection_id=col.id,
                    url=item.url,
                    name=item.name,
                    last_checked_at=None,  # de volgende ronde haalt ze op (binnen 5 minuten)
                    fail_count=0,
                    last_added=0,
                    added_total=0,
                    seen=[],
                    created_at=now,
                    updated_at=now,
                )
            )
            followed.add((col.id, item.url))
            added += 1
        await self.db.flush()
        await AuditService(self.db).record(
            "links.feed.import",
            p.actor,
            target_type="link_collection",
            target_id=parent.id,
            details={
                "collectie": parent.name,
                "feeds": added,
                "overgeslagen": len(skipped),
                "collecties_nieuw": created_cols,
            },
        )
        await self.db.commit()
        return {"added": added, "skipped": skipped, "collections_created": created_cols}
