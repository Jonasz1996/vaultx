"""Bijlagen bij kluisitems voor de Bitwarden-apps (fase 9).

Zoals bij Bitwarden versleutelt de client alles: de inhoud (EncArrayBuffer), de
bestandsnaam en de bestandssleutel. VaultX bewaart de blob in PostgreSQL (net als
de bijlagen van notities), zodat back-ups en meerdere nodes niets extra nodig hebben.

Bijlagen bij een item van een gedeelde kluis horen bij de organisatie (organization_id), net als
het item; wie het item mag bewerken, mag er bijlagen aan toevoegen of verwijderen. Het quotum
geldt dan per organisatie.

Downloaden gebeurt zonder Authorization-header (de clients doen een kale fetch op
de URL), dus de URL bevat een kort geldig, ondertekend token.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from collections import defaultdict
from datetime import timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.core.security import derive_key
from app.models import VaultAttachment, VaultCipher
from app.services.audit import AuditService
from app.services.notes import check_enc_file, check_enc_name
from app.services.vault import VaultService
from app.services.vault_auth import VaultCaller
from app.services.vault_org_ciphers import OrgCipherService
from app.services.vault_push import PushType

# Geldigheid van een download-URL: kort in het antwoord op "geef me de bijlage",
# langer in de sync (de clients vallen daarop terug).
DOWNLOAD_SECONDS = 5 * 60
SYNC_DOWNLOAD_SECONDS = 60 * 60
# Een aangekondigde bijlage die nooit geüpload werd, ruimen we na zo lang op.
PENDING_HOURS = 1


class AttachmentLinks:
    def __init__(self, settings: Settings) -> None:
        self.base = settings.public_url
        self.key = derive_key(settings.secret_key.get_secret_value(), "vaultx/attachment-download/v1")

    def _sig(self, attachment_id: UUID, expires: int) -> str:
        return hmac.new(self.key, f"{attachment_id}:{expires}".encode(), hashlib.sha256).hexdigest()

    def url(self, a: VaultAttachment, seconds: int = DOWNLOAD_SECONDS) -> str:
        expires = int(time.time()) + seconds
        token = f"{expires}.{self._sig(a.id, expires)}"
        return f"{self.base}/api/ciphers/{a.cipher_id}/attachment/{a.id}/download?token={token}"

    def check(self, attachment_id: UUID, token: str) -> bool:
        expires_raw, _unused, sig = token.partition(".")
        if not expires_raw.isdigit() or int(expires_raw) < time.time():
            return False
        return hmac.compare_digest(sig, self._sig(attachment_id, int(expires_raw)))

    def upload_url(self, a: VaultAttachment) -> str:
        return f"{self.base}/api/ciphers/{a.cipher_id}/attachment/{a.id}"


class AttachmentService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.vault = VaultService(db)
        self.orgs = OrgCipherService(db)
        self.audit = AuditService(db)

    async def by_cipher(self, user_id: UUID, cipher_ids: list[UUID] | None = None) -> dict[UUID, list]:
        """Geüploade bijlagen per persoonlijk item (zonder inhoud)."""
        stmt = select(VaultAttachment).where(
            VaultAttachment.user_id == user_id, VaultAttachment.uploaded_at.is_not(None)
        )
        if cipher_ids is not None:
            stmt = stmt.where(VaultAttachment.cipher_id.in_(cipher_ids))
        return await self._grouped(stmt)

    async def by_org_cipher(self, ciphers: list[VaultCipher]) -> dict[UUID, list]:
        """Geüploade bijlagen per item van een gedeelde kluis (de rechten zijn al gecontroleerd)."""
        ids = [x.id for x in ciphers if x.organization_id is not None]
        if not ids:
            return {}
        stmt = select(VaultAttachment).where(
            VaultAttachment.cipher_id.in_(ids),
            VaultAttachment.organization_id.is_not(None),
            VaultAttachment.uploaded_at.is_not(None),
        )
        return await self._grouped(stmt)

    async def _grouped(self, stmt) -> dict[UUID, list]:
        out: dict[UUID, list] = defaultdict(list)
        for a in await self.db.scalars(stmt.order_by(VaultAttachment.created_at)):
            out[a.cipher_id].append(a)
        return out

    # --- persoonlijk of gedeeld ---------------------------------------------------------

    async def _cipher(self, c: VaultCaller, cipher_id: UUID, *, edit: bool) -> VaultCipher:
        found = await self.orgs.find(c, cipher_id)
        if found is None:
            return await self.vault.get_cipher(c, cipher_id)
        cipher, perm, _unused = found
        if edit:
            self.orgs._need_edit(perm)
        return cipher

    @staticmethod
    def _owner(c: VaultCaller, cipher: VaultCipher):
        if cipher.organization_id is not None:
            return VaultAttachment.organization_id == cipher.organization_id
        return VaultAttachment.user_id == c.account.user_id

    async def _touch(self, c: VaultCaller, cipher: VaultCipher):
        if cipher.organization_id is not None:
            return await self.orgs._lock_org(cipher.organization_id)
        return await self.vault._touch(c)

    async def _changed(self, c: VaultCaller, cipher: VaultCipher, action: str, now, **details) -> None:
        if cipher.organization_id is not None:
            await self.orgs._record(c, action, cipher, **details)
            await self.orgs._notify(cipher.organization_id, PushType.SYNC_CIPHER_UPDATE, cipher.id, now, c)
        else:
            await self.vault._record(c, action, "vault_item", cipher.id, **details)
            await self.vault.push(c, PushType.SYNC_CIPHER_UPDATE, cipher.id, now)

    async def _usage(self, c: VaultCaller, cipher: VaultCipher) -> int:
        total = await self.db.scalar(
            select(func.coalesce(func.sum(VaultAttachment.size), 0)).where(self._owner(c, cipher))
        )
        return int(total or 0)

    async def _owned(
        self, c: VaultCaller, cipher_id: UUID, attachment_id: UUID, *, edit: bool
    ) -> tuple[VaultAttachment, VaultCipher]:
        cipher = await self._cipher(c, cipher_id, edit=edit)
        a = await self.db.scalar(
            select(VaultAttachment).where(
                VaultAttachment.id == attachment_id,
                VaultAttachment.cipher_id == cipher.id,
                self._owner(c, cipher),
            )
        )
        if a is None:
            raise NotFoundError(_("Attachment not found"))
        return a, cipher

    # --- acties -------------------------------------------------------------------------

    async def create(
        self, c: VaultCaller, cipher_id: UUID, *, file_name: str, key: str | None, size: int
    ) -> tuple[VaultAttachment, VaultCipher]:
        check_enc_name(file_name)
        if key is not None:
            check_enc_name(key)
        max_bytes = self.settings.vault_attachment_max_mb * 1024 * 1024
        if size <= 0 or size > max_bytes:
            raise InvalidOperationError(
                _(
                    "Attachments may be at most {vault_attachment_max_mb} MB",
                    vault_attachment_max_mb=self.settings.vault_attachment_max_mb,
                )
            )
        cipher = await self._cipher(c, cipher_id, edit=True)
        now = await self._touch(c, cipher)  # lockt account of organisatie: quotum en revisie in één keer
        await self.db.execute(
            delete(VaultAttachment).where(
                self._owner(c, cipher),
                VaultAttachment.uploaded_at.is_(None),
                VaultAttachment.created_at < now - timedelta(hours=PENDING_HOURS),
            )
        )
        quota = self.settings.vault_attachment_storage_mb * 1024 * 1024
        if await self._usage(c, cipher) + size > quota:
            if cipher.organization_id is not None:
                raise InvalidOperationError(
                    _("The attachment storage of this shared vault is full; delete other attachments first")
                )
            raise InvalidOperationError(
                _("Your storage for attachments is full; delete other attachments first")
            )
        a = VaultAttachment(
            user_id=None if cipher.organization_id else c.account.user_id,
            organization_id=cipher.organization_id,
            cipher_id=cipher.id,
            file_name=file_name,
            key=key,
            size=size,
            created_at=now,
        )
        self.db.add(a)
        cipher.revision_date = now
        await self.db.flush()
        await self.db.commit()
        return a, cipher

    async def renew(
        self, c: VaultCaller, cipher_id: UUID, attachment_id: UUID
    ) -> tuple[VaultAttachment, VaultCipher]:
        a, cipher = await self._owned(c, cipher_id, attachment_id, edit=True)
        if a.uploaded_at is not None:
            raise InvalidOperationError(_("This attachment has already been uploaded"))
        return a, cipher

    async def upload(self, c: VaultCaller, cipher_id: UUID, attachment_id: UUID, data: bytes) -> None:
        a, cipher = await self._owned(c, cipher_id, attachment_id, edit=True)
        if a.uploaded_at is not None:
            raise InvalidOperationError(_("This attachment has already been uploaded"))
        check_enc_file(data)
        if len(data) != a.size:
            raise InvalidOperationError(_("The size of the file doesn't match what was announced"))
        now = await self._touch(c, cipher)
        a.data = data
        a.uploaded_at = now
        # De revisie van het item zelf bleef staan sinds het aankondigen (zoals bij Bitwarden): de
        # client bewaarde dat antwoord, en een bewerking of `bw move` meteen daarna is niet verouderd.
        await self._changed(c, cipher, "vault.attachment.upload", now, size=len(data))
        await self.db.commit()

    async def get(self, c: VaultCaller, cipher_id: UUID, attachment_id: UUID) -> VaultAttachment:
        a, _unused = await self._owned(c, cipher_id, attachment_id, edit=False)
        if a.uploaded_at is None:
            raise NotFoundError(_("Attachment not found"))
        return a

    async def delete(self, c: VaultCaller, cipher_id: UUID, attachment_id: UUID) -> VaultCipher:
        a, cipher = await self._owned(c, cipher_id, attachment_id, edit=True)
        now = await self._touch(c, cipher)
        cipher.revision_date = now
        await self.db.delete(a)
        await self._changed(c, cipher, "vault.attachment.delete", now)
        await self.db.commit()
        return cipher

    async def download(self, cipher_id: UUID, attachment_id: UUID, token: str) -> bytes:
        if not AttachmentLinks(self.settings).check(attachment_id, token):
            raise NotFoundError(_("Attachment not found or link expired"))
        a = await self.db.scalar(
            select(VaultAttachment)
            .options(undefer(VaultAttachment.data))
            .where(VaultAttachment.id == attachment_id, VaultAttachment.cipher_id == cipher_id)
        )
        if a is None or a.data is None:
            raise NotFoundError(_("Attachment not found or link expired"))
        return a.data


def attachment_json(a: VaultAttachment, links: AttachmentLinks, seconds: int = DOWNLOAD_SECONDS) -> dict:
    return {
        "id": str(a.id),
        "url": links.url(a, seconds),
        "fileName": a.file_name,
        "key": a.key,
        "size": str(a.size),
        "sizeName": size_name(a.size),
        "object": "attachment",
    }


def size_name(size: int) -> str:
    value = float(size)
    for unit in ("Bytes", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "Bytes" else f"{value:.2f} {unit}"
        value /= 1024
    return f"{size} Bytes"


__all__ = ["AttachmentLinks", "AttachmentService", "attachment_json"]
