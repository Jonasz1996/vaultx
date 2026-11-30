"""Noodtoegang: een vertrouwd persoon kan na een wachttijd je kluis bekijken (backlog 24).

De eigenaar (grantor) versleutelt in zijn browser zijn user key met de publieke sleutel van de
vertrouwde persoon (grantee). VaultX bewaart die blob maar geeft hem pas vrij na een aanvraag
die de eigenaar goedkeurt, of die hij binnen de wachttijd niet weigert.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, new_uuid, utcnow


class VaultEmergencyAccess(Base):
    __tablename__ = "vault_emergency_access"
    __table_args__ = (UniqueConstraint("grantor_id", "grantee_id", name="uq_emergency_pair"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    grantor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    grantee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    wait_days: Mapped[int] = mapped_column(Integer)
    # User key van de eigenaar, RSA-OAEP met de publieke sleutel van de vertrouwde persoon.
    key_encrypted: Mapped[str] = mapped_column(Text)
    # SHA-256 van die publieke sleutel: een nieuw sleutelpaar (kluis gereset) vraagt opnieuw bevestigen.
    grantee_key_fingerprint: Mapped[str] = mapped_column(String(64))
    # confirmed: klaar; requested: aanvraag loopt; approved: eigenaar keurde goed.
    status: Mapped[str] = mapped_column(String(16), default="confirmed")
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # view: enkel bekijken; takeover: na goedkeuring een nieuw master password zetten (backlog 37).
    access_type: Mapped[str] = mapped_column(String(16), default="view", server_default="view")
    taken_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


__all__ = ["VaultEmergencyAccess"]
