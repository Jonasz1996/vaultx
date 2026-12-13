"""VaultX-eigen API voor de kluis: activeren vanuit de webinterface, status en apparaten.

Het Bitwarden-protocol zelf staat in app/schemas/bitwarden.py.
"""

import base64
import re
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import load_der_public_key
from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import ORMModel

# EncString type 2: AES-256-CBC + HMAC-SHA256, "2.<iv>|<ciphertext>|<mac>" in base64.
ENC_STRING_TYPE2 = re.compile(r"^2\.[A-Za-z0-9+/]+=*\|[A-Za-z0-9+/]+=*\|[A-Za-z0-9+/]+=*$")

PBKDF2_MIN_ITERATIONS = 600_000
PBKDF2_MAX_ITERATIONS = 2_000_000


def check_kdf(
    kdf: int, iterations: int, memory: int | None, parallelism: int | None
) -> tuple[int | None, int | None]:
    """Zelfde ondergrenzen als de Bitwarden-clients bij het instellen van een KDF.

    Geeft (geheugen, parallelisme) terug: bij PBKDF2 altijd None.
    """
    if kdf == 0:
        if not PBKDF2_MIN_ITERATIONS <= iterations <= PBKDF2_MAX_ITERATIONS:
            raise ValueError(
                f"PBKDF2 vraagt {PBKDF2_MIN_ITERATIONS:,} tot {PBKDF2_MAX_ITERATIONS:,} iteraties"
            )
        return None, None
    if not 2 <= iterations <= 10:
        raise ValueError("Argon2id vraagt 2 tot 10 iteraties")
    if memory is None or not 16 <= memory <= 1024:
        raise ValueError("Argon2id vraagt 16 tot 1024 MiB geheugen")
    if parallelism is None or not 1 <= parallelism <= 16:
        raise ValueError("Argon2id vraagt een parallelisme van 1 tot 16")
    return memory, parallelism


def _check_hash(v: str) -> str:
    try:
        raw = base64.b64decode(v, validate=True)
    except ValueError as exc:
        raise ValueError("master_password_hash is geen geldige base64") from exc
    if len(raw) != 32:
        raise ValueError("master_password_hash moet 32 bytes zijn")
    return v


class VaultEnroll(BaseModel):
    """Wat de browser na client-side sleutelafleiding naar VaultX stuurt.

    Het master password zelf verlaat de browser nooit.
    """

    salt: str = Field(max_length=320, description="Gebruikte KDF-salt; moet het kluis-e-mailadres zijn")
    kdf: Literal[0, 1] = Field(0, description="0 = PBKDF2-SHA256, 1 = Argon2id")
    kdf_iterations: int
    kdf_memory: int | None = Field(None, description="Argon2id, in MiB")
    kdf_parallelism: int | None = None
    master_password_hash: str = Field(max_length=128, description="base64(PBKDF2(master key, wachtwoord, 1))")
    user_key: str = Field(max_length=1024, description="User key versleuteld met de master key (EncString)")
    public_key: str = Field(max_length=4096, description="RSA-publieke sleutel, SPKI DER in base64")
    private_key: str = Field(
        max_length=8192, description="Private key versleuteld met de user key (EncString)"
    )

    @field_validator("master_password_hash")
    @classmethod
    def _hash_is_32_bytes(cls, v: str) -> str:
        return _check_hash(v)

    @field_validator("user_key", "private_key")
    @classmethod
    def _enc_string(cls, v: str) -> str:
        if not ENC_STRING_TYPE2.match(v):
            raise ValueError("verwacht een EncString van type 2 (AES-256-CBC-HMAC)")
        return v

    @field_validator("public_key")
    @classmethod
    def _rsa_public_key(cls, v: str) -> str:
        try:
            key = load_der_public_key(base64.b64decode(v, validate=True))
        except ValueError as exc:
            raise ValueError("public_key is geen geldige SPKI-sleutel") from exc
        if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 2048:
            raise ValueError("public_key moet een RSA-sleutel van minstens 2048 bit zijn")
        return v

    @model_validator(mode="after")
    def _kdf_minimums(self) -> "VaultEnroll":
        self.kdf_memory, self.kdf_parallelism = check_kdf(
            self.kdf, self.kdf_iterations, self.kdf_memory, self.kdf_parallelism
        )
        return self


class VaultDeviceOut(ORMModel):
    id: UUID
    name: str
    type: int
    type_name: str = ""
    created_at: datetime
    last_seen_at: datetime
    revoked_at: datetime | None
    # Versie die de client meldde (Bitwarden-Client-Version of X-VaultX-Sync-Version).
    client_version: str | None = None
    client_name: str | None = None
    # Bitwarden-app ouder dan de versie die CI test (backlog 99); tested_version zegt welke.
    outdated: bool = False
    tested_version: str | None = None
    # Krijgt pushmeldingen via de relay van Bitwarden (plugin push, backlog 176).
    push: bool = False
    # Hoe de app de laatste keer aanmeldde (backlog 177): wachtwoord, api-sleutel, authentik ... of
    # passkey (de webkluis, backlog 264).
    login_via: str | None = None


class UnlockPasskeyOut(BaseModel):
    """Passkey die de kluis ontgrendelt (backlog 264). Nooit de ingepakte sleutel zelf."""

    model_config = {"from_attributes": True}

    id: UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None = None
    # Passkey die tussen apparaten synchroniseert (iCloud, Google, Bitwarden ...).
    backed_up: bool = False


class VaultStatusOut(BaseModel):
    enrolled: bool
    # E-mailadres waarmee je inlogt in de Bitwarden-client (en de KDF-salt).
    email: str | None
    # Waarom activeren (nog) niet kan, bv. geen e-mailadres in Authentik.
    blocked_reason: str | None = None
    server_url: str
    kdf: int | None = None
    kdf_iterations: int | None = None
    kdf_memory: int | None = None
    kdf_parallelism: int | None = None
    # Salt voor de sleutelafleiding bij het ontgrendelen in de browser (fase 7).
    kdf_salt: str | None = None
    enrolled_at: datetime | None = None
    revision_date: datetime | None = None
    item_count: int = 0
    trash_count: int = 0
    folder_count: int = 0
    note_count: int = 0
    # Tweestapsverificatie voor de Bitwarden-apps (fase 9)
    two_factor_enabled: bool = False
    two_factor_enabled_at: datetime | None = None
    # Welke tweede stappen er zijn: authenticator-app en/of beveiligingssleutels (WebAuthn).
    authenticator_enabled: bool = False
    security_keys: list["SecurityKeyOut"] = []
    # False als VaultX geen domeinnaam heeft (VAULTX_PUBLIC_URL op een IP-adres).
    security_keys_available: bool = False
    security_keys_rp_id: str | None = None
    # Passkeys die de kluis ontgrendelen (plugin kluis-passkey, backlog 264); leeg als de plugin uit staat.
    unlock_passkeys: list[UnlockPasskeyOut] = []
    devices: list[VaultDeviceOut] = []


class VaultUserSummary(BaseModel):
    """Kluisstatus van een gebruiker, voor beheerders (zonder inhoud)."""

    enrolled: bool
    email: str | None = None
    enrolled_at: datetime | None = None
    item_count: int = 0
    active_devices: int = 0


class VaultUnlock(BaseModel):
    """Ontgrendelen in de VaultX-webinterface, bv. om notities te lezen (fase 7)."""

    master_password_hash: str = Field(max_length=128, description="base64(PBKDF2(master key, wachtwoord, 1))")


class VaultUnlockOut(BaseModel):
    # User key, versleuteld met de master key: de browser pakt hem zelf uit.
    user_key: str
    # Generatie van de user key (backlog 202): de browser stuurt ze mee bij het schrijven van
    # notities en configs (X-VaultX-Key-Generation), zodat een vorige sleutel niets meer opslaat.
    key_generation: int = 1


class VaultPasswordChange(BaseModel):
    """Master password en/of sleutelafleiding wijzigen (fase 9).

    De browser pakt de user key uit met het huidige master password en pakt hem opnieuw
    in met de nieuwe master key. De user key zelf (en dus alle inhoud) blijft dezelfde.
    """

    current_master_password_hash: str = Field(max_length=128)
    kdf: Literal[0, 1]
    kdf_iterations: int
    kdf_memory: int | None = None
    kdf_parallelism: int | None = None
    master_password_hash: str = Field(max_length=128)
    user_key: str = Field(
        max_length=1024, description="Dezelfde user key, versleuteld met de nieuwe master key"
    )

    @field_validator("current_master_password_hash", "master_password_hash")
    @classmethod
    def _hash_is_32_bytes(cls, v: str) -> str:
        return _check_hash(v)

    @field_validator("user_key")
    @classmethod
    def _enc_string(cls, v: str) -> str:
        if not ENC_STRING_TYPE2.match(v):
            raise ValueError("verwacht een EncString van type 2 (AES-256-CBC-HMAC)")
        return v

    @model_validator(mode="after")
    def _kdf_minimums(self) -> "VaultPasswordChange":
        self.kdf_memory, self.kdf_parallelism = check_kdf(
            self.kdf, self.kdf_iterations, self.kdf_memory, self.kdf_parallelism
        )
        return self


class TwoFactorSetup(BaseModel):
    """Stap 1: master password bewijzen; VaultX maakt een nieuw TOTP-geheim aan."""

    master_password_hash: str = Field(max_length=128)


class TwoFactorSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class TwoFactorEnable(BaseModel):
    """Stap 2: een code uit de authenticator-app bewijst dat het geheim goed is overgenomen."""

    code: str = Field(min_length=6, max_length=16)


class TwoFactorEnableOut(BaseModel):
    # Eenmalig getoond: hiermee kom je binnen als je telefoon of sleutel weg is. Leeg als
    # tweestapsverificatie al aan stond (dan blijft de bestaande herstelcode geldig).
    recovery_code: str | None = None


class TwoFactorDisable(BaseModel):
    """Bewijs voor het weghalen van (een deel van) de tweede stap: master password plus
    een code uit de app, de herstelcode of een antwoord van een gekoppelde sleutel."""

    master_password_hash: str = Field(max_length=128)
    code: str | None = Field(
        default=None, min_length=6, max_length=64, description="Code uit de app of de herstelcode"
    )
    security_key: dict[str, Any] | None = Field(
        default=None, description="PublicKeyCredential (JSON) van navigator.credentials.get"
    )


class SecurityKeyOut(BaseModel):
    model_config = {"from_attributes": True}

    id: UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None = None
    # Passkey die tussen apparaten synchroniseert (in plaats van een vaste sleutel zoals een YubiKey).
    backed_up: bool = False


class SecurityKeyStart(BaseModel):
    master_password_hash: str = Field(max_length=128)


class SecurityKeyOptions(BaseModel):
    # Opties voor navigator.credentials.create/get (base64url-velden).
    options: dict[str, Any] | None


class SecurityKeyAdd(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    credential: dict[str, Any] = Field(
        description="PublicKeyCredential (JSON) van navigator.credentials.create"
    )


class SecurityKeyAdded(BaseModel):
    key: SecurityKeyOut
    recovery_code: str | None = None


class UnlockPasskeyStart(BaseModel):
    """Stap 1 van koppelen: het master password en, als tweestapsverificatie aan staat, de tweede stap
    (een code uit de app, de herstelcode of een antwoord van een gekoppelde beveiligingssleutel)."""

    master_password_hash: str = Field(max_length=128)
    code: str | None = Field(default=None, min_length=6, max_length=64)
    security_key: dict[str, Any] | None = Field(
        default=None, description="PublicKeyCredential (JSON) van navigator.credentials.get"
    )


class UnlockPasskeyOptions(BaseModel):
    # Opties voor navigator.credentials.create (base64url-velden), met extensions.prf.
    options: dict[str, Any]
    # Invoer voor PRF (base64url): de browser vraagt er meteen na het koppelen de sleutel mee op.
    prf_salt: str
    # De user key, versleuteld met de master key (zoals /me/vault/unlock): de browser pakt hem uit met het
    # master password en pakt hem opnieuw in met de sleutel uit de passkey.
    user_key: str


class UnlockPasskeyAdd(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    credential: dict[str, Any] = Field(
        description="PublicKeyCredential (JSON) van navigator.credentials.create, zonder PRF-uitvoer"
    )
    wrapped_user_key: str = Field(
        max_length=1024, description="De user key, versleuteld met HKDF van de PRF-uitvoer (EncString type 2)"
    )


class UnlockPasskeyChallenge(BaseModel):
    # Opties voor navigator.credentials.get, met extensions.prf.eval.first.
    options: dict[str, Any]


class UnlockPasskeyOpen(BaseModel):
    credential: dict[str, Any] = Field(
        description="PublicKeyCredential (JSON) van navigator.credentials.get, zonder PRF-uitvoer"
    )


class UnlockPasskeyOpened(BaseModel):
    # De user key, versleuteld met de sleutel uit de passkey: de browser pakt hem zelf uit.
    wrapped_user_key: str
    key_generation: int = 1


class VaultReset(BaseModel):
    """Kluis verwijderen. Zonder master password (vergeten) moet de sessie net ingelogd zijn."""

    master_password_hash: str | None = Field(default=None, max_length=128)

    @field_validator("master_password_hash")
    @classmethod
    def _hash_is_32_bytes(cls, v: str | None) -> str | None:
        return _check_hash(v) if v else None


VaultStatusOut.model_rebuild()
