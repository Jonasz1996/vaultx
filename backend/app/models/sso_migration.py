import enum
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, new_uuid


class SsoMethod(enum.StrEnum):
    """Hoe een app na de migratie aanmeldt."""

    oidc = "oidc"  # de app is een OpenID Connect-client van Authentik (ook Proxmox/PBS-realm)
    ldap = "ldap"  # de app bindt op de LDAP-outpost van Authentik
    forward_auth = "forward_auth"  # Authentik-outpost voor de app, via NPM
    keep_local = "keep_local"  # bewust niet omzetten


class SsoStatus(enum.StrEnum):
    local = "local"  # nog lokale accounts
    sso_active = "sso_active"  # SSO werkt, lokale login staat nog aan
    local_disabled = "local_disabled"  # lokale login uitgezet, enkel het break-glass account blijft


class SsoMigration(TimestampMixin, Base):
    """SSO-migratie van één app uit de catalogus.

    Het break-glass account is een lokaal account in de app zelf. Het wachtwoord staat enkel als
    item in de kluis van wie het aanmaakte (de browser versleutelt het; VaultX ziet het nooit):
    hier staan alleen de gebruikersnaam en het id van dat kluisitem. Omzetten kan pas als dat
    item bestaat en de beheerder bevestigde dat hij er mee binnenkomt (breakglass_tested_at).
    """

    __tablename__ = "sso_migrations"
    __table_args__ = (
        CheckConstraint(
            "target_method IS NULL OR target_method IN ('oidc','ldap','forward_auth','keep_local')",
            name="target_method_valid",
        ),
        CheckConstraint("status IN ('local','sso_active','local_disabled')", name="status_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), unique=True
    )
    # Leeg = de aanbevolen methode.
    target_method: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default=SsoStatus.local.value)
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applied_method: Mapped[str | None] = mapped_column(String(16))
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    breakglass_username: Mapped[str | None] = mapped_column(String(255))
    # Kluisitem (vault_ciphers.id) in de kluis van breakglass_owner_id. Geen foreign key: een
    # verwijderd item mag de migratie niet meenemen, VaultX toont dan dat het ontbreekt.
    breakglass_cipher_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    breakglass_owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    breakglass_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    breakglass_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
