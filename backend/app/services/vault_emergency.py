"""Noodtoegang (backlog 24), zoals Bitwarden Emergency Access, enkel "bekijken".

1. De eigenaar kiest een vertrouwd persoon (een VaultX-gebruiker met een kluis) en een wachttijd.
   Zijn browser versleutelt de user key met de publieke sleutel van die persoon.
2. De vertrouwde persoon vraagt toegang aan. De eigenaar ziet dat in zijn kluis en kan weigeren
   of meteen goedkeuren; doet hij niets, dan is de aanvraag na de wachttijd goedgekeurd.
3. Na goedkeuring krijgt de vertrouwde persoon de versleutelde sleutel en de items van de eigenaar
   (enkel lezen) en ontsleutelt alles in zijn eigen browser met zijn private sleutel.

De eigenaar kan de toegang altijd intrekken. Elke stap staat in de audit.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.models import User, VaultAccount, VaultCipher, VaultEmergencyAccess
from app.services.audit import AuditService
from app.services.principal import Principal

Ea = VaultEmergencyAccess

MIN_WAIT_DAYS = 1
MAX_WAIT_DAYS = 30

CONFIRMED = "confirmed"
REQUESTED = "requested"
APPROVED = "approved"


def key_fingerprint(public_key: str) -> str:
    """SHA-256 (hex) van de publieke sleutel (base64 SPKI zoals de clients hem bewaren)."""
    try:
        raw = base64.b64decode(public_key, validate=True)
    except ValueError:
        raw = public_key.encode()
    return hashlib.sha256(raw).hexdigest()


def phrase(fingerprint: str) -> str:
    """Korte, leesbare vingerafdruk om mondeling te vergelijken (5 groepen van 4)."""
    return "-".join(fingerprint[i : i + 4] for i in range(0, 20, 4))


@dataclass(slots=True)
class EmergencyView:
    row: VaultEmergencyAccess
    other: User
    status: str
    auto_approve_at: datetime | None
    key_valid: bool


class EmergencyService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditService(db)

    @staticmethod
    def _need_session(p: Principal) -> None:
        if p.auth_method != "session":
            raise PermissionDeniedError(
                "Noodtoegang beheer je enkel ingelogd in VaultX, niet met een API-sleutel."
            )

    async def _account(self, user_id: UUID) -> VaultAccount:
        account = await self.db.get(VaultAccount, user_id)
        if account is None:
            raise InvalidOperationError("Activeer eerst je kluis")
        return account

    @staticmethod
    def effective_status(row: VaultEmergencyAccess, now: datetime) -> tuple[str, datetime | None]:
        """Status met de wachttijd verrekend, plus wanneer een lopende aanvraag vanzelf doorgaat."""
        if row.status == REQUESTED and row.requested_at is not None:
            auto = row.requested_at + timedelta(days=row.wait_days)
            return (APPROVED, auto) if auto <= now else (REQUESTED, auto)
        return row.status, None

    async def _view(self, row: VaultEmergencyAccess, other_id: UUID, now: datetime) -> EmergencyView:
        other = await self.db.get(User, other_id)
        assert other is not None
        grantee = await self.db.get(VaultAccount, row.grantee_id)
        status, auto = self.effective_status(row, now)
        valid = grantee is not None and key_fingerprint(grantee.public_key) == row.grantee_key_fingerprint
        return EmergencyView(row, other, status, auto, valid)

    async def overview(self, p: Principal) -> tuple[list[EmergencyView], list[EmergencyView]]:
        """(wie mag bij mijn kluis, bij wie mag ik)."""
        now = datetime.now(UTC)
        rows = (
            await self.db.scalars(
                select(VaultEmergencyAccess)
                .where(or_(Ea.grantor_id == p.user.id, Ea.grantee_id == p.user.id))
                .order_by(VaultEmergencyAccess.created_at)
            )
        ).all()
        granted = [await self._view(r, r.grantee_id, now) for r in rows if r.grantor_id == p.user.id]
        trusted = [await self._view(r, r.grantor_id, now) for r in rows if r.grantee_id == p.user.id]
        return granted, trusted

    async def lookup(self, p: Principal, email: str) -> tuple[User, VaultAccount]:
        """Vertrouwd persoon zoeken op het e-mailadres van zijn kluis."""
        self._need_session(p)
        account = await self.db.scalar(
            select(VaultAccount).where(VaultAccount.email == email.strip().lower())
        )
        if account is None:
            raise NotFoundError("Geen kluis met dat e-mailadres. Die persoon moet eerst een kluis activeren.")
        if account.user_id == p.user.id:
            raise InvalidOperationError("Jezelf kies je niet als vertrouwd persoon")
        user = await self.db.get(User, account.user_id)
        if user is None or not user.is_active:
            raise NotFoundError("Geen actieve gebruiker met dat e-mailadres")
        return user, account

    async def grant(
        self, p: Principal, grantee_id: UUID, wait_days: int, key_encrypted: str, fingerprint: str
    ) -> VaultEmergencyAccess:
        """Nieuw vertrouwd persoon, of de sleutel/wachttijd van een bestaande bijwerken."""
        self._need_session(p)
        await self._account(p.user.id)
        if grantee_id == p.user.id:
            raise InvalidOperationError("Jezelf kies je niet als vertrouwd persoon")
        if not MIN_WAIT_DAYS <= wait_days <= MAX_WAIT_DAYS:
            raise InvalidOperationError(f"Kies een wachttijd van {MIN_WAIT_DAYS} tot {MAX_WAIT_DAYS} dagen")
        grantee = await self.db.get(VaultAccount, grantee_id)
        user = await self.db.get(User, grantee_id)
        if grantee is None or user is None or not user.is_active:
            raise NotFoundError("Die persoon heeft geen (actieve) kluis")
        if key_fingerprint(grantee.public_key) != fingerprint:
            raise InvalidOperationError(
                "De sleutel van die persoon is intussen gewijzigd. Herlaad de pagina en probeer opnieuw."
            )
        if not key_encrypted.startswith("4."):
            raise InvalidOperationError("Onverwacht sleutelformaat (RSA-OAEP verwacht)")
        now = datetime.now(UTC)
        row = await self.db.scalar(
            select(VaultEmergencyAccess)
            .where(Ea.grantor_id == p.user.id, Ea.grantee_id == grantee_id)
            .with_for_update()
        )
        action = "vault.emergency.update"
        if row is None:
            row = VaultEmergencyAccess(grantor_id=p.user.id, grantee_id=grantee_id, created_at=now)
            self.db.add(row)
            action = "vault.emergency.grant"
            row.status = CONFIRMED
        row.wait_days = wait_days
        row.key_encrypted = key_encrypted
        row.grantee_key_fingerprint = fingerprint
        row.updated_at = now
        await self.db.flush()
        await self._record(p, action, row, grantee=user.email, wait_days=wait_days)
        await self.db.commit()
        return row

    async def _row(self, row_id: UUID, *, lock: bool = True) -> VaultEmergencyAccess:
        stmt = select(VaultEmergencyAccess).where(VaultEmergencyAccess.id == row_id)
        if lock:
            stmt = stmt.with_for_update()
        row = await self.db.scalar(stmt)
        if row is None:
            raise NotFoundError("Noodtoegang niet gevonden")
        return row

    async def _record(self, p: Principal, action: str, row: VaultEmergencyAccess, **details: Any) -> None:
        await self.audit.record(
            action,
            p.actor,
            target_type="vault_emergency_access",
            target_id=row.id,
            details={"grantor": str(row.grantor_id), "grantee": str(row.grantee_id), **details},
        )

    async def revoke(self, p: Principal, row_id: UUID) -> None:
        """Intrekken (eigenaar) of zelf afzien (vertrouwd persoon)."""
        self._need_session(p)
        row = await self._row(row_id)
        if p.user.id not in (row.grantor_id, row.grantee_id):
            raise NotFoundError("Noodtoegang niet gevonden")
        by = "grantor" if p.user.id == row.grantor_id else "grantee"
        await self._record(p, "vault.emergency.revoke", row, by=by)
        await self.db.delete(row)
        await self.db.commit()

    async def request(self, p: Principal, row_id: UUID) -> VaultEmergencyAccess:
        self._need_session(p)
        row = await self._row(row_id)
        if row.grantee_id != p.user.id:
            raise NotFoundError("Noodtoegang niet gevonden")
        if row.status != CONFIRMED:
            raise InvalidOperationError("Er loopt al een aanvraag")
        row.status = REQUESTED
        row.requested_at = datetime.now(UTC)
        row.updated_at = row.requested_at
        await self._record(p, "vault.emergency.request", row, wait_days=row.wait_days)
        await self.db.commit()
        return row

    async def decide(self, p: Principal, row_id: UUID, approve: bool) -> VaultEmergencyAccess:
        """Eigenaar keurt een lopende aanvraag goed of weigert ze (terug naar klaar)."""
        self._need_session(p)
        row = await self._row(row_id)
        if row.grantor_id != p.user.id:
            raise NotFoundError("Noodtoegang niet gevonden")
        now = datetime.now(UTC)
        status, _ = self.effective_status(row, now)
        if approve:
            if status not in (REQUESTED, APPROVED):
                raise InvalidOperationError("Er is geen aanvraag om goed te keuren")
            row.status = APPROVED
            row.approved_at = row.approved_at or now
        else:
            if row.status == CONFIRMED:
                raise InvalidOperationError("Er is geen aanvraag om te weigeren")
            # Ook na de wachttijd kan de eigenaar de toegang weer dichtzetten.
            row.status = CONFIRMED
            row.requested_at = None
            row.approved_at = None
        row.updated_at = now
        await self._record(p, "vault.emergency.approve" if approve else "vault.emergency.reject", row)
        await self.db.commit()
        return row

    async def view(self, p: Principal, row_id: UUID) -> tuple[VaultEmergencyAccess, list[VaultCipher]]:
        """Sleutel en items van de eigenaar, enkel na goedkeuring (of na de wachttijd)."""
        self._need_session(p)
        row = await self._row(row_id)
        if row.grantee_id != p.user.id:
            raise NotFoundError("Noodtoegang niet gevonden")
        status, auto = self.effective_status(row, datetime.now(UTC))
        if status != APPROVED:
            if status == REQUESTED and auto is not None:
                raise PermissionDeniedError(
                    f"Nog niet goedgekeurd. Zonder weigering kan je erbij vanaf {auto:%d/%m/%Y %H:%M} (UTC)."
                )
            raise PermissionDeniedError("Vraag eerst toegang aan")
        grantee = await self._account(p.user.id)
        if key_fingerprint(grantee.public_key) != row.grantee_key_fingerprint:
            raise InvalidOperationError(
                "Je sleutelpaar is veranderd sinds de eigenaar je toegang gaf. Vraag de eigenaar opnieuw te"
                " bevestigen."
            )
        ciphers = (
            await self.db.scalars(
                select(VaultCipher)
                .where(VaultCipher.user_id == row.grantor_id, VaultCipher.deleted_at.is_(None))
                .order_by(VaultCipher.created_at)
            )
        ).all()
        row.last_viewed_at = datetime.now(UTC)
        await self._record(p, "vault.emergency.view", row, items=len(ciphers))
        await self.db.commit()
        return row, list(ciphers)
