"""VaultX-profiel: versleutelde bladwijzers en instellingen van de browser (plugin vaultx-profiel).

VaultX is de bron: elke browser met VaultX Invuller leest de laatste versie, voegt zijn eigen
wijzigingen samen (drieweg, in de extensie) en schrijft een nieuwe versie met het revisienummer
waarop hij verder bouwde. Schreef een andere browser intussen al een nieuwere versie, dan geeft
VaultX 409 en begint de extensie opnieuw vanaf die versie. Zo raakt geen wijziging verloren.

De server ziet nooit de inhoud: ``data`` is een EncString (type 2) met de user key van de kluis.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.models import BrowserProfileVersion

SECTIONS = ("bladwijzers", "instellingen")
ENC_RE = re.compile(r"^2\.[A-Za-z0-9+/=]+\|[A-Za-z0-9+/=]+\|[A-Za-z0-9+/=]+$")


def _check_section(section: str) -> None:
    if section not in SECTIONS:
        raise NotFoundError(_("Unknown part of the profile: {section}", section=section))


def _out(v: BrowserProfileVersion, with_data: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "section": v.section,
        "revision": v.revision,
        "size": v.size,
        "device": v.device_name,
        "updated_at": v.created_at.isoformat() if v.created_at else None,
    }
    if with_data:
        out["data"] = v.data
    return out


class BrowserProfileService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    async def _latest(self, user_id: UUID, section: str) -> BrowserProfileVersion | None:
        return await self.db.scalar(
            select(BrowserProfileVersion)
            .where(BrowserProfileVersion.user_id == user_id, BrowserProfileVersion.section == section)
            .order_by(BrowserProfileVersion.revision.desc())
            .limit(1)
        )

    async def current(self, user_id: UUID) -> dict[str, Any]:
        """De laatste versie van elk onderdeel (met de versleutelde inhoud)."""
        sections = []
        for section in SECTIONS:
            v = await self._latest(user_id, section)
            if v is not None:
                sections.append(_out(v, with_data=True))
        return {"sections": sections, "max_bytes": self.settings.profile_max_kb * 1024}

    async def versions(self, user_id: UUID, section: str) -> list[dict[str, Any]]:
        _check_section(section)
        rows = await self.db.scalars(
            select(BrowserProfileVersion)
            .where(BrowserProfileVersion.user_id == user_id, BrowserProfileVersion.section == section)
            .order_by(BrowserProfileVersion.revision.desc())
        )
        return [_out(v, with_data=False) for v in rows]

    async def version(self, user_id: UUID, section: str, revision: int) -> dict[str, Any]:
        _check_section(section)
        v = await self.db.scalar(
            select(BrowserProfileVersion).where(
                BrowserProfileVersion.user_id == user_id,
                BrowserProfileVersion.section == section,
                BrowserProfileVersion.revision == revision,
            )
        )
        if v is None:
            raise NotFoundError(_("That version doesn't exist (any more)"))
        return _out(v, with_data=True)

    async def save(
        self,
        user_id: UUID,
        section: str,
        data: str,
        base_revision: int,
        device_id: UUID | None,
        device_name: str | None,
    ) -> dict[str, Any]:
        """Een nieuwe versie bewaren. 409 als base_revision niet de laatste is."""
        _check_section(section)
        if not ENC_RE.match(data):
            raise InvalidOperationError(_("The content must be encrypted (EncString type 2)"))
        size = len(data.encode())
        limit = self.settings.profile_max_kb * 1024
        if size > limit:
            raise InvalidOperationError(
                _(
                    "The profile is too big ({value} KB, max {profile_max_kb} KB)",
                    value=size // 1024,
                    profile_max_kb=self.settings.profile_max_kb,
                )
            )
        latest = await self._latest(user_id, section)
        current = latest.revision if latest else 0
        if base_revision != current:
            raise ConflictError(
                _("There's already a newer version ({current}); fetch that first", current=current)
            )
        v = BrowserProfileVersion(
            user_id=user_id,
            section=section,
            revision=current + 1,
            data=data,
            size=size,
            device_id=device_id,
            device_name=(device_name or None) and device_name[:255],
        )
        self.db.add(v)
        try:
            await self.db.flush()
        except IntegrityError as exc:  # twee browsers tegelijk op dezelfde revisie
            await self.db.rollback()
            raise ConflictError(_("A newer version was just saved; fetch that first")) from exc
        await self._prune(user_id, section, v.revision)
        await self.db.commit()
        await self.db.refresh(v)
        return _out(v, with_data=False)

    async def _prune(self, user_id: UUID, section: str, newest: int) -> None:
        keep_from = newest - self.settings.profile_keep + 1
        await self.db.execute(
            delete(BrowserProfileVersion).where(
                BrowserProfileVersion.user_id == user_id,
                BrowserProfileVersion.section == section,
                BrowserProfileVersion.revision < keep_from,
            )
        )

    async def stats(self, user_id: UUID) -> dict[str, Any]:
        rows = (
            await self.db.execute(
                select(BrowserProfileVersion.section, func.max(BrowserProfileVersion.revision))
                .where(BrowserProfileVersion.user_id == user_id)
                .group_by(BrowserProfileVersion.section)
            )
        ).all()
        return {section: rev for section, rev in rows}
