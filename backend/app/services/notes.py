"""Notities in de persoonlijke kluis (fase 7).

De browser versleutelt elke notitie met de user key van de kluis; deze service
bewaart enkel blobs, bewaakt revisies tegen elkaar overschrijven en houdt een
beperkte versiegeschiedenis bij. Bewerken wordt niet in de auditlog gezet (de
editor bewaart automatisch, dat zou de log overspoelen); aanmaken, prullenbak,
terugzetten, verwijderen en importeren wel.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.models import VaultAccount, VaultNote, VaultNoteFile, VaultNoteTombstone, VaultNoteVersion
from app.repositories import (
    VaultAccountRepository,
    VaultNoteFileRepository,
    VaultNoteRepository,
    VaultNoteVersionRepository,
)
from app.schemas.notes import NoteContent, NoteCreate, NoteTransferReport
from app.schemas.vault import ENC_STRING_TYPE2
from app.services.audit import AuditService
from app.services.principal import Principal

# Een nieuwe versie in de geschiedenis hoogstens om de zoveel tijd (de editor bewaart
# tijdens het typen elke seconde), en niet meer dan zoveel versies per notitie.
VERSION_INTERVAL = timedelta(minutes=10)
MAX_VERSIONS = 50

# Backlog 223: zo lang onthoudt VaultX welke notities definitief weg zijn (de trigger van migratie 0070
# ruimt oudere op); wie langer niet vroeg, krijgt de hele lijst. De overlap vangt een wijziging op die
# net vóór de vorige vraag begon maar pas daarna vastlag: die komt dan nog eens mee (de client
# vergelijkt revisies, dus dubbel kan geen kwaad).
TOMBSTONE_DAYS = 90
CHANGES_OVERLAP = timedelta(minutes=5)


@dataclass(slots=True)
class NoteChanges:
    notes: list[VaultNote]
    deleted: list[UUID]
    cursor: datetime
    full: bool


# EncArrayBuffer: type (1) + IV (16) + MAC (32) + minstens één AES-blok.
ENC_FILE_HEADER = 1 + 16 + 32
MAX_FILE_NAME = 2048


def check_enc_file(data: bytes) -> None:
    """Weigert alles wat geen EncArrayBuffer van type 2 is (dus ook onversleutelde bestanden)."""
    if len(data) < ENC_FILE_HEADER + 16 or data[0] != 2 or (len(data) - ENC_FILE_HEADER) % 16:
        raise InvalidOperationError(_("Expected an encrypted file (EncArrayBuffer type 2)"))


def check_enc_name(name: str) -> None:
    if len(name) > MAX_FILE_NAME or not ENC_STRING_TYPE2.match(name):
        raise InvalidOperationError(_("Expected an encrypted file name (EncString type 2)"))


class StaleNoteError(ConflictError):
    """Iemand anders (een ander tabblad of toestel) heeft de notitie intussen gewijzigd."""

    def __init__(self, current: VaultNote) -> None:
        super().__init__(_("This note was changed elsewhere in the meantime"))
        self.current = current


class NotesService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.accounts = VaultAccountRepository(db)
        self.notes = VaultNoteRepository(db)
        self.versions = VaultNoteVersionRepository(db)
        self.files = VaultNoteFileRepository(db)
        self.audit = AuditService(db)

    async def _account(self, p: Principal) -> VaultAccount:
        account = await self.accounts.get(p.user.id)
        if account is None:
            raise NotFoundError(_("Activate your vault first on the My vault page"))
        return account

    async def _note(self, p: Principal, note_id: UUID, *, lock: bool = False) -> VaultNote:
        note = await self.notes.owned(p.user.id, note_id, lock=lock)
        if note is None:
            raise NotFoundError(_("Note not found"))
        return note

    async def _record(self, p: Principal, action: str, note_id: UUID | None, **details) -> None:
        await self.audit.record(action, p.actor, target_type="vault_note", target_id=note_id, details=details)

    @staticmethod
    def _new(account: VaultAccount, content: str, note_id: UUID | None = None) -> VaultNote:
        now = datetime.now(UTC)
        note = VaultNote(user_id=account.user_id, content=content, revision=1, created_at=now, updated_at=now)
        if note_id is not None:
            note.id = note_id
        return note

    async def _flush_new(self) -> None:
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError(_("A note with that id already exists")) from exc

    async def list(self, p: Principal) -> list[VaultNote]:
        account = await self._account(p)
        return await self.notes.for_user(account.user_id)

    async def list_tag(self, p: Principal) -> str:
        """ETag van de lijst (backlog 223), zonder de inhoud te lezen: het aantal notities, de laatste
        wijziging en de som van de revisies. Elke wijziging (ook prullenbak, terugzetten en een
        sleutelrotatie) zet changed_at; een verwijdering verandert het aantal."""
        account = await self._account(p)
        count, latest, revisions = (
            await self.db.execute(
                select(
                    func.count(),
                    func.max(VaultNote.changed_at),
                    func.coalesce(func.sum(VaultNote.revision), 0),
                ).where(VaultNote.user_id == account.user_id)
            )
        ).one()
        stamp = int(latest.timestamp() * 1_000_000) if latest else 0
        return f'W/"notes-{count}-{stamp}-{revisions}"'

    async def changes(self, p: Principal, since: datetime | None) -> NoteChanges:
        """Wat veranderde sinds ``since`` (de ``cursor`` van de vorige keer), met de ids van wat
        definitief weg is. Zonder ``since``, of als die ouder is dan wat VaultX onthoudt (of in de
        toekomst ligt), de hele lijst met ``full``. De cursor is de klok van de database, net als
        changed_at: de klokken van de nodes doen er niet toe."""
        account = await self._account(p)
        now = await self.db.scalar(select(func.now()))
        assert now is not None
        oldest = now - timedelta(days=TOMBSTONE_DAYS) + CHANGES_OVERLAP
        if since is None or since < oldest or since > now + CHANGES_OVERLAP:
            return NoteChanges(await self.notes.for_user(account.user_id), [], now, True)
        start = since - CHANGES_OVERLAP
        notes = await self.db.scalars(
            select(VaultNote)
            .where(VaultNote.user_id == account.user_id, VaultNote.changed_at > start)
            .order_by(VaultNote.changed_at)
        )
        # Een id dat (met hetzelfde id) opnieuw aangemaakt werd, is niet weg.
        live = exists().where(VaultNote.id == VaultNoteTombstone.note_id)
        deleted = await self.db.scalars(
            select(VaultNoteTombstone.note_id)
            .where(
                VaultNoteTombstone.user_id == account.user_id, VaultNoteTombstone.deleted_at > start, ~live
            )
            .order_by(VaultNoteTombstone.deleted_at)
        )
        return NoteChanges(list(notes), list(deleted), now, False)

    async def create(self, p: Principal, data: NoteCreate) -> VaultNote:
        account = await self._account(p)
        note = self.notes.add(self._new(account, data.content, data.id))
        await self._flush_new()
        await self._record(p, "vault.note.create", note.id)
        await self.db.commit()
        return note

    async def import_many(self, p: Principal, items: list[NoteCreate]) -> list[VaultNote]:
        account = await self._account(p)
        notes = [self.notes.add(self._new(account, i.content, i.id)) for i in items]
        await self._flush_new()
        await self._record(p, "vault.note.import", None, count=len(notes))
        await self.db.commit()
        return notes

    async def report(self, p: Principal, r: NoteTransferReport) -> None:
        """Een export (onversleutelde zip) of een hele import, zoals de browser die meldt."""
        await self._account(p)
        if r.event == "export":
            await self._record(p, "vault.note.export", None, notes=r.notes, attachments=r.attachments)
        else:
            await self._record(
                p, "vault.note.import.done", None, notes=r.notes, attachments=r.attachments, skipped=r.skipped
            )
        await self.db.commit()

    async def update(self, p: Principal, note_id: UUID, data: NoteContent, base_revision: int) -> VaultNote:
        note = await self._note(p, note_id, lock=True)
        if note.revision != base_revision:
            raise StaleNoteError(note)
        if note.content == data.content:
            return note
        now = datetime.now(UTC)
        latest = await self.versions.latest(note.id)
        if latest is None or now - latest.saved_at >= VERSION_INTERVAL:
            self.versions.add(
                VaultNoteVersion(
                    note_id=note.id, revision=note.revision, content=note.content, saved_at=note.updated_at
                )
            )
            await self.db.flush()
            await self.versions.prune(note.id, MAX_VERSIONS)
        note.content = data.content
        note.revision += 1
        note.updated_at = now
        await self.db.commit()
        return note

    async def trash(self, p: Principal, note_id: UUID) -> VaultNote:
        note = await self._note(p, note_id, lock=True)
        if note.deleted_at is None:
            note.deleted_at = datetime.now(UTC)
            note.revision += 1
            await self._record(p, "vault.note.trash", note.id)
            await self.db.commit()
        return note

    async def restore(self, p: Principal, note_id: UUID) -> VaultNote:
        note = await self._note(p, note_id, lock=True)
        if note.deleted_at is not None:
            note.deleted_at = None
            note.revision += 1
            await self._record(p, "vault.note.restore", note.id)
            await self.db.commit()
        return note

    async def delete(self, p: Principal, note_id: UUID) -> None:
        note = await self._note(p, note_id, lock=True)
        await self._record(p, "vault.note.delete", note.id)
        await self.notes.delete(note)
        await self.db.commit()

    async def history(self, p: Principal, note_id: UUID) -> list[VaultNoteVersion]:
        note = await self._note(p, note_id)
        return await self.versions.for_note(note.id)

    # Bijlagen

    async def list_files(self, p: Principal) -> tuple[list[VaultNoteFile], int]:
        account = await self._account(p)
        return await self.files.for_user(account.user_id), await self.files.usage(account.user_id)

    async def upload(self, p: Principal, name: str, data: bytes, quota_bytes: int) -> VaultNoteFile:
        check_enc_name(name)
        check_enc_file(data)
        # Rijlock op het account: twee gelijktijdige uploads gaan samen niet over het quotum.
        account = await self.accounts.lock(p.user.id)
        if account is None:
            raise NotFoundError(_("Activate your vault first on the My vault page"))
        if await self.files.usage(account.user_id) + len(data) > quota_bytes:
            raise InvalidOperationError(
                _("Your storage for attachments is full; delete unused attachments first")
            )
        f = self.files.add(
            VaultNoteFile(
                user_id=account.user_id, name=name, size=len(data), data=data, created_at=datetime.now(UTC)
            )
        )
        await self.db.flush()
        await self.audit.record(
            "vault.note.file.upload",
            p.actor,
            target_type="vault_note_file",
            target_id=f.id,
            details={"size": len(data)},
        )
        await self.db.commit()
        return f

    async def file(self, p: Principal, file_id: UUID) -> VaultNoteFile:
        account = await self._account(p)
        f = await self.files.owned(account.user_id, file_id, with_data=True)
        if f is None:
            raise NotFoundError(_("Attachment not found"))
        return f

    async def delete_file(self, p: Principal, file_id: UUID) -> None:
        account = await self._account(p)
        f = await self.files.owned(account.user_id, file_id)
        if f is None:
            raise NotFoundError(_("Attachment not found"))
        await self.audit.record(
            "vault.note.file.delete", p.actor, target_type="vault_note_file", target_id=f.id
        )
        await self.files.delete(f)
        await self.db.commit()
