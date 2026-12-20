"""RSS- en Atom-feeds volgen in Links (backlog 193, plugin ``links-rss``, standaard uit).

Zoals Linkwarden: per collectie een of meer feeds. VaultX haalt elke feed elk uur op en zet nieuwe
items als gewone link met tag ``rss`` in die collectie, met de tekst uit de feed (samenvatting of
volledige inhoud) om in te zoeken. Bij het volgen komen meteen de 5 nieuwste items, daarna enkel wat
er bij komt. Een link die je verwijdert, komt niet terug (``seen``), en een adres dat al als link
bestaat, komt er niet nog eens bij. Een webpagina in plaats van een feed: VaultX zoekt de feed die
de pagina aanwijst (``<link rel="alternate" type="application/rss+xml">``).

Ophalen gebeurt met dezelfde beveiligde fetch als de websitepictogrammen (icons.py): het adres wordt
vlak voor de verbinding opgelost en gecontroleerd, ook na elke redirect. Enkel publieke adressen of
je eigen apps uit NPM en de catalogus; een beheerder mag ook een feed op het LAN volgen. Hoogstens
2 MB, 10 seconden en 3 redirects. XML met eigen entiteiten wordt geweigerd (geen XML-bommen).

Lukt ophalen niet, dan staat de reden bij de feed en wacht VaultX langer voor de volgende poging (1,
2, 4, ... hoogstens 24 uur). Met meerdere nodes claimt elke node een feed met een atomaire UPDATE;
enkel de node die dat lukt, haalt ze op. In logs en de auditlog staat enkel de host van een feed:
een feedadres bevat soms een persoonlijke sleutel.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from uuid import UUID

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.errors import (
    ConflictError,
    InvalidOperationError,
    NotFoundError,
    TooManyAttemptsError,
    VaultXError,
)
from app.core.i18n import _
from app.models import Application, DiscoveredHost, Link, LinkCollection, LinkFeed, User
from app.schemas.links import MAX_URL, FeedIn, FeedUpdate
from app.services import icons, job_runs, link_archive
from app.services.audit import AuditService
from app.services.links import LinksService
from app.services.principal import Principal

log = logging.getLogger(__name__)

MAX_FEED_BYTES = 2 * 1024 * 1024
TIMEOUT = 10.0
FIRST_ITEMS = 5  # bij het volgen meteen de 5 nieuwste
MAX_NEW_PER_FETCH = 50  # een feed die al zijn adressen vernieuwt, overspoelt je collectie niet
MAX_ITEMS = 500
MAX_FEEDS_PER_USER = 100
SEEN_MAX = 1000
SUMMARY_MAX = 1000
TEXT_MAX = 200_000
TITLE_MAX = 500
INTERVAL = timedelta(hours=1)
MAX_WAIT = timedelta(hours=24)
MANUAL_GAP = timedelta(seconds=30)
ROUND_SECONDS = 300
MAX_PER_ROUND = 200
RSS_TAG = "rss"
USER_AGENT = "Mozilla/5.0 (compatible; VaultX feed reader)"
ACCEPT = (
    "application/rss+xml, application/atom+xml, application/rdf+xml;q=0.9, "
    "application/xml;q=0.8, text/xml;q=0.8, */*;q=0.1"
)

ATOM = "{http://www.w3.org/2005/Atom}"
RSS1 = "{http://purl.org/rss/1.0/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
DC_DATE = "{http://purl.org/dc/elements/1.1/}date"
XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"
_ENTITY = re.compile(rb"<!entity", re.IGNORECASE)


class FeedError(Exception):
    """Ophalen of lezen lukte niet; ``message`` is een korte uitleg in het Nederlands."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class FeedItem:
    url: str
    title: str
    summary: str
    text: str
    published: datetime | None = None


@dataclass
class ParsedFeed:
    title: str
    items: list[FeedItem]


FeedFetcher = Callable[[str, Callable[[str], bool]], Awaitable[tuple[bytes, str]]]


# --- HTML naar tekst ---------------------------------------------------------------------------

_BLOCKS = {"p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "section"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "template"):
            self.skip += 1
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "template"):
            self.skip = max(0, self.skip - 1)
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def plain_text(html: str, limit: int = TEXT_MAX) -> str:
    """HTML uit een feed als platte tekst: zonder tags, scripts of stijlen, één regel per blok."""
    if not html:
        return ""
    parser = _Text()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # noqa: BLE001 - kapotte HTML: dan maar de ruwe tekst zonder tags
        return re.sub(r"<[^>]*>", " ", html)[:limit].strip()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)[:limit]


def _summary(text: str) -> str:
    one = " ".join(text.split())
    if len(one) <= SUMMARY_MAX:
        return one
    cut = one[: SUMMARY_MAX - 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut[-80:] else cut) + "…"


# --- feed lezen --------------------------------------------------------------------------------


def _text(el: ET.Element | None) -> str:
    return (el.text or "").strip() if el is not None else ""


def _absolute(link: str, base: str) -> str:
    link = (link or "").strip()
    if not link:
        return ""
    url = urljoin(base, link)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or len(url) > MAX_URL:
        return ""
    return url


def _date(raw: str) -> datetime | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    value: datetime | None = None
    with contextlib.suppress(TypeError, ValueError, IndexError, OverflowError):
        value = parsedate_to_datetime(raw)
    if value is None:
        with contextlib.suppress(ValueError):
            value = datetime.fromisoformat(raw)
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _title(raw: str, url: str) -> str:
    title = plain_text(raw, TITLE_MAX).replace("\n", " ").strip()
    if title:
        return title
    parts = urlsplit(url)
    return (parts.netloc + parts.path).rstrip("/")[:TITLE_MAX]


def _item(url: str, title: str, summary_html: str, text_html: str, published: datetime | None) -> FeedItem:
    text = plain_text(text_html or summary_html)
    summary = _summary(plain_text(summary_html, SUMMARY_MAX * 4) if summary_html else text)
    return FeedItem(url=url, title=_title(title, url), summary=summary, text=text, published=published)


def _rss_items(items: list[ET.Element], base: str) -> list[FeedItem]:
    out: list[FeedItem] = []
    for el in items[:MAX_ITEMS]:
        link = _text(el.find("link")) or _text(el.find(f"{RSS1}link"))
        guid = el.find("guid")
        if not link and guid is not None and guid.get("isPermaLink", "true").lower() != "false":
            link = _text(guid)
        if not link:
            alt = el.find(f"{ATOM}link")
            link = alt.get("href", "") if alt is not None else ""
        url = _absolute(link, base)
        if not url:
            continue
        title = _text(el.find("title")) or _text(el.find(f"{RSS1}title"))
        summary = _text(el.find("description")) or _text(el.find(f"{RSS1}description"))
        published = _date(_text(el.find("pubDate")) or _text(el.find(DC_DATE)))
        out.append(_item(url, title, summary, _text(el.find(CONTENT)), published))
    return out


def _atom_text(el: ET.Element | None) -> str:
    """Een Atom-tekst als HTML (type html), tekst (type text) of XHTML."""
    if el is None:
        return ""
    kind = el.get("type", "text")
    if kind == "xhtml":
        return " ".join(t.strip() for t in el.itertext() if t.strip())
    if kind == "html":
        return el.text or ""
    return (el.text or "").replace("&", "&amp;").replace("<", "&lt;")


def _atom_link(entry: ET.Element) -> str:
    """De link naar het artikel: rel="alternate" (of zonder rel), anders de eerste die geen
    link naar de feed zelf, een bijlage of reacties is."""
    links = [link for link in entry.findall(f"{ATOM}link") if link.get("href")]
    for link in links:
        if link.get("rel", "alternate") == "alternate":
            return link.get("href", "")
    for link in links:
        if link.get("rel") not in ("self", "edit", "replies", "enclosure", "license", "via"):
            return link.get("href", "")
    return ""


def _atom(root: ET.Element, url: str) -> ParsedFeed:
    feed_base = urljoin(url, root.get(XML_BASE, ""))
    items: list[FeedItem] = []
    for entry in root.findall(f"{ATOM}entry")[:MAX_ITEMS]:
        base = urljoin(feed_base, entry.get(XML_BASE, ""))
        link = _absolute(_atom_link(entry), base)
        if not link:
            continue
        published = _date(_text(entry.find(f"{ATOM}published")) or _text(entry.find(f"{ATOM}updated")))
        items.append(
            _item(
                link,
                _atom_text(entry.find(f"{ATOM}title")),
                _atom_text(entry.find(f"{ATOM}summary")),
                _atom_text(entry.find(f"{ATOM}content")),
                published,
            )
        )
    return ParsedFeed(title=_title(_atom_text(root.find(f"{ATOM}title")), url), items=items)


def parse_feed(data: bytes, url: str) -> ParsedFeed:
    """RSS 2.0 (en 0.9x), RSS 1.0 (RDF) of Atom 1.0. Items met de nieuwste eerst."""
    if _ENTITY.search(data):
        raise FeedError(_("the feed defines its own XML entities; VaultX doesn't read those"))
    try:
        root = ET.fromstring(data)  # noqa: S314 - geen entiteiten (hierboven), expat haalt niets op
    except ET.ParseError:
        if feed_links(data, url):
            raise FeedError(_("this is a web page, not a feed")) from None
        raise FeedError(_("not valid XML (is this really an RSS or Atom feed?)")) from None
    tag = root.tag
    if tag == f"{ATOM}feed":
        parsed = _atom(root, url)
    elif tag == "rss":
        channel = root.find("channel")
        if channel is None:
            raise FeedError(_("RSS feed without channel"))
        parsed = ParsedFeed(
            _title(_text(channel.find("title")), url), _rss_items(channel.findall("item"), url)
        )
    elif tag == f"{RDF}RDF":
        channel = root.find(f"{RSS1}channel")
        title = _text(channel.find(f"{RSS1}title")) if channel is not None else ""
        parsed = ParsedFeed(_title(title, url), _rss_items(root.findall(f"{RSS1}item"), url))
    elif tag.rsplit("}", 1)[-1].lower() == "html":
        raise FeedError(_("this is a web page, not a feed"))
    else:
        raise FeedError(_("not an RSS or Atom feed"))
    if parsed.items and all(i.published for i in parsed.items):
        parsed.items.sort(key=lambda i: i.published or datetime.min.replace(tzinfo=UTC), reverse=True)
    return parsed


class _FeedLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "link":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        rels = a.get("rel", "").lower().split()
        kind = a.get("type", "").lower().split(";")[0].strip()
        if "alternate" in rels and kind in ("application/rss+xml", "application/atom+xml") and a.get("href"):
            self.found.append(a["href"])


def feed_links(data: bytes, url: str) -> list[str]:
    """Feeds die een webpagina aanwijst (<link rel="alternate" type="application/rss+xml">)."""
    head = data[:262_144].decode("utf-8", errors="replace")
    parser = _FeedLinks()
    with contextlib.suppress(Exception):
        parser.feed(head)
    return [u for u in (_absolute(h, url) for h in parser.found) if u][:5]


# --- ophalen -----------------------------------------------------------------------------------


async def fetch_feed(url: str, allow_private: Callable[[str], bool]) -> tuple[bytes, str]:
    """De feed zelf (hoogstens 2 MB), met de beveiligde fetch van de pictogrammen. Geeft ook het
    adres na de redirects terug, voor relatieve links in de feed."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FeedError(_("only http or https addresses"))
    headers = {"User-Agent": USER_AGENT, "Accept": ACCEPT}
    try:
        async with httpx.AsyncClient(
            transport=icons.PinnedTransport(allow_private),
            timeout=TIMEOUT,
            follow_redirects=False,
            headers=headers,
        ) as client:
            resp, body, final = await icons.get_limited(client, url, MAX_FEED_BYTES + 1)
    except icons.BlockedAddress:
        raise FeedError(
            _("VaultX doesn't fetch this address: only public addresses or your own apps from NPM")
        ) from None
    except httpx.TooManyRedirects:
        raise FeedError(_("too many redirects")) from None
    except httpx.TimeoutException:
        raise FeedError(_("no answer within {TIMEOUT} seconds", TIMEOUT=f"{TIMEOUT:.0f}")) from None
    except httpx.InvalidURL:
        raise FeedError(_("invalid address")) from None
    except (httpx.HTTPError, OSError):
        raise FeedError(_("not reachable")) from None
    if resp.status_code != 200:
        raise FeedError(_("the server answered HTTP {status_code}", status_code=resp.status_code))
    if len(body) > MAX_FEED_BYTES:
        raise FeedError(_("bigger than 2 MB"))
    return body, final


def _key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def _host(url: str) -> str:
    return urlsplit(url).hostname or "?"


def wait_after(fail_count: int) -> timedelta:
    """Hoe lang tot de volgende poging: elk uur, na fouten 2, 4, 8 ... hoogstens 24 uur."""
    return min(INTERVAL * (2 ** min(max(fail_count, 0), 5)), MAX_WAIT)


def next_check(feed: LinkFeed) -> datetime | None:
    if feed.last_checked_at is None:
        return None
    return feed.last_checked_at + wait_after(feed.fail_count or 0)


async def own_hosts(db: AsyncSession) -> set[str]:
    """Domeinen van je eigen apps (NPM-hosts en catalogus): die mogen een privé-adres hebben, zoals
    bij de websitepictogrammen."""
    hosts: set[str] = set()
    for names in await db.scalars(
        select(DiscoveredHost.domain_names).where(DiscoveredHost.removed_at.is_(None))
    ):
        hosts.update(str(n).lower() for n in names or [])
    for url in await db.scalars(select(Application.url).where(Application.url.is_not(None))):
        host = urlsplit(url or "").hostname
        if host:
            hosts.add(host.lower())
    return hosts


class LinkFeeds:
    def __init__(self, db: AsyncSession, fetcher: FeedFetcher | None = None) -> None:
        self.db = db
        self.fetcher = fetcher or fetch_feed

    async def _allow(self, user: User) -> Callable[[str], bool]:
        if user.is_admin:  # een beheerder mag ook een feed op het LAN volgen
            return lambda host: True
        hosts = await own_hosts(self.db)
        return lambda host: host.lower() in hosts

    async def _feed(self, p: Principal, feed_id: UUID) -> LinkFeed:
        feed = await self.db.scalar(
            select(LinkFeed).where(LinkFeed.id == feed_id, LinkFeed.user_id == p.user.id)
        )
        if feed is None:
            raise NotFoundError(_("Feed not found"))
        return feed

    async def _collection(self, p: Principal, collection_id: UUID) -> LinkCollection:
        col = await self.db.scalar(
            select(LinkCollection).where(
                LinkCollection.id == collection_id, LinkCollection.user_id == p.user.id
            )
        )
        if col is None:
            raise NotFoundError(_("Collection not found"))
        return col

    async def list(self, p: Principal) -> list[LinkFeed]:
        rows = await self.db.scalars(
            select(LinkFeed)
            .where(LinkFeed.user_id == p.user.id)
            .order_by(func.lower(LinkFeed.name), LinkFeed.url)
        )
        return list(rows)

    async def _read(self, url: str, allow: Callable[[str], bool]) -> tuple[ParsedFeed, str]:
        """Ophalen en lezen; een webpagina met een feed erin: die feed (één stap)."""
        body, final = await self.fetcher(url, allow)
        try:
            return parse_feed(body, final), url
        except FeedError:
            found = feed_links(body, final)
            if not found:
                raise
        feed_url = found[0]
        body, final = await self.fetcher(feed_url, allow)
        return parse_feed(body, final), feed_url

    async def subscribe(self, p: Principal, data: FeedIn) -> tuple[LinkFeed, int]:
        col = await self._collection(p, data.collection_id)
        count = await self.db.scalar(
            select(func.count()).select_from(LinkFeed).where(LinkFeed.user_id == p.user.id)
        )
        if (count or 0) >= MAX_FEEDS_PER_USER:
            raise InvalidOperationError(
                _(
                    ("You already follow {MAX_FEEDS_PER_USER} feeds; that's the maximum"),
                    MAX_FEEDS_PER_USER=MAX_FEEDS_PER_USER,
                )
            )
        try:
            parsed, url = await self._read(data.url, await self._allow(p.user))
        except FeedError as exc:
            raise VaultXError(_("Couldn't fetch the feed: {message}", message=exc.message)) from None
        exists = await self.db.scalar(
            select(LinkFeed.id).where(
                LinkFeed.user_id == p.user.id, LinkFeed.collection_id == col.id, LinkFeed.url == url
            )
        )
        if exists is not None:
            raise ConflictError(_("You already follow this feed in {name}", name=col.name))
        now = datetime.now(UTC)
        feed = LinkFeed(
            user_id=p.user.id,
            collection_id=col.id,
            url=url,
            name=(data.name.strip() or parsed.title)[:255],
            last_checked_at=now,
            last_ok_at=now,
            fail_count=0,
            last_added=0,
            added_total=0,
            seen=[],
            created_at=now,
            updated_at=now,
        )
        self.db.add(feed)
        added = await self._ingest(feed, parsed, first=True, now=now)
        await self.db.flush()
        await AuditService(self.db).record(
            "links.feed.create",
            p.actor,
            target_type="link_feed",
            target_id=feed.id,
            details={"host": _host(url), "collectie": col.name, "toegevoegd": added},
        )
        await self.db.commit()
        return feed, added

    async def update(self, p: Principal, feed_id: UUID, data: FeedUpdate) -> LinkFeed:
        feed = await self._feed(p, feed_id)
        if data.collection_id is not None and data.collection_id != feed.collection_id:
            col = await self._collection(p, data.collection_id)
            clash = await self.db.scalar(
                select(LinkFeed.id).where(
                    LinkFeed.user_id == p.user.id, LinkFeed.collection_id == col.id, LinkFeed.url == feed.url
                )
            )
            if clash is not None:
                raise ConflictError(_("You already follow this feed in {name}", name=col.name))
            feed.collection_id = col.id
        if data.name is not None and data.name.strip():
            feed.name = data.name.strip()[:255]
        feed.updated_at = datetime.now(UTC)
        await AuditService(self.db).record(
            "links.feed.update",
            p.actor,
            target_type="link_feed",
            target_id=feed.id,
            details={"host": _host(feed.url)},
        )
        await self.db.commit()
        return feed

    async def delete(self, p: Principal, feed_id: UUID) -> None:
        feed = await self._feed(p, feed_id)
        await AuditService(self.db).record(
            "links.feed.delete",
            p.actor,
            target_type="link_feed",
            target_id=feed.id,
            details={"host": _host(feed.url), "toegevoegd": feed.added_total},
        )
        await self.db.delete(feed)
        await self.db.commit()

    async def refresh_now(self, p: Principal, feed_id: UUID) -> LinkFeed:
        feed = await self._feed(p, feed_id)
        now = datetime.now(UTC)
        if feed.last_checked_at and now - feed.last_checked_at < MANUAL_GAP:
            wait = int((MANUAL_GAP - (now - feed.last_checked_at)).total_seconds()) + 1
            raise TooManyAttemptsError(
                _("This feed was just fetched; try again in a moment"), retry_after=wait
            )
        await self.poll(feed, p.user, now=now)
        await self.db.commit()
        return feed

    async def poll(self, feed: LinkFeed, user: User, *, now: datetime | None = None) -> int:
        """Eén keer ophalen: nieuwe items als link, en de stand bij de feed. Nooit een uitzondering
        naar buiten: een kapotte feed mag de andere niet tegenhouden."""
        now = now or datetime.now(UTC)
        feed.last_checked_at = now
        try:
            body, final = await self.fetcher(feed.url, await self._allow(user))
            parsed = parse_feed(body, final)
        except FeedError as exc:
            return self._failed(feed, exc.message)
        except Exception:  # noqa: BLE001 - zie hierboven
            log.exception("RSS feed %s (%s): unexpected error", feed.id, _host(feed.url))
            return self._failed(feed, _("unexpected error while fetching"))
        # Nog nooit gelukt (bv. net uit een OPML-bestand, backlog 272): enkel de 5 nieuwste, zoals bij Volgen.
        added = await self._ingest(feed, parsed, first=feed.last_ok_at is None, now=now)
        feed.last_ok_at = now
        feed.last_error = None
        feed.fail_count = 0
        return added

    @staticmethod
    def _failed(feed: LinkFeed, message: str) -> int:
        feed.last_error = message[:500]
        feed.fail_count = (feed.fail_count or 0) + 1
        feed.last_added = 0
        return 0

    async def _ingest(self, feed: LinkFeed, parsed: ParsedFeed, *, first: bool, now: datetime) -> int:
        seen = list(feed.seen or [])
        known = set(seen)
        current: list[str] = []
        fresh: list[FeedItem] = []
        for item in parsed.items:
            key = _key(item.url)
            if key in current:
                continue
            current.append(key)
            if key not in known:
                fresh.append(item)
        fresh = fresh[: FIRST_ITEMS if first else MAX_NEW_PER_FETCH]
        existing = (
            set(
                await self.db.scalars(
                    select(Link.url).where(Link.user_id == feed.user_id, Link.url.in_([i.url for i in fresh]))
                )
            )
            if fresh
            else set()
        )
        add = [i for i in fresh if i.url not in existing]
        if add:
            tags, _unused = await LinksService(self.db).resolve_tags(feed.user_id, [RSS_TAG])
            # Oudste eerst, een microseconde uit elkaar: bij "Nieuwste eerst" staat het nieuwste
            # item bovenaan.
            created: list[Link] = []
            for n, item in enumerate(reversed(add)):
                at = now + timedelta(microseconds=n)
                link = Link(
                    user_id=feed.user_id,
                    collection_id=feed.collection_id,
                    url=item.url,
                    name=item.title,
                    description=item.summary,
                    text_content=item.text or None,
                    source="rss",
                    created_at=at,
                    updated_at=at,
                    tags=list(tags),
                    archives=[],
                )
                self.db.add(link)
                created.append(link)
            # Plugin links-archief: ook van links uit feeds een leesbare kopie, als de gebruiker dat wil.
            await link_archive.queue_new(self.db, feed.user_id, created, "rss")
        feed.seen = list(dict.fromkeys(current + seen))[:SEEN_MAX]
        feed.last_added = len(add)
        feed.added_total = (feed.added_total or 0) + len(add)
        if not feed.name:
            feed.name = parsed.title[:255]
        return len(add)


# --- achtergrond -------------------------------------------------------------------------------


async def poll_round(
    settings: Settings, fetcher: FeedFetcher | None = None, now: datetime | None = None
) -> int:
    """Haalt elke feed op die aan de beurt is; geeft het aantal nieuwe links."""
    if await plugins.skip_round("links-rss", settings):
        return 0
    now = now or datetime.now(UTC)
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(LinkFeed.id, LinkFeed.last_checked_at, LinkFeed.fail_count)
                .join(User, User.id == LinkFeed.user_id)
                .where(User.is_active.is_(True))
                .order_by(LinkFeed.last_checked_at.asc().nulls_first())
            )
        ).all()
    # Twee minuten speling: een ronde die net iets vroeg valt, wacht niet nog een uur extra.
    slack = timedelta(minutes=2)
    due = [
        (fid, checked)
        for fid, checked, fails in rows
        if checked is None or checked + wait_after(fails) - slack <= now
    ]
    added = 0
    for feed_id, checked in due[:MAX_PER_ROUND]:
        async with get_sessionmaker()() as db:
            claimed = await db.execute(
                update(LinkFeed)
                .where(LinkFeed.id == feed_id, LinkFeed.last_checked_at.is_not_distinct_from(checked))
                .values(last_checked_at=now)
                .returning(LinkFeed.id)
            )
            if claimed.first() is None:  # een andere node was sneller
                await db.rollback()
                continue
            await db.commit()
            feed = await db.get(LinkFeed, feed_id)
            user = await db.get(User, feed.user_id) if feed else None
            if feed is None or user is None:
                continue
            try:
                added += await LinkFeeds(db, fetcher).poll(feed, user, now=now)
                await db.commit()
            except Exception:
                await db.rollback()
                log.exception("RSS feed %s: saving failed", feed_id)
    if added:
        log.info("RSS feeds: %d new links", added)
    return added


async def run_scheduler(settings: Settings) -> None:
    await asyncio.sleep(120)  # laat de app eerst opstarten
    while True:
        try:
            async with job_runs.track("links-rss"):
                await poll_round(settings)
        except Exception:
            log.exception("RSS feeds: round failed")
        await asyncio.sleep(ROUND_SECONDS)


def start_scheduler(settings: Settings) -> asyncio.Task:
    return asyncio.create_task(run_scheduler(settings), name="links-rss")


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
