"""Achtergrondtaken per node (backlog 279).

Elke VaultX-node draait alle achtergrondtaken zelf (NPM-sync, RSS-feeds, linkcontrole, ntfy, ...); wat maar
één keer mag gebeuren, claimt elke taak in de database. Na elke ronde schrijft de node in
``background_runs`` (één rij per taak en node) wanneer de ronde begon en eindigde, hoe lang ze duurde en of
ze lukte. Systeemstatus toont dat per taak en per node; ``doctor`` (controle ``achtergrondtaken``) zegt het
als een taak al lang niet meer liep, op een node vastzit of een paar keer na elkaar mislukte.

- Een ronde die niets doet omdat de plugin van de taak uit staat, telt niet.
- Melden breekt nooit een taak: zonder tabel (migratie 0081 nog niet gedraaid) of zonder database probeert
  de node het de volgende ronde opnieuw, hoogstens :data:`RECORD_TIMEOUT` seconden.
- Bij een fout bewaart VaultX enkel de soort fout (``TimeoutError``), nooit de tekst: daar kan een adres,
  token of naam in staan. De tekst zelf staat in de log van de node.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import N_, _
from app.models import BackgroundRun

log = logging.getLogger(__name__)

STALE_ROUNDS = 3
"""Zoveel gemiste rondes (plus :data:`GRACE`) telt als *al lang niet meer gelopen*."""
GRACE = timedelta(minutes=15)
"""Speling: na het starten wacht de eerste ronde tot 10 minuten (de controle van de auditketen)."""
FAILURES_WARN = 3
"""Vanaf zoveel mislukte rondes na elkaar zegt doctor het."""
FORGET = timedelta(days=30)
"""Rijen van nodes of taken die zo lang niets meldden, verdwijnen."""
RECORD_TIMEOUT = 5.0
_INT_MAX = 2**31 - 1


def _every(seconds: float) -> Callable[[Settings], float | None]:
    return lambda _settings: seconds


def _minutes(name: str) -> Callable[[Settings], float | None]:
    """Een interval in minuten uit de instellingen; 0 zet de taak uit."""

    def period(settings: Settings) -> float | None:
        minutes = int(getattr(settings, name))
        return minutes * 60.0 if minutes > 0 else None

    return period


def _if(flag: Callable[[Settings], bool], seconds: float) -> Callable[[Settings], float | None]:
    return lambda settings: seconds if flag(settings) else None


def _ntfy_ready(settings: Settings) -> bool:
    from app.services import ntfy

    return ntfy.target(settings) is not None


@dataclass(frozen=True, slots=True)
class Job:
    key: str
    label: str
    plugin: str | None
    """De plugin waar de taak bij hoort; None = de kern."""
    period: Callable[[Settings], float | None]
    """Seconden tussen twee rondes, of None als de taak uit staat (instelling 0, ntfy niet ingesteld, ...)."""


JOBS: tuple[Job, ...] = (
    Job("npm-sync", N_("NPM synchronisation"), "npm", _minutes("npm_sync_interval_minutes")),
    Job("app-bewaking", N_("App monitoring"), "npm", _minutes("app_check_interval_minutes")),
    Job("ldap-bewaking", N_("LDAP outpost monitoring"), "ldap", _minutes("ldap_check_interval_minutes")),
    Job("tijdelijke-toegang", N_("Expire temporary access"), "authentik", _every(600)),
    Job("sso-plugins", N_("Check deployed SSO plugins"), "sso-plugins", _every(1800)),
    Job("ntfy", N_("Send notifications (ntfy)"), "ntfy", _if(_ntfy_ready, 60)),
    Job("verloop", N_("Expiry reminders"), "verloopoverzicht", _every(3600)),
    Job("config-export", N_("Config export"), "config-backup", _if(lambda s: s.config_export_enabled, 900)),
    Job("media-sync", N_("Snapshot to media"), "media-sync", _every(900)),
    Job("links-rss", N_("Fetch RSS feeds"), "links-rss", _every(300)),
    Job("links-archief", N_("Save readable copies"), "links-archief", _every(60)),
    Job("links-controle", N_("Check links"), "links-controle", _every(60)),
    Job(
        "audit-opruimen",
        N_("Clean up the audit log"),
        None,
        _if(lambda s: s.audit_retention_days > 0, 6 * 3600),
    ),
    Job("audit-controle", N_("Check the audit chain"), None, _every(3600)),
    Job("prullenbak", N_("Empty the vault trash"), None, _if(lambda s: s.vault_trash_days > 0, 6 * 3600)),
    Job("sleutelrotatie", N_("Clean up old key rotations"), None, _if(lambda s: s.vault_enabled, 3600)),
)
BY_KEY = {j.key: j for j in JOBS}


def plugin_on(job: Job, settings: Settings | None = None) -> bool:
    from app import plugins

    return job.plugin is None or plugins.is_enabled(job.plugin, settings)


async def record(
    db: AsyncSession,
    *,
    job: str,
    node: str,
    started_at: datetime,
    duration_ms: int,
    error: str | None,
    now: datetime | None = None,
) -> None:
    """De ronde melden (één rij per taak en node), en rijen die :data:`FORGET` niets meldden, vergeten."""
    now = now or datetime.now(UTC)
    ok = error is None
    stmt = insert(BackgroundRun).values(
        job=job,
        node=node,
        started_at=started_at,
        finished_at=now,
        duration_ms=max(0, min(duration_ms, _INT_MAX)),
        ok=ok,
        error=error[:300] if error else None,
        runs=1,
        failures=0 if ok else 1,
        last_ok_at=now if ok else None,
    )
    excluded = stmt.excluded
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[BackgroundRun.job, BackgroundRun.node],
            set_={
                "started_at": excluded.started_at,
                "finished_at": excluded.finished_at,
                "duration_ms": excluded.duration_ms,
                "ok": excluded.ok,
                "error": excluded.error,
                "runs": func.least(BackgroundRun.runs + 1, _INT_MAX),
                "failures": case((excluded.ok, 0), else_=func.least(BackgroundRun.failures + 1, _INT_MAX)),
                "last_ok_at": func.coalesce(excluded.last_ok_at, BackgroundRun.last_ok_at),
            },
        )
    )
    await db.execute(delete(BackgroundRun).where(BackgroundRun.finished_at < now - FORGET))


_failed = False


async def _save(job: str, started_at: datetime, duration_ms: int, error: str | None) -> None:
    global _failed
    from app.core.db import get_sessionmaker
    from app.services.nodes import node_name

    try:
        async with asyncio.timeout(RECORD_TIMEOUT), get_sessionmaker()() as db:
            await record(
                db, job=job, node=node_name(), started_at=started_at, duration_ms=duration_ms, error=error
            )
            await db.commit()
        _failed = False
    except Exception as exc:  # noqa: BLE001 - melden mag nooit een taak breken
        # Eén keer loggen tot het weer lukt (bv. tijdens een update, vóór migratie 0081).
        if not _failed:
            log.warning("Reporting background task %s failed: %s", job, type(exc).__name__)
        _failed = True


@contextlib.asynccontextmanager
async def track(key: str) -> AsyncIterator[None]:
    """Eén ronde van een achtergrondtaak meten en melden. Een fout in de ronde gaat gewoon door naar de lus
    van de taak (die logt en het de volgende ronde opnieuw probeert)."""
    job = BY_KEY[key]
    started = datetime.now(UTC)
    t0 = time.monotonic()
    error: str | None = None
    cancelled = False
    try:
        yield
    except asyncio.CancelledError:
        cancelled = True
        raise
    except Exception as exc:
        error = type(exc).__name__
        raise
    finally:
        # Een ronde die niets deed omdat de plugin uit staat, telt niet (de taak sloeg ze over).
        if not cancelled and plugin_on(job):
            await _save(key, started, int((time.monotonic() - t0) * 1000), error)


# --------------------------------------------------------------------------- overzicht en doctor


def limit(period: float) -> timedelta:
    """Hoe lang een taak met deze periode mag zwijgen voor ze *al lang niet meer gelopen* is."""
    return timedelta(seconds=period * STALE_ROUNDS) + GRACE


def judge(
    period: float | None,
    on: bool,
    rows: Sequence[BackgroundRun],
    starts: dict[str, datetime],
    now: datetime,
) -> tuple[str, list[str]]:
    """(stand, nodes waar de taak vastzit). Stand: ``off`` (plugin of instelling uit), ``waiting`` (nog niet
    aan de beurt na het starten), ``ok``, ``late`` (al lang niet meer gelopen) of ``failing`` (mislukte
    :data:`FAILURES_WARN` keer na elkaar). ``starts``: de actieve nodes en wanneer ze startten."""
    if not on or period is None:
        return "off", []
    allowed = limit(period)
    up_since = min(starts.values(), default=None)
    newest = max(rows, key=lambda r: r.finished_at, default=None)
    if newest is None:
        return ("late" if up_since is not None and now - up_since > allowed else "waiting"), []
    # Een node die net (her)startte, krijgt eerst zijn eerste ronde.
    if now - max(newest.finished_at, up_since or newest.finished_at) > allowed:
        return "late", []
    stuck = [
        r.node
        for r in rows
        if r.node in starts and now - max(r.finished_at, starts[r.node]) > allowed and r is not newest
    ]
    if not newest.ok and newest.failures >= FAILURES_WARN:
        return "failing", stuck
    return "ok", stuck


async def _rows(db: AsyncSession) -> list[BackgroundRun] | None:
    """Alle rijen, of None als de tabel er nog niet is (migratie 0081)."""
    try:
        return list(await db.scalars(select(BackgroundRun).order_by(BackgroundRun.job, BackgroundRun.node)))
    except DBAPIError:
        await db.rollback()
        return None


async def overview(db: AsyncSession, settings: Settings, now: datetime | None = None) -> dict[str, Any]:
    """Voor Systeemstatus: per taak de stand en per node de laatste ronde."""
    from app.services import nodes

    now = now or datetime.now(UTC)
    rows = await _rows(db)
    st = await nodes.state(db, now)
    starts = {r.name: r.started_at for r in st.active}
    by_job: dict[str, list[BackgroundRun]] = {}
    for r in rows or []:
        by_job.setdefault(r.job, []).append(r)
    jobs = []
    for job in JOBS:
        period = job.period(settings)
        on = plugin_on(job, settings)
        mine = by_job.get(job.key, [])
        state, stuck = judge(period, on, mine, starts, now)
        jobs.append(
            {
                "key": job.key,
                "label": _(job.label),
                "plugin": job.plugin,
                "plugin_on": on,
                "period_seconds": period,
                "state": state,
                "runs": [
                    {
                        "node": r.node,
                        "active_node": r.node in starts,
                        "started_at": r.started_at,
                        "finished_at": r.finished_at,
                        "duration_ms": r.duration_ms,
                        "ok": r.ok,
                        "error": r.error,
                        "runs": r.runs,
                        "failures": r.failures,
                        "last_ok_at": r.last_ok_at,
                        "stuck": r.node in stuck,
                    }
                    for r in mine
                ],
            }
        )
    return {
        "here": nodes.node_name(),
        "table": rows is not None,
        "stale_rounds": STALE_ROUNDS,
        "grace_minutes": int(GRACE.total_seconds() // 60),
        "failures_warn": FAILURES_WARN,
        "jobs": jobs,
    }


def age(delta: timedelta) -> str:
    """``40 seconden``, ``12 minuten``, ``3 uur``, ``2 dagen``."""
    s = max(0, int(delta.total_seconds()))
    if s < 120:
        return _("{s} seconds", s=s)
    if s < 2 * 3600:
        return _("{value} minutes", value=s // 60)
    if s < 2 * 86400:
        return _("{value} hours", value=s // 3600)
    return _("{value} days", value=s // 86400)
