"""Kluisoverzicht voor instantiebeheerders (backlog 30), zoals de admin-pagina van Vaultwarden.

Per gebruiker: kluis actief, tweestapsverificatie, apparaten, laatste sync en aantallen, en
hoeveel passkeys de kluis openen zonder master password (backlog 274, plugin ``kluis-passkey``).
Nooit inhoud: geen namen van items, sleutels of passkeys, geen hashes. Eén query met subqueries,
zodat de pagina ook bij honderden gebruikers snel blijft.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermissionDeniedError
from app.core.i18n import _
from app.models import (
    User,
    VaultAccount,
    VaultCipher,
    VaultDevice,
    VaultEmergencyAccess,
    VaultOrgKey,
    VaultSend,
    WebAuthnCredential,
)
from app.models.vault import KdfType
from app.services.principal import Principal
from app.services.webauthn import SCOPE_UNLOCK, SCOPE_VAULT

# Onder deze waarden toont het overzicht een waarschuwing (Bitwarden-standaard: 600 000 / 64 MiB).
MIN_PBKDF2_ITERATIONS = 600_000
MIN_ARGON2_MEMORY_MIB = 64


@dataclass(slots=True)
class VaultAccountSummary:
    user_id: UUID
    name: str
    email: str | None
    is_active: bool
    has_vault: bool
    vault_email: str | None
    created_at: datetime | None
    kdf: str | None
    kdf_weak: bool
    totp: bool
    security_keys: int
    unlock_passkeys: int
    devices: int
    last_sync_at: datetime | None
    items: int
    trashed: int
    sends: int
    shared_vaults: int
    emergency_contacts: int
    api_key: bool
    locked_until: datetime | None


def _kdf(account: VaultAccount) -> tuple[str, bool]:
    if account.kdf_type == KdfType.argon2id:
        mem = account.kdf_memory or 0
        label = f"Argon2id, {account.kdf_iterations}×, {mem} MiB, {account.kdf_parallelism or 1} threads"
        return label, mem < MIN_ARGON2_MEMORY_MIB
    return f"PBKDF2, {account.kdf_iterations:,}".replace(",", ".") + _(" iterations"), (
        account.kdf_iterations < MIN_PBKDF2_ITERATIONS
    )


class VaultAdminService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _query(self, q: str | None, only_vault: bool) -> Select:
        u, a = User, VaultAccount

        def count(stmt):
            return stmt.scalar_subquery()

        items = count(
            select(func.count())
            .select_from(VaultCipher)
            .where(VaultCipher.user_id == u.id, VaultCipher.deleted_at.is_(None))
        )
        trashed = count(
            select(func.count())
            .select_from(VaultCipher)
            .where(VaultCipher.user_id == u.id, VaultCipher.deleted_at.is_not(None))
        )
        devices = count(
            select(func.count())
            .select_from(VaultDevice)
            .where(VaultDevice.user_id == u.id, VaultDevice.revoked_at.is_(None))
        )
        last_sync = count(select(func.max(VaultDevice.last_seen_at)).where(VaultDevice.user_id == u.id))
        keys = count(
            select(func.count())
            .select_from(WebAuthnCredential)
            .where(WebAuthnCredential.user_id == u.id, WebAuthnCredential.scope == SCOPE_VAULT)
        )
        # Enkel passkeys met een ingepakte user key: alleen die openen de kluis (passkey_unlock.usable).
        unlock = count(
            select(func.count())
            .select_from(WebAuthnCredential)
            .where(
                WebAuthnCredential.user_id == u.id,
                WebAuthnCredential.scope == SCOPE_UNLOCK,
                WebAuthnCredential.wrapped_user_key.is_not(None),
            )
        )
        sends = count(select(func.count()).select_from(VaultSend).where(VaultSend.user_id == u.id))
        orgs = count(select(func.count()).select_from(VaultOrgKey).where(VaultOrgKey.user_id == u.id))
        emergency = count(
            select(func.count())
            .select_from(VaultEmergencyAccess)
            .where(VaultEmergencyAccess.grantor_id == u.id)
        )
        stmt = (
            select(u, a, items, trashed, devices, last_sync, keys, unlock, sends, orgs, emergency)
            .outerjoin(a, a.user_id == u.id)
            .order_by(a.user_id.is_(None), func.lower(func.coalesce(u.display_name, u.username, u.email)))
        )
        if only_vault:
            stmt = stmt.where(a.user_id.is_not(None))
        if q:
            like = f"%{q.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(func.coalesce(u.email, "")).like(like),
                    func.lower(func.coalesce(u.display_name, "")).like(like),
                    func.lower(func.coalesce(u.username, "")).like(like),
                    func.lower(func.coalesce(a.email, "")).like(like),
                )
            )
        return stmt

    async def overview(
        self,
        p: Principal,
        *,
        q: str | None = None,
        only_vault: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[VaultAccountSummary], int, dict[str, int]]:
        if not p.is_admin:
            raise PermissionDeniedError(_("Only instance administrators see the vault overview."))
        stmt = self._query(q, only_vault)
        total = await self.db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
        rows = (await self.db.execute(stmt.limit(limit).offset(offset))).all()
        now = datetime.now(UTC)
        out: list[VaultAccountSummary] = []
        for user, account, items, trashed, devices, last_sync, keys, unlock, sends, orgs, emergency in rows:
            kdf, weak = _kdf(account) if account else (None, False)
            locked = account.locked_until if account and account.locked_until else None
            if locked and locked <= now:
                locked = None
            out.append(
                VaultAccountSummary(
                    user_id=user.id,
                    name=user.display_name or user.username or user.email or "?",
                    email=user.email,
                    is_active=user.is_active,
                    has_vault=account is not None,
                    vault_email=account.email if account else None,
                    created_at=account.created_at if account else None,
                    kdf=kdf,
                    kdf_weak=weak,
                    totp=bool(account and account.totp_secret),
                    security_keys=keys,
                    unlock_passkeys=unlock if account else 0,
                    devices=devices,
                    last_sync_at=last_sync,
                    items=items,
                    trashed=trashed,
                    sends=sends,
                    shared_vaults=orgs,
                    emergency_contacts=emergency,
                    api_key=bool(account and account.api_key),
                    locked_until=locked,
                )
            )
        return out, total, await self._totals()

    async def _totals(self) -> dict[str, int]:
        a = VaultAccount
        vaults = await self.db.scalar(select(func.count()).select_from(a)) or 0
        with_2fa = (
            await self.db.scalar(
                select(func.count())
                .select_from(a)
                .where(
                    or_(
                        a.totp_secret.is_not(None),
                        a.user_id.in_(
                            select(WebAuthnCredential.user_id).where(WebAuthnCredential.scope == SCOPE_VAULT)
                        ),
                    )
                )
            )
            or 0
        )
        with_unlock = (
            await self.db.scalar(
                select(func.count())
                .select_from(a)
                .where(
                    a.user_id.in_(
                        select(WebAuthnCredential.user_id).where(
                            WebAuthnCredential.scope == SCOPE_UNLOCK,
                            WebAuthnCredential.wrapped_user_key.is_not(None),
                        )
                    )
                )
            )
            or 0
        )
        users = await self.db.scalar(select(func.count()).select_from(User).where(User.is_active)) or 0
        return {
            "users": users,
            "vaults": vaults,
            "with_2fa": with_2fa,
            "without_2fa": vaults - with_2fa,
            "with_unlock_passkey": with_unlock,
        }
