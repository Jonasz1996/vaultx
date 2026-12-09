"""Sleutelrotatie van de user key (backlog 202).

Een rotatie vervangt de user key van een kluis: de browser ontsleutelt alles wat met de oude
sleutel versleuteld is, versleutelt het met een nieuwe en zet het hier klaar (``ready``). De
server vervangt daarna alles in één transactie en houdt de oude waarden bij als back-up om
ongedaan te maken (7 dagen of tot je hem wist). Alles blijft end-to-end versleuteld: VaultX ziet
enkel blobs, nooit een sleutel.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, LargeBinary, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.models.base import Base, new_uuid, utcnow


class VaultKeyRotation(Base):
    __tablename__ = "vault_key_rotations"
    __table_args__ = (CheckConstraint("status IN ('staging', 'done', 'undone')", name="status_valid"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    # staging: de browser zet klaar; done: vervangen; undone: teruggezet.
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Tot wanneer het klaarzetten mag duren (daarna ruimt VaultX het op).
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Tot wanneer de back-up bestaat; None = (nog) geen of al gewist.
    backup_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Aantal vervangen rijen per soort.
    counts: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    # Oude accountvelden (ingepakte user key, private key, login-hash, KDF) zolang de back-up bestaat.
    old: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Stand na de rotatie (ingepakte user key, generatie): ongedaan maken enkel als die nog klopt.
    post: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class VaultKeyRotationRow(Base):
    """Eén rij die de user key versleutelt: eerst de nieuwe waarde, na de rotatie de oude."""

    __tablename__ = "vault_key_rotation_rows"

    rotation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_key_rotations.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    row_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Versie van de rij die de browser versleutelde (revisie of revisiedatum); na de rotatie die
    # van de nieuwe stand.
    stamp: Mapped[str] = mapped_column(String(64), default="", server_default="")
    ready: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    new: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    new_blob: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    old: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    old_blob: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))


__all__ = ["VaultKeyRotation", "VaultKeyRotationRow"]
