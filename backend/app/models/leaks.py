"""Gelekte wachtwoorden (plugin ``wachtwoordgezondheid``, app.services.leaks): welke kluisitems de
webkluis bij de laatste controle als gelekt doorgaf, en wanneer er per gebruiker gecontroleerd werd."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class VaultLeakMark(Base):
    """Een kluisitem waarvan het wachtwoord in Have I Been Pwned staat. Enkel het id: geen
    wachtwoord, geen hash en niet hoe vaak (dat aantal zou de mogelijke wachtwoorden verraden)."""

    __tablename__ = "vault_leak_marks"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    cipher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_ciphers.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    since: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VaultLeakCheck(Base):
    """De laatste volledige controle per gebruiker (vanuit eender welke browser): zo controleert de
    webkluis hoogstens eens per dag vanzelf."""

    __tablename__ = "vault_leak_checks"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    passwords: Mapped[int] = mapped_column(Integer, default=0)
    leaked: Mapped[int] = mapped_column(Integer, default=0)
