import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, new_uuid


class AccessRequest(TimestampMixin, Base):
    """Een aanvraag van een gebruiker voor toegang tot een app (F4).

    Bij goedkeuren zet VaultX de Authentik-gebruiker in een groep die aan de app gebonden is,
    eventueel tot `expires_at`; dan haalt de planner hem er weer uit (access_requests.py). Zat de
    gebruiker al in die groep (`was_member`), dan haalt VaultX hem er nooit uit.
    """

    __tablename__ = "access_requests"
    __table_args__ = (
        Index(
            "uq_access_requests_pending",
            "user_id",
            "application_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    reason: Mapped[str | None] = mapped_column(Text)
    # pending, approved, denied, expired (einddatum voorbij), revoked (met de hand ingetrokken)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    group_name: Mapped[str | None] = mapped_column(String(255))
    group_pk: Mapped[str | None] = mapped_column(String(64))
    authentik_user_pk: Mapped[int | None] = mapped_column(Integer)
    was_member: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    decided_by: Mapped[str | None] = mapped_column(String(255))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    message: Mapped[str | None] = mapped_column(Text)

    application = relationship("Application", lazy="joined")
    user = relationship("User", lazy="joined")
