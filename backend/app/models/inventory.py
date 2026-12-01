"""Apps uit ClusterForge, en per gebruiker welke apps geen login hebben (backlog 50)."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, new_uuid, utcnow

LOGIN_KINDS = ("app", "sso", "none", "unknown")


class InventoryApp(TimestampMixin, Base):
    """Een selfhosted app zoals ClusterForge ze kent. ClusterForge stuurt telkens de volledige lijst."""

    __tablename__ = "inventory_apps"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_inventory_apps_source_external_id"),
        CheckConstraint("login IN ('app','sso','none','unknown')", name="login_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    source: Mapped[str] = mapped_column(String(32), default="clusterforge")
    external_id: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(String(2048))
    group_name: Mapped[str | None] = mapped_column(String(255))
    login: Mapped[str] = mapped_column(String(16), default="unknown")


class VaultAppMark(Base):
    """Een app die volgens deze gebruiker geen login heeft (dus geen kluisitem nodig)."""

    __tablename__ = "vault_app_marks"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    app_key: Mapped[str] = mapped_column(String(300), primary_key=True)
    mark: Mapped[str] = mapped_column(String(16), default="no_login")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
