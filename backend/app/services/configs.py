"""Configs-kluis (backlog 122): versleutelde configs, scripts, txt-bestanden en templates.

De browser versleutelt elk bestand (en elke lege map) met de user key van de kluis; deze service
bewaart enkel blobs, bewaakt revisies tegen elkaar overschrijven en houdt bij elke bewaring de
vorige versie bij (bestanden worden bewust bewaard, niet tijdens het typen). In de auditlog komen
aanmaken, importeren, prullenbak, terugzetten en verwijderen, en de export en import zoals de
browser ze meldt (enkel aantallen), nooit een pad of inhoud.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.i18n import _
from app.models import VaultAccount, VaultConfigFile, VaultConfigVersion
from app.repositories import VaultAccountRepository
from app.repositories.configs import VaultConfigFileRepository, VaultConfigVersionRepository
from app.schemas.configs import ConfigContent, ConfigCreate, ConfigTransferReport
from app.services.audit import AuditService
from app.services.principal import Principal

MAX_VERSIONS = 50


class StaleConfigError(ConflictError):
    """Een ander tabblad of toestel heeft het bestand intussen gewijzigd."""

    def __init__(self, current: VaultConfigFile) -> None:
        super().__init__(_("This file was changed elsewhere in the meantime"))
        self.current = current


class ConfigsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.accounts = VaultAccountRepository(db)
        self.files = VaultConfigFileRepository(db)
        self.versions = VaultConfigVersionRepository(db)
        self.audit = AuditService(db)

    async def _account(self, p: Principal) -> VaultAccount:
        account = await self.accounts.get(p.user.id)
        if account is None:
            raise NotFoundError(_("Activate your vault first on the My vault page"))
        return account

    async def _file(self, p: Principal, file_id: UUID, *, lock: bool = False) -> VaultConfigFile:
        f = await self.files.owned(p.user.id, file_id, lock=lock)
        if f is None:
            raise NotFoundError(_("File not found"))
        return f

    async def _record(self, p: Principal, action: str, file_id: UUID | None, **details) -> None:
        await self.audit.record(
            action, p.actor, target_type="vault_config_file", target_id=file_id, details=details
        )

    @staticmethod
    def _new(account: VaultAccount, data: ConfigCreate) -> VaultConfigFile:
        now = datetime.now(UTC)
        return VaultConfigFile(
            id=data.id,
            user_id=account.user_id,
            content=data.content,
            revision=1,
            created_at=now,
            updated_at=now,
        )

    async def _flush_new(self) -> None:
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError(_("A file with that id already exists")) from exc

    async def list(self, p: Principal) -> list[VaultConfigFile]:
        account = await self._account(p)
        return await self.files.for_user(account.user_id)

    async def usage(self, p: Principal) -> tuple[int, int]:
        account = await self._account(p)
        return await self.files.usage(account.user_id)

    async def create(self, p: Principal, data: ConfigCreate) -> VaultConfigFile:
        account = await self._account(p)
        f = self.files.add(self._new(account, data))
        await self._flush_new()
        await self._record(p, "vault.config.create", f.id)
        await self.db.commit()
        return f

    async def import_many(self, p: Principal, items: list[ConfigCreate]) -> list[VaultConfigFile]:
        account = await self._account(p)
        files = [self.files.add(self._new(account, i)) for i in items]
        await self._flush_new()
        await self._record(p, "vault.config.import", None, count=len(files))
        await self.db.commit()
        return files

    async def report(self, p: Principal, r: ConfigTransferReport) -> None:
        """Een export of een hele import, zoals de browser die meldt: enkel de aantallen."""
        await self._account(p)
        if r.event == "export":
            await self._record(
                p, "vault.config.export", None, count=r.files, scope="alles" if r.whole else "map"
            )
        else:
            await self._record(
                p,
                "vault.config.import.done",
                None,
                created=r.files,
                updated=r.updated,
                unchanged=r.unchanged,
                skipped=r.skipped,
            )
        await self.db.commit()

    async def update(
        self, p: Principal, file_id: UUID, data: ConfigContent, base_revision: int
    ) -> VaultConfigFile:
        f = await self._file(p, file_id, lock=True)
        if f.revision != base_revision:
            raise StaleConfigError(f)
        if f.content == data.content:
            return f
        self.versions.add(
            VaultConfigVersion(file_id=f.id, revision=f.revision, content=f.content, saved_at=f.updated_at)
        )
        await self.db.flush()
        await self.versions.prune(f.id, MAX_VERSIONS)
        f.content = data.content
        f.revision += 1
        f.updated_at = datetime.now(UTC)
        await self.db.commit()
        return f

    async def trash(self, p: Principal, file_id: UUID) -> VaultConfigFile:
        f = await self._file(p, file_id, lock=True)
        if f.deleted_at is None:
            f.deleted_at = datetime.now(UTC)
            f.revision += 1
            await self._record(p, "vault.config.trash", f.id)
            await self.db.commit()
        return f

    async def restore(self, p: Principal, file_id: UUID) -> VaultConfigFile:
        f = await self._file(p, file_id, lock=True)
        if f.deleted_at is not None:
            f.deleted_at = None
            f.revision += 1
            await self._record(p, "vault.config.restore", f.id)
            await self.db.commit()
        return f

    async def delete(self, p: Principal, file_id: UUID) -> None:
        f = await self._file(p, file_id, lock=True)
        await self._record(p, "vault.config.delete", f.id)
        await self.files.delete(f)
        await self.db.commit()

    async def history(self, p: Principal, file_id: UUID) -> list[VaultConfigVersion]:
        f = await self._file(p, file_id)
        return await self.versions.for_file(f.id)
