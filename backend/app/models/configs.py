"""Configs-kluis (backlog 122): een aparte, end-to-end versleutelde kluis voor configs, scripts,
txt-bestanden en templates, met mappen en versiegeschiedenis.

Zoals bij de notities zet de browser pad, soort (bestand of lege map), taal en inhoud samen in
één JSON-document en versleutelt dat met de user key (EncString type 2). De server ziet enkel een
blob, de grootte ervan, een revisienummer en tijdstempels; de boom, het zoeken en de
syntax-kleuren rekent de browser uit.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, new_uuid, utcnow


class VaultConfigFile(Base):
    __tablename__ = "vault_config_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    # EncString van {"v": 1, "id", "kind": "file"|"folder", "path", "lang", "body"}.
    content: Mapped[str] = mapped_column(Text)
    # Stijgt bij elke wijziging; wie met een oudere revisie schrijft, krijgt 409 (niets overschrijven).
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VaultConfigVersion(Base):
    """Een eerdere versie van een bestand, even versleuteld als het bestand zelf."""

    __tablename__ = "vault_config_versions"
    __table_args__ = (UniqueConstraint("file_id", "revision", name="uq_vault_config_versions_file_revision"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_config_files.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    # Moment waarop deze versie de actuele was (de updated_at van toen).
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


__all__ = ["VaultConfigFile", "VaultConfigVersion"]
