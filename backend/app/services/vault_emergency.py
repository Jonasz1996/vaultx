"""Noodtoegang (backlog 24 en 37), zoals Bitwarden Emergency Access: bekijken of overnemen.

1. De eigenaar kiest een vertrouwd persoon (een VaultX-gebruiker met een kluis) en een wachttijd.
   Zijn browser versleutelt de user key met de publieke sleutel van die persoon.
2. De vertrouwde persoon vraagt toegang aan. De eigenaar ziet dat in zijn kluis en kan weigeren
   of meteen goedkeuren; doet hij niets, dan is de aanvraag na de wachttijd goedgekeurd.
3. Na goedkeuring krijgt de vertrouwde persoon de versleutelde sleutel en de items van de eigenaar
   (enkel lezen) en ontsleutelt alles in zijn eigen browser met zijn private sleutel.

Overnemen (enkel als de eigenaar dat bij het toevoegen koos): na goedkeuring zet de vertrouwde
persoon een nieuw master password op de kluis van de eigenaar. Zijn browser pakt de user key uit en
opnieuw in met de nieuwe master key (zelfde KDF en salt als de eigenaar), de server ziet dat
wachtwoord nooit. Zoals bij Bitwarden worden alle apparaten van de eigenaar afgemeld en gaat de
tweestapsverificatie van de kluis uit, anders blokkeert die het inloggen. De VaultX-login van de
eigenaar (Authentik) blijft onaangeroerd.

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

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.models import User, VaultAccount, VaultCipher, VaultEmergencyAccess
from app.services.audit import AuditService
from app.services.principal import Principal
from app.services.vault import VaultService
from app.services.vault_auth import clear_vault_two_factor
from app.services.vault_push import PushType, publish

Ea = VaultEmergencyAccess

MIN_WAIT_DAYS = 1
MAX_WAIT_DAYS = 30

CONFIRMED = "confirmed"
REQUESTED = "requested"
APPROVED = "approved"

VIEW = "view"
TAKEOVER = "takeover"
ACCESS_TYPES = (VIEW, TAKEOVER)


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
        self,
        p: Principal,
        grantee_id: UUID,
        wait_days: int,
        key_encrypted: str,
        fingerprint: str,
        access_type: str | None = None,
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
        if access_type is not None and access_type not in ACCESS_TYPES:
            raise InvalidOperationError("Kies bekijken of overnemen")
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
            row.access_type = access_type or VIEW
        elif access_type is not None and access_type != row.access_type:
            # Van bekijken naar overnemen (of terug): een lopende aanvraag gold voor het oude soort.
            row.access_type = access_type
            row.status = CONFIRMED
            row.requested_at = None
            row.approved_at = None
        row.wait_days = wait_days
        row.key_encrypted = key_encrypted
        row.grantee_key_fingerprint = fingerprint
        row.updated_at = now
        await self.db.flush()
        await self._record(
            p, action, row, grantee=user.email, wait_days=wait_days, access_type=row.access_type
        )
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
        from app.core.config import get_settings
        from app.services import ntfy

        days = row.wait_days
        ntfy.later(
            get_settings(),
            f"noodtoegang:{row.id}:{int(row.requested_at.timestamp())}",
            "Noodtoegang aangevraagd",
            "Iemand vroeg noodtoegang tot een kluis. Zonder weigeren krijgt die na "
            f"{days} dag{'en' if days != 1 else ''} toegang. Weigeren kan in de webkluis (Noodtoegang).",
            priority=ntfy.WAARSCHUWING,
            tags=("sos",),
            click="/vault",
        )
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

    async def _approved(self, p: Principal, row_id: UUID) -> VaultEmergencyAccess:
        """De rij van een goedgekeurde aanvraag van deze vertrouwde persoon, met een geldige sleutel."""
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
        return row

    async def view(self, p: Principal, row_id: UUID) -> tuple[VaultEmergencyAccess, list[VaultCipher]]:
        """Sleutel en items van de eigenaar, enkel na goedkeuring (of na de wachttijd)."""
        row = await self._approved(p, row_id)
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

    async def _takeover_row(self, p: Principal, row_id: UUID) -> VaultEmergencyAccess:
        row = await self._approved(p, row_id)
        if row.access_type != TAKEOVER:
            raise PermissionDeniedError(
                "Deze noodtoegang is enkel om te bekijken. De eigenaar moet overnemen toestaan."
            )
        return row

    async def takeover_params(self, p: Principal, row_id: UUID) -> tuple[VaultEmergencyAccess, VaultAccount]:
        """Wat de browser nodig heeft om een nieuw master password voor de eigenaar te maken."""
        row = await self._takeover_row(p, row_id)
        return row, await self._account(row.grantor_id)

    async def takeover(
        self, p: Principal, row_id: UUID, master_password_hash: str, user_key: str, settings: Settings
    ) -> VaultAccount:
        """Nieuw master password op de kluis van de eigenaar (de user key blijft dezelfde)."""
        row = await self._takeover_row(p, row_id)
        vault = VaultService(self.db)
        grantor = await vault.accounts.lock(row.grantor_id)
        if grantor is None:
            raise InvalidOperationError("De eigenaar heeft geen kluis meer")
        now = datetime.now(UTC)
        had_2fa = grantor.two_factor_enabled
        revoked, unlocks = await vault.set_master_password(
            grantor, master_password_hash, user_key, now, reason="emergency_takeover"
        )
        await clear_vault_two_factor(self.db, settings, grantor)
        grantor.failed_logins = 0
        grantor.locked_until = None
        row.taken_over_at = now
        row.updated_at = now
        await self._record(
            p,
            "vault.emergency.takeover",
            row,
            devices_signed_out=revoked,
            device_unlocks_revoked=unlocks,
            two_factor_disabled=had_2fa,
        )
        await publish(self.db, grantor.user_id, PushType.LOG_OUT)
        await self.db.commit()
        return grantor
