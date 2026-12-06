"""SSO-beheer (plugin sso-beheer): per app wat Authentik doet en welk account de Invuller invult.

Authentik blijft zelf de SSO doen; VaultX legt hier enkel vast wat bij elke app hoort, zodat er één
overzicht is: de SSO-methode (uit de SSO-migratie), de bijbehorende Authentik-app, het account dat
VaultX Invuller invult en de noodlogin (break-glass van de SSO-migratie).

Er staan geen geheimen in: van het autofill-account enkel het id van het kluisitem (de browser
ontsleutelt naam, gebruikersnaam en wachtwoord zelf). Het autofill-account is per gebruiker, want
het kluisitem staat in de eigen kluis.
"""

import uuid

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, new_uuid


class SsoAppSetting(TimestampMixin, Base):
    __tablename__ = "sso_app_settings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), unique=True
    )
    # Slug van de applicatie in Authentik (bv. "proxmoxve"); leeg = die van VaultX zelf, als VaultX
    # de provider aanmaakte (automatisch inloggen), anders onbekend.
    authentik_slug: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)


class SsoAutofillAccount(TimestampMixin, Base):
    __tablename__ = "sso_autofill_accounts"
    __table_args__ = (UniqueConstraint("user_id", "application_id", name="uq_sso_autofill_user_app"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    # Kluisitem (vault_ciphers.id) in de kluis van user_id. Geen foreign key, zoals bij break-glass:
    # een verwijderd item laat de instelling staan en het overzicht toont dat het ontbreekt.
    cipher_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
