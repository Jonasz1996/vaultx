"""Prullenbak van de kluis automatisch legen (backlog 38).

Met ``VAULTX_VAULT_TRASH_DAYS`` (0 = uit, de standaard) verwijdert VaultX items die langer dan
zoveel dagen in de prullenbak liggen, zoals Bitwarden na 30 dagen doet. Bijlagen gaan mee weg.

Net als bij zelf definitief verwijderen bewaart VaultX eerst de versleutelde stand als versie
(``python -m app.cli item-history`` / ``item-restore``): niets verdwijnt stil. Per eigenaar (een
gebruiker of een gedeelde kluis) één transactie onder het slot van die kluis, met een auditregel
per item en een live melding naar de apps.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.i18n import N_, _
from app.models import VaultAccount, VaultCipher, VaultCipherVersion, VaultOrg, VaultOrgKey
from app.repositories import VaultAccountRepository, VaultCipherVersionRepository
from app.services import job_runs
from app.services.audit import AuditService
from app.services.principal import Actor
from app.services.vault import CIPHER_VERSIONS_KEPT, next_revision
from app.services.vault_push import PushType, publish

log = logging.getLogger(__name__)

MAX_PER_ROUND = 5000
LABEL = N_("trash (automatic)")


@dataclass(slots=True)
class TrashResult:
    personal: int = 0
    organization: int = 0
    owners: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.personal + self.organization


class VaultTrash:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditService(db)
        self.accounts = VaultAccountRepository(db)
        self.versions = VaultCipherVersionRepository(db)

    @staticmethod
    def cutoff(days: int, now: datetime | None = None) -> datetime:
        if days < 1:
            raise ValueError(_("At least 1 day"))
        return (now or datetime.now(UTC)) - timedelta(days=days)

    async def preview(self, days: int, now: datetime | None = None) -> dict[str, int]:
        """Hoeveel items er weg zouden gaan, per soort eigenaar."""
        cutoff = self.cutoff(days, now)
        rows = (
            await self.db.execute(
                select(VaultCipher.user_id, VaultCipher.organization_id).where(
                    VaultCipher.deleted_at.is_not(None), VaultCipher.deleted_at < cutoff
                )
            )
        ).all()
        return {
            "personal": sum(1 for u, _unused in rows if u is not None),
            "organization": sum(1 for u, o in rows if u is None and o is not None),
        }

    def _old(self, cutoff: datetime):
        return select(VaultCipher).where(VaultCipher.deleted_at.is_not(None), VaultCipher.deleted_at < cutoff)

    async def _keep(self, cipher: VaultCipher, now: datetime) -> None:
        self.versions.add(
            VaultCipherVersion(
                cipher_id=cipher.id,
                user_id=cipher.user_id,
                organization_id=cipher.organization_id,
                type=cipher.type,
                data=cipher.data,
                folder_id=cipher.folder_id if cipher.user_id else None,
                favorite=cipher.favorite if cipher.user_id else False,
                revision_date=cipher.revision_date,
                deleted_at=cipher.deleted_at,
                archived_at=cipher.archived_at,
                replaced_at=now,
                reason="trash_purge",
                replaced_by=_(LABEL),
            )
        )
        await self.db.flush()
        await self.versions.prune(cipher.id, CIPHER_VERSIONS_KEPT)

    async def _remove(self, cipher: VaultCipher, actor: Actor, now: datetime, days: int) -> None:
        await self._keep(cipher, now)
        await self.audit.record(
            "vault.item.purge",
            actor,
            target_type="vault_item",
            target_id=cipher.id,
            details={
                "owner": str(cipher.user_id or cipher.organization_id),
                "organization": cipher.organization_id is not None,
                "in_trash_since": cipher.deleted_at.isoformat() if cipher.deleted_at else None,
                "days": days,
            },
        )
        await self.db.delete(cipher)

    async def _purge_user(self, user_id: UUID, cutoff: datetime, actor: Actor, days: int, limit: int) -> int:
        account = await self.accounts.lock(user_id)
        if account is None:
            return 0
        ciphers = list(
            await self.db.scalars(
                self._old(cutoff)
                .where(VaultCipher.user_id == user_id)
                .order_by(VaultCipher.deleted_at)
                .limit(limit)
            )
        )
        if not ciphers:
            return 0
        now = next_revision(account.revision_date)
        account.revision_date = now
        for cipher in ciphers:
            await self._remove(cipher, actor, now, days)
            await publish(self.db, user_id, PushType.SYNC_LOGIN_DELETE, item_id=cipher.id, revision=now)
        return len(ciphers)

    async def _purge_org(self, org_id: UUID, cutoff: datetime, actor: Actor, days: int, limit: int) -> int:
        org = await self.db.scalar(
            select(VaultOrg).where(VaultOrg.organization_id == org_id).with_for_update()
        )
        ciphers = list(
            await self.db.scalars(
                self._old(cutoff)
                .where(VaultCipher.organization_id == org_id, VaultCipher.user_id.is_(None))
                .order_by(VaultCipher.deleted_at)
                .limit(limit)
            )
        )
        if not ciphers:
            return 0
        now = next_revision(org.revision_date if org else None)
        if org is not None:
            org.revision_date = now
        members = list(
            await self.db.scalars(select(VaultOrgKey.user_id).where(VaultOrgKey.organization_id == org_id))
        )
        if members:
            await self.db.execute(
                update(VaultAccount)
                .where(VaultAccount.user_id.in_(members), VaultAccount.revision_date < now)
                .values(revision_date=now)
            )
        for cipher in ciphers:
            await self._remove(cipher, actor, now, days)
            for uid in members:
                await publish(self.db, uid, PushType.SYNC_LOGIN_DELETE, item_id=cipher.id, revision=now)
        return len(ciphers)

    async def purge(
        self, days: int, actor: Actor, now: datetime | None = None, limit: int = MAX_PER_ROUND
    ) -> TrashResult:
        """Alles wat te lang in de prullenbak ligt; elke eigenaar in een eigen transactie."""
        cutoff = self.cutoff(days, now)
        result = TrashResult()
        users = list(
            await self.db.scalars(
                select(VaultCipher.user_id)
                .where(VaultCipher.deleted_at.is_not(None), VaultCipher.deleted_at < cutoff)
                .where(VaultCipher.user_id.is_not(None))
                .distinct()
            )
        )
        orgs = list(
            await self.db.scalars(
                select(VaultCipher.organization_id)
                .where(VaultCipher.deleted_at.is_not(None), VaultCipher.deleted_at < cutoff)
                .where(VaultCipher.user_id.is_(None), VaultCipher.organization_id.is_not(None))
                .distinct()
            )
        )
        await self.db.rollback()
        for uid in users:
            if result.total >= limit:
                break
            n = await self._purge_user(uid, cutoff, actor, days, limit - result.total)
            await self.db.commit()
            if n:
                result.personal += n
                result.owners.append(str(uid))
        for oid in orgs:
            if result.total >= limit:
                break
            n = await self._purge_org(oid, cutoff, actor, days, limit - result.total)
            await self.db.commit()
            if n:
                result.organization += n
                result.owners.append(str(oid))
        if result.total:
            log.info("Trash: %d items permanently deleted", result.total)
        return result


async def purge_round(settings: Settings) -> TrashResult:
    if settings.vault_trash_days <= 0:
        return TrashResult()
    async with get_sessionmaker()() as db:
        return await VaultTrash(db).purge(settings.vault_trash_days, Actor.system("vault-trash"))


async def run_trash(settings: Settings) -> None:
    await asyncio.sleep(180)  # laat de app eerst opstarten
    while True:
        try:
            async with job_runs.track("prullenbak"):
                await purge_round(settings)
        except Exception:
            log.exception("Emptying the trash: round failed")
        await asyncio.sleep(6 * 3600)


def start_trash(settings: Settings) -> asyncio.Task | None:
    if settings.vault_trash_days <= 0:
        return None
    return asyncio.create_task(run_trash(settings), name="vault-trash")


async def stop_trash(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
