"""Persoonlijke kluis, compatibel met de officiële Bitwarden-clients (fase 2).

De server ziet nooit een master password of een sleutel in klare tekst. Alles
wat de clients versleutelen (namen, gebruikersnamen, wachtwoorden, notities,
de user key zelf) bewaart VaultX als ondoorzichtige EncStrings.
"""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column, relationship

from app.models.base import Base, TimestampMixin, new_uuid, utcnow


class KdfType(enum.IntEnum):
    pbkdf2_sha256 = 0
    argon2id = 1


class VaultAccount(TimestampMixin, Base):
    """Kluisaccount van één VaultX-gebruiker (1:1, zelfde id als users.id).

    Bitwarden-clients loggen in met e-mail + master password. Het e-mailadres is
    dat van de gebruiker in Authentik op het moment van activeren; het blijft
    vast omdat het ook de KDF-salt is (zie kdf_salt).
    """

    __tablename__ = "vault_accounts"
    __table_args__ = (
        CheckConstraint("kdf_type IN (0, 1)", name="kdf_type_valid"),
        UniqueConstraint("email", name="uq_vault_accounts_email"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Kleine letters, zonder spaties: de loginnaam voor Bitwarden-clients.
    email: Mapped[str] = mapped_column(String(320))
    # Salt voor de client-side KDF. Vandaag gelijk aan het e-mailadres, maar apart
    # bewaard omdat Bitwarden de salt loskoppelt van het e-mailadres.
    kdf_salt: Mapped[str] = mapped_column(String(320))
    kdf_type: Mapped[int] = mapped_column(Integer)
    kdf_iterations: Mapped[int] = mapped_column(Integer)
    kdf_memory: Mapped[int | None] = mapped_column(Integer)
    kdf_parallelism: Mapped[int | None] = mapped_column(Integer)
    # Server-side hash (PBKDF2-SHA256 met eigen salt) van de master password hash
    # die de client stuurt. Formaat: zie services/vault_auth.py.
    master_password_hash: Mapped[str] = mapped_column(String(255))
    # User key, versleuteld met de master key (EncString).
    user_key: Mapped[str] = mapped_column(Text)
    public_key: Mapped[str] = mapped_column(Text)
    # Private key, versleuteld met de user key (EncString).
    private_key: Mapped[str] = mapped_column(Text)
    # Bitwarden-v2-velden (signing key, signed public key, security state) als
    # ondoorzichtige blob, zodat een latere v2-upgrade geen schemawijziging vraagt.
    account_keys_v2: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Id van de user key zoals de client hem meldt (POST /api/accounts/key-management/user-key-id).
    user_key_id: Mapped[str | None] = mapped_column(String(64))
    # Stijgt bij elke sleutelrotatie (backlog 202): schrijven met een oudere generatie = 409.
    key_generation: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # Ontgrendelen met Authentik (VaultX Invuller) toegestaan voor deze kluis.
    device_unlock_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Verandert bij elk event dat bestaande tokens ongeldig moet maken.
    security_stamp: Mapped[str] = mapped_column(String(64))
    # Laatste wijziging aan de kluis; clients doen een volledige sync als die nieuwer is.
    revision_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Bescherming tegen wachtwoord raden via het token-endpoint.
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Tweestapsverificatie (fase 9): TOTP-geheim, versleuteld met de serversleutel
    # (seal_secret, context "vault-totp:<user_id>"). totp_pending tijdens het instellen.
    totp_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    totp_pending: Mapped[bytes | None] = mapped_column(LargeBinary)
    # Laatst gebruikte tijdstap: dezelfde code werkt geen tweede keer.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    # SHA-256 van de herstelcode (160 bits willekeur, dus geen trage hash nodig).
    recovery_code_hash: Mapped[str | None] = mapped_column(String(64))
    # Gezet zodra er een tweede stap is (authenticator-app en/of beveiligingssleutels,
    # zie models/webauthn.py); leeg = geen tweestapsverificatie.
    two_factor_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # API-sleutel voor `bw login --apikey` (client_id "user.<user_id>"), versleuteld met de
    # serversleutel (context "vault-api-key:<user_id>"), zodat je ze in de app opnieuw kan bekijken
    # zoals bij Bitwarden. Leeg = geen sleutel.
    api_key: Mapped[bytes | None] = mapped_column(LargeBinary)
    api_key_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Beveiligingsmeldingen bovenaan Mijn kluis: alles tot dit moment is gezien (backlog 44).
    notices_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Equivalente domeinen zoals Bitwarden (backlog 192, plugin domeinen): groepen domeinen of
    # IP-adressen die bij het invullen als één site gelden, bv. [["example.com", "192.168.1.10"]].
    # Geen geheim (ook Bitwarden bewaart ze leesbaar); leeg = geen groepen.
    equivalent_domains: Mapped[list[list[str]] | None] = mapped_column(JSONB)

    user = relationship("User")

    @property
    def two_factor_enabled(self) -> bool:
        return self.two_factor_enabled_at is not None


class VaultDevice(Base):
    """Een Bitwarden-client (CLI, extensie, app) die is ingelogd op een kluis."""

    __tablename__ = "vault_devices"
    __table_args__ = (UniqueConstraint("user_id", "identifier", name="uq_vault_devices_user_identifier"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    # Door de client gekozen apparaat-id (deviceIdentifier).
    identifier: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255))
    # Bitwarden DeviceType (bv. 8 = Chrome-extensie, 23 = Linux CLI).
    type: Mapped[int] = mapped_column(Integer)
    # SHA-256 van het refresh token (zoals bij browsersessies).
    refresh_token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # "Onthoud mij" bij tweestapsverificatie: SHA-256 van het token dat de client bewaart.
    remember_token_hash: Mapped[str | None] = mapped_column(String(64))
    remember_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Versie van de client zoals die zich meldt (VaultX Sync: header X-VaultX-Sync-Version).
    client_version: Mapped[str | None] = mapped_column(String(32))
    # Welke client die versie meldde: "vaultx-sync" of de Bitwarden-Client-Name (browser, cli, ...).
    client_name: Mapped[str | None] = mapped_column(String(32))
    # Pushmeldingen via de relay van Bitwarden (plugin push, backlog 176): het token dat de app op
    # Android of iPhone meldt, een eigen willekeurige id voor de relay, en bij welke installatie
    # ("regio:installatie-id") het aangemeld is. Leeg = niet aangemeld.
    push_token: Mapped[str | None] = mapped_column(Text)
    push_uuid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    push_registered_for: Mapped[str | None] = mapped_column(String(80))
    # Hoe de app de laatste keer aanmeldde (backlog 177): "wachtwoord", "api-sleutel" of "authentik"
    # (Bitwarden-apps via Authentik). Leeg = aangemeld vóór VaultX dit bijhield.
    login_via: Mapped[str | None] = mapped_column(String(16))


class VaultSsoCode(Base):
    """Bitwarden-apps via Authentik (plugin bitwarden-sso, backlog 177).

    Na Authentik krijgt de app een eenmalige code mee naar zijn terugkeer-URL; die ruilt hij bij
    /identity/connect/token in, samen met zijn PKCE-verifier. Lukte het bij Authentik niet (onbekende
    identiteit, geen kluis), dan hoort bij de code een foutmelding en geen gebruiker: de app toont die
    melding bij het inruilen, zoals Bitwarden. Met tweestapsverificatie stuurt de app dezelfde code
    opnieuw met de code uit de authenticator; pas na een geslaagde aanmelding verdwijnt de rij."""

    __tablename__ = "vault_sso_codes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    # SHA-256 van de code (zoals bij refresh tokens): de code zelf staat nergens.
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # browser, desktop, mobile of cli, met de terugkeer-URL en de PKCE-challenge van die app.
    client_id: Mapped[str] = mapped_column(String(16))
    redirect_uri: Mapped[str] = mapped_column(String(255))
    code_challenge: Mapped[str] = mapped_column(String(128))
    error: Mapped[str | None] = mapped_column(Text)
    # Meldde Authentik een tweede factor (amr)? Enkel voor de auditlog.
    idp_mfa: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class VaultAuthRequest(Base):
    """Inloggen met apparaat (plugin inloggen-met-apparaat, backlog 194), zoals Bitwarden.

    Een toestel dat al eens aanmeldde, vraagt aan te melden zonder master password: het stuurt een
    publieke sleutel (RSA; de private sleutel blijft op dat toestel) en de hash van een toegangscode.
    Een toestel waar je al aangemeld bent, keurt goed en versleutelt daarbij de user key met die
    publieke sleutel: VaultX ziet de user key dus nooit. Met de toegangscode haalt het nieuwe toestel
    het antwoord op en meldt het één keer aan, binnen 15 minuten na de aanvraag."""

    __tablename__ = "vault_auth_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    # Het toestel dat aanvraagt (deviceIdentifier en Bitwarden DeviceType), en vanaf welk adres.
    device_identifier: Mapped[str] = mapped_column(String(255))
    device_type: Mapped[int] = mapped_column(Integer)
    request_ip: Mapped[str | None] = mapped_column(String(64))
    # SPKI van de RSA-sleutel van dat toestel (base64), zoals de app ze stuurt.
    public_key: Mapped[str] = mapped_column(Text)
    # SHA-256 van de toegangscode (zoals bij refresh tokens): de code zelf staat nergens.
    access_code_hash: Mapped[str] = mapped_column(String(64))
    # Het antwoord: de user key, versleuteld voor public_key (EncString type 4). Weigeren = False.
    key: Mapped[str | None] = mapped_column(Text)
    approved: Mapped[bool | None] = mapped_column(Boolean)
    response_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_device_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_devices.id", ondelete="SET NULL"), index=True
    )
    # Wanneer het nieuwe toestel ermee aanmeldde: daarna is de aanvraag op.
    authentication_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VaultFolder(Base):
    __tablename__ = "vault_folders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(Text)  # EncString
    revision_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VaultCipher(Base):
    """Een kluisitem (login, notitie, kaart, ...).

    `data` bevat het versleutelde, type-specifieke deel zoals de client het
    stuurt (name, notes, login, fields, passwordHistory, key, ...). VaultX
    interpreteert die velden niet; alleen de velden die de server zelf beheert
    (map, favoriet, prullenbak, revisiedatum) zijn kolommen.
    """

    __tablename__ = "vault_ciphers"
    __table_args__ = (
        CheckConstraint("type BETWEEN 1 AND 99", name="type_valid"),
        # Persoonlijk (user_id) of van een gedeelde kluis (organization_id), nooit allebei.
        CheckConstraint("(user_id IS NULL) <> (organization_id IS NULL)", name="one_owner"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    # Gedeelde kluis (Bitwarden-organisatie): versleuteld met de organisatiesleutel, zichtbaar
    # via collecties (models/vault_org.py). Een lid dat zijn kluis wist, neemt het item niet mee.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_folders.id", ondelete="SET NULL"), index=True
    )
    type: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    favorite: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revision_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VaultCipherVersion(Base):
    """Vorige versie van een kluisitem, bewaard vóór elke wijziging of definitieve verwijdering.

    Even versleuteld als het item zelf: de server kan ze niet lezen, maar wel terugzetten als
    kopie. Zo kan een item dat een client (per ongeluk) overschreef, hersteld worden zonder
    databasedump. Geen foreign key naar vault_ciphers: versies overleven het verwijderen.
    """

    __tablename__ = "vault_cipher_versions"
    __table_args__ = (CheckConstraint("(user_id IS NULL) <> (organization_id IS NULL)", name="one_owner"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    cipher_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    # Versie van een item van een gedeelde kluis.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    folder_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    favorite: Mapped[bool] = mapped_column(default=False)
    # De revisiedatum die deze versie had toen ze nog de actuele was.
    revision_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Wanneer, waarom (update | delete) en door welk apparaat ze vervangen werd.
    replaced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str] = mapped_column(String(16))
    replaced_by: Mapped[str | None] = mapped_column(String(320))


class VaultAttachment(Base):
    """Bijlage bij een kluisitem (fase 9), versleuteld door de Bitwarden-client.

    `data` is een EncArrayBuffer; `key` is de bestandssleutel, versleuteld met de user
    key (of de itemsleutel); `file_name` is een EncString. Tot de client de inhoud
    uploadt, is `data` leeg en telt de bijlage niet mee in het item.
    """

    __tablename__ = "vault_attachments"
    # Van een persoon (user_id) of van een gedeelde kluis (organization_id), zoals het item.
    __table_args__ = (CheckConstraint("(user_id IS NULL) <> (organization_id IS NULL)", name="one_owner"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    cipher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_ciphers.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    file_name: Mapped[str] = mapped_column(Text)
    key: Mapped[str | None] = mapped_column(Text)
    # Grootte van de versleutelde inhoud, zoals de client ze aankondigt.
    size: Mapped[int] = mapped_column(BigInteger)
    data: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


__all__ = ["KdfType", "VaultAccount", "VaultAttachment", "VaultCipher", "VaultDevice", "VaultFolder"]
