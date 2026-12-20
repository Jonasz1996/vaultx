"""Kapotte links vinden (backlog 215, plugin ``links-controle``, standaard uit).

Eens per week kijkt VaultX na of elke link nog antwoordt, met dezelfde beveiligde fetch als de RSS-feeds,
de websitepictogrammen en de leesbare kopie (icons.py): het adres wordt vlak voor de verbinding opgelost
en gecontroleerd, ook na elke redirect. Enkel publieke adressen of je eigen apps uit NPM en de catalogus;
een link van een beheerder mag ook naar het LAN. Er gaan geen cookies of aanmeldgegevens mee, en VaultX
leest hoogstens 16 kB van het antwoord.

Kapot is een link:

- bij HTTP 404 of 410 (meteen);
- als de host niet bestaat (DNS: onbekende naam; meteen);
- als ze drie keer na elkaar onbereikbaar is: geen verbinding, geen antwoord op tijd, een fout in TLS,
  te veel doorverwijzingen of HTTP 5xx. Na een mislukte poging probeert VaultX het de volgende dag.

Elk ander antwoord telt als bereikbaar, ook 401, 403 of 429: de site is er nog. Een kapotte link kijkt
VaultX elke week opnieuw na; antwoordt ze weer, dan is ze niet meer kapot. Een adres dat VaultX niet
ophaalt (het LAN voor een gewone gebruiker, geen http of https) is *overgeslagen*, nooit kapot.

Niets wordt vanzelf verwijderd. Elke minuut kijkt VaultX hoogstens 20 links na, hoogstens 2 per host.
Met meerdere nodes claimt elke node een link met een atomaire UPDATE (lease van 15 minuten). Antwoordt
in een ronde geen enkele van minstens 3 links die de vorige keer wel antwoordden (het netwerk of de DNS
van VaultX zelf ligt plat), dan telt ze niet en komen die links een uur later terug, hoogstens een dag
lang. In logs en de auditlog staat enkel de host.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.errors import NotFoundError, TooManyAttemptsError
from app.core.i18n import _
from app.models import Link, LinkCheck, User
from app.services import icons, job_runs
from app.services.audit import AuditService
from app.services.principal import Principal

log = logging.getLogger(__name__)

PLUGIN = "links-controle"
WEEK = timedelta(days=7)
RETRY = timedelta(days=1)
OFFLINE_RETRY = timedelta(hours=1)
OFFLINE_LIMIT = timedelta(days=1)  # zo lang hoogstens uitstellen omdat er niets antwoordde
LEASE = timedelta(minutes=15)
FAILURES_FOR_BROKEN = 3
ROUND_SECONDS = 60
MAX_PER_ROUND = 20
PER_HOST = 2
CANDIDATES = 200
CONCURRENCY = 5
TIMEOUT = 10.0
TOTAL_TIMEOUT = 15.0
READ_LIMIT = 16 * 1024
MANUAL_GAP = timedelta(seconds=30)
USER_AGENT = "Mozilla/5.0 (compatible; VaultX link check)"
ACCEPT = "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"

Kind = Literal["ok", "kapot", "onbereikbaar", "overgeslagen"]


@dataclass(frozen=True, slots=True)
class Outcome:
    """Wat één poging opleverde. ``http_status`` is er enkel als de server antwoordde."""

    kind: Kind
    http_status: int | None = None
    reason: str | None = None


Prober = Callable[[str, Callable[[str], bool]], Awaitable[Outcome]]


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "?").lower()
    except ValueError:
        return "?"


def _causes(exc: BaseException) -> list[BaseException]:
    out: list[BaseException] = []
    cur: BaseException | None = exc
    while cur is not None and cur not in out and len(out) < 10:
        out.append(cur)
        cur = cur.__cause__ or cur.__context__
    return out


def _unknown_host(exc: BaseException) -> bool | None:
    """True bij "deze naam bestaat niet", False bij een andere DNS-fout, None als het geen DNS-fout is."""
    for e in _causes(exc):
        if isinstance(e, socket.gaierror):
            missing = {socket.EAI_NONAME, getattr(socket, "EAI_NODATA", socket.EAI_NONAME)}
            return e.errno in missing
    return None


async def probe(url: str, allow_private: Callable[[str], bool]) -> Outcome:
    """Eén keer nakijken of de link antwoordt, met de beveiligde fetch (hoogstens 16 kB, 15 s)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return Outcome("overgeslagen", reason=_("invalid address"))
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return Outcome("overgeslagen", reason=_("no http or https address"))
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
            resp, _body, _final = await icons.get_limited(client, url, READ_LIMIT)
    except icons.BlockedAddress:
        return Outcome("overgeslagen", reason=_("address on the LAN: VaultX doesn't fetch it for you"))
    except httpx.TooManyRedirects:
        return Outcome("onbereikbaar", reason=_("too many redirects"))
    except httpx.InvalidURL:
        return Outcome("onbereikbaar", reason=_("invalid redirect"))
    except (httpx.TimeoutException, TimeoutError):
        return Outcome("onbereikbaar", reason=_("no answer in time"))
    except (httpx.HTTPError, OSError) as exc:
        unknown = _unknown_host(exc)
        if unknown:
            return Outcome("kapot", reason=_("unknown host"))
        if unknown is False:
            return Outcome("onbereikbaar", reason=_("DNS doesn't answer"))
        if any(isinstance(e, ssl.SSLError) for e in _causes(exc)):
            return Outcome("onbereikbaar", reason=_("error in the certificate or TLS"))
        return Outcome("onbereikbaar", reason=_("no connection"))
    code = resp.status_code
    if code in (404, 410):
        return Outcome("kapot", http_status=code, reason=f"HTTP {code}")
    if code >= 500:
        return Outcome("onbereikbaar", http_status=code, reason=f"HTTP {code}")
    return Outcome("ok", http_status=code)


def next_state(row: dict[str, Any], o: Outcome, now: datetime) -> dict[str, Any]:
    """De nieuwe stand van een link na een poging (een dict met de kolommen van LinkCheck)."""
    out: dict[str, Any] = {"checked_at": now, "http_status": o.http_status}
    was_broken = row.get("status") == "kapot"
    if o.kind in ("ok", "overgeslagen"):
        return out | {
            "status": o.kind,
            "failures": 0,
            "reason": o.reason,
            "broken_since": None,
            "due_at": now + WEEK,
        }
    failures = int(row.get("failures") or 0) + 1
    broken = was_broken or o.kind == "kapot" or failures >= FAILURES_FOR_BROKEN
    if not broken:
        return out | {
            "status": "onbereikbaar",
            "failures": failures,
            "reason": o.reason,
            "due_at": now + RETRY,
        }
    reason = o.reason
    if o.kind == "onbereikbaar" and not was_broken:
        reason = _(
            "unreachable {FAILURES_FOR_BROKEN} times in a row ({reason})",
            FAILURES_FOR_BROKEN=FAILURES_FOR_BROKEN,
            reason=o.reason,
        )
    return out | {
        "status": "kapot",
        "failures": failures,
        "reason": reason,
        "broken_since": row.get("broken_since") if was_broken and row.get("broken_since") else now,
        "due_at": now + WEEK,
    }


def offline(checks: list[tuple[dict[str, Any] | None, Outcome]], now: datetime) -> bool:
    """Geen enkel antwoord van minstens 3 links die de vorige keer wel antwoordden: dan ligt het aan
    VaultX zelf. Enkel zulke links tellen (een ronde met enkel links die al faalden, zou anders elk uur
    opnieuw wachten), en hoogstens een dag na hun beurt: daarna telt een mislukte poging toch."""
    witnesses = [
        o
        for prev, o in checks
        if prev
        and prev.get("status") == "ok"
        and prev.get("checked_at") is not None
        and now - prev["checked_at"] <= WEEK + OFFLINE_LIMIT
        and o.kind != "overgeslagen"
    ]
    return len(witnesses) >= 3 and all(o.http_status is None for o in witnesses)


def per_host(rows: list[Any], limit: int = MAX_PER_ROUND, each: int = PER_HOST) -> list[Any]:
    """Hoogstens ``each`` links per host, in de volgorde van ``rows``, tot ``limit``."""
    seen: dict[str, int] = {}
    out = []
    for r in rows:
        host = _host(r.url)
        if seen.get(host, 0) >= each:
            continue
        seen[host] = seen.get(host, 0) + 1
        out.append(r)
        if len(out) >= limit:
            break
    return out


def active() -> bool:
    """Staat de plugin aan? Met de plugin uit is geen enkele link kapot: geen chip, een lege filter."""
    return plugins.is_enabled(PLUGIN)


async def states(db: AsyncSession, link_ids: list[UUID]) -> dict[UUID, tuple[str | None, datetime | None]]:
    """Per kapotte link: (reden, kapot sinds). Eén query voor een hele lijst; niets met de plugin uit."""
    if not link_ids or not active():
        return {}
    rows = await db.execute(
        select(LinkCheck.link_id, LinkCheck.reason, LinkCheck.broken_since).where(
            LinkCheck.link_id.in_(link_ids), LinkCheck.status == "kapot"
        )
    )
    return {link_id: (reason, since) for link_id, reason, since in rows}


async def _allow_for(db: AsyncSession, admins: set[UUID]) -> Callable[[UUID], Callable[[str], bool]]:
    from app.services.link_feeds import own_hosts

    hosts = await own_hosts(db)

    def allow(user_id: UUID) -> Callable[[str], bool]:
        if user_id in admins:  # een beheerder mag ook links op het LAN laten nakijken
            return lambda host: True
        return lambda host: host.lower() in hosts

    return allow


async def check_round(settings: Settings, prober: Prober | None = None, now: datetime | None = None) -> int:
    """Kijkt de links na die aan de beurt zijn; geeft het aantal nagekeken links."""
    if await plugins.skip_round(PLUGIN, settings):
        return 0
    prober = prober or probe
    now = now or datetime.now(UTC)
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(Link.id, Link.url, Link.user_id, User.is_admin)
                .join(User, User.id == Link.user_id)
                .outerjoin(LinkCheck, LinkCheck.link_id == Link.id)
                .where(
                    User.is_active.is_(True),
                    Link.url != "",  # een bewaard bestand (backlog 253) heeft geen adres om na te kijken
                    or_(LinkCheck.link_id.is_(None), LinkCheck.due_at <= now),
                )
                .order_by(func.coalesce(LinkCheck.due_at, Link.created_at), Link.id)
                .limit(CANDIDATES)
            )
        ).all()
        picked = per_host(rows)
        if not picked:
            return 0
        ids = [r.id for r in picked]
        await db.execute(
            insert(LinkCheck)
            .values([{"link_id": i, "due_at": now} for i in ids])
            .on_conflict_do_nothing(index_elements=["link_id"])
        )
        claimed = set(
            (
                await db.execute(
                    update(LinkCheck)
                    .where(LinkCheck.link_id.in_(ids), LinkCheck.due_at <= now)
                    .values(due_at=now + LEASE)
                    .returning(LinkCheck.link_id)
                )
            ).scalars()
        )
        allow = await _allow_for(db, {r.user_id for r in picked if r.is_admin})
        await db.commit()
    mine = [r for r in picked if r.id in claimed]  # de rest nam een andere node
    if not mine:
        return 0
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(r: Any) -> Outcome:
        async with gate:
            try:
                return await prober(r.url, allow(r.user_id))
            except Exception:  # noqa: BLE001 - één link mag de ronde niet stoppen
                log.exception("Link check: %s failed", _host(r.url))
                return Outcome("onbereikbaar", reason=_("internal error while checking"))

    outcomes = await asyncio.gather(*(one(r) for r in mine))
    async with get_sessionmaker()() as db:
        current = {
            c.link_id: c
            for c in (
                await db.execute(select(LinkCheck).where(LinkCheck.link_id.in_([r.id for r in mine])))
            ).scalars()
        }
        before = [_as_dict(current[r.id]) if r.id in current else None for r in mine]
        if offline(list(zip(before, outcomes, strict=True)), now):
            log.warning("Link check: not a single answer in this round; again in an hour")
            await db.execute(
                update(LinkCheck)
                .where(LinkCheck.link_id.in_([r.id for r in mine]))
                .values(due_at=now + OFFLINE_RETRY)
            )
            await db.commit()
            return 0
        broken = 0
        for r, o in zip(mine, outcomes, strict=True):
            row = current.get(r.id)
            if row is None:  # intussen verwijderd
                continue
            for key, value in next_state(_as_dict(row), o, now).items():
                setattr(row, key, value)
            broken += row.status == "kapot"
        await db.commit()
    log.info("Link check: %d links checked, %d broken", len(mine), broken)
    return len(mine)


def _as_dict(row: LinkCheck) -> dict[str, Any]:
    return {
        "status": row.status,
        "failures": row.failures,
        "broken_since": row.broken_since,
        "checked_at": row.checked_at,
    }


class LinkChecker:
    """Nakijken op vraag van de gebruiker (*Opnieuw nakijken*) en het overzicht voor Links."""

    def __init__(self, db: AsyncSession, prober: Prober | None = None) -> None:
        self.db = db
        self.prober = prober or probe
        self.audit = AuditService(db)

    async def _link(self, p: Principal, link_id: UUID) -> Link:
        link = await self.db.scalar(select(Link).where(Link.id == link_id, Link.user_id == p.user.id))
        if link is None:
            raise NotFoundError(_("Link not found"))
        return link

    async def check_now(self, p: Principal, link_id: UUID, now: datetime | None = None) -> Link:
        now = now or datetime.now(UTC)
        link = await self._link(p, link_id)
        row = await self.db.get(LinkCheck, link.id)
        if (
            row is not None
            and row.checked_at is not None
            and timedelta(0) <= now - row.checked_at < MANUAL_GAP
        ):
            raise TooManyAttemptsError(_("This link was just checked; try again in a moment"))
        from app.services.link_feeds import own_hosts

        hosts = await own_hosts(self.db)
        allow: Callable[[str], bool] = (
            (lambda host: True) if p.user.is_admin else (lambda host: host.lower() in hosts)
        )
        url, host = link.url, _host(link.url)
        # Geen databaseverbinding vasthouden terwijl de site antwoordt (tot 15 seconden).
        await self.db.commit()
        outcome = await self.prober(url, allow)
        row = await self.db.get(LinkCheck, link_id)
        if row is None:
            row = LinkCheck(link_id=link_id, status="nieuw", failures=0, due_at=now)
            self.db.add(row)
        state = next_state(_as_dict(row), outcome, now)
        for key, value in state.items():
            setattr(row, key, value)
        await self.audit.record(
            "links.check",
            p.actor,
            target_type="link",
            target_id=str(link_id),
            details={"host": host, "uitkomst": state["status"]},
        )
        await self.db.commit()
        return await self._link(p, link_id)

    async def summary(self, p: Principal) -> dict[str, int]:
        """Hoeveel van mijn links kapot, onbereikbaar of nagekeken zijn (voor de zijbalk van Links)."""
        rows = await self.db.execute(
            select(LinkCheck.status, func.count())
            .join(Link, Link.id == LinkCheck.link_id)
            .where(Link.user_id == p.user.id)
            .group_by(LinkCheck.status)
        )
        counts = {status: int(n) for status, n in rows.all()}
        total = await self.db.scalar(select(func.count()).select_from(Link).where(Link.user_id == p.user.id))
        return {
            "kapot": int(counts.get("kapot", 0)),
            "onbereikbaar": int(counts.get("onbereikbaar", 0)),
            "overgeslagen": int(counts.get("overgeslagen", 0)),
            "nagekeken": sum(int(n) for s, n in counts.items() if s != "nieuw"),
            "links": int(total or 0),
        }


async def reset(db: AsyncSession, link_id: UUID) -> None:
    """Het adres van een link veranderde: opnieuw nakijken in de volgende ronde."""
    await db.execute(
        update(LinkCheck)
        .where(LinkCheck.link_id == link_id)
        .values(
            status="nieuw", failures=0, reason=None, http_status=None, broken_since=None, due_at=func.now()
        )
    )


async def run_scheduler(settings: Settings) -> None:
    await asyncio.sleep(120)  # laat de app eerst opstarten
    while True:
        try:
            async with job_runs.track("links-controle"):
                await check_round(settings)
        except Exception:
            log.exception("Link check: round failed")
        await asyncio.sleep(ROUND_SECONDS)


def start_scheduler(settings: Settings) -> asyncio.Task:
    return asyncio.create_task(run_scheduler(settings), name=PLUGIN)


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
