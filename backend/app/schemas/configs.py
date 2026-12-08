"""Configs-kluis (backlog 122). De inhoud is een EncString die de server niet kan lezen."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import ORMModel
from app.schemas.vault import ENC_STRING_TYPE2

# Eén aanvraag blijft zo onder de 1 MiB die nginx standaard aanvaardt (client_max_body_size 1m):
# de webinterface laat bestanden tot 512 KiB tekst toe en kijkt de versleutelde lengte na.
MAX_CONFIG_CONTENT = 1_000_000


class ConfigContent(BaseModel):
    content: str = Field(
        max_length=MAX_CONFIG_CONTENT, description="EncString (type 2) met pad, taal en inhoud"
    )

    @field_validator("content")
    @classmethod
    def _enc_string(cls, v: str) -> str:
        if not ENC_STRING_TYPE2.match(v):
            raise ValueError("verwacht een EncString van type 2 (AES-256-CBC-HMAC)")
        return v


class ConfigCreate(ConfigContent):
    # De browser kiest het id en versleutelt het mee: zo kan de server twee bestanden niet
    # ongemerkt omwisselen.
    id: UUID = Field(description="Door de client gekozen id (UUID v4)")


class ConfigUpdate(ConfigContent):
    base_revision: int = Field(ge=1, description="Revisie waarop de wijziging gebaseerd is")


class ConfigImport(BaseModel):
    """Meerdere bestanden in één keer (een map importeren); de webinterface stuurt pakjes van
    hoogstens ~900 kB."""

    files: list[ConfigCreate] = Field(min_length=1, max_length=200)


MAX_REPORTED = 100_000


class ConfigTransferReport(BaseModel):
    """Wat de browser meldt na een export of import (backlog 130): enkel aantallen, nooit paden
    of inhoud. Een export gebeurt helemaal in de browser, dus de server ziet ze enkel zo (zoals
    Bitwarden's "kluis geëxporteerd")."""

    event: Literal["export", "import"]
    files: int = Field(ge=0, le=MAX_REPORTED, description="Export: bestanden in de zip. Import: nieuw")
    whole: bool = Field(default=False, description="Export: de hele Configs-kluis, niet één map")
    updated: int = Field(default=0, ge=0, le=MAX_REPORTED, description="Import: bijgewerkt")
    unchanged: int = Field(default=0, ge=0, le=MAX_REPORTED, description="Import: al gelijk")
    skipped: int = Field(default=0, ge=0, le=MAX_REPORTED, description="Import: niet meegekomen")


class ConfigOut(ORMModel):
    id: UUID
    content: str
    revision: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class ConfigVersionOut(ORMModel):
    revision: int
    content: str
    saved_at: datetime
