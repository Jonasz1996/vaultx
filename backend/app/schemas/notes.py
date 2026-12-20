"""Notities (fase 7). De inhoud is een EncString die de server niet kan lezen."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.i18n import _
from app.schemas.common import ORMModel
from app.schemas.vault import ENC_STRING_TYPE2

# Ruim genoeg voor een lange notitie (een EncString is ~1,4x de tekst), klein genoeg om
# geen opslagplaats voor grote bestanden te worden.
MAX_NOTE_CONTENT = 2_000_000


class NoteContent(BaseModel):
    content: str = Field(max_length=MAX_NOTE_CONTENT, description="EncString (type 2) with the note")

    @field_validator("content")
    @classmethod
    def _enc_string(cls, v: str) -> str:
        if not ENC_STRING_TYPE2.match(v):
            raise ValueError(_("expected an EncString of type 2 (AES-256-CBC-HMAC)"))
        return v


class NoteCreate(NoteContent):
    # De browser kiest het id zelf en versleutelt het mee in de inhoud: zo kan de server
    # notities niet ongemerkt omwisselen. Leeg = de server kiest (oudere clients).
    id: UUID | None = Field(None, description="Id chosen by the client (UUID v4)")


class NoteUpdate(NoteContent):
    base_revision: int = Field(ge=1, description="Revision the change is based on")


class NoteOut(ORMModel):
    id: UUID
    content: str
    revision: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class NoteChangesOut(BaseModel):
    """GET /me/notes/changes (backlog 223): wat veranderde sinds de vorige vraag."""

    cursor: str = Field(description="Pass this next time as ?since= (database clock)")
    full: bool = Field(
        description=(
            "true: notes is the whole list (first request, or longer than 90 days ago); then "
            "replace everything you had"
        )
    )
    notes: list[NoteOut] = Field(description="Created, changed, moved to the trash or restored")
    deleted: list[UUID] = Field(description="Permanently deleted since since")


class NoteVersionOut(ORMModel):
    revision: int
    content: str
    saved_at: datetime


class NoteImport(BaseModel):
    """Meerdere notities in één keer, bv. een geïmporteerde Obsidian-kluis."""

    notes: list[NoteCreate] = Field(min_length=1, max_length=200)


MAX_REPORTED = 100_000


class NoteTransferReport(BaseModel):
    """Wat de browser meldt na een export of import van notities (backlog 136): enkel aantallen,
    nooit titels, mappen of inhoud. De export (een onversleutelde zip) gebeurt in de browser."""

    event: Literal["export", "import"]
    notes: int = Field(ge=0, le=MAX_REPORTED, description="Export: notes in the zip. Import: new")
    attachments: int = Field(default=0, ge=0, le=MAX_REPORTED, description="Attachments")
    skipped: int = Field(default=0, ge=0, le=MAX_REPORTED, description="Import: not carried over")


class NoteFileOut(ORMModel):
    id: UUID
    name: str = Field(description="EncString (type 2) with the file name")
    size: int = Field(description="Size of the encrypted blob in bytes")
    created_at: datetime


class NoteFilesOut(BaseModel):
    files: list[NoteFileOut]
    used_bytes: int
    quota_bytes: int
    max_file_bytes: int


class SyncDeviceOut(ORMModel):
    """Een toestel met VaultX Sync: naam, versie van de plugin en laatst gezien."""

    id: UUID
    name: str
    client_version: str
    created_at: datetime
    last_seen_at: datetime
    # Laatste keer (24 uur) dat dit toestel de limiet per minuut raakte (backlog 102).
    throttled_at: datetime | None = None
    # De limiet die geldt (VAULTX_NOTES_SYNC_RATE_PER_MINUTE, 0 = geen), voor de uitleg in de dialoog.
    rate_per_minute: int = 0
