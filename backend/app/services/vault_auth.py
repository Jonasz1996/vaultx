"""Inloggen van Bitwarden-clients op een VaultX-kluis.

Flow (zoals de officiële clients het doen):
1. prelogin: de client vraagt KDF-instellingen en salt op voor een e-mailadres;
2. de client leidt lokaal de master key af en stuurt een afgeleide hash naar
   /identity/connect/token (grant_type=password);
3. VaultX controleert die hash, en daarnaast of de VaultX-gebruiker nog actief
   is. Authentik blijft zo de baas over wie binnen mag: een gebruiker die in
   VaultX gedeactiveerd is, kan ook zijn kluis niet meer openen of verversen;
4. VaultX geeft een kortlevend access token (JWT, HS256) en een refresh token
   per apparaat. Het access token bevat de security stamp; wijzigt die (bv. bij
   het resetten van de kluis), dan zijn alle tokens meteen ongeldig.
"""

from __future__ import annotations

import hmac
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import OctKey
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.i18n import N_, _
from app.core.security import (
    SealedSecretError,
    derive_key,
    dummy_master_password_hash,
    hash_token,
    new_token,
    open_secret,
    pkce_challenge,
    verify_master_password,
)
from app.models import User, VaultAccount, VaultDevice, VaultSsoCode
from app.repositories import UserRepository, VaultAccountRepository, VaultDeviceRepository
from app.services import ntfy, totp
from app.services.audit import AuditService
from app.services.lockout import count_failure
from app.services.principal import Actor
from app.services.webauthn import SCOPE_VAULT, WebAuthnError, WebAuthnService

DEFAULT_KDF_ITERATIONS = 600_000
# "Onthoud mij" bij tweestapsverificatie: zo lang vraagt een apparaat geen code meer.
REMEMBER_DAYS = 30

# Prelogin van een onbekend adres (backlog 157): (kdf, iteraties, geheugen in MiB, parallelisme).
# Enkel de twee instellingen die de webkluis zelf maakt: PBKDF2 bij het aanmaken, Argon2id met de
# Bitwarden-standaard na een wijziging. Zo kan elk antwoord ook van een echt account komen, en
# weigeren de Invuller en de webkluis het niet als te zwak (Bitwarden zelf geeft ook 5.000 en
# 100.000 iteraties, die VaultX nooit bewaart). PBKDF2 staat er twee keer: het komt vaker voor.
UNKNOWN_KDF_PRESETS: tuple[tuple[int, int, int | None, int | None], ...] = (
    (0, DEFAULT_KDF_ITERATIONS, None, None),
    (0, DEFAULT_KDF_ITERATIONS, None, None),
    (1, 3, 64, 4),
)


def totp_context(user_id: UUID) -> str:
    return f"vault-totp:{user_id}"


# Het geheim van de authenticator-app gaat niet open met deze VAULTX_SECRET_KEY (docs/backup.md).
VAULT_TOTP_UNREADABLE = N_(
    "The code of your authenticator app can't be checked on this server: VAULTX_SECRET_KEY "
    "changed since you linked the app. Sign in with your recovery code, or ask an administrator "
    "to turn off the second step of your vault (python -m app.cli reset-vault-2fa)."
)


def api_key_context(user_id: UUID) -> str:
    return f"vault-api-key:{user_id}"


# Het geheim van de API-sleutel gaat niet open met deze VAULTX_SECRET_KEY (docs/backup.md).
API_KEY_UNREADABLE = N_(
    "This API key can't be checked on this server: VAULTX_SECRET_KEY changed since it was "
    "created. Create a new one in the web vault (Account > API key > Renew)."
)


def clear_two_factor(account: VaultAccount) -> None:
    """Zet tweestapsverificatie uit (de beveiligingssleutels wist clear_vault_two_factor, de
    onthouden toestellen forget_remembered_devices)."""
    account.totp_secret = None
    account.totp_pending = None
    account.totp_last_step = None
    account.recovery_code_hash = None
    account.two_factor_enabled_at = None


async def forget_remembered_devices(db: AsyncSession, user_id: UUID) -> int:
    """*2FA onthouden* vervalt op elk toestel van deze gebruiker (backlog 147, zoals Vaultwarden
    1.37.3): na elke wijziging van de tweede stap (erbij, weg, uit, herstelcode gebruikt) vraagt elk
    toestel opnieuw een code. Wie een gelekte authenticator vervangt, sluit zo ook een toestel buiten
    dat de oude code onthield. Geeft het aantal toestellen dat het onthield."""
    result = await db.execute(
        update(VaultDevice)
        .where(VaultDevice.user_id == user_id, VaultDevice.remember_token_hash.is_not(None))
        .values(remember_token_hash=None, remember_until=None)
    )
    return int(getattr(result, "rowcount", 0) or 0)


async def clear_vault_two_factor(db: AsyncSession, settings: Settings, account: VaultAccount) -> int:
    """Alles uit: authenticator-app, herstelcode, de beveiligingssleutels van de kluis en de
    onthouden toestellen. Geeft het aantal toestellen dat de tweede stap onthield."""
    clear_two_factor(account)
    await WebAuthnService(db, settings).delete_all(account.user_id, SCOPE_VAULT)
    return await forget_remembered_devices(db, account.user_id)


# Bitwarden DeviceType, voor leesbare apparaatnamen in de UI en de auditlog.
DEVICE_TYPES = {
    0: "Android",
    1: "iOS",
    2: N_("Chrome extension"),
    3: N_("Firefox extension"),
    4: N_("Opera extension"),
    5: N_("Edge extension"),
    6: "Windows-desktop",
    7: "macOS-desktop",
    8: "Linux-desktop",
    9: "Chrome",
    10: "Firefox",
    11: "Opera",
    12: "Edge",
    13: "Internet Explorer",
    14: N_("Unknown browser"),
    15: "Android (Amazon)",
    16: "Windows (UWP)",
    17: "Safari",
    18: "Vivaldi",
    19: N_("Vivaldi extension"),
    20: N_("Safari extension"),
    21: "SDK",
    22: "Server",
    23: "Windows-CLI",
    24: "macOS-CLI",
    25: "Linux-CLI",
    26: "DuckDuckGo",
}


def device_type_name(device_type: int) -> str:
    return DEVICE_TYPES.get(device_type, f"Type {device_type}")


class IdentityError(Exception):
    """Fout in /identity: wordt als OAuth-fout (400) met Bitwarden-ErrorModel teruggegeven."""

    def __init__(
        self,
        error: str,
        message: str,
        description: str | None = None,
        extra: dict | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.error = error
        self.message = message
        self.description = description or error
        # Extra velden in het antwoord, bv. TwoFactorProviders2 als een tweede stap nodig is.
        self.extra = extra or {}


class TwoFactorProvider:
    """Bitwarden TwoFactorProviderType (enkel wat VaultX ondersteunt)."""

    AUTHENTICATOR = 0
    REMEMBER = 5
    WEBAUTHN = 7
    RECOVERY_CODE = 8


@dataclass(slots=True)
class TwoFactorInput:
    provider: int | None
    token: str
    remember: bool


def two_factor_required(account: VaultAccount, webauthn_options: dict | None = None) -> IdentityError:
    """Antwoord "tweede stap nodig" met de methodes die deze kluis heeft. Voor een sleutel
    (provider 7) staan de opties voor navigator.credentials.get erbij, met een nieuwe challenge."""
    providers: dict[str, dict | None] = {}
    if account.totp_secret is not None:
        providers[str(TwoFactorProvider.AUTHENTICATOR)] = None
    if webauthn_options is not None:
        providers[str(TwoFactorProvider.WEBAUTHN)] = webauthn_options
    if not providers:
        # Enkel sleutels, maar VaultX heeft (nu) geen domeinnaam: de clients tonen dan nog
        # altijd de knop voor de herstelcode.
        providers[str(TwoFactorProvider.AUTHENTICATOR)] = None
    return IdentityError(
        "invalid_grant",
        _("Two-step login is required."),
        "Two factor required.",
        extra={
            "TwoFactorProviders": [int(k) for k in providers],
            "TwoFactorProviders2": providers,
            "MasterPasswordPolicy": {"Object": "masterPasswordPolicy"},
            "Email": account.email,
        },
    )


class VaultAuthError(Exception):
    """Ongeldig of verlopen access token: de client moet verversen of opnieuw inloggen."""


@dataclass(slots=True)
class PreloginData:
    kdf: int
    iterations: int
    memory: int | None
    parallelism: int | None
    salt: str


@dataclass(slots=True)
class TokenGrant:
    access_token: str
    expires_in: int
    refresh_token: str | None
    account: VaultAccount
    # "Onthoud dit apparaat" na tweestapsverificatie; de client stuurt het later terug.
    two_factor_token: str | None = None
    # Ontgrendelen met een passkey (backlog 264): de user key, ingepakt met de sleutel uit die passkey.
    passkey_key: str | None = None


@dataclass(slots=True)
class VaultCaller:
    """Een geauthenticeerde Bitwarden-client."""

    user: User
    account: VaultAccount
    device: VaultDevice
    meta: RequestMeta

    @property
    def actor(self) -> Actor:
        return Actor.for_user(self.user, self.meta)

    @property
    def client_label(self) -> str:
        return f"{device_type_name(self.device.type)}: {self.device.name}"


def normalize_email(email: str) -> str:
    return email.strip().lower()


def unknown_prelogin(secret_key: str, email: str) -> PreloginData:
    """KDF-instellingen voor een adres zonder kluis, zoals Bitwarden het doet: vast per adres
    (een HMAC met een eigen sleutel afgeleid van VAULTX_SECRET_KEY), dus elke vraag naar hetzelfde
    adres krijgt hetzelfde antwoord, en verspreid over de instellingen die echte accounts hebben.
    Vroeger kreeg elk onbekend adres PBKDF2, waardoor een account met Argon2id opviel."""
    key = derive_key(secret_key, "vaultx/prelogin-kdf/v1")
    digest = hmac.new(key, email.encode(), "sha256").digest()
    preset = UNKNOWN_KDF_PRESETS[int.from_bytes(digest[:8], "big") % len(UNKNOWN_KDF_PRESETS)]
    kdf, iterations, memory, parallelism = preset
    return PreloginData(kdf, iterations, memory, parallelism, email)


class VaultTokens:
    """Ondertekenen en controleren van de access tokens voor Bitwarden-clients."""

    ALGORITHM = "HS256"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.key = OctKey.import_key(
            derive_key(settings.secret_key.get_secret_value(), "vaultx/vault-access-token/v1")
        )
        self.issuer = f"{settings.public_url}|login"

    def issue(
        self, user: User, account: VaultAccount, device: VaultDevice, client_id: str
    ) -> tuple[str, int]:
        lifetime = self.settings.vault_access_token_minutes * 60
        now = int(time.time())
        claims = {
            "nbf": now,
            "iat": now,
            "exp": now + lifetime,
            "iss": self.issuer,
            # De clients lezen deze claims uit het token (zonder handtekening te controleren).
            "sub": str(account.user_id),
            "email": account.email,
            "email_verified": True,
            "name": user.display_name or user.username or account.email,
            "premium": True,
            "sstamp": account.security_stamp,
            "device": str(device.id),
            "devicetype": str(device.type),
            "client_id": client_id,
            "scope": ["api", "offline_access"],
            "amr": ["Application"],
        }
        return jwt.encode({"alg": self.ALGORITHM}, claims, self.key), lifetime

    def verify(self, token: str) -> dict:
        try:
            decoded = jwt.decode(token, self.key, algorithms=[self.ALGORITHM])
            jwt.JWTClaimsRegistry(
                iss={"essential": True, "value": self.issuer},
                exp={"essential": True},
                sub={"essential": True},
                sstamp={"essential": True},
                device={"essential": True},
                leeway=30,
            ).validate(decoded.claims)
        except (JoseError, ValueError) as exc:
            raise VaultAuthError(_("Invalid access token")) from exc
        return decoded.claims


# Versie die een client meldt (Bitwarden-Client-Version, X-VaultX-Sync-Version): strikt formaat.
CLIENT_VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}(?:-[0-9A-Za-z.-]{1,16})?$")


def clean_client_version(value: str | None) -> str | None:
    value = (value or "").strip()
    return value if CLIENT_VERSION.match(value) else None


# Bitwarden-versie die CI bij elke PR test (vaste @bitwarden/cli uit .github/bitwarden-cli-version;
# een test houdt beide gelijk). De wekelijkse workflow bitwarden-latest test ook de nieuwste en opent
# een PR die beide samen ophoogt als die slaagt (.github/scripts/bitwarden_tested.py, backlog 112).
# Een app die een oudere versie meldt, krijgt een melding in Mijn kluis > apparaten (backlog 99).
BITWARDEN_TESTED = "2026.11.1"


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split("-", 1)[0].split("."))


def bitwarden_outdated(version: str | None, client_name: str | None) -> bool:
    """True als een Bitwarden-app (niet VaultX Sync of VaultX Invuller) een versie ouder dan
    BITWARDEN_TESTED meldt."""
    version = clean_client_version(version)
    # Eigen clients (vaultx-sync, vaultx-invuller) hebben hun eigen versienummers.
    if version is None or (client_name or "").startswith("vaultx-"):
        return False
    return _numbers(version) < _numbers(BITWARDEN_TESTED)


_CLIENT_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


def note_client_version(device: VaultDevice, version: str | None, name: str | None = None) -> bool:
    """Versie (en welke client: ``vaultx-sync``, of de Bitwarden-Client-Name zoals ``browser``)
    op het apparaat zetten als ze geldig en anders is; True als er iets veranderde."""
    version = clean_client_version(version)
    # Zonder naam (bv. verversen zonder header): de bekende naam houden.
    name = (name or device.client_name or "bitwarden").strip().lower()
    if version is None or not _CLIENT_NAME.match(name):
        return False
    if device.client_version == version and device.client_name == name:
        return False
    device.client_version = version
    device.client_name = name
    return True


class VaultAuthService:
    # Door de identity-route gezet uit Bitwarden-Client-Version en -Name (geen geheim).
    client_version: str | None = None
    client_name: str | None = None

    async def _count_failure(self, account: VaultAccount, now: datetime) -> bool:
        return await count_failure(
            self.db,
            account,
            max_failed=self.settings.vault_max_failed_logins,
            lockout_minutes=self.settings.vault_lockout_minutes,
            now=now,
        )

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.accounts = VaultAccountRepository(db)
        self.devices = VaultDeviceRepository(db)
        self.users = UserRepository(db)
        self.audit = AuditService(db)
        self.tokens = VaultTokens(settings)
        self.webauthn = WebAuthnService(db, settings)

    async def _two_factor_required(self, account: VaultAccount) -> IdentityError:
        creds = await self.webauthn.credentials(account.user_id, SCOPE_VAULT)
        return two_factor_required(
            account, self.webauthn.assertion_options(account.user_id, SCOPE_VAULT, creds)
        )

    async def prelogin(self, email: str) -> PreloginData:
        email = normalize_email(email)
        account = await self.accounts.by_email(email)
        if account is None:
            # Geen verschil tussen bestaande en onbekende adressen (backlog 157).
            return unknown_prelogin(self.settings.secret_key.get_secret_value(), email)
        return PreloginData(
            account.kdf_type,
            account.kdf_iterations,
            account.kdf_memory,
            account.kdf_parallelism,
            account.kdf_salt,
        )

    async def password_grant(
        self,
        *,
        username: str,
        password_hash: str,
        client_id: str,
        device_identifier: str,
        device_name: str,
        device_type: int,
        meta: RequestMeta,
        two_factor: TwoFactorInput | None = None,
    ) -> TokenGrant:
        email = normalize_email(username)
        account = await self.accounts.by_email(email)
        stored = account.master_password_hash if account else dummy_master_password_hash()
        valid = await run_in_threadpool(verify_master_password, password_hash, stored)
        now = datetime.now(UTC)

        if account is None:
            await self.audit.record(
                "vault.login",
                Actor.anonymous(meta),
                outcome="failure",
                target_type="vault",
                details={"reason": _("unknown email address"), "client": device_type_name(device_type)},
            )
            await self.db.commit()
            raise IdentityError(
                "invalid_grant",
                _("Email address or master password is incorrect."),
                "invalid_username_or_password",
            )

        account = await self.accounts.lock(account.user_id)
        assert account is not None
        user = await self.users.get(account.user_id)
        assert user is not None
        actor = Actor.for_user(user, meta)

        if account.locked_until is not None and account.locked_until > now:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={"reason": _("temporarily locked"), "client": device_type_name(device_type)},
            )
            await self.db.commit()
            raise IdentityError(
                "invalid_grant",
                _("Too many failed attempts. Try again in a few minutes."),
                "account_locked",
            )

        if not valid:
            details = {"reason": _("wrong master password"), "client": device_type_name(device_type)}
            if await self._count_failure(account, now):
                details["locked_until"] = account.locked_until.isoformat()
            await self.audit.record(
                "vault.login",
                actor,
                outcome="failure",
                target_type="vault",
                target_id=account.user_id,
                details=details,
            )
            await self.db.commit()
            raise IdentityError(
                "invalid_grant",
                _("Email address or master password is incorrect."),
                "invalid_username_or_password",
            )

        if not user.is_active:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={"reason": _("user deactivated"), "client": device_type_name(device_type)},
            )
            await self.db.commit()
            raise IdentityError("invalid_grant", _("Your VaultX account is deactivated."), "user_disabled")

        device = await self.devices.by_identifier(account.user_id, device_identifier)
        remember_token: str | None = None
        two_factor_method: str | None = None
        if account.two_factor_enabled:
            two_factor_method, remember_token = await self._second_step(
                account, actor, device, two_factor, device_type, now
            )

        return await self._issue(
            account,
            user,
            actor,
            device,
            client_id=client_id,
            device_identifier=device_identifier,
            device_name=device_name,
            device_type=device_type,
            now=now,
            remember_token=remember_token,
            extra={"two_factor": two_factor_method} if two_factor_method else {},
            login_via="wachtwoord",
        )

    async def _issue(
        self,
        account: VaultAccount,
        user: User,
        actor: Actor,
        device: VaultDevice | None,
        *,
        client_id: str,
        device_identifier: str,
        device_name: str,
        device_type: int,
        now: datetime,
        remember_token: str | None = None,
        extra: dict[str, Any] | None = None,
        login_via: str | None = None,
    ) -> TokenGrant:
        """Geslaagde login: apparaat registreren of bijwerken, refresh token, audit, access token."""
        account.failed_logins = 0
        account.locked_until = None
        refresh_token = new_token()
        is_new = device is None
        if device is None:
            device = self.devices.add(
                VaultDevice(
                    user_id=account.user_id,
                    identifier=device_identifier,
                    name=device_name,
                    type=device_type,
                    refresh_token_hash=hash_token(refresh_token),
                    created_at=now,
                    last_seen_at=now,
                )
            )
        else:
            # Opnieuw inloggen op hetzelfde apparaat: nieuw refresh token, oude vervalt.
            device.name = device_name
            device.type = device_type
            device.refresh_token_hash = hash_token(refresh_token)
            device.last_seen_at = now
            device.revoked_at = None
        if remember_token is not None:
            device.remember_token_hash = hash_token(remember_token)
            device.remember_until = now + timedelta(days=REMEMBER_DAYS)
        if login_via is not None:
            device.login_via = login_via
        note_client_version(device, self.client_version, self.client_name)
        await self.db.flush()
        await self.audit.record(
            "vault.login",
            actor,
            target_type="vault",
            target_id=account.user_id,
            details={
                "client": device_type_name(device_type),
                "device": device_name,
                "device_id": str(device.id),
                **(extra or {}),
            },
        )
        await self.db.commit()
        if is_new:
            # ntfy (plugin): enkel het soort toestel, nooit de naam die de client meegeeft (die kan
            # "iPhone van ..." zijn) of wie.
            ntfy.later(
                self.settings,
                f"toestel:{device.id}",
                _("New device on a vault"),
                _(
                    (
                        "A new device ({value}) signed in to a vault. Wasn't that you? Revoke it at My "
                        "vault > Apps, devices and security and change your master password."
                    ),
                    value=device_type_name(device_type),
                ),
                priority=ntfy.WAARSCHUWING,
                tags=("iphone",),
                click="/vault/settings",
            )
        access_token, expires_in = self.tokens.issue(user, account, device, client_id)
        return TokenGrant(access_token, expires_in, refresh_token, account, remember_token)

    async def api_key_grant(
        self,
        *,
        client_id: str,
        client_secret: str,
        device_identifier: str,
        device_name: str,
        device_type: int,
        meta: RequestMeta,
    ) -> TokenGrant:
        """`bw login --apikey`: client_id "user.<user_id>" en het geheim uit de API-sleutel.

        Zoals bij Bitwarden zonder tweede stap: de sleutel is zelf een sterk geheim, en de kluis
        blijft versleuteld tot `bw unlock` met het master password."""
        bad = IdentityError("invalid_client", _("API key is incorrect."))
        try:
            user_id = UUID(client_id.removeprefix("user."))
        except ValueError:
            raise bad from None
        if not client_id.startswith("user."):
            raise bad
        account = await self.accounts.lock(user_id)
        now = datetime.now(UTC)
        if account is None or account.api_key is None:
            await self.audit.record(
                "vault.login",
                Actor.anonymous(meta),
                outcome="failure",
                target_type="vault",
                details={"reason": _("unknown API key"), "client": device_type_name(device_type)},
            )
            await self.db.commit()
            raise bad
        user = await self.users.get(account.user_id)
        assert user is not None
        actor = Actor.for_user(user, meta)
        details = {"client": device_type_name(device_type), "method": "api_key"}
        if account.locked_until is not None and account.locked_until > now:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("temporarily locked")},
            )
            await self.db.commit()
            raise IdentityError("invalid_grant", _("Too many failed attempts. Try again in a few minutes."))
        try:
            stored = open_secret(
                self.settings.secret_key.get_secret_value(), account.api_key, api_key_context(account.user_id)
            )
        except SealedSecretError:
            # Andere VAULTX_SECRET_KEY: niet na te kijken, dus ook geen poging voor de vergrendeling.
            await self.audit.record(
                "vault.login",
                actor,
                outcome="failure",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("API key can't be opened (VAULTX_SECRET_KEY)")},
            )
            await self.db.commit()
            raise IdentityError("invalid_client", _(API_KEY_UNREADABLE)) from None
        if not hmac.compare_digest(stored.encode(), client_secret.encode()):
            if await self._count_failure(account, now):
                details["locked_until"] = account.locked_until.isoformat()
            await self.audit.record(
                "vault.login",
                actor,
                outcome="failure",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("wrong API key secret")},
            )
            await self.db.commit()
            raise bad
        if not user.is_active:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("user deactivated")},
            )
            await self.db.commit()
            raise IdentityError("invalid_grant", _("Your VaultX account is deactivated."), "user_disabled")
        device = await self.devices.by_identifier(account.user_id, device_identifier)
        return await self._issue(
            account,
            user,
            actor,
            device,
            client_id="cli",
            device_identifier=device_identifier,
            device_name=device_name,
            device_type=device_type,
            now=now,
            extra={"method": "api_key"},
            login_via="api-sleutel",
        )

    async def _second_step(
        self,
        account: VaultAccount,
        actor: Actor,
        device: VaultDevice | None,
        two_factor: TwoFactorInput | None,
        device_type: int,
        now: datetime,
    ) -> tuple[str, str | None]:
        """Tweede stap na een juist master password. Geeft (methode, nieuw onthoud-token) terug,
        of gooit IdentityError: zonder code de vraag om een code, met een foute code een fout
        die meetelt voor de vergrendeling (net als een fout master password)."""
        if two_factor is None or not two_factor.token:
            raise await self._two_factor_required(account)
        if two_factor.provider == TwoFactorProvider.REMEMBER:
            if (
                device is not None
                and device.remember_token_hash is not None
                and device.remember_until is not None
                and device.remember_until > now
                and hmac.compare_digest(device.remember_token_hash, hash_token(two_factor.token))
            ):
                return _("remembered device"), None
            # Verlopen of onbekend: gewoon opnieuw om een code vragen (zoals Bitwarden).
            raise await self._two_factor_required(account)

        method: str | None = None
        if two_factor.provider == TwoFactorProvider.AUTHENTICATOR and account.totp_secret is not None:
            try:
                secret = open_secret(
                    self.settings.secret_key.get_secret_value(),
                    account.totp_secret,
                    totp_context(account.user_id),
                )
            except SealedSecretError:
                # Andere VAULTX_SECRET_KEY dan bij het koppelen: geen fout van de gebruiker, dus geen
                # poging voor de vergrendeling, en een uitleg in plaats van een interne fout.
                await self.audit.record(
                    "vault.login",
                    actor,
                    outcome="failure",
                    target_type="vault",
                    target_id=account.user_id,
                    details={
                        "reason": _("second step can't be opened (VAULTX_SECRET_KEY)"),
                        "client": device_type_name(device_type),
                    },
                )
                await self.db.commit()
                raise IdentityError("invalid_grant", _(VAULT_TOTP_UNREADABLE), "invalid_two_factor") from None
            step = totp.verify(secret, two_factor.token, account.totp_last_step)
            if step is not None:
                account.totp_last_step = step
                method = "authenticator"
        elif two_factor.provider == TwoFactorProvider.WEBAUTHN:
            try:
                cred = await self.webauthn.verify(account.user_id, SCOPE_VAULT, two_factor.token)
                method = _("security key ({name})", name=cred.name)
            except WebAuthnError:
                method = None
        elif two_factor.provider == TwoFactorProvider.RECOVERY_CODE and account.recovery_code_hash:
            given = hash_token(totp.normalize_recovery_code(two_factor.token))
            if hmac.compare_digest(given, account.recovery_code_hash):
                # Zoals bij Bitwarden: de herstelcode zet tweestapsverificatie uit.
                forgotten = await clear_vault_two_factor(self.db, self.settings, account)
                details: dict[str, Any] = {
                    "reason": _("recovery code used"),
                    "client": device_type_name(device_type),
                }
                if forgotten:
                    details["remember_revoked"] = forgotten
                await self.audit.record(
                    "vault.2fa.disable",
                    actor,
                    target_type="vault",
                    target_id=account.user_id,
                    details=details,
                )
                method = "herstelcode"
        if method is None:
            details = {"reason": _("wrong code (two-step login)"), "client": device_type_name(device_type)}
            if await self._count_failure(account, now):
                details["locked_until"] = account.locked_until.isoformat()
            await self.audit.record(
                "vault.login",
                actor,
                outcome="failure",
                target_type="vault",
                target_id=account.user_id,
                details=details,
            )
            await self.db.commit()
            raise IdentityError("invalid_grant", _("The code is invalid. Try again."), "invalid_two_factor")
        new_remember = new_token() if two_factor.remember and account.two_factor_enabled else None
        return method, new_remember

    async def sso_grant(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
        client_id: str,
        device_identifier: str,
        device_name: str,
        device_type: int,
        meta: RequestMeta,
        two_factor: TwoFactorInput | None = None,
    ) -> TokenGrant:
        """Bitwarden-apps via Authentik (plugin bitwarden-sso, backlog 177): de eenmalige code van na
        Authentik inruilen (``grant_type=authorization_code``), met de PKCE-verifier van de app.

        Klopt de code, de app, de terugkeer-URL of de verifier niet, dan vervalt de code. Daarna
        dezelfde stappen als na een juist master password: vergrendeling, actief account, de tweede
        stap van de kluis (met dezelfde code opnieuw) en een nieuw apparaat of token. De kluis blijft
        versleuteld: de app vraagt daarna het master password om te ontgrendelen."""
        from app import plugins
        from app.services.bitwarden_sso import NO_VAULT, OFF, PLUGIN

        invalid = IdentityError(
            "invalid_grant",
            _("This sign-in code is invalid or expired. Sign in again through Authentik."),
            "invalid_grant",
        )
        now = datetime.now(UTC)
        row = await self.db.scalar(
            select(VaultSsoCode).where(VaultSsoCode.code_hash == hash_token(code)).with_for_update()
        )
        if row is None or row.expires_at <= now:
            raise invalid
        if (
            row.client_id != client_id
            or row.redirect_uri != redirect_uri
            or not hmac.compare_digest(pkce_challenge(code_verifier), row.code_challenge)
        ):
            # Een onderschepte code zonder de verifier van de app: weg ermee.
            await self.db.delete(row)
            await self.db.commit()
            raise invalid
        if row.error is not None or row.user_id is None:
            message = row.error or invalid.message
            await self.db.delete(row)
            await self.db.commit()
            raise IdentityError("invalid_grant", message, "sso_failed")
        if not plugins.is_enabled(PLUGIN, self.settings):
            await self.db.delete(row)
            await self.db.commit()
            raise IdentityError("invalid_grant", _(OFF), "sso_off")

        account = await self.accounts.lock(row.user_id)
        user = await self.users.get(row.user_id)
        if account is None or user is None:
            await self.db.delete(row)
            await self.db.commit()
            raise IdentityError("invalid_grant", _(NO_VAULT), "sso_failed")
        actor = Actor.for_user(user, meta)
        details: dict[str, Any] = {"via": "authentik", "client": device_type_name(device_type)}
        if account.locked_until is not None and account.locked_until > now:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("temporarily locked")},
            )
            await self.db.commit()
            raise IdentityError(
                "invalid_grant",
                _("Too many failed attempts. Try again in a few minutes."),
                "account_locked",
            )
        if not user.is_active:
            await self.db.delete(row)
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("user deactivated")},
            )
            await self.db.commit()
            raise IdentityError("invalid_grant", _("Your VaultX account is deactivated."), "user_disabled")

        device = await self.devices.by_identifier(account.user_id, device_identifier)
        remember_token: str | None = None
        two_factor_method: str | None = None
        if account.two_factor_enabled:
            # Zoals Bitwarden: Authentik vervangt het master password bij het aanmelden, niet de
            # tweede stap van de kluis. Zonder (juiste) code blijft de code geldig voor een nieuwe poging.
            two_factor_method, remember_token = await self._second_step(
                account, actor, device, two_factor, device_type, now
            )
        idp_mfa = row.idp_mfa
        await self.db.delete(row)
        extra: dict[str, Any] = {"via": "authentik"}
        if two_factor_method:
            extra["two_factor"] = two_factor_method
        if idp_mfa:
            extra["idp_mfa"] = True
        return await self._issue(
            account,
            user,
            actor,
            device,
            client_id=client_id,
            device_identifier=device_identifier,
            device_name=device_name,
            device_type=device_type,
            now=now,
            remember_token=remember_token,
            extra=extra,
            login_via="authentik",
        )

    async def auth_request_grant(
        self,
        *,
        username: str,
        access_code: str,
        auth_request_id: str,
        client_id: str,
        device_identifier: str,
        device_name: str,
        device_type: int,
        meta: RequestMeta,
        two_factor: TwoFactorInput | None = None,
    ) -> TokenGrant:
        """Inloggen met apparaat (plugin inloggen-met-apparaat, backlog 194): ``grant_type=password`` met
        de toegangscode als wachtwoord en ``authRequest=<id>``, zoals de Bitwarden-apps.

        Zoals Bitwarden (AuthRequest.IsValidForAuthentication): beantwoord en goedgekeurd, niet verlopen
        (15 minuten), nog niet gebruikt, van deze kluis en de toegangscode klopt (constante tijd). Strenger:
        enkel het toestel dat aanvroeg. De tweede stap van de kluis blijft gelden, zoals bij Vaultwarden;
        zonder (juiste) code blijft de aanvraag geldig voor een nieuwe poging."""
        from app import plugins
        from app.models import VaultAuthRequest
        from app.services.vault_auth_requests import LOGIN_VIA, OFF, PLUGIN, is_expired

        invalid = IdentityError(
            "invalid_grant",
            _("This sign-in request is invalid, expired or already used. Request again."),
            "invalid_auth_request",
        )
        if not plugins.is_enabled(PLUGIN, self.settings):
            raise IdentityError("invalid_grant", _(OFF), "auth_request_off")
        try:
            request_id = UUID(auth_request_id)
        except ValueError:
            raise invalid from None
        now = datetime.now(UTC)
        details: dict[str, Any] = {"via": _("other device"), "client": device_type_name(device_type)}
        account = await self.accounts.by_email(normalize_email(username))
        if account is None:
            await self.audit.record(
                "vault.login",
                Actor.anonymous(meta),
                outcome="failure",
                target_type="vault",
                details={**details, "reason": _("unknown email address")},
            )
            await self.db.commit()
            raise invalid
        account = await self.accounts.lock(account.user_id)
        assert account is not None
        user = await self.users.get(account.user_id)
        assert user is not None
        actor = Actor.for_user(user, meta)
        if account.locked_until is not None and account.locked_until > now:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("temporarily locked")},
            )
            await self.db.commit()
            raise IdentityError(
                "invalid_grant",
                _("Too many failed attempts. Try again in a few minutes."),
                "account_locked",
            )
        row = await self.db.scalar(
            select(VaultAuthRequest).where(VaultAuthRequest.id == request_id).with_for_update()
        )
        if (
            row is None
            or row.user_id != account.user_id
            or row.approved is not True
            or row.response_date is None
            or row.authentication_date is not None
            or is_expired(row, now)
            or row.device_identifier != device_identifier
            or not hmac.compare_digest(row.access_code_hash, hash_token(access_code))
        ):
            failed = {**details, "reason": _("invalid, expired or used sign-in request")}
            if await self._count_failure(account, now):
                failed["locked_until"] = account.locked_until.isoformat()
            await self.audit.record(
                "vault.login",
                actor,
                outcome="failure",
                target_type="vault",
                target_id=account.user_id,
                details=failed,
            )
            await self.db.commit()
            raise invalid
        if not user.is_active:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("user deactivated")},
            )
            await self.db.commit()
            raise IdentityError("invalid_grant", _("Your VaultX account is deactivated."), "user_disabled")

        device = await self.devices.by_identifier(account.user_id, device_identifier)
        remember_token: str | None = None
        extra: dict[str, Any] = {"via": _("other device"), "request": str(row.id)}
        if account.two_factor_enabled:
            two_factor_method, remember_token = await self._second_step(
                account, actor, device, two_factor, device_type, now
            )
            extra["two_factor"] = two_factor_method
        row.authentication_date = now
        return await self._issue(
            account,
            user,
            actor,
            device,
            client_id=client_id,
            device_identifier=device_identifier,
            device_name=device_name,
            device_type=device_type,
            now=now,
            remember_token=remember_token,
            extra=extra,
            login_via=LOGIN_VIA,
        )

    async def passkey_grant(
        self,
        *,
        username: str,
        device_response: str,
        client_id: str,
        device_identifier: str,
        device_name: str,
        device_type: int,
        meta: RequestMeta,
    ) -> TokenGrant:
        """De webkluis ontgrendelen met een passkey (plugin kluis-passkey, backlog 264):
        ``grant_type=webauthn`` met het antwoord van de passkey op een challenge die enkel een VaultX-sessie
        krijgt (``/api/v1/me/vault/unlock-passkeys/challenge``). Gebruikersverificatie is verplicht; dat
        is samen met de sessie al meer dan twee factoren, dus de tweede stap van de kluis komt er niet bij
        (zoals bij Bitwarden). De token-JSON krijgt de ingepakte user key van die passkey mee."""
        from app import plugins
        from app.services.passkey_unlock import PLUGIN, usable
        from app.services.webauthn import SCOPE_UNLOCK

        if not plugins.is_enabled(PLUGIN, self.settings):
            raise IdentityError(
                "invalid_grant", _("Unlocking with a passkey is off on this server."), "passkey_off"
            )
        refused = IdentityError("invalid_grant", _("This passkey was not accepted."), "invalid_passkey")
        account = await self.accounts.by_email(normalize_email(username))
        if account is None:
            await self.audit.record(
                "vault.login",
                Actor.anonymous(meta),
                outcome="failure",
                target_type="vault",
                details={
                    "reason": _("unknown email address"),
                    "via": "passkey",
                    "client": device_type_name(device_type),
                },
            )
            await self.db.commit()
            raise refused
        account = await self.accounts.lock(account.user_id)
        assert account is not None
        user = await self.users.get(account.user_id)
        assert user is not None
        actor = Actor.for_user(user, meta)
        now = datetime.now(UTC)
        details: dict[str, Any] = {"via": "passkey", "client": device_type_name(device_type)}
        if account.locked_until is not None and account.locked_until > now:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("temporarily locked")},
            )
            await self.db.commit()
            raise IdentityError(
                "invalid_grant",
                _("Too many failed attempts. Try again in a few minutes."),
                "account_locked",
            )
        webauthn = WebAuthnService(self.db, self.settings)
        creds = usable(await webauthn.credentials(account.user_id, SCOPE_UNLOCK))
        try:
            cred = await webauthn.verify(
                account.user_id, SCOPE_UNLOCK, device_response, creds, require_uv=True
            )
        except WebAuthnError as exc:
            failed = {**details, "reason": _("passkey not accepted")}
            if await self._count_failure(account, now):
                failed["locked_until"] = account.locked_until.isoformat()
            await self.audit.record(
                "vault.login",
                actor,
                outcome="failure",
                target_type="vault",
                target_id=account.user_id,
                details=failed,
            )
            await self.db.commit()
            raise IdentityError("invalid_grant", str(exc), "invalid_passkey") from exc
        if not user.is_active:
            await self.audit.record(
                "vault.login",
                actor,
                outcome="denied",
                target_type="vault",
                target_id=account.user_id,
                details={**details, "reason": _("user deactivated")},
            )
            await self.db.commit()
            raise IdentityError("invalid_grant", _("Your VaultX account is deactivated."), "user_disabled")
        wrapped = cred.wrapped_user_key
        device = await self.devices.by_identifier(account.user_id, device_identifier)
        grant = await self._issue(
            account,
            user,
            actor,
            device,
            client_id=client_id,
            device_identifier=device_identifier,
            device_name=device_name,
            device_type=device_type,
            now=now,
            extra={"via": "passkey", "passkey": cred.name},
            login_via="passkey",
        )
        grant.passkey_key = wrapped
        return grant

    async def refresh_grant(self, refresh_token: str, client_id: str) -> TokenGrant:
        invalid = IdentityError(
            "invalid_grant", _("Your session has expired. Log in again."), "invalid_grant"
        )
        device = await self.devices.by_refresh_hash(hash_token(refresh_token))
        if device is None or device.revoked_at is not None:
            raise invalid
        now = datetime.now(UTC)
        if device.last_seen_at < now - timedelta(days=self.settings.vault_device_idle_days):
            raise invalid
        account = await self.accounts.get(device.user_id)
        user = await self.users.get(device.user_id)
        if account is None or user is None or not user.is_active:
            raise invalid
        device.last_seen_at = now
        note_client_version(device, self.client_version, self.client_name)
        await self.db.commit()
        access_token, expires_in = self.tokens.issue(user, account, device, client_id)
        return TokenGrant(access_token, expires_in, refresh_token, account)

    async def authenticate(self, access_token: str, meta: RequestMeta) -> VaultCaller:
        claims = self.tokens.verify(access_token)
        try:
            user_id = UUID(str(claims["sub"]))
            device_id = UUID(str(claims["device"]))
        except ValueError as exc:
            raise VaultAuthError(_("Invalid access token")) from exc
        account = await self.accounts.get(user_id)
        if account is None or account.security_stamp != claims["sstamp"]:
            raise VaultAuthError(_("Vault reset or deleted"))
        device = await self.devices.get(device_id)
        if device is None or device.user_id != user_id or device.revoked_at is not None:
            raise VaultAuthError(_("Device signed out"))
        user = await self.users.get(user_id)
        if user is None or not user.is_active:
            raise VaultAuthError(_("User deactivated"))
        return VaultCaller(user=user, account=account, device=device, meta=meta)
