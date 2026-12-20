"""Auditketen elke dag nakijken (backlog 198).

**Keten controleren** op de pagina *Audit* rekent een keten na als iemand erop klikt. Deze taak
doet hetzelfde elke dag voor elke keten, zodat een regel die buiten VaultX om gewijzigd of gewist
werd (de databasetrigger moet daarvoor uit) ook opvalt als niemand kijkt:

- Elke node kijkt elk uur (de eerste keer 10 minuten na de start) of de laatste controle ouder is
  dan 24 uur. Eén node tegelijk: een transactieslot, en wie het niet krijgt, slaat over.
- De controle leest in één momentopname (REPEATABLE READ): een opruiming (bewaartermijn) of nieuwe
  regels tijdens het narekenen geven dus geen vals alarm.
- Lijkt een keten gebroken, dan rekent VaultX ze nog eens na onder het slot van die keten (zelfde
  slot als schrijven en opruimen) voor er iets gemeld wordt.
- Het resultaat staat per keten in ``audit_chain_checks``: ``doctor`` (controle ``audit``) en
  *Systeemstatus* lezen het daar. Nooit een FOUT: een gebroken keten is bewijs, geen reden om de
  node uit de VIP te halen.
- ntfy (plugin): één probleem per keten, prioriteit 4, en *Opgelost* zodra de keten weer klopt. De
  tekst noemt geen namen van organisaties (geen persoonsgegevens in meldingen).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.i18n import _
from app.models import AuditChainCheck, AuditCheckpoint, AuditLog
from app.repositories.audit import chain_key
from app.services import job_runs, ntfy
from app.services.audit import AuditService, VerifyResult, _chain_lock_key

log = logging.getLogger(__name__)

EVERY = timedelta(hours=24)
STALE = timedelta(hours=48)
FIRST_DELAY_SECONDS = 600
TICK_SECONDS = 3600
# Transactieslot voor de ronde, los van de ketensloten (die komen uit een SHA-256, dit niet).
ROUND_LOCK = 0x7661_756C_7478_0198  # "vaultx" + backlog 198


@dataclass(slots=True)
class ChainCheck:
    chain: str
    organization_id: UUID | None
    valid: bool
    checked: int
    broken_at_id: int | None = None
    reason: str | None = None

    @classmethod
    def of(cls, r: VerifyResult) -> ChainCheck:
        return cls(
            chain_key(r.organization_id),
            r.organization_id,
            r.valid,
            r.entries_checked,
            r.broken_at_id,
            r.reason,
        )


def _org(chain: str) -> UUID | None:
    return None if chain == "instance" else UUID(chain)


async def _chains(db: AsyncSession) -> list[UUID | None]:
    """Elke keten met regels, en elke keten die volledig opgeruimd is (enkel een checkpoint)."""
    with_rows = set(await db.scalars(select(AuditLog.organization_id).distinct()))
    pruned = {_org(c) for c in await db.scalars(select(AuditCheckpoint.chain))}
    return sorted(with_rows | pruned, key=lambda o: "" if o is None else str(o))


async def verify_all(db: AsyncSession) -> list[ChainCheck]:
    """Alle ketens narekenen in de lopende transactie (de aanroeper kiest de isolatie)."""
    audit = AuditService(db)
    return [ChainCheck.of(await audit.verify(org)) for org in await _chains(db)]


async def confirm(organization_id: UUID | None, sessionmaker: Callable[[], AsyncSession]) -> ChainCheck:
    """Een keten die gebroken lijkt, opnieuw narekenen onder haar eigen slot."""
    async with sessionmaker() as db:
        audit = AuditService(db)
        await audit.repo.lock_chain(_chain_lock_key(organization_id))
        result = await audit.verify(organization_id)
        await db.rollback()
    return ChainCheck.of(result)


async def run_check(
    sessionmaker: Callable[[], AsyncSession] | None = None,
    *,
    now: datetime | None = None,
    force: bool = False,
) -> list[ChainCheck] | None:
    """Eén ronde: None als het nog niet nodig is (of een andere node bezig is), anders het resultaat
    per keten, al bewaard."""
    make = sessionmaker or get_sessionmaker()
    now = now or datetime.now(UTC)
    async with make() as db:
        await db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        if not await db.scalar(select(func.pg_try_advisory_xact_lock(ROUND_LOCK))):
            return None
        last = await db.scalar(select(func.max(AuditChainCheck.checked_at)))
        if not force and last is not None and now - last < EVERY:
            return None
        results = await verify_all(db)
        results = [r if r.valid else await confirm(r.organization_id, make) for r in results]
        seen = {r.chain for r in results}
        rows = {row.chain: row for row in await db.scalars(select(AuditChainCheck))}
        for r in results:
            row = rows.get(r.chain)
            if row is None:
                row = AuditChainCheck(chain=r.chain)
                db.add(row)
            row.checked_at = now
            row.valid = r.valid
            row.checked = r.checked
            row.broken_at_id = r.broken_at_id
            row.reason = r.reason
        gone = [c for c in rows if c not in seen]
        if gone:
            await db.execute(delete(AuditChainCheck).where(AuditChainCheck.chain.in_(gone)))
        await db.commit()
    for r in results:
        if not r.valid:
            log.warning("Audit chain %s broken at entry #%s: %s", r.chain, r.broken_at_id, r.reason)
    return results


def _which(chain: str) -> str:
    return _("the instance chain") if chain == "instance" else _("the chain of an organization")


async def notify(settings: Settings, results: list[ChainCheck]) -> None:
    for r in results:
        key = f"audit-keten:{r.chain}"
        if r.valid:
            await ntfy.resolved(
                settings,
                key,
                _("Audit log: {value} is correct again.", value=_which(r.chain)),
                click="/audit",
            )
            continue
        await ntfy.problem(
            settings,
            key,
            _("Audit log: chain broken"),
            _(
                (
                    "In {value}, entry #{broken_at_id} is wrong ({reason}). Someone changed or deleted "
                    "entries outside VaultX, directly in the database. Keep a dump and review the audit "
                    "log (Verify chain)."
                ),
                value=_which(r.chain),
                broken_at_id=r.broken_at_id,
                reason=r.reason,
            ),
            priority=ntfy.DEGRADED,
            click="/audit",
        )


async def run_scheduler(settings: Settings) -> None:
    await asyncio.sleep(FIRST_DELAY_SECONDS)  # laat de app eerst opstarten
    while True:
        try:
            async with job_runs.track("audit-controle"):
                results = await run_check()
                if results is not None:
                    await notify(settings, results)
        except Exception as exc:  # noqa: BLE001 - de volgende ronde probeert het opnieuw
            log.warning("Audit chain check failed: %s", exc)
        await asyncio.sleep(TICK_SECONDS)


def start_scheduler(settings: Settings) -> asyncio.Task | None:
    return asyncio.create_task(run_scheduler(settings), name="audit-check")


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
