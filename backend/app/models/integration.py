"""Integratie-instellingen die een beheerder in VaultX zelf zet (Instellingen > Integraties)."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, LargeBinary, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class IntegrationSetting(Base):
    """Eén instelling (bv. authentik_api_token), versleuteld met VAULTX_SECRET_KEY. Wint van de
    env-variabele met dezelfde naam; zonder rij geldt de env-variabele."""

    __tablename__ = "integration_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
