"""Aan/uit-stand van de plugins (Instellingen > Plugins), zie app.plugins."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class PluginState(Base):
    """Eén plugin die een beheerder aan- of uitzette. Zonder rij geldt VAULTX_PLUGINS_DISABLED of
    de standaard (aan)."""

    __tablename__ = "plugin_states"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
