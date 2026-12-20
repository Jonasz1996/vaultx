"""Herstelsleutel van de kluis (grote update 18/12, punt 7).

Vergat je je master password, dan was je kluis tot nu toe weg (behalve met noodtoegang *overnemen*).
Met een herstelsleutel zet je een nieuw master password en blijven al je items.

Zoals de rest van de kluis: VaultX ziet de herstelsleutel nooit.

- De browser maakt 32 willekeurige bytes (de herstelsleutel, om af te drukken) en leidt er met
  HKDF-SHA256 twee sleutels uit af: ``wrap`` (64 bytes) pakt de user key in, ``auth`` (32 bytes) is
  het bewijs. VaultX bewaart de ingepakte user key en SHA-256(auth).
- Maken vraagt je master password (zoals een export). Een nieuwe vervangt de oude; weghalen kan altijd.
- Herstellen gebeurt in de webinterface, met een VaultX-sessie die minder dan 10 minuten oud is
  (zoals de kluis leegmaken): je bewijst dat je net aanmeldde (Authentik of je VaultX-wachtwoord) en
  dat je de herstelsleutel hebt. Stap 1 geeft de ingepakte user key, stap 2 zet het nieuwe master
  password. Daarna zijn alle apparaten afgemeld, zoals bij het wijzigen van je master password, en
  meldt VaultX het (ntfy, Beveiligingsmeldingen via de auditlog).
- Vijf foute herstelsleutels: een kwartier niets. Een sleutelrotatie maakt de herstelsleutel ongeldig
  (hij hoort bij één sleutel van de kluis); met de kluis verdwijnt ook de herstelsleutel.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import _
from app.models import VaultAccount, VaultRecoveryKey
from app.schemas.vault import RecoveryKeyCreate, RecoveryKeyFinish, RecoveryKeyStatus
from app.services import ntfy
from app.services.audit import AuditService
from app.services.principal import Principal
from app.services.vault import RESET_FRESH_LOGIN_MINUTES, VaultService
from app.services.vault_push import PushType, publish

MAX_FAILURES = 5
LOCK_MINUTES = 15


def auth_hash(auth_b64: str) -> str:
    return hashlib.sha256(base64.b64decode(auth_b64)).hexdigest()


class RecoveryKeyService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.vault = VaultService(db)
        self.audit = AuditService(db)

    async def _account(self, p: Principal) -> VaultAccount:
        account = await self.vault.accounts.get(p.user.id)
        if account is None:
            raise NotFoundError(_("You don't have a vault yet"))
        return account

    async def status(self, p: Principal) -> RecoveryKeyStatus:
        account = await self._account(p)
        row = await self.db.get(VaultRecoveryKey, p.user.id)
        if row is None:
            return RecoveryKeyStatus(exists=False)
        return RecoveryKeyStatus(
            exists=True,
            valid=row.key_generation == account.key_generation,
            created_at=row.created_at,
            used_at=row.used_at,
        )

    async def create(self, p: Principal, body: RecoveryKeyCreate) -> RecoveryKeyStatus:
        account = await self.vault._verify_master(  # noqa: SLF001 - zelfde controle als elders in de kluis
            p, body.master_password_hash, self.settings, "vault.recovery_key.create"
        )
        row = await self.db.get(VaultRecoveryKey, p.user.id)
        replaced = row is not None
        if row is None:
            row = VaultRecoveryKey(user_id=p.user.id)
            self.db.add(row)
        row.enc_user_key = body.enc_user_key
        row.auth_hash = auth_hash(body.auth)
        row.key_generation = account.key_generation
        row.created_at = datetime.now(UTC)
        row.used_at = None
        row.failures = 0
        row.locked_until = None
        await self.audit.record(
            "vault.recovery_key.create",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={"replaced": replaced},
        )
        await self.db.commit()
        ntfy.later(
            self.settings,
            f"herstelsleutel:{p.user.id}",
            _("Recovery key for a vault created"),
            _(
                "Someone created a recovery key that can set a new master password for a vault. Wasn't "
                "that you? Remove it at My vault > Apps, devices and security and change your master "
                "password."
            ),
            priority=ntfy.WAARSCHUWING,
            tags=("key",),
            click="/vault/settings",
        )
        return await self.status(p)

    async def delete(self, p: Principal) -> None:
        row = await self.db.get(VaultRecoveryKey, p.user.id)
        if row is None:
            raise NotFoundError(_("There is no recovery key"))
        await self.db.delete(row)
        await self.audit.record(
            "vault.recovery_key.delete", p.actor, target_type="vault", target_id=p.user.id
        )
        await self.db.commit()

    async def _check(self, p: Principal, auth: str, step: str) -> tuple[VaultAccount, VaultRecoveryKey]:
        """Verse sessie, een geldige herstelsleutel en het juiste bewijs. Commit bij een fout."""
        action = "vault.recovery_key.use"
        if not await self.vault._fresh_session(p):  # noqa: SLF001
            raise await self.audit.deny(
                action,
                p.actor,
                target_type="vault",
                target_id=p.user.id,
                message=_(
                    "Log in again first: recovering with a recovery key only works within "
                    "{minutes} minutes after logging in.",
                    minutes=RESET_FRESH_LOGIN_MINUTES,
                ),
            )
        account = await self.vault.accounts.lock(p.user.id)
        if account is None:
            raise NotFoundError(_("You don't have a vault yet"))
        row = await self.db.get(VaultRecoveryKey, p.user.id, with_for_update=True)
        if row is None:
            raise NotFoundError(_("There is no recovery key for this vault"))
        now = datetime.now(UTC)
        if row.locked_until is not None and row.locked_until > now:
            raise PermissionDeniedError(_("Too many wrong recovery keys. Try again in a quarter of an hour."))
        if row.key_generation != account.key_generation:
            raise InvalidOperationError(
                _(
                    "This recovery key belongs to an earlier key of your vault (key rotation). "
                    "It no longer works."
                )
            )
        if not hmac.compare_digest(row.auth_hash, auth_hash(auth)):
            row.failures = (row.failures or 0) + 1
            details: dict = {"step": step, "reason": _("wrong recovery key")}
            if row.failures >= MAX_FAILURES:
                row.failures = 0
                row.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                details["locked_until"] = row.locked_until.isoformat()
            await self.audit.record(
                action, p.actor, outcome="failure", target_type="vault", target_id=p.user.id, details=details
            )
            await self.db.commit()
            raise InvalidOperationError(_("This recovery key is not right"))
        return account, row

    async def start(self, p: Principal, auth: str) -> tuple[VaultAccount, VaultRecoveryKey]:
        account, row = await self._check(p, auth, "start")
        row.failures = 0
        await self.db.commit()
        return account, row

    async def finish(self, p: Principal, body: RecoveryKeyFinish) -> None:
        account, row = await self._check(p, body.auth, "finish")
        now = datetime.now(UTC)
        account.kdf_type = body.kdf
        account.kdf_iterations = body.kdf_iterations
        account.kdf_memory = body.kdf_memory
        account.kdf_parallelism = body.kdf_parallelism
        account.failed_logins = 0
        account.locked_until = None
        revoked, unlocks = await self.vault.set_master_password(
            account, body.master_password_hash, body.user_key, now, reason="recovery_key"
        )
        row.used_at = now
        row.failures = 0
        await self.audit.record(
            "vault.recovery_key.use",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={"kdf": body.kdf, "devices_signed_out": revoked, "device_unlocks_revoked": unlocks},
        )
        await publish(self.db, account.user_id, PushType.LOG_OUT)
        await self.db.commit()
        ntfy.later(
            self.settings,
            f"herstelsleutel-gebruikt:{p.user.id}",
            _("Master password reset with a recovery key"),
            _(
                "Someone set a new master password for a vault with its recovery key; all devices were "
                "signed out. Wasn't that you? Change your VaultX password and master password now."
            ),
            priority=ntfy.WAARSCHUWING,
            tags=("key",),
            click="/vault/settings",
        )
