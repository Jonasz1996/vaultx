"""Bewaartermijn van de auditlog (backlog 32).

Met ``VAULTX_AUDIT_RETENTION_DAYS`` (0 = alles bewaren, anders minstens 90) ruimt VaultX elke nacht
regels op die ouder zijn. Per keten:

1. onder het slot van die keten (zelfde slot als nieuwe regels schrijven);
2. eerst het stuk dat weg mag controleren: is de keten daar gebroken, dan wordt er niets
   verwijderd (anders zou opruimen het bewijs van een wijziging wissen);
3. de regels verwijderen (de databasetrigger laat dat enkel toe met ``vaultx.audit_prune`` en voor
   regels van meer dan 90 dagen oud);
4. de hash van de laatst verwijderde regel bewaren als checkpoint: de controle van de keten
   begint voortaan daar, dus elke wijziging in wat overblijft blijft zichtbaar;
5. een regel ``audit.prune`` in de instantieketen met wat er weg is.

Meerdere nodes: het ketenslot zorgt dat er maar één tegelijk opruimt; de tweede vindt niets meer.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AUDIT_MIN_RETENTION_DAYS, Settings
from app.core.db import get_sessionmaker
from app.core.i18n import _
from app.models import AuditCheckpoint, AuditLog
from app.repositories.audit import _same_chain, chain_key
from app.services import job_runs
from app.services.audit import AuditService, _chain_lock_key
from app.services.principal import Actor

log = logging.getLogger(__name__)


@dataclass(slots=True)
class PruneResult:
    chain: str
    deleted: int
    until_id: int | None = None
    refused: str | None = None


class AuditRetention:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditService(db)

    async def chains(self) -> list[UUID | None]:
        rows = await self.db.scalars(select(AuditLog.organization_id).distinct())
        return list(rows)

    async def preview(self, days: int, now: datetime | None = None) -> dict[str, int]:
        cutoff = self._cutoff(days, now)
        rows = await self.db.execute(
            select(AuditLog.organization_id, func.count())
            .where(AuditLog.occurred_at < cutoff)
            .group_by(AuditLog.organization_id)
        )
        return {chain_key(org): n for org, n in rows.all()}

    @staticmethod
    def _cutoff(days: int, now: datetime | None) -> datetime:
        if days < AUDIT_MIN_RETENTION_DAYS:
            raise ValueError(
                _(
                    "Retention period must be at least {AUDIT_MIN_RETENTION_DAYS} days",
                    AUDIT_MIN_RETENTION_DAYS=AUDIT_MIN_RETENTION_DAYS,
                )
            )
        return (now or datetime.now(UTC)) - timedelta(days=days)

    async def prune_chain(self, organization_id: UUID | None, cutoff: datetime) -> PruneResult:
        key = chain_key(organization_id)
        await self.audit.repo.lock_chain(_chain_lock_key(organization_id))
        until_id = await self.db.scalar(
            select(func.max(AuditLog.id)).where(_same_chain(organization_id), AuditLog.occurred_at < cutoff)
        )
        if until_id is None:
            return PruneResult(key, 0)
        check = await self.audit.verify(organization_id, until_id=until_id)
        if not check.valid:
            return PruneResult(
                key, 0, until_id, _("chain broken at entry #{broken_at_id}", broken_at_id=check.broken_at_id)
            )
        last_hash = await self.db.scalar(select(AuditLog.hash).where(AuditLog.id == until_id))
        await self.db.execute(text("SET LOCAL vaultx.audit_prune = 'on'"))
        res = await self.db.execute(
            delete(AuditLog).where(_same_chain(organization_id), AuditLog.id <= until_id)
        )
        await self.db.execute(text("SET LOCAL vaultx.audit_prune = 'off'"))
        deleted = res.rowcount or 0
        now = datetime.now(UTC)
        cp = await self.db.get(AuditCheckpoint, key)
        if cp is None:
            cp = AuditCheckpoint(chain=key, pruned_count=0)
            self.db.add(cp)
        cp.last_id = until_id
        cp.last_hash = last_hash
        cp.pruned_count = (cp.pruned_count or 0) + deleted
        cp.pruned_before = cutoff
        cp.updated_at = now
        await self.db.flush()
        return PruneResult(key, deleted, until_id)

    async def prune(self, days: int, actor: Actor, now: datetime | None = None) -> list[PruneResult]:
        """Alle ketens opruimen, elke keten in een eigen transactie."""
        cutoff = self._cutoff(days, now)
        results: list[PruneResult] = []
        for org in await self.chains():
            result = await self.prune_chain(org, cutoff)
            await self.db.commit()
            if result.deleted or result.refused:
                results.append(result)
        for r in results:
            details = {"chain": r.chain, "deleted": r.deleted, "until_id": r.until_id, "days": days}
            if r.refused:
                details["refused"] = r.refused
                log.warning("Audit cleanup refused for chain %s: %s", r.chain, r.refused)
            await self.audit.record(
                "audit.prune",
                actor,
                outcome="failure" if r.refused else "success",
                target_type="audit_chain",
                target_id=r.chain,
                details=details,
            )
        await self.db.commit()
        return results


async def prune_round(settings: Settings) -> list[PruneResult]:
    if settings.audit_retention_days <= 0:
        return []
    async with get_sessionmaker()() as db:
        return await AuditRetention(db).prune(settings.audit_retention_days, Actor.system("audit-retention"))


async def run_retention(settings: Settings) -> None:
    await asyncio.sleep(120)  # laat de app eerst opstarten
    while True:
        try:
            async with job_runs.track("audit-opruimen"):
                await prune_round(settings)
        except Exception:
            log.exception("Audit cleanup: round failed")
        await asyncio.sleep(6 * 3600)


def start_retention(settings: Settings) -> asyncio.Task | None:
    if settings.audit_retention_days <= 0:
        return None
    return asyncio.create_task(run_retention(settings), name="audit-retention")


async def stop_retention(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
