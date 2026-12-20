"""Persoonlijke kluis: activeren vanuit VaultX en items/mappen voor Bitwarden-clients.

Activeren gebeurt in de VaultX-webinterface, waar de gebruiker al via Authentik
is ingelogd. De browser leidt de sleutels af uit het master password en stuurt
alleen versleutelde sleutels en een afgeleide hash. Zo is een kluis altijd aan
een Authentik-identiteit gekoppeld, en kan niemand een kluis aanmaken voor het
e-mailadres van iemand anders.
"""

from __future__ import annotations

import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import N_, _
from app.core.security import (
    SealedSecretError,
    hash_master_password,
    hash_token,
    open_secret,
    seal_secret,
    verify_master_password,
)
from app.models import (
    UserSession,
    VaultAccount,
    VaultCipher,
    VaultCipherArchive,
    VaultCipherVersion,
    VaultDevice,
    VaultFolder,
    WebAuthnCredential,
)
from app.models.base import new_uuid
from app.repositories import (
    VaultAccountRepository,
    VaultCipherRepository,
    VaultCipherVersionRepository,
    VaultDeviceRepository,
    VaultFolderRepository,
    VaultNoteRepository,
    WebAuthnCredentialRepository,
)
from app.schemas.vault import VaultEnroll, VaultPasswordChange
from app.services import totp
from app.services.audit import AuditService
from app.services.device_unlock import revoke_all
from app.services.lockout import count_failure
from app.services.principal import Principal
from app.services.vault_auth import (
    VaultCaller,
    api_key_context,
    clear_two_factor,
    clear_vault_two_factor,
    device_type_name,
    forget_remembered_devices,
    normalize_email,
    totp_context,
)
from app.services.vault_orgs import access_for, org_archives, visible_org_ciphers_by_id
from app.services.vault_push import PushType, publish
from app.services.webauthn import SCOPE_UNLOCK, SCOPE_VAULT, WebAuthnError, WebAuthnService

# Zoals Bitwarden: 30 tekens, letters en cijfers (≈178 bits).
API_KEY_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

# Kluis verwijderen zonder master password (vergeten) mag enkel kort na een nieuwe login.
RESET_FRESH_LOGIN_MINUTES = 10


class StaleCipherError(Exception):
    """De client werkt met een verouderde versie van het item."""


# Zoveel vorige versies bewaart VaultX per item (bij elke wijziging en bij definitief verwijderen).
CIPHER_VERSIONS_KEPT = 50

# De authenticator-app is niet na te kijken: VAULTX_SECRET_KEY is anders dan toen ze gekoppeld werd.
TOTP_UNREADABLE_HERE = N_(
    "The code of your authenticator app can't be checked on this server: VAULTX_SECRET_KEY "
    "changed since you linked the app. Use your recovery code or a security key."
)

# Velden van een login waarvan het verdwijnen bij een update in het auditlog komt.
_LOGIN_FIELDS = ("username", "password", "totp", "uris", "fido2Credentials")


def removed_fields(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Welke ingevulde velden een update leegmaakt of weglaat (enkel namen, geen inhoud).

    De server kan de versleutelde waarden niet lezen, maar wel zien dat bv. `login.totp`
    eerst een EncString was en nu ontbreekt. Dat maakt een stil verlies zichtbaar.
    """

    def filled(v: Any) -> bool:
        return v not in (None, "", [], {})

    out = [k for k, v in old.items() if k != "login" and filled(v) and not filled(new.get(k))]
    old_login, new_login = old.get("login"), new.get("login")
    if isinstance(old_login, dict):
        new_login = new_login if isinstance(new_login, dict) else {}
        out += [
            f"login.{k}" for k in _LOGIN_FIELDS if filled(old_login.get(k)) and not filled(new_login.get(k))
        ]
    return sorted(out)


def next_revision(previous: datetime | None) -> datetime:
    """Nieuwe revisiedatum: hele milliseconden (zoals clients ze terugsturen), strikt stijgend."""
    now = datetime.now(UTC)
    now = now.replace(microsecond=now.microsecond // 1000 * 1000)
    if previous is not None and previous >= now:
        prev_ms = previous.replace(microsecond=previous.microsecond // 1000 * 1000)
        now = prev_ms + timedelta(milliseconds=1)
    return now


def is_stale(current: datetime, last_known: datetime) -> bool:
    """Is de kopie van de client ouder dan wat de server heeft?

    Clients kennen de revisie tot op de milliseconde (JavaScript-datums); oudere revisies
    in de database hebben nog microseconden. Minder dan 1 ms verschil telt dus als gelijk.

    Nieuwere Bitwarden-clients (via de Bitwarden-SDK, bv. de CLI vanaf 2026.11) sturen de
    revisie afgekapt op hele seconden. Dan kan het enkel op de seconde: de revisie op de server,
    ook afgekapt, moet gelijk zijn. Daarom krijgt een gewijzigd item altijd een revisie in een
    latere seconde dan zijn vorige (zie `later_second`).
    """
    last = last_known.astimezone(UTC)
    if last.microsecond == 0:
        return current.astimezone(UTC).replace(microsecond=0) != last
    return abs(current - last) >= timedelta(milliseconds=1)


def later_second(previous: datetime, now: datetime) -> datetime:
    """Nieuwe revisie van een gewijzigd item: minstens in de seconde na de vorige revisie.

    Zo ziet ook een client die de revisie afkapt op hele seconden elke wijziging, en kunnen twee
    opslagen van dezelfde oude kopie niet allebei winnen, ook niet binnen dezelfde seconde. Bij
    snel na elkaar wijzigen ligt de revisie dan hoogstens een seconde in de toekomst."""
    return max(now, previous.astimezone(UTC).replace(microsecond=0) + timedelta(seconds=1))


def new_security_stamp() -> str:
    return secrets.token_hex(16)


@dataclass(slots=True)
class VaultStatus:
    email: str | None
    blocked_reason: str | None
    account: VaultAccount | None
    devices: list[VaultDevice]
    item_count: int = 0
    trash_count: int = 0
    folder_count: int = 0
    note_count: int = 0


class VaultService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.accounts = VaultAccountRepository(db)
        self.devices = VaultDeviceRepository(db)
        self.folders = VaultFolderRepository(db)
        self.ciphers = VaultCipherRepository(db)
        self.versions = VaultCipherVersionRepository(db)
        self.notes = VaultNoteRepository(db)
        self.audit = AuditService(db)

    # --- Beheer vanuit VaultX (ingelogd via Authentik) --------------------------------

    def _enroll_email(self, p: Principal) -> tuple[str | None, str | None]:
        if not p.user.email:
            return None, _("Your Authentik account has no email address. Fill it in there and log in again.")
        email = normalize_email(p.user.email)
        # Controle 2, punt 10: de kluis hangt aan het e-mailadres (salt). Wie in Authentik zijn eigen
        # adres mag wijzigen, zou anders het adres van een ander kunnen "bezetten". Vertrouwd zijn: een
        # adres dat Authentik als geverifieerd meldt, of een account dat een beheerder aanmaakte.
        trusted = p.user.email_verified or p.user.has_password or p.is_admin
        if get_settings().vault_require_verified_email and not trusted:
            return email, (
                _(
                    "Authentik doesn't report your email address as verified. Ask an administrator to "
                    "confirm it in Authentik (or set VAULTX_VAULT_REQUIRE_VERIFIED_EMAIL=false)."
                )
            )
        return email, None

    async def status(self, p: Principal) -> VaultStatus:
        account = await self.accounts.get(p.user.id)
        if account is None:
            email, blocked = self._enroll_email(p)
            if email and await self.accounts.by_email(email) is not None:
                blocked = _("This email address is already in use for another vault.")
            return VaultStatus(email=email, blocked_reason=blocked, account=None, devices=[])
        items, trash = await self.ciphers.counts(account.user_id)
        return VaultStatus(
            email=account.email,
            blocked_reason=None,
            account=account,
            devices=await self.devices.for_user(account.user_id),
            item_count=items,
            trash_count=trash,
            folder_count=len(await self.folders.for_user(account.user_id)),
            note_count=(await self.notes.counts(account.user_id))[0],
        )

    async def enroll(self, p: Principal, data: VaultEnroll) -> VaultAccount:
        if await self.accounts.get(p.user.id) is not None:
            raise ConflictError(_("Your vault is already activated"))
        email, blocked = self._enroll_email(p)
        if email is None or blocked:
            raise InvalidOperationError(blocked)
        if data.salt != email:
            # De browser moet de sleutels afleiden met precies de salt die clients later krijgen.
            raise InvalidOperationError(_("Salt doesn't match the email address of your vault"))
        if await self.accounts.by_email(email) is not None:
            raise ConflictError(_("This email address is already in use for another vault"))
        now = datetime.now(UTC)
        account = self.accounts.add(
            VaultAccount(
                user_id=p.user.id,
                email=email,
                kdf_salt=email,
                kdf_type=data.kdf,
                kdf_iterations=data.kdf_iterations,
                kdf_memory=data.kdf_memory,
                kdf_parallelism=data.kdf_parallelism,
                master_password_hash=await run_in_threadpool(hash_master_password, data.master_password_hash),
                user_key=data.user_key,
                public_key=data.public_key,
                private_key=data.private_key,
                security_stamp=new_security_stamp(),
                revision_date=now,
                failed_logins=0,
                created_at=now,
                updated_at=now,
            )
        )
        await self.db.flush()
        await self.audit.record(
            "vault.enroll",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={"email": email, "kdf": data.kdf, "kdf_iterations": data.kdf_iterations},
        )
        await self.db.commit()
        return account

    async def _fresh_session(self, p: Principal) -> bool:
        if p.auth_method != "session" or p.session_id is None:
            return False
        session = await self.db.get(UserSession, p.session_id)
        if session is None:
            return False
        return session.created_at > datetime.now(UTC) - timedelta(minutes=RESET_FRESH_LOGIN_MINUTES)

    async def _count_failure(self, account: VaultAccount, settings: Settings) -> bool:
        """Eén mislukte poging erbij (atomair); True als het account nu vergrendeld is."""
        return await count_failure(
            self.db,
            account,
            max_failed=settings.vault_max_failed_logins,
            lockout_minutes=settings.vault_lockout_minutes,
        )

    async def _verify_master(
        self,
        p: Principal,
        master_password_hash: str,
        settings: Settings,
        action: str,
        *,
        second_step: bool = False,
    ) -> VaultAccount:
        """Controleert het master password in de webinterface, met dezelfde grens op mislukte
        pogingen als bij inloggen vanuit een app: het telt samen. Commit bij een fout."""
        account = await self.accounts.lock(p.user.id)
        if account is None:
            raise NotFoundError(_("You don't have a vault yet"))
        now = datetime.now(UTC)
        if account.locked_until is not None and account.locked_until > now:
            await self.audit.record(
                action,
                p.actor,
                outcome="denied",
                target_type="vault",
                target_id=p.user.id,
                details={"reason": _("temporarily locked")},
            )
            await self.db.commit()
            raise PermissionDeniedError(_("Too many failed attempts. Try again in a few minutes."))
        valid = await run_in_threadpool(
            verify_master_password, master_password_hash, account.master_password_hash
        )
        if not valid:
            details: dict[str, Any] = {"reason": _("wrong master password")}
            if await self._count_failure(account, settings):
                details["locked_until"] = account.locked_until.isoformat()
            await self.audit.record(
                action,
                p.actor,
                outcome="failure",
                target_type="vault",
                target_id=p.user.id,
                details=details,
            )
            await self.db.commit()
            raise InvalidOperationError(_("The master password is incorrect"))
        if not second_step:
            # Met een tweede stap erna (2FA-code) telt pas het geheel als geslaagd.
            account.failed_logins = 0
            account.locked_until = None
        return account

    async def prove_login(
        self,
        p: Principal,
        master_password_hash: str,
        code: str | None,
        security_key: str | None,
        settings: Settings,
        action: str,
    ) -> VaultAccount:
        """Wat een app nodig heeft om in te loggen: het master password en, als tweestapsverificatie aan
        staat, de tweede stap. Voor iets dat zelf een weg naar binnen wordt (een passkey om te
        ontgrendelen, backlog 264). Fouten tellen mee voor de vergrendeling; commit bij een fout."""
        account = await self._verify_master(p, master_password_hash, settings, action, second_step=True)
        if account.two_factor_enabled:
            await self._verify_second_factor(p, account, settings, action, code, security_key)
        else:
            account.failed_logins = 0
            account.locked_until = None
        return account

    async def record_export(
        self, p: Principal, fmt: str, *, items: int, notes: int, attachments: int = 0, encrypted: bool = True
    ) -> None:
        """Een export van de kluis zoals de browser die meldt (backlog 136, 207): enkel aantallen."""
        account = await self.accounts.get(p.user.id)
        if account is None:
            raise NotFoundError(_("Activate your vault first on the My vault page"))
        await self.audit.record(
            "vault.export",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={
                "format": fmt,
                "items": items,
                "notes": notes,
                "attachments": attachments,
                "versleuteld": encrypted,
            },
        )
        await self.db.commit()

    async def unlock(self, p: Principal, master_password_hash: str, settings: Settings) -> VaultAccount:
        """Ontgrendelen in de webinterface (notities, fase 7).

        De browser bewijst het master password met dezelfde afgeleide hash als een
        Bitwarden-client en krijgt dan de versleutelde user key.
        """
        account = await self._verify_master(p, master_password_hash, settings, "vault.unlock")
        await self.audit.record("vault.unlock", p.actor, target_type="vault", target_id=p.user.id)
        await self.db.commit()
        return account

    async def change_password(
        self, p: Principal, data: VaultPasswordChange, settings: Settings
    ) -> VaultAccount:
        """Nieuw master password en/of nieuwe KDF. Zoals bij Bitwarden worden daarna alle
        apparaten afgemeld: hun tokens en hun afgeleide sleutels kloppen niet meer."""
        account = await self._verify_master(
            p, data.current_master_password_hash, settings, "vault.password.change"
        )
        now = datetime.now(UTC)
        account.kdf_type = data.kdf
        account.kdf_iterations = data.kdf_iterations
        account.kdf_memory = data.kdf_memory
        account.kdf_parallelism = data.kdf_parallelism
        revoked, unlocks = await self.set_master_password(
            account, data.master_password_hash, data.user_key, now, reason="password_change"
        )
        await self.audit.record(
            "vault.password.change",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={
                "kdf": data.kdf,
                "kdf_iterations": data.kdf_iterations,
                "devices_signed_out": revoked,
                "device_unlocks_revoked": unlocks,
            },
        )
        await publish(self.db, account.user_id, PushType.LOG_OUT)
        await self.db.commit()
        return account

    async def set_master_password(
        self, account: VaultAccount, master_password_hash: str, user_key: str, now: datetime, *, reason: str
    ) -> tuple[int, int]:
        """Nieuwe login-hash en ingepakte user key, en alle apparaten afmelden.

        Geeft (afgemelde apparaten, ingetrokken ontgrendelingen via Authentik) terug. Gedeeld door
        zelf wijzigen en noodtoegang overnemen."""
        account.master_password_hash = await run_in_threadpool(hash_master_password, master_password_hash)
        account.user_key = user_key
        return await self.sign_out_everywhere(account, now, reason=reason)

    async def sign_out_everywhere(
        self, account: VaultAccount, now: datetime, *, reason: str
    ) -> tuple[int, int]:
        """Nieuwe security stamp en revisie, alle apparaten afmelden, ontgrendelen met Authentik intrekken
        en de passkeys om te ontgrendelen weghalen. Geeft (afgemelde apparaten, ingetrokken
        ontgrendelingen: Authentik-apparaten en passkeys samen) terug."""
        account.security_stamp = new_security_stamp()
        account.revision_date = max(now, account.revision_date + timedelta(microseconds=1))
        account.updated_at = now
        revoked = 0
        for device in await self.devices.for_user(account.user_id):
            device.remember_token_hash = None
            device.remember_until = None
            if device.revoked_at is None:
                device.revoked_at = now
                revoked += 1
        # Ontgrendelen met Authentik: de user key blijft dezelfde, dus de blobs zouden nog werken.
        # Toch intrekken, zodat een gelekte apparaatsleutel na een wachtwoordwissel niets meer opent.
        unlocks = await revoke_all(self.db, account.user_id, reason)
        # Passkeys om te ontgrendelen (backlog 264): ook die blijven anders werken.
        unlocks += await WebAuthnCredentialRepository(self.db).delete_all(account.user_id, SCOPE_UNLOCK)
        return revoked, unlocks

    # --- Tweestapsverificatie voor de Bitwarden-apps (fase 9) -------------------------
    # Twee soorten tweede stap, naast elkaar: een authenticator-app (TOTP) en
    # beveiligingssleutels/passkeys (WebAuthn). two_factor_enabled_at staat zolang er minstens
    # één is; de herstelcode hoort bij het geheel en wordt gemaakt als de eerste erbij komt.

    def _seal_totp(self, settings: Settings, account: VaultAccount, secret: str) -> bytes:
        return seal_secret(settings.secret_key.get_secret_value(), secret, totp_context(account.user_id))

    def _open_totp(self, settings: Settings, account: VaultAccount, sealed: bytes) -> str:
        return open_secret(settings.secret_key.get_secret_value(), sealed, totp_context(account.user_id))

    async def security_keys(self, user_id: UUID, settings: Settings) -> list[WebAuthnCredential]:
        return await WebAuthnService(self.db, settings).credentials(user_id, SCOPE_VAULT)

    async def _turn_on(self, account: VaultAccount) -> str | None:
        """Eerste tweede stap erbij: herstelcode maken. Geeft die terug (eenmalig te tonen),
        of None als tweestapsverificatie al aan stond."""
        if account.two_factor_enabled:
            return None
        recovery = totp.new_recovery_code()
        account.recovery_code_hash = hash_token(totp.normalize_recovery_code(recovery))
        account.two_factor_enabled_at = datetime.now(UTC)
        return recovery

    async def _second_step_changed(self, account: VaultAccount, details: dict[str, Any]) -> None:
        """Backlog 147: elke wijziging van de tweede stap laat *2FA onthouden* op alle toestellen
        vervallen (zoals Vaultwarden 1.37.3); het aantal komt in de auditregel."""
        forgotten = await forget_remembered_devices(self.db, account.user_id)
        if forgotten:
            details["remember_revoked"] = forgotten

    async def _turn_off_if_empty(self, account: VaultAccount, settings: Settings) -> bool:
        if account.totp_secret is not None or await self.security_keys(account.user_id, settings):
            return False
        clear_two_factor(account)
        return True

    async def _verify_second_factor(
        self,
        p: Principal,
        account: VaultAccount,
        settings: Settings,
        action: str,
        code: str | None,
        security_key: str | None,
    ) -> str:
        """Bewijs dat je de tweede stap hebt (code uit de app, herstelcode of een gekoppelde
        sleutel) voor je er iets aan wijzigt. Een fout telt mee voor de vergrendeling: anders
        raadt wie je sessie en master password heeft de zes cijfers gewoon tot hij er is."""
        via = None
        if security_key:
            try:
                cred = await WebAuthnService(self.db, settings).verify(
                    account.user_id, SCOPE_VAULT, security_key
                )
                via = _("security key ({name})", name=cred.name)
            except WebAuthnError:
                via = None
        elif code:
            unreadable = False
            if account.totp_secret is not None:
                try:
                    secret = self._open_totp(settings, account, account.totp_secret)
                except SealedSecretError:  # andere VAULTX_SECRET_KEY dan bij het koppelen
                    unreadable = True
                else:
                    step = totp.verify(secret, code, account.totp_last_step)
                    if step is not None:
                        account.totp_last_step = step
                        via = "authenticator"
            if (
                via is None
                and account.recovery_code_hash
                and hmac.compare_digest(
                    hash_token(totp.normalize_recovery_code(code)), account.recovery_code_hash
                )
            ):
                via = "herstelcode"
            if via is None and unreadable:
                raise InvalidOperationError(_(TOTP_UNREADABLE_HERE))
        if via is None:
            await self._count_failure(account, settings)
            await self.audit.record(
                action,
                p.actor,
                outcome="failure",
                target_type="vault",
                target_id=p.user.id,
                details={"reason": _("second step missing or wrong")},
            )
            await self.db.commit()
            raise InvalidOperationError(
                _("The code is wrong") if code or not security_key else _("The security key was not accepted")
            )
        account.failed_logins = 0
        return via

    async def api_key(
        self, p: Principal | VaultCaller, master_password_hash: str, settings: Settings, *, rotate: bool
    ) -> tuple[str, str, datetime]:
        """API-sleutel voor `bw login --apikey` tonen (aangemaakt als er nog geen is) of vernieuwen.
        Geeft (client_id, client_secret, aangemaakt op)."""
        action = "vault.api_key.rotate" if rotate else "vault.api_key.view"
        account = await self._verify_master(p, master_password_hash, settings, action)
        master = settings.secret_key.get_secret_value()
        context = api_key_context(account.user_id)
        if rotate or account.api_key is None:
            secret = "".join(secrets.choice(API_KEY_ALPHABET) for _unused in range(30))
            account.api_key = seal_secret(master, secret, context)
            account.api_key_created_at = datetime.now(UTC)
            action = "vault.api_key.rotate" if rotate else "vault.api_key.create"
        else:
            try:
                secret = open_secret(master, account.api_key, context)
            except SealedSecretError:
                # Niet zelf vervangen: is de sleutel van de server later weer de oude, dan werkt de
                # bestaande API-sleutel opnieuw. Vernieuwen blijft de keuze van de gebruiker.
                raise InvalidOperationError(
                    _(
                        "Your API key can't be read on this server: VAULTX_SECRET_KEY changed since it "
                        "was created. Choose Renew for a new key."
                    )
                ) from None
        await self.audit.record(action, p.actor, target_type="vault", target_id=account.user_id)
        await self.db.commit()
        assert account.api_key_created_at is not None
        return f"user.{account.user_id}", secret, account.api_key_created_at

    async def verify_password(self, c: VaultCaller, master_password_hash: str, settings: Settings) -> None:
        """`POST /accounts/verify-password` van de Bitwarden-apps (backlog 164): enkel controleren,
        met dezelfde grens op mislukte pogingen als inloggen. De apps van 2026 controleren lokaal;
        oudere apps en accounts zonder bewaarde hash vragen het de server, bv. voor een export."""
        await self._verify_master(c, master_password_hash, settings, "vault.password.verify")
        await self.audit.record("vault.password.verify", c.actor, target_type="vault", target_id=c.user.id)
        await self.db.commit()

    async def setup_two_factor(
        self, p: Principal, master_password_hash: str, settings: Settings
    ) -> tuple[str, str]:
        account = await self._verify_master(p, master_password_hash, settings, "vault.2fa.setup")
        if account.totp_secret is not None:
            raise ConflictError(_("An authenticator app is already linked. Remove it first."))
        secret = totp.new_secret()
        account.totp_pending = self._seal_totp(settings, account, secret)
        await self.db.commit()
        return secret, totp.otpauth_uri(secret, account.email)

    async def enable_two_factor(self, p: Principal, code: str, settings: Settings) -> str | None:
        account = await self.accounts.lock(p.user.id)
        if account is None:
            raise NotFoundError(_("You don't have a vault yet"))
        if account.totp_secret is not None:
            raise ConflictError(_("An authenticator app is already linked"))
        if account.totp_pending is None:
            raise InvalidOperationError(_("Start again: there's no new link ready"))
        try:
            secret = self._open_totp(settings, account, account.totp_pending)
        except SealedSecretError:
            raise InvalidOperationError(_("Start again: the new link can no longer be read")) from None
        step = totp.verify(secret, code, None)
        if step is None:
            raise InvalidOperationError(_("The code is wrong. Check your phone's clock and try again."))
        account.totp_secret = account.totp_pending
        account.totp_pending = None
        account.totp_last_step = step
        recovery = await self._turn_on(account)
        details: dict[str, Any] = {"method": "authenticator"}
        await self._second_step_changed(account, details)
        await self.audit.record(
            "vault.2fa.enable", p.actor, target_type="vault", target_id=p.user.id, details=details
        )
        await self.db.commit()
        return recovery

    async def remove_authenticator(
        self,
        p: Principal,
        master_password_hash: str,
        code: str | None,
        security_key: str | None,
        settings: Settings,
    ) -> None:
        """Enkel de authenticator-app weghalen; gekoppelde sleutels blijven."""
        action = "vault.2fa.disable"
        account = await self._verify_master(p, master_password_hash, settings, action, second_step=True)
        if account.totp_secret is None:
            raise InvalidOperationError(_("No authenticator app is linked"))
        via = await self._verify_second_factor(p, account, settings, action, code, security_key)
        account.totp_secret = None
        account.totp_pending = None
        account.totp_last_step = None
        off = await self._turn_off_if_empty(account, settings)
        details: dict[str, Any] = {"method": "authenticator", "via": via, "two_factor_off": off}
        await self._second_step_changed(account, details)
        await self.audit.record(action, p.actor, target_type="vault", target_id=p.user.id, details=details)
        await self.db.commit()

    async def disable_two_factor(
        self,
        p: Principal,
        master_password_hash: str,
        code: str | None,
        settings: Settings,
        security_key: str | None = None,
    ) -> None:
        account = await self._verify_master(
            p, master_password_hash, settings, "vault.2fa.disable", second_step=True
        )
        if not account.two_factor_enabled:
            raise InvalidOperationError(_("Two-step login is not on"))
        via = await self._verify_second_factor(p, account, settings, "vault.2fa.disable", code, security_key)
        details: dict[str, Any] = {"via": via}
        if forgotten := await clear_vault_two_factor(self.db, settings, account):
            details["remember_revoked"] = forgotten
        await self.audit.record(
            "vault.2fa.disable", p.actor, target_type="vault", target_id=p.user.id, details=details
        )
        await self.db.commit()

    async def two_factor_challenge(self, p: Principal, settings: Settings) -> dict | None:
        """Opties om met een gekoppelde sleutel te bewijzen dat je hem hebt (bij weghalen)."""
        svc = WebAuthnService(self.db, settings)
        return svc.assertion_options(p.user.id, SCOPE_VAULT, await svc.credentials(p.user.id, SCOPE_VAULT))

    async def security_key_options(self, p: Principal, master_password_hash: str, settings: Settings) -> dict:
        account = await self._verify_master(p, master_password_hash, settings, "vault.2fa.setup")
        await self.db.commit()
        try:
            return await WebAuthnService(self.db, settings).registration_options(
                p.user.id, SCOPE_VAULT, account.email, p.user.display_name or account.email
            )
        except WebAuthnError as exc:
            raise InvalidOperationError(str(exc)) from exc

    async def add_security_key(
        self, p: Principal, name: str, credential: str, settings: Settings
    ) -> tuple[WebAuthnCredential, str | None]:
        """Tweede helft van het koppelen. De challenge kreeg je pas na je master password
        (security_key_options), dus die hoeft hier niet opnieuw."""
        account = await self.accounts.lock(p.user.id)
        if account is None:
            raise NotFoundError(_("You don't have a vault yet"))
        try:
            cred = await WebAuthnService(self.db, settings).register(p.user.id, SCOPE_VAULT, name, credential)
        except WebAuthnError as exc:
            raise InvalidOperationError(str(exc)) from exc
        recovery = await self._turn_on(account)
        details: dict[str, Any] = {
            "method": "beveiligingssleutel",
            "name": cred.name,
            "passkey": cred.backed_up,
        }
        await self._second_step_changed(account, details)
        await self.audit.record(
            "vault.2fa.enable", p.actor, target_type="vault", target_id=p.user.id, details=details
        )
        await self.db.commit()
        return cred, recovery

    async def remove_security_key(
        self,
        p: Principal,
        key_id: UUID,
        master_password_hash: str,
        code: str | None,
        security_key: str | None,
        settings: Settings,
    ) -> None:
        action = "vault.2fa.disable"
        account = await self._verify_master(p, master_password_hash, settings, action, second_step=True)
        cred = await self.db.get(WebAuthnCredential, key_id)
        if cred is None or cred.user_id != p.user.id or cred.scope != SCOPE_VAULT:
            raise NotFoundError(_("Key not found"))
        via = await self._verify_second_factor(p, account, settings, action, code, security_key)
        name = cred.name
        await self.db.delete(cred)
        await self.db.flush()
        off = await self._turn_off_if_empty(account, settings)
        details: dict[str, Any] = {
            "method": "beveiligingssleutel",
            "name": name,
            "via": via,
            "two_factor_off": off,
        }
        await self._second_step_changed(account, details)
        await self.audit.record(action, p.actor, target_type="vault", target_id=p.user.id, details=details)
        await self.db.commit()

    async def admin_reset_two_factor(self, p: Principal, user_id: UUID, settings: Settings) -> None:
        """Beheerder: telefoon, sleutels en herstelcode kwijt. Het master password blijft nodig."""
        if not p.is_admin:
            raise await self.audit.deny("vault.2fa.disable", p.actor, target_type="vault", target_id=user_id)
        account = await self.accounts.lock(user_id)
        if account is None or not account.two_factor_enabled:
            raise NotFoundError(_("This user has no two-step login on the vault"))
        details: dict[str, Any] = {"via": "beheerder"}
        if forgotten := await clear_vault_two_factor(self.db, settings, account):
            details["remember_revoked"] = forgotten
        await self.audit.record(
            "vault.2fa.disable", p.actor, target_type="vault", target_id=user_id, details=details
        )
        await self.db.commit()

    async def reset(self, p: Principal, master_password_hash: str | None, settings: Settings) -> None:
        """Verwijdert de kluis met alle items. Zonder master password is de inhoud
        toch onleesbaar; dit is de enige 'herstel'-optie bij een vergeten wachtwoord.

        Bewijs vereist: het master password, of (als je dat kwijt bent) een browsersessie
        die net is ingelogd. Een gestolen of vergeten open sessie wist zo niet je kluis."""
        if master_password_hash:
            account = await self._verify_master(p, master_password_hash, settings, "vault.reset")
        else:
            if not await self._fresh_session(p):
                raise await self.audit.deny(
                    "vault.reset",
                    p.actor,
                    target_type="vault",
                    target_id=p.user.id,
                    message=(
                        _(
                            (
                                "Fill in your master password. If you forgot it, log in again and delete "
                                "the vault within {RESET_FRESH_LOGIN_MINUTES} minutes."
                            ),
                            RESET_FRESH_LOGIN_MINUTES=RESET_FRESH_LOGIN_MINUTES,
                        )
                    ),
                )
            account = await self.accounts.lock(p.user.id)
            if account is None:
                raise NotFoundError(_("You don't have a vault yet"))
        items, trash = await self.ciphers.counts(account.user_id)
        # Vóór het wissen: de apparaten verdwijnen met de kluis, en de relay (plugin push) moet nog
        # weten welke gsm's de afmelding krijgen.
        await publish(self.db, p.user.id, PushType.LOG_OUT)
        await WebAuthnCredentialRepository(self.db).delete_all(account.user_id, SCOPE_VAULT)
        await WebAuthnCredentialRepository(self.db).delete_all(account.user_id, SCOPE_UNLOCK)
        await self.accounts.delete(account)
        await self.audit.record(
            "vault.reset",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={"items_deleted": items + trash},
        )
        await self.db.commit()

    async def revoke_device(self, p: Principal, device_id: UUID) -> VaultDevice:
        device = await self.devices.get(device_id)
        if device is None or device.user_id != p.user.id:
            raise NotFoundError(_("Device not found"))
        device.remember_token_hash = None
        device.remember_until = None
        if device.revoked_at is None:
            device.revoked_at = datetime.now(UTC)
            await self.audit.record(
                "vault.device.revoke",
                p.actor,
                target_type="vault_device",
                target_id=device.id,
                details={"device": device.name, "client": device_type_name(device.type)},
            )
            await publish(self.db, device.user_id, PushType.LOG_OUT, device_id=device.id)
            await self.db.commit()
        return device

    # --- Bitwarden-clients -------------------------------------------------------------

    async def _touch(self, c: VaultCaller) -> datetime:
        """Lockt het account en zet een nieuwe revisiedatum (strikt stijgend)."""
        account = await self.accounts.lock(c.account.user_id)
        assert account is not None
        now = next_revision(account.revision_date)
        account.revision_date = now
        c.account = account
        return now

    async def set_user_key_id(self, c: VaultCaller, user_key_id: str) -> None:
        """De client meldt het id van zijn user key (nieuw in de Bitwarden-SDK)."""
        account = await self.accounts.lock(c.account.user_id)
        assert account is not None
        if account.user_key_id != user_key_id:
            account.user_key_id = user_key_id
            await self._record(c, "vault.user_key_id.set", "vault", account.user_id, user_key_id=user_key_id)
            await self.db.commit()

    async def _record(
        self, c: VaultCaller, action: str, target_type: str, target_id: Any, **details: Any
    ) -> None:
        await self.audit.record(
            action,
            c.actor,
            target_type=target_type,
            target_id=target_id,
            details={"client": c.client_label, **details},
        )

    async def push(
        self, c: VaultCaller, type_: PushType, item_id: UUID | None = None, revision: datetime | None = None
    ) -> None:
        """Meldt de wijziging aan de andere apparaten (live sync), bij de commit."""
        await publish(
            self.db, c.account.user_id, type_, item_id=item_id, revision=revision, context=c.device.identifier
        )

    async def _push_many(
        self, c: VaultCaller, ciphers: list[VaultCipher], type_: PushType, revision: datetime
    ) -> None:
        """Eén item: een gerichte melding. Meerdere: zoals Bitwarden één 'sync je items'."""
        if len(ciphers) == 1:
            await self.push(c, type_, ciphers[0].id, revision)
        elif ciphers:
            await self.push(c, PushType.SYNC_CIPHERS, revision=revision)

    async def _folder_id(self, c: VaultCaller, folder_id: UUID | None) -> UUID | None:
        if folder_id is not None and await self.folders.owned(c.account.user_id, folder_id) is None:
            raise InvalidOperationError(_("Folder not found"))
        return folder_id

    async def sync_data(self, c: VaultCaller) -> tuple[list[VaultFolder], list[VaultCipher]]:
        return (
            await self.folders.for_user(c.account.user_id),
            await self.ciphers.for_user(c.account.user_id),
        )

    async def get_cipher(self, c: VaultCaller, cipher_id: UUID) -> VaultCipher:
        cipher = await self.ciphers.owned(c.account.user_id, cipher_id)
        if cipher is None:
            raise NotFoundError(_("Item not found"))
        return cipher

    async def list_ciphers(self, c: VaultCaller) -> list[VaultCipher]:
        return [x for x in await self.ciphers.for_user(c.account.user_id) if x.deleted_at is None]

    async def create_cipher(
        self,
        c: VaultCaller,
        *,
        type_: int,
        payload: dict[str, Any],
        folder_id: UUID | None,
        favorite: bool,
        archived_at: datetime | None,
    ) -> VaultCipher:
        folder_id = await self._folder_id(c, folder_id)
        now = await self._touch(c)
        cipher = self.ciphers.add(
            VaultCipher(
                user_id=c.account.user_id,
                folder_id=folder_id,
                type=type_,
                data=payload,
                favorite=favorite,
                created_at=now,
                revision_date=now,
                archived_at=archived_at,
            )
        )
        await self.db.flush()
        await self._record(c, "vault.item.create", "vault_item", cipher.id, type=type_)
        await self.push(c, PushType.SYNC_CIPHER_CREATE, cipher.id, now)
        await self.db.commit()
        return cipher

    async def import_items(
        self,
        c: VaultCaller,
        *,
        folders: list[tuple[UUID | None, str]],
        ciphers: list[tuple[int, dict[str, Any], bool, datetime | None]],
        relationships: list[tuple[int, int]],
    ) -> tuple[int, int]:
        """Importeert een export die de client al versleuteld heeft, in één transactie.

        `folders` zijn (bestaand id of None, naam); een id dat niet van deze gebruiker is,
        wordt een nieuwe map (zoals bij Bitwarden). `relationships` koppelt de index van
        een item aan de index van een map. Geeft (nieuwe items, nieuwe mappen) terug.
        """
        folder_of: dict[int, int] = {}
        for item_index, folder_index in relationships:
            if item_index >= len(ciphers) or folder_index >= len(folders):
                raise InvalidOperationError(_("Invalid link between item and folder in the import"))
            folder_of[item_index] = folder_index
        now = await self._touch(c)
        folder_ids: list[UUID] = []
        created_folders = 0
        for existing_id, name in folders:
            folder = await self.folders.owned(c.account.user_id, existing_id) if existing_id else None
            if folder is None:
                folder = self.folders.add(
                    VaultFolder(id=new_uuid(), user_id=c.account.user_id, name=name, revision_date=now)
                )
                created_folders += 1
            folder_ids.append(folder.id)
        await self.db.flush()
        for index, (type_, payload, favorite, archived_at) in enumerate(ciphers):
            self.ciphers.add(
                VaultCipher(
                    user_id=c.account.user_id,
                    folder_id=folder_ids[folder_of[index]] if index in folder_of else None,
                    type=type_,
                    data=payload,
                    favorite=favorite,
                    created_at=now,
                    revision_date=now,
                    archived_at=archived_at,
                )
            )
        await self.db.flush()
        await self._record(
            c, "vault.import", "vault", c.account.user_id, items=len(ciphers), folders=created_folders
        )
        await self.push(c, PushType.SYNC_VAULT, revision=now)
        await self.db.commit()
        return len(ciphers), created_folders

    async def update_cipher(
        self,
        c: VaultCaller,
        cipher_id: UUID,
        *,
        type_: int,
        payload: dict[str, Any],
        folder_id: UUID | None,
        favorite: bool,
        archived_at: datetime | None,
        last_known_revision: datetime | None,
    ) -> VaultCipher:
        # Eerst het account locken (zoals elke schrijfactie op de kluis), dan pas het item
        # opnieuw lezen en vergelijken. Anders kunnen twee gelijktijdige opslagen van dezelfde
        # oude kopie allebei de controle doorstaan en overschrijft de tweede de eerste.
        now = await self._touch(c)
        cipher = await self.ciphers.owned(c.account.user_id, cipher_id, fresh=True)
        if cipher is None:
            raise NotFoundError(_("Item not found"))
        # Een client met een oudere kopie mag niet overschrijven. Bitwarden-server laat hier
        # één seconde marge; daardoor won een tweede opslag van dezelfde oude kopie binnen
        # die seconde toch. Revisies zijn nu hele, strikt stijgende milliseconden, dus de
        # kopie klopt enkel als ze op de milliseconde gelijk is.
        if last_known_revision is not None and is_stale(cipher.revision_date, last_known_revision):
            # Niets wijzigen, wel vastleggen dat een verouderde kopie geweigerd werd.
            actor, label = c.actor, c.client_label
            await self.db.rollback()
            await self.audit.record(
                "vault.item.update",
                actor,
                outcome="denied",
                target_type="vault_item",
                target_id=cipher_id,
                details={
                    "client": label,
                    "reden": _("outdated copy"),
                    "client_revisie": last_known_revision.astimezone(UTC).isoformat(),
                },
            )
            await self.db.commit()
            raise StaleCipherError()
        now = later_second(cipher.revision_date, now)
        c.account.revision_date = now  # het account blijft de nieuwste revisie
        folder_id = await self._folder_id(c, folder_id)
        version = await self._keep_version(c, cipher, "update")
        removed = removed_fields(cipher.data or {}, payload)
        cipher.type = type_
        cipher.data = payload
        cipher.folder_id = folder_id
        cipher.favorite = favorite
        cipher.archived_at = archived_at
        cipher.revision_date = now
        details: dict[str, Any] = {"type": type_, "versie": version.id}
        if last_known_revision is None:
            # Bitwarden laat dit toe; we noteren het, want zo'n opslag is niet gecontroleerd.
            details["revisiecontrole"] = "ontbrak"
        if removed:
            details["verwijderde_velden"] = removed
        await self._record(c, "vault.item.update", "vault_item", cipher.id, **details)
        await self.push(c, PushType.SYNC_CIPHER_UPDATE, cipher.id, now)
        await self.db.commit()
        return cipher

    async def _keep_version(
        self, c: VaultCaller | None, cipher: VaultCipher, reason: str
    ) -> VaultCipherVersion:
        """Bewaart de huidige (versleutelde) stand van het item vóór het overschreven wordt."""
        version = self.versions.add(
            VaultCipherVersion(
                cipher_id=cipher.id,
                user_id=cipher.user_id,
                type=cipher.type,
                data=cipher.data,
                folder_id=cipher.folder_id,
                favorite=cipher.favorite,
                revision_date=cipher.revision_date,
                deleted_at=cipher.deleted_at,
                archived_at=cipher.archived_at,
                replaced_at=datetime.now(UTC),
                reason=reason,
                replaced_by=c.client_label[:320] if c is not None else "beheerder",
            )
        )
        await self.db.flush()
        await self.versions.prune(cipher.id, CIPHER_VERSIONS_KEPT)
        return version

    async def restore_version_as_copy(self, user_id: UUID, version_id: int, actor: Any) -> VaultCipher:
        """Zet een bewaarde versie terug als NIEUW item naast het huidige (nooit overschrijven).

        Zo kies je zelf in de app welke versie klopt en verwijder je daarna de andere.
        """
        version = await self.versions.owned(user_id, version_id)
        if version is None:
            raise NotFoundError(_("Version not found"))
        account = await self.accounts.lock(user_id)
        assert account is not None
        now = next_revision(account.revision_date)
        account.revision_date = now
        folder_id = version.folder_id
        if folder_id is not None and await self.folders.owned(user_id, folder_id) is None:
            folder_id = None
        copy = self.ciphers.add(
            VaultCipher(
                user_id=user_id,
                folder_id=folder_id,
                type=version.type,
                data=version.data,
                favorite=version.favorite,
                created_at=now,
                revision_date=now,
                archived_at=version.archived_at,
            )
        )
        await self.db.flush()
        await self.audit.record(
            "vault.item.restore_version",
            actor,
            target_type="vault_item",
            target_id=copy.id,
            details={"versie": version.id, "van_item": str(version.cipher_id)},
        )
        await publish(self.db, user_id, PushType.SYNC_VAULT, revision=now)
        await self.db.commit()
        return copy

    async def update_cipher_partial(
        self, c: VaultCaller, cipher_id: UUID, *, folder_id: UUID | None, favorite: bool
    ) -> VaultCipher:
        cipher = await self.get_cipher(c, cipher_id)
        cipher.folder_id = await self._folder_id(c, folder_id)
        cipher.favorite = favorite
        cipher.revision_date = await self._touch(c)
        await self.push(c, PushType.SYNC_CIPHER_UPDATE, cipher.id, cipher.revision_date)
        await self.db.commit()
        return cipher

    async def trash_ciphers(self, c: VaultCaller, cipher_ids: list[UUID]) -> None:
        ciphers = await self.ciphers.owned_many(c.account.user_id, cipher_ids)
        if not ciphers:
            raise NotFoundError(_("Item not found"))
        now = await self._touch(c)
        for cipher in ciphers:
            if cipher.deleted_at is None:
                cipher.deleted_at = now
                cipher.revision_date = now
                await self._record(c, "vault.item.trash", "vault_item", cipher.id)
        await self._push_many(c, ciphers, PushType.SYNC_CIPHER_UPDATE, now)
        await self.db.commit()

    async def restore_ciphers(self, c: VaultCaller, cipher_ids: list[UUID]) -> list[VaultCipher]:
        ciphers = await self.ciphers.owned_many(c.account.user_id, cipher_ids)
        if not ciphers:
            raise NotFoundError(_("Item not found"))
        now = await self._touch(c)
        for cipher in ciphers:
            if cipher.deleted_at is not None:
                cipher.deleted_at = None
                cipher.revision_date = now
                await self._record(c, "vault.item.restore", "vault_item", cipher.id)
        await self._push_many(c, ciphers, PushType.SYNC_CIPHER_UPDATE, now)
        await self.db.commit()
        return ciphers

    async def set_archived(
        self, c: VaultCaller, cipher_ids: list[UUID], *, archived: bool
    ) -> list[VaultCipher]:
        """Archiveren vanuit de Bitwarden-apps (backlog 165, `PUT /ciphers/archive` en `/unarchive`):
        het item verdwijnt uit de lijst en uit het invullen, maar blijft in de kluis, de export en
        het archief. Items buiten de prullenbak: je eigen items, en items van een gedeelde kluis die
        je ziet (ook met enkel leesrecht). Die laatste archiveer je enkel voor jezelf, zoals Bitwarden
        (backlog 168): de anderen zien ze gewoon, het item zelf verandert niet."""
        owned = await self.ciphers.owned_many(c.account.user_id, cipher_ids)
        own = [x for x in owned if x.deleted_at is None and (x.archived_at is None) == archived]
        mine = {x.id for x in owned}
        others = [i for i in dict.fromkeys(cipher_ids) if i not in mine]
        shared: list[VaultCipher] = []
        if others:
            visible = await visible_org_ciphers_by_id(self.db, await access_for(self.db, c.user.id), others)
            current = await org_archives(self.db, c.user.id, [x.id for x in visible])
            shared = [x for x in visible if x.deleted_at is None and (x.id in current) != archived]
        if not own and not shared:
            raise InvalidOperationError(
                _("Nothing archived: none of these items is outside the trash and not yet in your archive.")
                if archived
                else _("Nothing taken out of the archive: none of these items is in your archive.")
            )
        now = await self._touch(c)
        action = "vault.item.archive" if archived else "vault.item.unarchive"
        for cipher in own:
            cipher.archived_at = now if archived else None
            cipher.revision_date = now
            await self._record(c, action, "vault_item", cipher.id)
        for cipher in shared:
            if archived:
                self.db.add(VaultCipherArchive(cipher_id=cipher.id, user_id=c.user.id, archived_at=now))
            else:
                await self.db.execute(
                    delete(VaultCipherArchive).where(
                        VaultCipherArchive.cipher_id == cipher.id, VaultCipherArchive.user_id == c.user.id
                    )
                )
            await self.audit.record(
                action,
                c.actor,
                organization_id=cipher.organization_id,
                target_type="vault_item",
                target_id=cipher.id,
                details={"client": c.client_label, "enkel_voor_jou": True},
            )
        if shared:
            # Het gedeelde item zelf verandert niet (geen nieuwe revisie voor de anderen): je eigen
            # apparaten halen alles opnieuw op, zoals Bitwarden na archiveren.
            await self.push(c, PushType.SYNC_CIPHERS, revision=now)
        else:
            await self._push_many(c, own, PushType.SYNC_CIPHER_UPDATE, now)
        await self.db.commit()
        return own + shared

    async def delete_ciphers(self, c: VaultCaller, cipher_ids: list[UUID]) -> None:
        ciphers = await self.ciphers.owned_many(c.account.user_id, cipher_ids)
        if not ciphers:
            raise NotFoundError(_("Item not found"))
        now = await self._touch(c)
        await self._push_many(c, ciphers, PushType.SYNC_LOGIN_DELETE, now)
        for cipher in ciphers:
            version = await self._keep_version(c, cipher, "delete")
            await self._record(c, "vault.item.delete", "vault_item", cipher.id, versie=version.id)
            await self.ciphers.delete(cipher)
        await self.db.commit()

    async def move_ciphers(self, c: VaultCaller, cipher_ids: list[UUID], folder_id: UUID | None) -> None:
        folder_id = await self._folder_id(c, folder_id)
        ciphers = await self.ciphers.owned_many(c.account.user_id, cipher_ids)
        now = await self._touch(c)
        for cipher in ciphers:
            cipher.folder_id = folder_id
            cipher.revision_date = now
        await self._push_many(c, ciphers, PushType.SYNC_CIPHER_UPDATE, now)
        await self.db.commit()

    async def create_folder(self, c: VaultCaller, name: str) -> VaultFolder:
        now = await self._touch(c)
        folder = self.folders.add(VaultFolder(user_id=c.account.user_id, name=name, revision_date=now))
        await self.db.flush()
        await self._record(c, "vault.folder.create", "vault_folder", folder.id)
        await self.push(c, PushType.SYNC_FOLDER_CREATE, folder.id, now)
        await self.db.commit()
        return folder

    async def get_folder(self, c: VaultCaller, folder_id: UUID) -> VaultFolder:
        folder = await self.folders.owned(c.account.user_id, folder_id)
        if folder is None:
            raise NotFoundError(_("Folder not found"))
        return folder

    async def update_folder(self, c: VaultCaller, folder_id: UUID, name: str) -> VaultFolder:
        folder = await self.get_folder(c, folder_id)
        folder.name = name
        folder.revision_date = await self._touch(c)
        await self._record(c, "vault.folder.update", "vault_folder", folder.id)
        await self.push(c, PushType.SYNC_FOLDER_UPDATE, folder.id, folder.revision_date)
        await self.db.commit()
        return folder

    async def delete_folder(self, c: VaultCaller, folder_id: UUID) -> None:
        folder = await self.get_folder(c, folder_id)
        now = await self._touch(c)
        await self._record(c, "vault.folder.delete", "vault_folder", folder.id)
        await self.push(c, PushType.SYNC_FOLDER_DELETE, folder.id, now)
        await self.folders.delete(folder)
        await self.db.commit()
