"""Leesbare kopie bewaren in Links (backlog 205, plugin ``links-archief``, standaard uit).

Zoals Linkwarden: per link haalt *Bewaren* de pagina op en houdt VaultX enkel de leesbare tekst over
(readable.py: titels, alinea's, lijsten, citaten, code, tabellen en links; geen scripts, stijlen,
formulieren of afbeeldingen van buitenaf). De kopie staat als gewone ``readable``-archief bij de link,
in hetzelfde formaat als die uit een Linkwarden-import (de JSON van Readability), en de tekst komt in
``text_content``: daarin zoekt het zoekveld van Links.

Ophalen gebeurt met dezelfde beveiligde fetch als de RSS-feeds en de websitepictogrammen (icons.py):
het adres wordt vlak voor de verbinding opgelost en gecontroleerd, ook na elke redirect. Enkel publieke
adressen of je eigen apps uit NPM en de catalogus; een beheerder mag ook een pagina op het LAN bewaren.
Een eigen app die naar een andere host doorstuurt (de aanmeldpagina van Authentik), bewaart VaultX niet.
Hoogstens 2 MB per pagina (een grotere pagina: het begin, met een melding), 10 seconden per stap en
25 in totaal, 3 redirects. Er gaan geen cookies of aanmeldgegevens mee.

Kaartweergave (backlog 252, plugin ``links-kaarten``): noemt de pagina een afbeelding (``og:image`` of
``twitter:image``), dan haalt VaultX die met dezelfde beveiligde fetch op en bewaart ze als
``preview``-archief, zoals Linkwarden. Hoogstens 512 KB en enkel PNG, JPEG of WebP (op de inhoud
gecontroleerd); lukt het niet, dan is er gewoon geen afbeelding, de kopie zelf lukt wel. Een vorige
afbeelding blijft dan staan.

Nieuwe links automatisch bewaren is een keuze per gebruiker (uit, links die je zelf toevoegt, of ook
links uit RSS-feeds). Die komen in ``link_archive_jobs``; elke minuut bewaart VaultX er hoogstens 20.
Met meerdere nodes claimt elke node een taak met een atomaire UPDATE. Lukt het niet, dan nog eens na
10 minuten en na een uur; daarna staat de fout bij de link tot je *Opnieuw proberen* kiest. In logs en
de auditlog staat enkel de host van een pagina.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.errors import ConflictError, NotFoundError, TooManyAttemptsError, VaultXError
from app.core.i18n import _
from app.models import Link, LinkArchive, LinkArchiveJob, LinkArchiveSettings, User
from app.services import icons, job_runs, readable
from app.services.audit import AuditService
from app.services.principal import Principal

log = logging.getLogger(__name__)

PLUGIN = "links-archief"
CARDS = "links-kaarten"
MAX_PAGE_BYTES = 2 * 1024 * 1024
TIMEOUT = 10.0
TOTAL_TIMEOUT = 25.0
MANUAL_GAP = timedelta(seconds=30)
ROUND_SECONDS = 60
MAX_PER_ROUND = 20
LEASE = timedelta(minutes=15)  # een node die halverwege stopt: na 15 minuten probeert een andere het
RETRY_AFTER = (timedelta(minutes=10), timedelta(hours=1))  # na poging 1 en 2; na de derde opgeven
MAX_ATTEMPTS = 3
ERROR_MAX = 500
USER_AGENT = "Mozilla/5.0 (compatible; VaultX link archiver)"
ACCEPT = "text/html,application/xhtml+xml;q=0.9,text/plain;q=0.8,*/*;q=0.1"
MAX_PREVIEW_BYTES = 512 * 1024
PREVIEW_TOTAL_TIMEOUT = 15.0
PREVIEW_TYPES = ("image/png", "image/jpeg", "image/webp")
PREVIEW_ACCEPT = "image/webp,image/png,image/jpeg;q=0.9,*/*;q=0.1"

Auto = Literal["uit", "zelf", "alles"]
AUTO_CHOICES: tuple[Auto, ...] = ("uit", "zelf", "alles")


class ArchiveError(Exception):
    """Bewaren lukte niet; ``message`` is een korte uitleg in het Nederlands."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class FetchedPage:
    body: bytes
    url: str  # na de redirects
    content_type: str
    truncated: bool


PageFetcher = Callable[[str, Callable[[str], bool]], Awaitable[FetchedPage]]


@dataclass
class Preview:
    """De afbeelding van een pagina voor de kaartweergave (backlog 252)."""

    data: bytes
    media_type: str


PreviewFetcher = Callable[[str, Callable[[str], bool]], Awaitable[Preview | None]]


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "?").lower()


async def fetch_page(url: str, allow_private: Callable[[str], bool]) -> FetchedPage:
    """De pagina zelf (hoogstens 2 MB, een grotere wordt afgekapt), met de beveiligde fetch."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ArchiveError(_("only http or https addresses"))
    headers = {"User-Agent": USER_AGENT, "Accept": ACCEPT, "Accept-Language": "nl,en;q=0.8"}
    try:
        async with (
            asyncio.timeout(TOTAL_TIMEOUT),
            httpx.AsyncClient(
                transport=icons.PinnedTransport(allow_private),
                timeout=TIMEOUT,
                follow_redirects=False,
                headers=headers,
            ) as client,
        ):
            resp, body, final = await icons.get_limited(client, url, MAX_PAGE_BYTES + 1)
    except icons.BlockedAddress:
        raise ArchiveError(
            _("VaultX doesn't fetch this address: only public addresses or your own apps from NPM")
        ) from None
    except httpx.TooManyRedirects:
        raise ArchiveError(_("too many redirects")) from None
    except (httpx.TimeoutException, TimeoutError):
        raise ArchiveError(_("no answer in time")) from None
    except httpx.InvalidURL:
        raise ArchiveError(_("invalid address")) from None
    except (httpx.HTTPError, OSError):
        raise ArchiveError(_("not reachable")) from None
    if not 200 <= resp.status_code < 300:
        raise ArchiveError(_("the server answered HTTP {status_code}", status_code=resp.status_code))
    return FetchedPage(
        body=body[:MAX_PAGE_BYTES],
        url=final,
        content_type=resp.headers.get("content-type", ""),
        truncated=len(body) > MAX_PAGE_BYTES,
    )


async def fetch_preview(url: str, allow_private: Callable[[str], bool]) -> Preview | None:
    """De afbeelding van de pagina (og:image), met dezelfde beveiligde fetch als de pagina: hoogstens
    512 KB, enkel PNG, JPEG of WebP op basis van de eerste bytes (geen SVG of HTML). Elke fout = None."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    headers = {"User-Agent": USER_AGENT, "Accept": PREVIEW_ACCEPT}
    try:
        async with (
            asyncio.timeout(PREVIEW_TOTAL_TIMEOUT),
            httpx.AsyncClient(
                transport=icons.PinnedTransport(allow_private),
                timeout=TIMEOUT,
                follow_redirects=False,
                headers=headers,
            ) as client,
        ):
            resp, body, _unused = await icons.get_limited(client, url, MAX_PREVIEW_BYTES + 1)
    except (icons.BlockedAddress, httpx.HTTPError, httpx.InvalidURL, OSError, TimeoutError, ValueError):
        return None
    if not 200 <= resp.status_code < 300 or len(body) > MAX_PREVIEW_BYTES:
        return None
    media_type = icons.sniff_image(body)
    return Preview(body, media_type) if media_type in PREVIEW_TYPES else None


def document(result: readable.Readable, page: FetchedPage, now: datetime) -> dict[str, Any]:
    """De kopie in het formaat van Readability (zoals Linkwarden ze bewaart), met wat VaultX erbij zet."""
    return {
        "title": result.title,
        "byline": result.byline or None,
        "dir": result.dir or None,
        "lang": result.lang or None,
        "content": result.content,
        "textContent": result.text,
        "length": len(result.text),
        "excerpt": result.excerpt,
        "siteName": result.site_name or None,
        "publishedTime": result.published or None,
        "url": page.url,
        "savedAt": now.isoformat(),
        "truncated": page.truncated or result.truncated,
        "savedBy": "vaultx",
    }


async def _setting(db: AsyncSession, user_id: UUID) -> Auto:
    value = await db.scalar(select(LinkArchiveSettings.auto).where(LinkArchiveSettings.user_id == user_id))
    return value if value in AUTO_CHOICES else "uit"  # type: ignore[return-value]


async def queue_new(
    db: AsyncSession, user_id: UUID, links: list[Link], source: Literal["zelf", "rss"]
) -> int:
    """Nieuwe links in de wachtrij zetten als de gebruiker dat wil (en de plugin aan staat). Gebruikt
    door Links (zelf toegevoegd, ook via de API) en de RSS-feeds; niet door een import."""
    if not links or not plugins.is_enabled(PLUGIN):
        return 0
    auto = await _setting(db, user_id)
    if auto == "uit" or (source == "rss" and auto != "alles"):
        return 0
    todo = [link for link in links if urlsplit(link.url).scheme.lower() in ("http", "https")]
    if not todo:
        return 0
    await db.flush()  # de id's van de nieuwe links
    now = datetime.now(UTC)
    for link in todo:
        db.add(LinkArchiveJob(link_id=link.id, user_id=user_id, due_at=now, attempts=0, created_at=now))
    return len(todo)


async def states(db: AsyncSession, link_ids: list[UUID]) -> dict[UUID, tuple[str, str | None]]:
    """Per link in de wachtrij: ("wachtrij", fout van de vorige poging of None) of ("mislukt", fout).
    Eén query voor een hele lijst."""
    if not link_ids or not plugins.is_enabled(PLUGIN):
        return {}
    rows = await db.execute(
        select(LinkArchiveJob.link_id, LinkArchiveJob.due_at, LinkArchiveJob.last_error).where(
            LinkArchiveJob.link_id.in_(link_ids)
        )
    )
    return {
        link_id: ("wachtrij" if due_at is not None else "mislukt", error) for link_id, due_at, error in rows
    }


class LinkArchiver:
    def __init__(
        self,
        db: AsyncSession,
        fetcher: PageFetcher | None = None,
        preview_fetcher: PreviewFetcher | None = None,
    ) -> None:
        self.db = db
        self.fetcher = fetcher or fetch_page
        self.preview_fetcher = preview_fetcher or fetch_preview

    async def _allow(self, user: User) -> tuple[Callable[[str], bool], set[str]]:
        from app.services.link_feeds import own_hosts  # link_feeds gebruikt deze module ook

        hosts = await own_hosts(self.db)
        if user.is_admin:  # een beheerder mag ook een pagina op het LAN bewaren
            return (lambda host: True), hosts
        return (lambda host: host.lower() in hosts), hosts

    async def capture(self, link: Link, user: User, now: datetime) -> tuple[dict[str, Any], Preview | None]:
        """Ophalen en lezen; geeft de kopie als JSON-document (of een ArchiveError) en, met de plugin
        links-kaarten, de afbeelding van de pagina als die er is."""
        if urlsplit(link.url).scheme.lower() not in ("http", "https"):
            raise ArchiveError(_("only http or https addresses"))
        allow, own = await self._allow(user)
        # Geen databaseverbinding vasthouden terwijl de site antwoordt (tot 25 seconden).
        await self.db.commit()
        page = await self.fetcher(link.url, allow)
        start, end = _host(link.url), _host(page.url)
        if start in own and end != start:
            raise ArchiveError(
                _(
                    "the page redirects to another host (a sign-in page?); VaultX only keeps what is "
                    "visible without signing in"
                )
            )
        try:
            result = await asyncio.to_thread(readable.extract, page.body, page.content_type, page.url)
        except readable.ReadableError as exc:
            raise ArchiveError(exc.message) from None
        except Exception:  # noqa: BLE001 - een rare pagina mag niets anders breken
            log.exception("Readable copy of %s: reading failed", _host(link.url))
            raise ArchiveError(_("the page could not be read")) from None
        preview = None
        if result.image and plugins.is_enabled(CARDS):
            preview = await self.preview_fetcher(result.image, allow)
        return document(result, page, now), preview

    @staticmethod
    def _put(link: Link, kind: str, media_type: str, data: bytes, now: datetime) -> None:
        existing = next((a for a in link.archives if a.kind == kind), None)
        if existing is None:
            link.archives.append(
                LinkArchive(
                    link_id=link.id,
                    kind=kind,
                    media_type=media_type,
                    size=len(data),
                    data=data,
                    created_at=now,
                )
            )
        else:
            existing.media_type = media_type
            existing.size = len(data)
            existing.data = data
            existing.created_at = now

    def store(self, link: Link, doc: dict[str, Any], now: datetime, preview: Preview | None = None) -> int:
        """De kopie bij de link zetten (een oude vervangen), de tekst om in te zoeken, een titel als de
        link er nog geen had en de afbeelding van de pagina (een oude vervangen; zonder nieuwe blijft de
        oude staan). Geeft de grootte van de kopie in bytes."""
        data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
        self._put(link, "readable", "application/json", data, now)
        if preview is not None:
            self._put(link, "preview", preview.media_type, preview.data, now)
        link.text_content = doc["textContent"] or None
        if not (link.name or "").strip() and doc["title"]:
            link.name = doc["title"][:500]
        link.updated_at = now
        return len(data)

    # --- met de hand ----------------------------------------------------------------------------

    async def _link(self, p: Principal, link_id: UUID) -> Link:
        link = await self.db.scalar(select(Link).where(Link.id == link_id, Link.user_id == p.user.id))
        if link is None:
            raise NotFoundError(_("Link not found"))
        return link

    async def save_now(self, p: Principal, link_id: UUID) -> Link:
        link = await self._link(p, link_id)
        now = datetime.now(UTC)
        current = next((a for a in link.archives if a.kind == "readable"), None)
        if current is not None and current.created_at and now - current.created_at < MANUAL_GAP:
            wait = int((MANUAL_GAP - (now - current.created_at)).total_seconds()) + 1
            raise TooManyAttemptsError(_("This link was just saved; try again in a moment"), retry_after=wait)
        try:
            doc, preview = await self.capture(link, p.user, now)
        except ArchiveError as exc:
            # Een taak in de wachtrij: die toont nu deze fout (de gebruiker zag ze al).
            await self.db.execute(
                update(LinkArchiveJob)
                .where(LinkArchiveJob.link_id == link.id)
                .values(due_at=None, last_error=exc.message[:ERROR_MAX])
            )
            await self.db.commit()
            raise VaultXError(_("Couldn't save the page: {message}", message=exc.message)) from None
        size = self.store(link, doc, now, preview)
        await self.db.execute(delete(LinkArchiveJob).where(LinkArchiveJob.link_id == link.id))
        await AuditService(self.db).record(
            "links.archive.save",
            p.actor,
            target_type="link",
            target_id=link.id,
            details={
                "host": _host(link.url),
                "grootte": size,
                "ingekort": doc["truncated"],
                "afbeelding": preview is not None,
            },
        )
        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            raise ConflictError(_("This link was just saved; refresh the page")) from None
        return link

    async def remove(self, p: Principal, link_id: UUID) -> None:
        link = await self._link(p, link_id)
        current = next((a for a in link.archives if a.kind == "readable"), None)
        if current is None:
            raise NotFoundError(_("This link has no readable copy"))
        link.archives.remove(current)
        link.text_content = None
        link.updated_at = datetime.now(UTC)
        await self.db.execute(delete(LinkArchiveJob).where(LinkArchiveJob.link_id == link.id))
        await AuditService(self.db).record(
            "links.archive.delete",
            p.actor,
            target_type="link",
            target_id=link.id,
            details={"host": _host(link.url)},
        )
        await self.db.commit()

    async def settings(self, p: Principal) -> dict[str, Any]:
        counts = dict(
            (
                await self.db.execute(
                    select(LinkArchiveJob.due_at.is_(None), func.count())
                    .where(LinkArchiveJob.user_id == p.user.id)
                    .group_by(LinkArchiveJob.due_at.is_(None))
                )
            ).all()
        )
        return {
            "auto": await _setting(self.db, p.user.id),
            "wachtrij": counts.get(False, 0),
            "mislukt": counts.get(True, 0),
        }

    async def set_auto(self, p: Principal, auto: Auto) -> dict[str, Any]:
        row = await self.db.get(LinkArchiveSettings, p.user.id)
        now = datetime.now(UTC)
        if row is None:
            self.db.add(LinkArchiveSettings(user_id=p.user.id, auto=auto, updated_at=now))
        else:
            row.auto = auto
            row.updated_at = now
        await AuditService(self.db).record(
            "links.archive.settings",
            p.actor,
            target_type="user",
            target_id=p.user.id,
            details={"automatisch": auto},
        )
        await self.db.commit()
        return await self.settings(p)

    async def retry_failed(self, p: Principal) -> int:
        result = await self.db.execute(
            update(LinkArchiveJob)
            .where(LinkArchiveJob.user_id == p.user.id, LinkArchiveJob.due_at.is_(None))
            .values(due_at=datetime.now(UTC), attempts=0, last_error=None)
            .returning(LinkArchiveJob.link_id)
        )
        count = len(result.all())
        if count:
            await AuditService(self.db).record(
                "links.archive.retry",
                p.actor,
                target_type="user",
                target_id=p.user.id,
                details={"aantal": count},
            )
        await self.db.commit()
        return count

    # --- automatisch ----------------------------------------------------------------------------

    async def run_job(self, link: Link, user: User, attempts: int, now: datetime) -> bool:
        """Eén taak uit de wachtrij; nooit een uitzondering naar buiten. True als het lukte."""
        try:
            doc, preview = await self.capture(link, user, now)
        except ArchiveError as exc:
            message = exc.message
        except Exception:  # noqa: BLE001 - een kapotte pagina mag de andere niet tegenhouden
            log.exception("Readable copy of %s: unexpected error", _host(link.url))
            message = _("unexpected error while saving")
        else:
            self.store(link, doc, now, preview)
            await self.db.execute(delete(LinkArchiveJob).where(LinkArchiveJob.link_id == link.id))
            return True
        retry = RETRY_AFTER[attempts - 1] if attempts < MAX_ATTEMPTS else None
        await self.db.execute(
            update(LinkArchiveJob)
            .where(LinkArchiveJob.link_id == link.id)
            .values(due_at=now + retry if retry else None, last_error=message[:ERROR_MAX])
        )
        return False


# --- achtergrond -------------------------------------------------------------------------------


async def archive_round(
    settings: Settings,
    fetcher: PageFetcher | None = None,
    now: datetime | None = None,
    preview_fetcher: PreviewFetcher | None = None,
) -> int:
    """Bewaart de links die aan de beurt zijn (hoogstens MAX_PER_ROUND); geeft het aantal dat lukte."""
    if await plugins.skip_round(PLUGIN, settings):
        return 0
    now = now or datetime.now(UTC)
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(LinkArchiveJob.link_id, LinkArchiveJob.due_at)
                .join(User, User.id == LinkArchiveJob.user_id)
                .where(User.is_active.is_(True), LinkArchiveJob.due_at <= now)
                .order_by(LinkArchiveJob.due_at, LinkArchiveJob.created_at)
                .limit(MAX_PER_ROUND)
            )
        ).all()
    saved = 0
    for link_id, due_at in rows:
        async with get_sessionmaker()() as db:
            claimed = await db.execute(
                update(LinkArchiveJob)
                .where(LinkArchiveJob.link_id == link_id, LinkArchiveJob.due_at == due_at)
                .values(due_at=now + LEASE, attempts=LinkArchiveJob.attempts + 1)
                .returning(LinkArchiveJob.attempts)
            )
            attempts = claimed.scalar_one_or_none()
            if attempts is None:  # een andere node was sneller
                await db.rollback()
                continue
            await db.commit()
            link = await db.get(Link, link_id)
            user = await db.get(User, link.user_id) if link else None
            if link is None or user is None:
                continue
            try:
                saved += await LinkArchiver(db, fetcher, preview_fetcher).run_job(link, user, attempts, now)
                await db.commit()
            except Exception:
                await db.rollback()
                log.exception("Readable copy %s: saving failed", link_id)
    if saved:
        log.info("Links: %d readable copies saved", saved)
    return saved


async def run_scheduler(settings: Settings) -> None:
    await asyncio.sleep(90)  # laat de app eerst opstarten
    while True:
        try:
            async with job_runs.track("links-archief"):
                await archive_round(settings)
        except Exception:
            log.exception("Readable copies: round failed")
        await asyncio.sleep(ROUND_SECONDS)


def start_scheduler(settings: Settings) -> asyncio.Task:
    return asyncio.create_task(run_scheduler(settings), name=PLUGIN)


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
