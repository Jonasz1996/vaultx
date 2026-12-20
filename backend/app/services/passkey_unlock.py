"""Kluis ontgrendelen met een passkey (backlog 264, plugin ``kluis-passkey``, standaard uit).

Zoals *Log in with passkey* van Bitwarden, voor de webkluis, Notities en de Configs-kluis van VaultX.
Een passkey met de WebAuthn-uitbreiding PRF geeft de browser bij elke aanmelding dezelfde 32 geheime
bytes voor dezelfde invoer (``PRF_SALT``). Daaruit maakt de browser met HKDF een sleutel en
versleutelt daarmee de user key van de kluis (EncString type 2). VaultX bewaart enkel dat resultaat
bij de passkey; de PRF-bytes en de ruwe user key verlaten de browser nooit.

| aanvaller heeft                               | resultaat                                         |
|-----------------------------------------------|---------------------------------------------------|
| dump van de VaultX-database                   | niets: de ingepakte sleutel vraagt de passkey     |
| je VaultX-sessie                              | niets: de passkey (met pincode of biometrie) ontbreekt |
| je VaultX-sessie en je master password        | geen passkey koppelen zonder ook je tweede stap   |

- Koppelen vraagt het master password (de browser heeft de ruwe user key nodig) en, als
  tweestapsverificatie aan staat, ook de tweede stap: anders zou een nieuwe passkey die omzeilen.
- Ontgrendelen vraagt een VaultX-sessie (voor de challenge) en de passkey met gebruikersverificatie
  (pincode, vingerafdruk of gezicht). Dat zijn samen al twee factoren, dus de tweede stap van de kluis
  komt er niet nog eens bij, zoals bij Bitwarden.
- Master password wijzigen, de sleutel van de kluis vervangen, noodtoegang overnemen of de kluis
  leegmaken haalt alle passkeys om te ontgrendelen weg (``VaultService.sign_out_everywhere``, ``reset``).
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers.structs import ResidentKeyRequirement, UserVerificationRequirement

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import N_, _
from app.models import WebAuthnCredential
from app.repositories import VaultAccountRepository
from app.services import ntfy
from app.services.audit import AuditService
from app.services.device_unlock import ENC_STRING_RE
from app.services.lockout import count_failure
from app.services.principal import Principal
from app.services.vault import VaultService
from app.services.webauthn import SCOPE_UNLOCK, WebAuthnError, WebAuthnService

PLUGIN = "kluis-passkey"
MAX_PASSKEYS = 10
# Vaste invoer voor PRF. De browser zet er zelf "WebAuthn PRF" en een nulbyte voor en hasht het geheel,
# dus deze bytes komen nooit rechtstreeks bij de sleutel.
PRF_SALT = hashlib.sha256(b"VaultX: de kluis ontgrendelen met een passkey (v1)").digest()
NO_PRF = N_(
    "This passkey can't unlock your vault: it doesn't support the PRF extension. A YubiKey 5, "
    "Google Password Manager (Android), iCloud Keychain and Windows Hello (Windows 11) usually "
    "can."
)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def usable(creds: list[WebAuthnCredential]) -> list[WebAuthnCredential]:
    return [c for c in creds if c.wrapped_user_key]


def without_prf(credential: dict[str, Any]) -> dict[str, Any]:
    """Wat de browser over uitbreidingen meldt, hoort niet bij de controle en kan PRF-uitvoer bevatten:
    die mag VaultX nooit zien, dus ze gaat er vóór alles af."""
    return {k: v for k, v in credential.items() if k not in ("clientExtensionResults", "extensions")}


class PasskeyUnlockService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.webauthn = WebAuthnService(db, settings)
        self.accounts = VaultAccountRepository(db)
        self.audit = AuditService(db)

    async def passkeys(self, user_id: UUID) -> list[WebAuthnCredential]:
        return await self.webauthn.credentials(user_id, SCOPE_UNLOCK)

    # ------------------------------------------------------------------ koppelen

    async def registration_options(
        self,
        p: Principal,
        master_password_hash: str,
        code: str | None,
        security_key: str | None,
    ) -> tuple[dict[str, Any], str]:
        """Stap 1: na het master password (en de tweede stap) de opties voor navigator.credentials.create
        en de user key (versleuteld met de master key, zoals ``/me/vault/unlock``). Gebruikersverificatie
        is verplicht; PRF vraagt de browser met ``extensions.prf``."""
        account = await VaultService(self.db).prove_login(
            p, master_password_hash, code, security_key, self.settings, "vault.passkey_unlock.add"
        )
        await self.db.commit()
        if len(await self.passkeys(p.user.id)) >= MAX_PASSKEYS:
            raise InvalidOperationError(
                _("You can link at most {MAX_PASSKEYS} passkeys to unlock.", MAX_PASSKEYS=MAX_PASSKEYS)
            )
        try:
            options = await self.webauthn.registration_options(
                p.user.id,
                SCOPE_UNLOCK,
                account.email,
                p.user.display_name or account.email,
                user_verification=UserVerificationRequirement.REQUIRED,
                resident_key=ResidentKeyRequirement.PREFERRED,
            )
        except WebAuthnError as exc:
            raise InvalidOperationError(str(exc)) from exc
        options["extensions"] = {"prf": {}}
        return options, account.user_key

    async def add(
        self, p: Principal, name: str, credential: dict[str, Any], wrapped_user_key: str
    ) -> WebAuthnCredential:
        """Stap 2: de nieuwe passkey met de user key die de browser ermee inpakte. De challenge kreeg je
        pas na je master password (en tweede stap), dus die hoeven hier niet opnieuw."""
        if not ENC_STRING_RE.match(wrapped_user_key):
            raise InvalidOperationError(_("The wrapped key must be an encrypted EncString (type 2)"))
        prf = (credential.get("clientExtensionResults") or {}).get("prf") or {}
        if isinstance(prf, dict) and prf.get("enabled") is False:
            raise InvalidOperationError(_(NO_PRF))
        account = await self.accounts.lock(p.user.id)
        if account is None:
            raise NotFoundError(_("You don't have a vault yet"))
        if len(await self.passkeys(p.user.id)) >= MAX_PASSKEYS:
            raise InvalidOperationError(
                _("You can link at most {MAX_PASSKEYS} passkeys to unlock.", MAX_PASSKEYS=MAX_PASSKEYS)
            )
        try:
            cred = await self.webauthn.register(
                p.user.id, SCOPE_UNLOCK, name, json.dumps(without_prf(credential)), require_uv=True
            )
        except WebAuthnError as exc:
            raise InvalidOperationError(str(exc)) from exc
        cred.wrapped_user_key = wrapped_user_key
        await self.audit.record(
            "vault.passkey_unlock.add",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={"name": cred.name, "passkey": cred.backed_up, "passkey_id": str(cred.id)},
        )
        await self.db.commit()
        # Backlog 265: ook bovenaan Mijn kluis (``VaultNotices``, met naam en adres). Via ntfy enkel
        # wat er gebeurde: niet wie, niet de naam van de passkey (die kan "iPhone van ..." zijn).
        ntfy.later(
            self.settings,
            f"passkey-ontgrendelen:{cred.id}",
            _("Passkey to unlock a vault linked"),
            _(
                "Someone linked a passkey that opens a vault without the master password. Wasn't that "
                "you? Remove it at My vault > Apps, devices and security and change your master "
                "password."
            ),
            priority=ntfy.WAARSCHUWING,
            tags=("key",),
            click="/vault/settings",
        )
        return cred

    async def remove(self, p: Principal, passkey_id: UUID) -> None:
        cred = await self.db.get(WebAuthnCredential, passkey_id)
        if cred is None or cred.user_id != p.user.id or cred.scope != SCOPE_UNLOCK:
            raise NotFoundError(_("Passkey not found"))
        name = cred.name
        await self.db.delete(cred)
        await self.audit.record(
            "vault.passkey_unlock.remove",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={"name": name},
        )
        await self.db.commit()

    # ------------------------------------------------------------------ ontgrendelen

    async def unlock_options(self, p: Principal) -> dict[str, Any]:
        """Opties voor navigator.credentials.get, met de PRF-invoer. Enkel met een VaultX-sessie: wie de
        passkey heeft maar niet aangemeld is bij VaultX, krijgt geen challenge."""
        if await self.accounts.get(p.user.id) is None:
            raise NotFoundError(_("You don't have a vault yet"))
        creds = usable(await self.passkeys(p.user.id))
        if not creds:
            raise NotFoundError(_("You don't have a passkey to unlock your vault yet"))
        options = self.webauthn.assertion_options(
            p.user.id, SCOPE_UNLOCK, creds, user_verification=UserVerificationRequirement.REQUIRED
        )
        if options is None:
            raise InvalidOperationError(
                _("Passkeys only work on the VaultX domain name. Unlock here with your master password.")
            )
        options["extensions"] = {"prf": {"eval": {"first": b64url(PRF_SALT)}}}
        return options

    async def open(self, p: Principal, credential: str) -> tuple[str, int]:
        """Notities en de Configs-kluis: de passkey controleren en de ingepakte user key teruggeven (met de
        sleutelgeneratie, zoals ``/me/vault/unlock``). Een fout telt mee voor de vergrendeling."""
        account = await self.accounts.lock(p.user.id)
        if account is None:
            raise NotFoundError(_("You don't have a vault yet"))
        now = datetime.now(UTC)
        if account.locked_until is not None and account.locked_until > now:
            await self.audit.record(
                "vault.unlock",
                p.actor,
                outcome="denied",
                target_type="vault",
                target_id=p.user.id,
                details={"reason": _("temporarily locked"), "via": "passkey"},
            )
            await self.db.commit()
            raise PermissionDeniedError(_("Too many failed attempts. Try again in a few minutes."))
        creds = usable(await self.passkeys(p.user.id))
        try:
            cred = await self.webauthn.verify(p.user.id, SCOPE_UNLOCK, credential, creds, require_uv=True)
        except WebAuthnError as exc:
            details: dict[str, Any] = {"reason": _("passkey not accepted"), "via": "passkey"}
            if await count_failure(
                self.db,
                account,
                max_failed=self.settings.vault_max_failed_logins,
                lockout_minutes=self.settings.vault_lockout_minutes,
            ):
                details["locked_until"] = account.locked_until.isoformat()
            await self.audit.record(
                "vault.unlock",
                p.actor,
                outcome="failure",
                target_type="vault",
                target_id=p.user.id,
                details=details,
            )
            await self.db.commit()
            raise InvalidOperationError(str(exc)) from exc
        account.failed_logins = 0
        account.locked_until = None
        await self.audit.record(
            "vault.unlock",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={"via": "passkey", "passkey": cred.name},
        )
        await self.db.commit()
        assert cred.wrapped_user_key is not None
        return cred.wrapped_user_key, account.key_generation
