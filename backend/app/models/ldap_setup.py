import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, new_uuid


class LdapSetup(TimestampMixin, Base):
    """De LDAP-outpost van Authentik die VaultX voor een organisatie opzette (SSO stap 2).

    Apps zonder OIDC (OPNsense, TrueNAS) binden op deze outpost; de gebruikers blijven die van
    Authentik. Per object staat of VaultX het zelf aanmaakte; weghalen ruimt enkel die op. Het
    wachtwoord van het bind-account (een app-wachtwoord van een Authentik-serviceaccount) staat
    versleuteld (AES-GCM, sleutel afgeleid van VAULTX_SECRET_KEY).
    """

    __tablename__ = "ldap_setups"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), unique=True
    )
    base_dn: Mapped[str] = mapped_column(String(255))
    # Waar apps en VaultX de outpost bereiken, bv. ldap://192.168.115.162:389 of ldaps://...:636.
    ldap_url: Mapped[str | None] = mapped_column(String(2048))
    verify_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    access: Mapped[str] = mapped_column(String(80))
    groups: Mapped[list[str]] = mapped_column(JSONB, default=list)
    provider_pk: Mapped[int | None] = mapped_column(Integer)
    provider_name: Mapped[str | None] = mapped_column(String(255))
    application_slug: Mapped[str | None] = mapped_column(String(255))
    outpost_pk: Mapped[str | None] = mapped_column(String(64))
    outpost_name: Mapped[str | None] = mapped_column(String(255))
    # Leeg = handmatig uitrollen (docker compose); anders de service connection in Authentik.
    service_connection: Mapped[str | None] = mapped_column(String(64))
    bind_user_pk: Mapped[int | None] = mapped_column(Integer)
    # Rol in Authentik met enkel "zoeken in de hele directory" op deze provider.
    bind_role_pk: Mapped[str | None] = mapped_column(String(64))
    bind_username: Mapped[str | None] = mapped_column(String(255))
    bind_secret_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, default=b"")
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean)
    last_test_message: Mapped[str | None] = mapped_column(Text)
    # Automatische controle (elke VAULTX_LDAP_CHECK_INTERVAL_MINUTES): binden als het bind-account.
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_check_ok: Mapped[bool | None] = mapped_column(Boolean)
    last_check_message: Mapped[str | None] = mapped_column(Text)
    failing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cleanup_error: Mapped[str | None] = mapped_column(Text)
    # MFA verplicht (punt 3, 30/11): eigen bindflow van VaultX op de provider, en de vorige flow
    # om terug te zetten. mfa_objects: wat VaultX daarvoor in Authentik maakte (om op te ruimen).
    mfa_flow_pk: Mapped[str | None] = mapped_column(String(64))
    mfa_previous_flow_pk: Mapped[str | None] = mapped_column(String(64))
    mfa_objects: Mapped[dict | None] = mapped_column(JSONB)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )

    @property
    def bind_dn(self) -> str | None:
        if not self.bind_username:
            return None
        return f"cn={self.bind_username},ou=users,{self.base_dn}"
