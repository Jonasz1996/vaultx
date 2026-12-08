"""Nieuw in deze versie (backlog 183): welke PR's uit CHANGELOG.md er bij kwamen sinds de vorige
versie die deze VaultX draaide, en tot waar elke beheerder ze zag. Zie app.services.releases."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Identity, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class VaultxRelease(Base):
    """Een node startte code met PR's die VaultX nog niet kende. De eerste rij is het vertrekpunt
    (``baseline``: niets nieuw, want er is geen vorige versie). Geen geheimen of persoonsgegevens."""

    __tablename__ = "vaultx_releases"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    version: Mapped[str] = mapped_column(String(32))
    # Nieuw in deze versie, hoogste PR-nummer eerst.
    prs: Mapped[list[int]] = mapped_column(JSONB, default=list)
    # Alles wat VaultX daarna kent (om de volgende versie mee te vergelijken).
    known_prs: Mapped[list[int]] = mapped_column(JSONB, default=list)
    baseline: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VaultxReleaseSeen(Base):
    """Tot en met welke release een beheerder *Gezien* koos."""

    __tablename__ = "vaultx_release_seen"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    release_id: Mapped[int] = mapped_column(BigInteger)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
