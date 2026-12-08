"""Welke VaultX-nodes zich melden en met welke code (backlog 141), zie app.services.nodes."""

from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class VaultxNode(Base):
    """Eén node (hostnaam): commit en versie van de code die de service er draait, wanneer die
    startte en wanneer hij zich laatst meldde. Geen geheimen of persoonsgegevens."""

    __tablename__ = "vaultx_nodes"

    name: Mapped[str] = mapped_column(String(128), primary_key=True)
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    version: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
