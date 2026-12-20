"""Dubbele links vinden en samenvoegen (backlog 248, plugin links-dubbels).

Na een paar imports (Linkwarden, de bladwijzers van twee browsers) staat dezelfde pagina vaak meer dan eens
in Links: met en zonder www., met http en https, met een / op het einde of met volgcodes (utm_source,
fbclid, ...). Dubbels groepeert de links waarvan het adres na het opschonen gelijk is. Samenvoegen houdt
één link en zet er de tags, markeringen, leesbare kopieën, de tekst van de pagina en een lege titel of
beschrijving van de andere bij; de andere gaan weg. Alles of niets, één regel in de auditlog (enkel de host).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.errors import InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.models import Link, LinkArchive, LinkHighlight, link_tag_map
from app.repositories import LinkRepository
from app.schemas.links import MAX_TAGS
from app.services import link_reading
from app.services.audit import AuditService
from app.services.link_highlights import MAX_PER_LINK
from app.services.principal import Principal

PLUGIN = "links-dubbels"
# Zoveel groepen hoogstens in één antwoord, en in één keer Alles samenvoegen (de rest volgt daarna).
MAX_GROUPS = 200
# Zoveel links hoogstens in één keer samenvoegen met de link die je houdt.
MAX_MERGE = 100

# Volgcodes die niets aan de pagina veranderen: alles wat met utm_ begint, en deze (Matomo, Google, Meta,
# Microsoft, Mailchimp, HubSpot, Marketo, Instagram, Yandex, X, TikTok, LinkedIn).
TRACKING_PREFIXES = ("utm_",)
TRACKING = frozenset(
    {
        "pk_campaign",
        "pk_kwd",
        "pk_keyword",
        "pk_source",
        "pk_medium",
        "pk_content",
        "pk_cid",
        "mtm_campaign",
        "mtm_kwd",
        "mtm_keyword",
        "mtm_source",
        "mtm_medium",
        "mtm_content",
        "mtm_cid",
        "mtm_group",
        "mtm_placement",
        "gclid",
        "gclsrc",
        "dclid",
        "gbraid",
        "wbraid",
        "_ga",
        "_gl",
        "fbclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "_hsenc",
        "_hsmi",
        "__hssc",
        "__hstc",
        "__hsfp",
        "mkt_tok",
        "igshid",
        "igsh",
        "yclid",
        "twclid",
        "ttclid",
        "li_fat_id",
    }
)


def active() -> bool:
    return plugins.is_enabled(PLUGIN)


def _tracking(name: str) -> bool:
    low = name.lower()
    return low.startswith(TRACKING_PREFIXES) or low in TRACKING


def duplicate_key(url: str) -> str:
    """Het adres zoals Dubbels het vergelijkt: host in kleine letters zonder www. en zonder de standaardpoort,
    http en https gelijk, pad zonder / op het einde, de parameters zonder volgcodes en op naam gesorteerd,
    zonder #-deel (behalve #/ en #!: dat zijn de pagina's van een web-app). Het pad houdt zijn hoofdletters:
    /Docs en /docs kunnen twee pagina's zijn. Een adres dat geen http(s) is, blijft zoals het is."""
    raw = url.strip()
    try:
        s = urlsplit(raw)
        host = (s.hostname or "").lower()
        port = s.port
    except ValueError:
        return raw.rstrip("/")
    if s.scheme.lower() not in ("http", "https") or not host:
        return raw.rstrip("/")
    host = host.removeprefix("www.")
    if port and port not in (80, 443):
        host = f"{host}:{port}"
    pairs = [(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if not _tracking(k)]
    query = urlencode(sorted(pairs))
    fragment = s.fragment if s.fragment.startswith(("/", "!")) else ""
    return host + s.path.rstrip("/") + (f"?{query}" if query else "") + (f"#{fragment}" if fragment else "")


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or url[:100]
    except ValueError:
        return url[:100]


@dataclass(slots=True)
class Group:
    key: str
    links: list[Link]
    keep: UUID  # het voorstel: vastgepind, dan in een collectie, dan de oudste


@dataclass(slots=True)
class Found:
    groups: list[Group]
    total_groups: int
    total_links: int

    @property
    def truncated(self) -> bool:
        return self.total_groups > len(self.groups)


@dataclass(slots=True)
class Merged:
    groups: int = 0
    removed: int = 0
    tags_added: int = 0
    highlights_moved: int = 0
    archives_moved: int = 0

    def add(self, other: Merged) -> None:
        self.groups += other.groups
        self.removed += other.removed
        self.tags_added += other.tags_added
        self.highlights_moved += other.highlights_moved
        self.archives_moved += other.archives_moved


def _keep_first(row: Any) -> tuple[bool, bool, datetime, str]:
    return (not row.pinned, row.collection_id is None, row.created_at, str(row.id))


async def find(db: AsyncSession, user_id: UUID, limit: int = MAX_GROUPS) -> Found:
    """De groepen dubbels, de grootste eerst. Twee queries plus die voor tags en archieven: eerst enkel de
    adressen van alle links (ook bij tienduizenden links klein), dan de links van de getoonde groepen."""
    rows = (
        await db.execute(
            # Bewaarde bestanden (geen adres, backlog 253) zijn nooit dubbel.
            select(Link.id, Link.url, Link.pinned, Link.collection_id, Link.created_at).where(
                Link.user_id == user_id, Link.url != ""
            )
        )
    ).all()
    by_key: dict[str, list[Any]] = {}
    for row in rows:
        by_key.setdefault(duplicate_key(row.url), []).append(row)
    dupes = sorted(((k, v) for k, v in by_key.items() if len(v) > 1), key=lambda kv: (-len(kv[1]), kv[0]))
    shown = dupes[:limit]
    ids = [row.id for _unused, group in shown for row in group]
    links = {link.id: link for link in await LinkRepository(db).owned_many(user_id, ids)}
    groups = []
    for key, group in shown:
        ordered = sorted(group, key=_keep_first)
        members = [links[row.id] for row in ordered if row.id in links]
        if len(members) > 1:
            groups.append(Group(key=key, links=members, keep=members[0].id))
    return Found(groups=groups, total_groups=len(dupes), total_links=sum(len(v) for _unused, v in dupes))


async def _merge(db: AsyncSession, user_id: UUID, pairs: list[tuple[Link, list[Link]]]) -> Merged:
    """Per paar alles van de andere links bij de link die blijft zetten en de andere verwijderen (zonder
    commit). Wat een nieuwere dubbel heeft, gaat voor op een oudere: die kopie is verser. Een vast aantal
    query's, ook voor 200 groepen: eerst alles uitrekenen, dan per soort één statement."""
    out = Merged()
    now = datetime.now(UTC)
    ids = [link.id for keep, others in pairs for link in (keep, *others)]
    marks: dict[UUID, list[Any]] = {}
    for row in (
        await db.execute(
            select(LinkHighlight.id, LinkHighlight.link_id, LinkHighlight.text, LinkHighlight.start).where(
                LinkHighlight.link_id.in_(ids)
            )
        )
    ).all():
        marks.setdefault(row.link_id, []).append(row)
    with_text = set(
        (
            await db.scalars(
                select(Link.id).where(
                    Link.id.in_(ids), Link.text_content.is_not(None), Link.text_content != ""
                )
            )
        ).all()
    )
    tag_rows: list[dict[str, UUID]] = []
    archive_moves: list[dict[str, UUID]] = []
    mark_moves: list[dict[str, UUID]] = []
    text_from: dict[UUID, UUID] = {}
    link_rows: list[dict[str, Any]] = []
    remove: list[UUID] = []
    for keep, others in pairs:
        others = sorted(others, key=lambda link: link.created_at, reverse=True)
        have = {t.name for t in keep.tags}
        new_tags = []
        for other in others:
            for tag in other.tags:
                if tag.name not in have:
                    have.add(tag.name)
                    new_tags.append(tag)
        if len(keep.tags) + len(new_tags) > MAX_TAGS:
            raise InvalidOperationError(
                _(
                    "Together these links have more than {MAX_TAGS} tags ({value}); nothing was changed",
                    MAX_TAGS=MAX_TAGS,
                    value=keep.name or keep.url,
                )
            )
        tag_rows += [{"link_id": keep.id, "tag_id": tag.id} for tag in new_tags]

        kinds = {a.kind for a in keep.archives}
        moved_archives = 0
        for other in others:
            for archive in other.archives:
                if archive.kind not in kinds:
                    kinds.add(archive.kind)
                    archive_moves.append({"id": archive.id, "link_id": keep.id})
                    moved_archives += 1

        own = marks.get(keep.id, [])
        seen = {(m.text, m.start) for m in own}
        room = max(0, MAX_PER_LINK - len(own))
        moved_marks = 0
        for other in others:
            for mark in marks.get(other.id, []):
                if (mark.text, mark.start) not in seen and moved_marks < room:
                    seen.add((mark.text, mark.start))
                    mark_moves.append({"id": mark.id, "link_id": keep.id})
                    moved_marks += 1

        if keep.id not in with_text:
            source = next((o.id for o in others if o.id in with_text), None)
            if source is not None:
                text_from[keep.id] = source
        link_rows.append(
            {
                "id": keep.id,
                "name": keep.name
                if keep.name.strip()
                else next((o.name for o in others if o.name.strip()), ""),
                "description": keep.description
                if keep.description.strip()
                else next((o.description for o in others if o.description.strip()), ""),
                "pinned": keep.pinned or any(o.pinned for o in others),
                # Leeslijst (backlog 258): wat je het laatst deed met een van hen.
                **dict(zip(("read_later_at", "read_at"), link_reading.merged([keep, *others]), strict=True)),
                "updated_at": now,
            }
        )
        remove += [o.id for o in others]
        out.add(Merged(1, len(others), len(new_tags), moved_marks, moved_archives))

    # De statements hieronder gaan buiten de objecten in de sessie om: die eruit, de link die blijft
    # wordt daarna opnieuw gelezen.
    for keep, others in pairs:
        for link in (keep, *others):
            if link in db:
                db.expunge(link)
    if tag_rows:
        await db.execute(insert(link_tag_map), tag_rows)
    # Eerst verhuizen, dan pas verwijderen: ON DELETE CASCADE nam ze anders mee.
    if archive_moves:
        await db.execute(update(LinkArchive), archive_moves)
    if mark_moves:
        await db.execute(update(LinkHighlight), mark_moves)
    if text_from:
        texts = dict(
            (
                await db.execute(
                    select(Link.id, Link.text_content).where(Link.id.in_(list(text_from.values())))
                )
            ).all()
        )
        await db.execute(update(Link), [{"id": k, "text_content": texts[v]} for k, v in text_from.items()])
    await db.execute(update(Link), link_rows)
    await LinkRepository(db).delete_many(user_id, remove)
    return out


async def _reload(db: AsyncSession, user_id: UUID, link_id: UUID) -> Link:
    stmt = (
        select(Link)
        .where(Link.user_id == user_id, Link.id == link_id)
        .execution_options(populate_existing=True)
    )
    return (await db.scalars(stmt)).one()


async def _audit(
    db: AsyncSession, p: Principal, target: UUID | None, merged: Merged, hosts: list[str]
) -> None:
    details: dict[str, Any] = {**asdict(merged), "hosts": hosts[:50]}
    await AuditService(db).record(
        "links.merge", p.actor, target_type="link", target_id=target, details=details
    )


async def merge(db: AsyncSession, p: Principal, keep_id: UUID, remove: list[UUID]) -> tuple[Link, Merged]:
    """Eén groep: ``remove`` gaat op in ``keep_id``. Enkel links die op hetzelfde adres uitkomen."""
    remove = [i for i in dict.fromkeys(remove) if i != keep_id]
    if not remove:
        raise InvalidOperationError(_("Choose at least one other link to merge"))
    if len(remove) > MAX_MERGE:
        raise InvalidOperationError(_("Merge at most {MAX_MERGE} links at once", MAX_MERGE=MAX_MERGE))
    found = {link.id: link for link in await LinkRepository(db).owned_many(p.user.id, [keep_id, *remove])}
    if len(found) != len(remove) + 1:
        raise NotFoundError(_("Not all links found; nothing was changed"))
    keep = found[keep_id]
    key = duplicate_key(keep.url)
    # Een bewaard bestand (geen adres, backlog 253) is nooit een dubbel van iets.
    if not key or any(duplicate_key(found[i].url) != key for i in remove):
        raise InvalidOperationError(_("These links don't end up at the same address; nothing was changed"))
    merged = await _merge(db, p.user.id, [(keep, [found[i] for i in remove])])
    await _audit(db, p, keep.id, merged, [_host(keep.url)])
    await db.commit()
    return await _reload(db, p.user.id, keep.id), merged


async def merge_all(db: AsyncSession, p: Principal) -> tuple[Merged, int]:
    """Alles samenvoegen volgens het voorstel, hoogstens MAX_GROUPS groepen; geeft ook hoeveel groepen er
    daarna nog over zijn. Alles of niets."""
    found = await find(db, p.user.id)
    pairs = [
        (next(link for link in g.links if link.id == g.keep), [link for link in g.links if link.id != g.keep])
        for g in found.groups
    ]
    hosts = list(dict.fromkeys(_host(keep.url) for keep, _unused in pairs))
    total = await _merge(db, p.user.id, pairs) if pairs else Merged()
    if total.groups:
        await _audit(db, p, None, total, hosts)
    await db.commit()
    return total, found.total_groups - total.groups
