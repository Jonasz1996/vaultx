"""Sleutelrotatie van de user key (backlog 202)."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.i18n import _
from app.schemas.vault import ENC_STRING_TYPE2, VaultPasswordChange, _check_hash

# Soorten rijen die de user key versleutelt; note_file komt apart binnen (de inhoud is binair).
StageKind = Literal[
    "cipher",
    "cipher_version",
    "attachment",
    "folder",
    "send",
    "emergency",
    "note",
    "note_version",
    "config",
    "config_version",
    "profile",
]


class KeyRotationStart(BaseModel):
    master_password_hash: str = Field(max_length=128)

    @field_validator("master_password_hash")
    @classmethod
    def _hash(cls, v: str) -> str:
        return _check_hash(v)


class KeyRotationUndo(KeyRotationStart):
    pass


class KeyRotationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    # staging: de browser zet klaar; done: vervangen; undone: teruggezet.
    status: str
    created_at: datetime
    expires_at: datetime
    committed_at: datetime | None = None
    # Tot wanneer ongedaan maken kan (None = geen back-up meer).
    backup_until: datetime | None = None
    undone_at: datetime | None = None
    # Bij het starten: hoeveel rijen per soort; na vervangen: hoeveel er vervangen zijn.
    counts: dict[str, int] = {}


class KeyRotationStartOut(KeyRotationOut):
    # De huidige user key (ingepakt met de master key, zoals bij ontgrendelen) en de private key
    # (versleuteld met die user key): de browser pakt ze uit en versleutelt alles opnieuw.
    user_key: str
    private_key: str


class KeyRotationStatusOut(BaseModel):
    key_generation: int
    active: KeyRotationOut | None = None
    last: KeyRotationOut | None = None
    # Waarom roteren (nog) niet kan.
    blockers: list[str] = []


class KeyRotationRowsOut(BaseModel):
    kind: str
    # Per rij: id, stamp (terug te sturen), de versleutelde velden en wat de browser nodig heeft
    # (bv. cipher_id bij bijlagen, grantee_public_key bij noodtoegang).
    rows: list[dict[str, Any]]
    # Volgende pagina: geef dit mee als after. None = alles gehad.
    next: str | None = None


class KeyRotationStageRow(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    stamp: str = Field(default="", max_length=64)
    values: dict[str, Any]


class KeyRotationStage(BaseModel):
    kind: StageKind
    rows: list[KeyRotationStageRow] = Field(min_length=1, max_length=5000)


class KeyRotationStaged(BaseModel):
    staged: int


class KeyRotationCommit(VaultPasswordChange):
    """Vervangen: het (nieuwe of hetzelfde) master password zoals bij Master password wijzigen,
    met de nieuwe user key ingepakt met de master key en de private key versleuteld met de nieuwe
    user key (hetzelfde sleutelpaar)."""

    private_key: str = Field(max_length=16384, description="Private key, encrypted with the new user key")

    @field_validator("private_key")
    @classmethod
    def _private_key(cls, v: str) -> str:
        if not ENC_STRING_TYPE2.match(v):
            raise ValueError(_("expected an EncString of type 2 (AES-256-CBC-HMAC)"))
        return v


class KeyRotationDiscardOut(BaseModel):
    # cancelled: klaarzetten afgebroken; backup_deleted: back-up gewist; nothing: niets te doen.
    result: Literal["cancelled", "backup_deleted", "nothing"]
