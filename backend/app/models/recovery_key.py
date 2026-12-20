"""Herstelsleutel van de kluis (grote update 18/12, punt 7, app.services.recovery_key).

Een afdrukbare sleutel waarmee je een nieuw master password zet als je het oude vergat, zonder je
items te verliezen. De browser maakt 32 willekeurige bytes en leidt er twee sleutels uit af: één pakt
de user key in (``enc_user_key``, EncString type 2) en één bewijst dat je de sleutel hebt (van die
laatste bewaart VaultX enkel een SHA-256). VaultX ziet de herstelsleutel zelf nooit.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class VaultRecoveryKey(Base):
    __tablename__ = "vault_recovery_keys"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), primary_key=True
    )
    # De user key, ingepakt met de sleutel uit de herstelsleutel (EncString type 2).
    enc_user_key: Mapped[str] = mapped_column(Text)
    # SHA-256 (hex) van het bewijs uit de herstelsleutel: genoeg om te controleren, niet om iets te openen.
    auth_hash: Mapped[str] = mapped_column(String(64))
    # Geldt enkel voor deze sleutel van de kluis: na een sleutelrotatie is ze ongeldig.
    key_generation: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
