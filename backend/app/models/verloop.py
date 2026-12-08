"""Verloopoverzicht (plugin ``verloopoverzicht``, app.services.verloop): welke herinnering al ging
en welke kluisitems een vervaldatum hebben."""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, SmallInteger, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class ExpiryReminder(Base):
    """Eén ding dat verloopt (``key`` = soort plus id, geen persoonsgegevens): voor welke vervaldatum
    en tot welke stap (30, 14, 7 of 1 dag vooraf, 0 = verlopen) er al een herinnering ging. Zo gaat
    elke stap één keer weg, ook met meerdere nodes, en geeft een vernieuwing *Opgelost*."""

    __tablename__ = "expiry_reminders"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Laatst afgehandelde stap in dagen; None = nog niets gemeld voor deze vervaldatum.
    stage: Mapped[int | None] = mapped_column(SmallInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VaultExpiryMark(Base):
    """Vervaldatum van een kluisitem, doorgegeven door de webkluis (veld ``vx:verloopt`` of de
    vervaldatum van een kaart). Enkel het id van het item en de datum: naam en inhoud blijven
    end-to-end versleuteld."""

    __tablename__ = "vault_expiry_marks"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    cipher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_ciphers.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    expires_on: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(16))  # veld | kaart
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
