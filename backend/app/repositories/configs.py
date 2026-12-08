from uuid import UUID

from sqlalchemy import delete, func, select

from app.models import VaultConfigFile, VaultConfigVersion
from app.repositories.base import Repository


class VaultConfigFileRepository(Repository[VaultConfigFile]):
    model = VaultConfigFile

    async def for_user(self, user_id: UUID) -> list[VaultConfigFile]:
        rows = await self.db.scalars(
            select(VaultConfigFile)
            .where(VaultConfigFile.user_id == user_id)
            .order_by(VaultConfigFile.created_at)
        )
        return list(rows)

    async def owned(self, user_id: UUID, file_id: UUID, *, lock: bool = False) -> VaultConfigFile | None:
        stmt = select(VaultConfigFile).where(
            VaultConfigFile.id == file_id, VaultConfigFile.user_id == user_id
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return await self.db.scalar(stmt)

    async def usage(self, user_id: UUID) -> tuple[int, int]:
        """(aantal bestanden en mappen, totale grootte van de versleutelde inhoud in tekens)."""
        row = (
            await self.db.execute(
                select(func.count(), func.coalesce(func.sum(func.length(VaultConfigFile.content)), 0)).where(
                    VaultConfigFile.user_id == user_id
                )
            )
        ).one()
        return int(row[0]), int(row[1])


class VaultConfigVersionRepository(Repository[VaultConfigVersion]):
    model = VaultConfigVersion

    async def for_file(self, file_id: UUID) -> list[VaultConfigVersion]:
        rows = await self.db.scalars(
            select(VaultConfigVersion)
            .where(VaultConfigVersion.file_id == file_id)
            .order_by(VaultConfigVersion.revision.desc())
        )
        return list(rows)

    async def prune(self, file_id: UUID, keep: int) -> None:
        """Houdt enkel de `keep` recentste versies over."""
        keep_ids = (
            select(VaultConfigVersion.id)
            .where(VaultConfigVersion.file_id == file_id)
            .order_by(VaultConfigVersion.revision.desc())
            .limit(keep)
        )
        await self.db.execute(
            delete(VaultConfigVersion).where(
                VaultConfigVersion.file_id == file_id, VaultConfigVersion.id.not_in(keep_ids)
            )
        )
