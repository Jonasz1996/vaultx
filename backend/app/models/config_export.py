import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, new_uuid


class ConfigExport(TimestampMixin, Base):
    """Een export van de config van NPM en Authentik naar JSON (zonder geheimen).

    Elke nacht één (trigger "nightly"), en op vraag ("manual"). Ze staan in de database, dus de
    nachtelijke databasedump neemt ze mee. Na een netwerkwissel of een kapotte NPM zie je zo hoe
    elke proxy host, provider en applicatie stond.
    """

    __tablename__ = "config_exports"
    __table_args__ = (Index("ix_config_exports_created_at", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    trigger: Mapped[str] = mapped_column(String(20))
    # running, ok, partial (een deel lukte niet), failed
    status: Mapped[str] = mapped_column(String(20), default="running")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    errors: Mapped[list[str]] = mapped_column(JSONB, default=list)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
