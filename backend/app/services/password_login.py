"""Gewone login met gebruikersnaam (of e-mail) en een VaultX-wachtwoord, naast Authentik.

Met een gekoppelde beveiligingssleutel of passkey (WebAuthn) volgt na het wachtwoord een
tweede stap: de server geeft dan een kort geldig, ondertekend ticket en de opties voor de
sleutel, en maakt pas een sessie als de sleutel (of de herstelcode) klopt. Via Authentik
inloggen vraagt die stap niet: daar regelt Authentik zelf de MFA.
"""

from __future__ import annotations

import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.errors import (
    AuthenticationError,
    InvalidOperationError,
    NotFoundError,
    PermissionDeniedError,
    TooManyAttemptsError,
)
from app.core.i18n import N_, _
from app.core.security import (
    SealedSecretError,
    dummy_password_hash,
    hash_password,
    hash_token,
    open_secret,
    password_needs_rehash,
    seal_secret,
    verify_password,
)
from app.models import User, WebAuthnCredential
from app.repositories import UserRepository
from app.services import totp
from app.services.audit import AuditService
from app.services.lockout import count_failure
from app.services.principal import Actor, Principal
from app.services.webauthn import SCOPE_LOGIN, WebAuthnError, WebAuthnService

log = logging.getLogger(__name__)

WRONG_CREDENTIALS = N_("Username or password is incorrect")
TEMPORARY_EXPIRED = N_(
    "Your temporary password has expired. Ask your system administrator to reset your account again."
)
MAX_PASSWORD_LENGTH = 1024
# Zo lang heb je na een juist wachtwoord om je sleutel aan te raken.
SECOND_STEP_SECONDS = 300
# Zo lang heb je na het tijdelijke wachtwoord om een eigen wachtwoord te kiezen.
TEMPORARY_CHANGE_SECONDS = 900
# Standaard geldigheid van een tijdelijk wachtwoord (app.cli reset-account).
TEMPORARY_PASSWORD_MINUTES = 60
# Geen tekens die op elkaar lijken (0/O, 1/l/I): het wachtwoord wordt overgetypt.
_TEMP_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


MFA_REQUIRED_OUTSIDE = N_(
    "From outside VaultX always asks for a second step after your password. Set up an "
    "authenticator app or security key on your account page (at home, or after a login through "
    "Authentik)."
)


@dataclass(slots=True)
class SecondStep:
    """Wachtwoord klopt, nu nog de tweede stap: ticket, opties voor navigator.credentials.get
    (None zonder sleutels) en of een code uit een authenticator-app kan."""

    ticket: str
    options: dict[str, Any] | None
    totp: bool = False


def login_totp_context(user_id: UUID) -> str:
    return f"login-totp:{user_id}"


def seal_login_totp(settings: Settings, user_id: UUID, secret: str) -> bytes:
    return seal_secret(settings.secret_key.get_secret_value(), secret, login_totp_context(user_id))


def open_login_totp(settings: Settings, user_id: UUID, sealed: bytes) -> str:
    return open_secret(settings.secret_key.get_secret_value(), sealed, login_totp_context(user_id))


# Het geheim van de authenticator-app gaat niet open met deze VAULTX_SECRET_KEY (docs/backup.md).
LOGIN_TOTP_UNREADABLE = N_(
    "The code of your authenticator app can't be checked on this server: VAULTX_SECRET_KEY "
    "changed since you linked the app. Use your recovery code or a security key, or ask an "
    "administrator to turn off your second step (python -m app.cli reset-login-2fa)."
)


def check_login_totp(settings: Settings, user: User, code: str) -> bool:
    """Code uit de authenticator-app; een gebruikte tijdstap telt niet opnieuw. Gooit
    SealedSecretError als het geheim niet opengaat (andere VAULTX_SECRET_KEY)."""
    if not user.login_totp_secret or not code:
        return False
    step = totp.verify(
        open_login_totp(settings, user.id, user.login_totp_secret), code, user.login_totp_last_step
    )
    if step is None:
        return False
    user.login_totp_last_step = step
    return True


def clear_login_totp(user: User) -> bool:
    had = user.login_totp_secret is not None
    user.login_totp_secret = None
    user.login_totp_pending = None
    user.login_totp_last_step = None
    return had


@dataclass(slots=True)
class PasswordChangeRequired:
    """Tijdelijk wachtwoord klopt: eerst een eigen wachtwoord kiezen, dan pas een sessie."""

    ticket: str
    expires_at: datetime


def new_temporary_password() -> str:
    """Vier groepen van vijf tekens (ruim 110 bits), makkelijk over te typen."""
    return "-".join("".join(secrets.choice(_TEMP_ALPHABET) for _unused in range(5)) for _unused in range(4))


def check_password_policy(settings: Settings, password: str, user: User | None = None) -> None:
    """Geen eisen aan het wachtwoord, behalve dat het niet leeg mag zijn."""
    if not password:
        raise InvalidOperationError(_("Fill in a password"))
    if len(password) > MAX_PASSWORD_LENGTH:
        raise InvalidOperationError(
            _(
                "The password may be at most {MAX_PASSWORD_LENGTH} characters long",
                MAX_PASSWORD_LENGTH=MAX_PASSWORD_LENGTH,
            )
        )


def set_password(user: User, password: str) -> None:
    user.password_hash = hash_password(password)
    user.password_changed_at = datetime.now(UTC)
    user.failed_logins = 0
    user.locked_until = None
    # Een gewoon (nieuw) wachtwoord is nooit tijdelijk; zie set_temporary_password.
    user.password_temporary_until = None


def set_temporary_password(user: User, password: str, minutes: int = TEMPORARY_PASSWORD_MINUTES) -> datetime:
    """Tijdelijk wachtwoord: werkt `minutes` lang, en enkel om een eigen wachtwoord te kiezen."""
    set_password(user, password)
    user.password_temporary_until = datetime.now(UTC) + timedelta(minutes=minutes)
    return user.password_temporary_until


class PasswordLoginService:
    async def _count_failure(self, user: User, now: datetime) -> bool:
        return await count_failure(
            self.db,
            user,
            max_failed=self.settings.local_login_max_failed,
            lockout_minutes=self.settings.local_login_lockout_minutes,
            now=now,
        )

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.users = UserRepository(db)
        self.audit = AuditService(db)

    def _tickets(self) -> URLSafeTimedSerializer:
        return URLSafeTimedSerializer(self.settings.secret_key.get_secret_value(), salt="vaultx/login-2fa/v1")

    def _change_tickets(self) -> URLSafeTimedSerializer:
        return URLSafeTimedSerializer(
            self.settings.secret_key.get_secret_value(), salt="vaultx/login-temp/v1"
        )

    @staticmethod
    def _password_mark(user: User) -> str:
        # Ticket vervalt als het wachtwoord intussen wijzigt.
        return hash_token(user.password_hash or "")[:16]

    async def login(
        self, login: str, password: str, meta: RequestMeta, *, external: bool = False
    ) -> User | SecondStep | PasswordChangeRequired:
        """Wachtwoord controleren. Zonder sleutels: de ingelogde gebruiker; met sleutels: een
        tweede stap (nog geen sessie, geen geslaagde login in de auditlog). Met een tijdelijk
        wachtwoord: eerst een eigen wachtwoord kiezen (ook nog geen sessie)."""
        user = await self.authenticate(login, password, meta, finish=False)
        if user.password_temporary_until is not None:
            await self.audit.record(
                "auth.login",
                Actor.for_user(user, meta),
                outcome="denied",
                target_type="user",
                target_id=user.id,
                details={"method": "password", "reason": _("temporary password: choose your own first")},
            )
            await self.db.commit()
            ticket = self._change_tickets().dumps({"u": str(user.id), "p": self._password_mark(user)})
            return PasswordChangeRequired(ticket=ticket, expires_at=user.password_temporary_until)
        creds = await WebAuthnService(self.db, self.settings).credentials(user.id, SCOPE_LOGIN)
        has_totp = user.login_totp_secret is not None
        if not creds and not has_totp:
            if external and self.settings.external_login_require_mfa:
                # Van buitenaf nooit met enkel een wachtwoord (Jonas, 1/12).
                await self._deny(
                    user, Actor.for_user(user, meta), "denied", _("from outside: second step required")
                )
                raise PermissionDeniedError(_(MFA_REQUIRED_OUTSIDE))
            await self._finish(user, Actor.for_user(user, meta), password, external=external)
            return user
        await self.db.commit()
        ticket = self._tickets().dumps({"u": str(user.id), "p": self._password_mark(user)})
        options = (
            WebAuthnService(self.db, self.settings).assertion_options(user.id, SCOPE_LOGIN, creds)
            if creds
            else None
        )
        return SecondStep(ticket=ticket, options=options, totp=has_totp)

    async def second_step(
        self,
        ticket: str,
        meta: RequestMeta,
        *,
        security_key: str | None = None,
        recovery_code: str | None = None,
        code: str | None = None,
        external: bool = False,
    ) -> User:
        """Tweede stap na het wachtwoord: een gekoppelde sleutel, een code uit de authenticator-app
        of de herstelcode. Een fout
        telt mee voor dezelfde vergrendeling als een fout wachtwoord."""
        expired = AuthenticationError(_("The login has expired. Fill in your password again."))
        try:
            data = self._tickets().loads(ticket, max_age=SECOND_STEP_SECONDS)
            user_id = UUID(str(data["u"]))
        except (BadSignature, KeyError, TypeError, ValueError):
            raise expired from None
        user = await self.db.get(User, user_id, with_for_update=True)
        if user is None or user.password_hash is None or data.get("p") != self._password_mark(user):
            raise expired
        now = datetime.now(UTC)
        actor = Actor.for_user(user, meta)
        if user.locked_until is not None and user.locked_until > now:
            await self._deny(user, actor, "denied", _("temporarily locked after too many failed attempts"))
            raise TooManyAttemptsError(
                _(
                    "Too many failed attempts. Password login for this account is temporarily locked; "
                    "try again later."
                )
            )
        if not user.is_active:
            await self._deny(user, actor, "denied", _("account deactivated in VaultX"))
            raise AuthenticationError(_("This account is deactivated in VaultX"))
        webauthn = WebAuthnService(self.db, self.settings)
        via: str | None = None
        if security_key:
            try:
                cred = await webauthn.verify(user.id, SCOPE_LOGIN, security_key)
                via = _("security key ({name})", name=cred.name)
            except WebAuthnError:
                via = None
        elif code:
            try:
                if check_login_totp(self.settings, user, code):
                    via = "authenticator-app"
            except SealedSecretError:
                # Geen fout van de gebruiker: telt niet mee voor de vergrendeling.
                await self._deny(user, actor, "failure", _("second step can't be opened (VAULTX_SECRET_KEY)"))
                raise AuthenticationError(_(LOGIN_TOTP_UNREADABLE)) from None
        elif recovery_code and user.login_recovery_code_hash:
            given = hash_token(totp.normalize_recovery_code(recovery_code))
            if hmac.compare_digest(given, user.login_recovery_code_hash):
                # Zoals bij de kluis: de herstelcode zet de tweede stap uit.
                await webauthn.delete_all(user.id, SCOPE_LOGIN)
                clear_login_totp(user)
                user.login_recovery_code_hash = None
                await self.audit.record(
                    "auth.2fa.disable",
                    actor,
                    target_type="user",
                    target_id=user.id,
                    details={"via": "herstelcode"},
                )
                via = "herstelcode"
        if via is None:
            locked = await self._count_failure(user, now)
            await self._deny(user, actor, "failure", _("second step is wrong"), locked=locked)
            raise AuthenticationError(
                _("The security key was not accepted")
                if security_key
                else _("The code is wrong")
                if code
                else _("The recovery code is wrong")
            )
        await self._finish(user, actor, None, second_step=via, external=external)
        return user

    async def change_temporary(self, ticket: str, new_password: str, meta: RequestMeta) -> User:
        """Eigen wachtwoord kiezen na het tijdelijke; daarna is de gebruiker ingelogd."""
        expired = AuthenticationError(_("The temporary password must be filled in again."))
        try:
            data = self._change_tickets().loads(ticket, max_age=TEMPORARY_CHANGE_SECONDS)
            user_id = UUID(str(data["u"]))
        except (BadSignature, KeyError, TypeError, ValueError):
            raise expired from None
        user = await self.db.get(User, user_id, with_for_update=True)
        if (
            user is None
            or user.password_hash is None
            or user.password_temporary_until is None
            or data.get("p") != self._password_mark(user)
        ):
            raise expired
        actor = Actor.for_user(user, meta)
        if user.password_temporary_until <= datetime.now(UTC):
            await self._deny(user, actor, "denied", _("temporary password expired"))
            raise AuthenticationError(_(TEMPORARY_EXPIRED))
        if not user.is_active:
            await self._deny(user, actor, "denied", _("account deactivated in VaultX"))
            raise AuthenticationError(_("This account is deactivated in VaultX"))
        check_password_policy(self.settings, new_password, user)
        if await run_in_threadpool(verify_password, new_password, user.password_hash):
            raise InvalidOperationError(_("Choose a password other than the temporary one"))
        user.password_hash = await run_in_threadpool(hash_password, new_password)
        user.password_changed_at = datetime.now(UTC)
        user.password_temporary_until = None
        await self.audit.record(
            "user.password_change",
            actor,
            target_type="user",
            target_id=user.id,
            details={"via": _("temporary password (account recovery)")},
        )
        await self._finish(user, actor, None, second_step=None)
        return user

    async def authenticate(
        self, login: str, password: str, meta: RequestMeta, *, finish: bool = True
    ) -> User:
        """Controleert gebruikersnaam en wachtwoord. Commit bij falen; met finish=False telt een
        juist wachtwoord nog niet als geslaagde login (er volgt een tweede stap)."""
        user = await self.users.by_login(login) if len(login) <= 320 else None
        if user is None or user.password_hash is None:
            # Even traag als een echt account; niet in de auditlog, anders kan iedereen zonder
            # account die (append-only) log volschrijven.
            # Argon2 in een thread: anders staat de hele server stil zolang hij rekent.
            await run_in_threadpool(verify_password, password, dummy_password_hash())
            log.info("Password login for unknown name refused")
            raise AuthenticationError(_(WRONG_CREDENTIALS))

        now = datetime.now(UTC)
        actor = Actor.for_user(user, meta)
        if user.locked_until is not None and user.locked_until > now:
            await self._deny(user, actor, "denied", _("temporarily locked after too many wrong passwords"))
            raise TooManyAttemptsError(
                _(
                    "Too many failed attempts. Password login for this account is temporarily locked; "
                    "try again later."
                )
            )
        if not await run_in_threadpool(verify_password, password, user.password_hash):
            locked = await self._count_failure(user, now)
            await self._deny(user, actor, "failure", _("wrong password"), locked=locked)
            raise AuthenticationError(_(WRONG_CREDENTIALS))
        if not user.is_active:
            await self._deny(user, actor, "denied", _("account deactivated in VaultX"))
            raise AuthenticationError(_("This account is deactivated in VaultX"))
        if user.password_temporary_until is not None and user.password_temporary_until <= now:
            # Wie dit ziet, kende het tijdelijke wachtwoord al: geen lek.
            await self._deny(user, actor, "denied", _("temporary password expired"))
            raise AuthenticationError(_(TEMPORARY_EXPIRED))
        if user.password_temporary_until is not None and finish:
            # Elders (bv. wachtwoord bevestigen) telt een tijdelijk wachtwoord niet als login.
            raise AuthenticationError(_(WRONG_CREDENTIALS))

        if finish:
            await self._finish(user, actor, password)
        return user

    async def _finish(
        self,
        user: User,
        actor: Actor,
        password: str | None,
        *,
        second_step: str | None = None,
        external: bool = False,
    ) -> None:
        user.failed_logins = 0
        user.locked_until = None
        user.last_login_at = datetime.now(UTC)
        if password is not None and user.password_hash and password_needs_rehash(user.password_hash):
            user.password_hash = await run_in_threadpool(hash_password, password)
        details: dict[str, Any] = {"method": "password", "is_admin": user.is_admin}
        if second_step:
            details["second_step"] = second_step
        if external:
            details["van_buitenaf"] = True
        await self.audit.record("auth.login", actor, target_type="user", target_id=user.id, details=details)

    async def _deny(
        self, user: User, actor: Actor, outcome: str, reason: str, *, locked: bool = False
    ) -> None:
        details: dict = {"method": "password", "reason": reason}
        if locked:
            details["locked_minutes"] = self.settings.local_login_lockout_minutes
        await self.audit.record(
            "auth.login", actor, outcome=outcome, target_type="user", target_id=user.id, details=details
        )
        await self.db.commit()


class LoginSecurityKeyService:
    """Beveiligingssleutels en passkeys als tweede stap na het VaultX-wachtwoord (Mijn account)."""

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.audit = AuditService(db)
        self.webauthn = WebAuthnService(db, settings)

    async def keys(self, user_id: UUID) -> list[WebAuthnCredential]:
        return await self.webauthn.credentials(user_id, SCOPE_LOGIN)

    async def _verify_password(self, p: Principal, password: str, action: str) -> User:
        user = await self.db.get(User, p.user.id, with_for_update=True)
        assert user is not None
        if user.password_hash is None:
            raise InvalidOperationError(
                _(
                    "Your account has no VaultX password. Whoever logs in through Authentik sets up "
                    "their security key in Authentik."
                )
            )
        now = datetime.now(UTC)
        if user.locked_until is not None and user.locked_until > now:
            raise TooManyAttemptsError(_("Too many wrong attempts. Try again in a few minutes."))
        if not await run_in_threadpool(verify_password, password, user.password_hash):
            # Zelfde teller als bij inloggen: met een gestolen sessie raad je het wachtwoord niet.
            await self._count_failure(user, now)
            await self.audit.record(
                action,
                p.actor,
                outcome="failure",
                target_type="user",
                target_id=user.id,
                details={"reason": _("password incorrect")},
            )
            await self.db.commit()
            raise InvalidOperationError(_("Your password is incorrect"))
        return user

    async def _count_failure(self, user: User, now: datetime) -> bool:
        return await count_failure(
            self.db,
            user,
            max_failed=self.settings.local_login_max_failed,
            lockout_minutes=self.settings.local_login_lockout_minutes,
            now=now,
        )

    async def options(self, p: Principal, password: str) -> dict[str, Any]:
        user = await self._verify_password(p, password, "auth.2fa.enable")
        await self.db.commit()
        try:
            return await self.webauthn.registration_options(
                user.id, SCOPE_LOGIN, user.username or user.email or str(user.id), user.display_name or ""
            )
        except WebAuthnError as exc:
            raise InvalidOperationError(str(exc)) from exc

    async def add(self, p: Principal, name: str, credential: str) -> tuple[WebAuthnCredential, str | None]:
        user = await self.db.get(User, p.user.id, with_for_update=True)
        assert user is not None
        if user.password_hash is None:
            raise InvalidOperationError(_("Your account has no VaultX password"))
        try:
            cred = await self.webauthn.register(user.id, SCOPE_LOGIN, name, credential)
        except WebAuthnError as exc:
            raise InvalidOperationError(str(exc)) from exc
        recovery = None
        if user.login_recovery_code_hash is None:
            recovery = totp.new_recovery_code()
            user.login_recovery_code_hash = hash_token(totp.normalize_recovery_code(recovery))
        await self.audit.record(
            "auth.2fa.enable",
            p.actor,
            target_type="user",
            target_id=user.id,
            details={"method": "beveiligingssleutel", "name": cred.name, "passkey": cred.backed_up},
        )
        await self.db.commit()
        return cred, recovery

    async def challenge(self, p: Principal) -> dict[str, Any] | None:
        return self.webauthn.assertion_options(p.user.id, SCOPE_LOGIN, await self.keys(p.user.id))

    async def remove(
        self,
        p: Principal,
        key_id: UUID,
        password: str,
        *,
        security_key: str | None = None,
        recovery_code: str | None = None,
        code: str | None = None,
    ) -> None:
        """Sleutel weghalen: wachtwoord plus een gekoppelde sleutel, een code uit de
        authenticator-app of de herstelcode, anders haalt wie je sessie en wachtwoord heeft de
        tweede stap zomaar weg."""
        action = "auth.2fa.disable"
        user = await self._verify_password(p, password, action)
        cred = await self.db.get(WebAuthnCredential, key_id)
        if cred is None or cred.user_id != user.id or cred.scope != SCOPE_LOGIN:
            raise NotFoundError(_("Key not found"))
        via = None
        if security_key:
            try:
                used = await self.webauthn.verify(user.id, SCOPE_LOGIN, security_key)
                via = _("security key ({name})", name=used.name)
            except WebAuthnError:
                via = None
        else:
            via = self._code_or_recovery(user, code, recovery_code)
        if via is None:
            await self._count_failure(user, datetime.now(UTC))
            await self.audit.record(
                action,
                p.actor,
                outcome="failure",
                target_type="user",
                target_id=user.id,
                details={"reason": _("second step missing or wrong")},
            )
            await self.db.commit()
            raise InvalidOperationError(
                _("The security key was not accepted") if security_key else _("The recovery code is wrong")
            )
        user.failed_logins = 0
        name = cred.name
        await self.db.delete(cred)
        await self.db.flush()
        off = not await self.keys(user.id) and user.login_totp_secret is None
        if off:
            user.login_recovery_code_hash = None
        await self.audit.record(
            action,
            p.actor,
            target_type="user",
            target_id=user.id,
            details={"name": name, "via": via, "two_factor_off": off},
        )
        await self.db.commit()

    def _code_or_recovery(self, user: User, code: str | None, recovery_code: str | None) -> str | None:
        try:
            if code and check_login_totp(self.settings, user, code):
                return "authenticator-app"
        except SealedSecretError:
            if not recovery_code:
                raise InvalidOperationError(_(LOGIN_TOTP_UNREADABLE)) from None
        if recovery_code and user.login_recovery_code_hash:
            given = hash_token(totp.normalize_recovery_code(recovery_code))
            if hmac.compare_digest(given, user.login_recovery_code_hash):
                return "herstelcode"
        return None

    # --- Authenticator-app (TOTP) ------------------------------------------------------
    # Werkt op elk adres, ook op het LAN-IP waar een beveiligingssleutel niet kan.

    async def totp_start(self, p: Principal, password: str) -> tuple[str, str]:
        """Stap 1: nieuw geheim (nog niet actief) en de otpauth-URI voor de QR-code."""
        user = await self._verify_password(p, password, "auth.2fa.enable")
        user.failed_logins = 0
        secret = totp.new_secret()
        user.login_totp_pending = seal_login_totp(self.settings, user.id, secret)
        await self.db.commit()
        account = user.username or user.email or str(user.id)
        return secret, totp.otpauth_uri(secret, account, issuer="VaultX-login")

    async def totp_confirm(self, p: Principal, code: str) -> str | None:
        """Stap 2: met een code uit de app bevestigen. Geeft de herstelcode bij de eerste tweede stap."""
        user = await self.db.get(User, p.user.id, with_for_update=True)
        assert user is not None
        if user.login_totp_pending is None:
            raise InvalidOperationError(_("Start again: there is no authenticator app pending"))
        try:
            secret = open_login_totp(self.settings, user.id, user.login_totp_pending)
        except SealedSecretError:
            raise InvalidOperationError(_("Start again: the new link can no longer be read")) from None
        step = totp.verify(secret, code, None)
        if step is None:
            raise InvalidOperationError(_("The code is wrong. Check that your phone's clock is correct."))
        user.login_totp_secret = user.login_totp_pending
        user.login_totp_pending = None
        user.login_totp_last_step = step
        recovery = None
        if user.login_recovery_code_hash is None:
            recovery = totp.new_recovery_code()
            user.login_recovery_code_hash = hash_token(totp.normalize_recovery_code(recovery))
        await self.audit.record(
            "auth.2fa.enable",
            p.actor,
            target_type="user",
            target_id=user.id,
            details={"method": "authenticator-app"},
        )
        await self.db.commit()
        return recovery

    async def totp_remove(
        self, p: Principal, password: str, *, code: str | None = None, recovery_code: str | None = None
    ) -> None:
        action = "auth.2fa.disable"
        user = await self._verify_password(p, password, action)
        if user.login_totp_secret is None:
            raise NotFoundError(_("No authenticator app is linked"))
        via = self._code_or_recovery(user, code, recovery_code)
        if via is None:
            await self._count_failure(user, datetime.now(UTC))
            await self.audit.record(
                action,
                p.actor,
                outcome="failure",
                target_type="user",
                target_id=user.id,
                details={"reason": _("code or recovery code missing or wrong")},
            )
            await self.db.commit()
            raise InvalidOperationError(_("The code or recovery code is wrong"))
        user.failed_logins = 0
        clear_login_totp(user)
        off = not await self.keys(user.id)
        if off:
            user.login_recovery_code_hash = None
        await self.audit.record(
            action,
            p.actor,
            target_type="user",
            target_id=user.id,
            details={"name": "authenticator-app", "via": via, "two_factor_off": off},
        )
        await self.db.commit()

    async def reset(self, user: User, actor: Actor) -> int:
        """Beheerder of CLI: alle sleutels voor het wachtwoordlogin weg (sleutel en code kwijt)."""
        count = len(await self.keys(user.id))
        await self.webauthn.delete_all(user.id, SCOPE_LOGIN)
        app = clear_login_totp(user)
        user.login_recovery_code_hash = None
        await self.audit.record(
            "auth.2fa.disable",
            actor,
            target_type="user",
            target_id=user.id,
            details={"via": "beheerder", "keys": count, "authenticator_app": app},
        )
        await self.db.commit()
        return count
