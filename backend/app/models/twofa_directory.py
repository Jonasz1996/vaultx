"""Waar kan tweestapsverificatie aan? (backlog 225, plugin ``tweestap-mogelijk``): de lijst van 2FA
Directory zoals VaultX ze laatst ophaalde. Zie app.services.twofa_directory. Publieke gegevens: geen
geheimen, geen persoonsgegevens en niets over wat er in iemands kluis staat."""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TwofaDirectory(Base):
    """Eén rij per bron (het adres van de lijst)."""

    __tablename__ = "twofa_directory"

    source: Mapped[str] = mapped_column(String(200), primary_key=True)
    # Domein -> adres van de handleiding van die site ("" als 2FA Directory er geen kent).
    sites: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    site_count: Mapped[int] = mapped_column(Integer, default=0)
    # Laatste geslaagde ophaling; de vorige lijst blijft staan als een poging mislukt.
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
