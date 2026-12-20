"""Draaien alle nodes dezelfde code? (backlog 141)

Elke VaultX-service meldt zich bij het opstarten en daarna om de :data:`HEARTBEAT` seconden in de
tabel ``vaultx_nodes``: hostnaam, commit (:func:`app.core.build.commit`), versie, wanneer gestart en
laatst gezien. Een node die :data:`ACTIVE` lang niets meldde, telt niet meer mee (gestopt of
verwijderd); na :data:`FORGET` verdwijnt zijn rij.

``doctor`` (controle ``nodes``) en het dashboard tonen zo een node die na een ClusterForge-update
nog andere code draait, of een service die na een update niet herstartte (de code op schijf is
nieuwer dan wat de service meldt). Melden mag nooit iets breken: zonder tabel (migratie 0057 nog
niet gedraaid) of zonder database probeert de node het de volgende ronde opnieuw.

Bij elke melding meet de node ook zijn klok tegenover die van de database (backlog 254,
:func:`measure_offset`); ``doctor`` (controle ``klok``) zegt het als een node meer dan
:data:`CLOCK_WARN_MS` afwijkt.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core.build import commit
from app.core.i18n import _
from app.models import VaultxNode

log = logging.getLogger(__name__)

HEARTBEAT = 300
"""Seconden tussen twee meldingen van een node."""
ACTIVE = timedelta(minutes=15)
"""Zo lang na de laatste melding telt een node nog mee (drie gemiste rondes)."""
FORGET = timedelta(days=7)
"""Daarna verdwijnt de rij van een node die zich niet meer meldt."""
CLOCK_WARN_MS = 5_000
"""Backlog 254: vanaf zoveel afwijking van de klok van de database zeggen doctor en het dashboard *Let op*."""
CLOCK_BREAKS_MS = 30_000
"""Vanaf hier mislukken codes van tweestapsverificatie (een stap van 30 s) en aanmeldingen van de
Bitwarden-apps op die node."""
_INT_MAX = 2**31 - 1


def node_name() -> str:
    return socket.gethostname()[:128] or _("unknown")


def short(sha: str | None) -> str:
    return sha[:7] if sha else _("unknown")


async def measure_offset(db: AsyncSession) -> int:
    """Hoeveel milliseconden loopt de klok van deze node voor (+) of achter (-) op die van de database?

    ``clock_timestamp()`` is de echte tijd op de databaseserver (``now()`` is het begin van de
    transactie). Het midden van voor en na de vraag neemt de heen-en-terugtijd weg, op de helft ervan
    na: op een LAN een paar milliseconden."""
    before = time.time()
    db_now = await db.scalar(select(func.clock_timestamp()))
    after = time.time()
    if db_now is None:  # pragma: no cover - PostgreSQL geeft altijd een tijd
        raise RuntimeError(_("clock_timestamp() returned nothing"))
    offset = round(((before + after) / 2 - db_now.timestamp()) * 1000)
    return max(-_INT_MAX, min(_INT_MAX, offset))


def format_offset(ms: int) -> str:
    """``+7,2 s`` of ``-0,3 s``, met een komma zoals in het Nederlands."""
    return f"{ms / 1000:+.1f} s".replace(".", ",")


async def beat(
    db: AsyncSession,
    *,
    started_at: datetime,
    name: str | None = None,
    sha: str | None = None,
    version: str = __version__,
    now: datetime | None = None,
    offset_ms: int | None = None,
) -> None:
    """Deze node melden (of bijwerken), met de klok tegenover de database (``offset_ms``, anders
    gemeten), en nodes die al :data:`FORGET` zweeg, vergeten."""
    now = now or datetime.now(UTC)
    values = {
        "name": name or node_name(),
        "commit_sha": sha if sha is not None else commit(),
        "version": version[:32],
        "started_at": started_at,
        "last_seen_at": now,
        "clock_offset_ms": offset_ms if offset_ms is not None else await measure_offset(db),
    }
    stmt = insert(VaultxNode).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[VaultxNode.name],
            set_={
                k: stmt.excluded[k]
                for k in ("commit_sha", "version", "started_at", "last_seen_at", "clock_offset_ms")
            },
        )
    )
    await db.execute(delete(VaultxNode).where(VaultxNode.last_seen_at < now - FORGET))


@dataclass(slots=True)
class NodeState:
    """Wat doctor en het dashboard over de nodes zeggen."""

    active: list[VaultxNode]
    stale: list[VaultxNode]
    commits: dict[str | None, list[str]]
    """Commit -> namen van de actieve nodes die hem draaien."""

    @property
    def mixed(self) -> bool:
        return len(self.commits) > 1

    def clock_off(self) -> list[VaultxNode]:
        """Actieve nodes waarvan de klok bij hun laatste melding :data:`CLOCK_WARN_MS` of meer afweek."""
        return [
            r
            for r in self.active
            if r.clock_offset_ms is not None and abs(r.clock_offset_ms) >= CLOCK_WARN_MS
        ]

    def describe(self) -> str:
        """``vaultx-1 en vaultx-2: abc1234; vaultx-3: def5678``, de grootste groep eerst."""
        groups = sorted(self.commits.items(), key=lambda kv: (-len(kv[1]), short(kv[0])))
        return "; ".join(f"{' en '.join(names)}: {short(sha)}" for sha, names in groups)


async def state(db: AsyncSession, now: datetime | None = None) -> NodeState:
    now = now or datetime.now(UTC)
    rows = list((await db.scalars(select(VaultxNode).order_by(VaultxNode.name))).all())
    active = [r for r in rows if r.last_seen_at >= now - ACTIVE]
    commits: dict[str | None, list[str]] = {}
    for r in active:
        commits.setdefault(r.commit_sha, []).append(r.name)
    return NodeState(active=active, stale=[r for r in rows if r not in active], commits=commits)


async def observe_release() -> None:
    """Nieuw in deze versie (backlog 183, plugin systeemstatus): PR's die VaultX nog niet kende,
    in een eigen transactie zodat het melden van de node er nooit onder lijdt."""
    from app import plugins
    from app.core.db import get_sessionmaker
    from app.services import releases

    if not plugins.is_enabled("systeemstatus"):
        return
    async with get_sessionmaker()() as db:
        await releases.observe(db)
        await db.commit()


async def run_heartbeat() -> None:
    from app.core.db import get_sessionmaker

    started = datetime.now(UTC)
    failed = False
    release_failed = False
    while True:
        try:
            async with get_sessionmaker()() as db:
                await beat(db, started_at=started)
                await db.commit()
            failed = False
        except Exception as exc:  # noqa: BLE001
            # Eén keer loggen tot het weer lukt (bv. tijdens een update, vóór migratie 0057).
            if not failed:
                log.warning("Reporting node failed: %s", type(exc).__name__)
            failed = True
        try:
            await observe_release()
            release_failed = False
        except Exception as exc:  # noqa: BLE001
            # Zoals hierboven, bv. vóór migratie 0061.
            if not release_failed:
                log.warning("Keeping track of what's new in this version failed: %s", type(exc).__name__)
            release_failed = True
        await asyncio.sleep(HEARTBEAT)


def start_heartbeat() -> asyncio.Task:
    return asyncio.create_task(run_heartbeat(), name="nodes")


async def stop_heartbeat(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
