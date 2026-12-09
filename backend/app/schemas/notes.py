"""Notities (fase 7). De inhoud is een EncString die de server niet kan lezen."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import ORMModel
from app.schemas.vault import ENC_STRING_TYPE2

# Ruim genoeg voor een lange notitie (een EncString is ~1,4x de tekst), klein genoeg om
# geen opslagplaats voor grote bestanden te worden.
MAX_NOTE_CONTENT = 2_000_000


class NoteContent(BaseModel):
    content: str = Field(max_length=MAX_NOTE_CONTENT, description="EncString (type 2) met de notitie")

    @field_validator("content")
    @classmethod
    def _enc_string(cls, v: str) -> str:
        if not ENC_STRING_TYPE2.match(v):
            raise ValueError("verwacht een EncString van type 2 (AES-256-CBC-HMAC)")
        return v


class NoteCreate(NoteContent):
    # De browser kiest het id zelf en versleutelt het mee in de inhoud: zo kan de server
    # notities niet ongemerkt omwisselen. Leeg = de server kiest (oudere clients).
    id: UUID | None = Field(None, description="Door de client gekozen id (UUID v4)")


class NoteUpdate(NoteContent):
    base_revision: int = Field(ge=1, description="Revisie waarop de wijziging gebaseerd is")


class NoteOut(ORMModel):
    id: UUID
    content: str
    revision: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class NoteChangesOut(BaseModel):
    """GET /me/notes/changes (backlog 223): wat veranderde sinds de vorige vraag."""

    cursor: str = Field(description="Geef dit de volgende keer mee als ?since= (klok van de database)")
    full: bool = Field(
        description="true: notes is de hele lijst (eerste vraag, of langer dan 90 dagen geleden); "
        "vervang dan alles wat je had"
    )
    notes: list[NoteOut] = Field(description="Aangemaakt, gewijzigd, naar de prullenbak of teruggezet")
    deleted: list[UUID] = Field(description="Definitief verwijderd sinds since")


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
    notes: int = Field(ge=0, le=MAX_REPORTED, description="Export: notities in de zip. Import: nieuw")
    attachments: int = Field(default=0, ge=0, le=MAX_REPORTED, description="Bijlagen")
    skipped: int = Field(default=0, ge=0, le=MAX_REPORTED, description="Import: niet meegekomen")


class NoteFileOut(ORMModel):
    id: UUID
    name: str = Field(description="EncString (type 2) met de bestandsnaam")
    size: int = Field(description="Grootte van de versleutelde blob in bytes")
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
