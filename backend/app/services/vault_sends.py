"""Sends: tekst delen via een link, zoals Bitwarden Send.

Beheer gebeurt door de eigenaar met een gewone Bitwarden-client (GET/POST/PUT/DELETE /api/sends).
Openen kan iedereen met de link, in twee stappen zoals de huidige clients het doen:

1. ``/identity/connect/token`` met ``grant_type=send_access`` en het id uit de link, eventueel met
   het wachtwoordbewijs (``password_hash_b64``: PBKDF2 van het wachtwoord met de sleutel uit de link
   als salt). VaultX geeft een kort Send-token;
2. ``POST /api/sends/access`` met dat token geeft de versleutelde inhoud. Elke opening telt mee voor
   het maximum aantal keer openen.

De sleutel om te ontsleutelen zit enkel in het #-deel van de link en komt nooit bij de server.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import OctKey
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.errors import InvalidOperationError, NotFoundError
from app.core.security import derive_key
from app.models import VaultAccount, VaultSend
from app.repositories import VaultAccountRepository
from app.services.audit import AuditService
from app.services.principal import Actor
from app.services.vault import next_revision
from app.services.vault_auth import IdentityError, VaultAuthError, VaultCaller
from app.services.vault_push import PushType, publish

TEXT = 0
FILE = 1
# AuthType van de clients: 0 e-mail met code, 1 wachtwoord, 2 niets.
AUTH_EMAIL = 0
AUTH_PASSWORD = 1
AUTH_NONE = 2

# Zoals Bitwarden: een Send verdwijnt ten laatste na 31 dagen.
MAX_DELETION_DAYS = 31
TOKEN_SECONDS = 300
MAX_FAILED_PASSWORDS = 10
LOCK_MINUTES = 15
# Ruim voor 1000 tekens tekst (de limiet van de clients) na versleuteling.
MAX_ENC_LENGTH = 20_000
FILE_UNSUPPORTED = (
    "Bestanden delen via Send kan nog niet in VaultX. Deel de tekst, of zet het bestand als bijlage"
    " bij een item in een gedeelde kluis."
)


def access_id(send_id: UUID) -> str:
    """Het id in de link: 22 tekens base64url van het UUID (zoals Bitwarden)."""
    return base64.urlsafe_b64encode(send_id.bytes).decode().rstrip("=")


def parse_access_id(value: str) -> UUID | None:
    value = (value or "").strip()
    if not 20 <= len(value) <= 24:
        return None
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except ValueError:
        return None
    return UUID(bytes=raw) if len(raw) == 16 else None


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


@dataclass(slots=True)
class SendInput:
    type: int
    name: str
    notes: str | None
    key: str
    text: str | None
    hidden: bool
    password: str | None
    emails: str | None
    max_access_count: int | None
    expiration_date: datetime | None
    deletion_date: datetime | None
    disabled: bool
    hide_email: bool


class SendPasswords:
    """HMAC van het wachtwoordbewijs, met een sleutel afgeleid van VAULTX_SECRET_KEY."""

    def __init__(self, settings: Settings) -> None:
        self.key = derive_key(settings.secret_key.get_secret_value(), "vaultx/send-password/v1")

    def hash(self, proof: str) -> bytes:
        return hmac.new(self.key, proof.encode(), hashlib.sha256).digest()

    def check(self, stored: bytes, proof: str) -> bool:
        return hmac.compare_digest(stored, self.hash(proof))


def password_marker(send: VaultSend) -> str | None:
    """Wat de eigenaar als ``password`` terugkrijgt: niet het bewijs zelf, enkel een vingerafdruk."""
    return base64.b64encode(send.password_hash).decode() if send.password_hash else None


def _pw(send: VaultSend) -> str:
    """Vingerafdruk van het wachtwoord in het token: een nieuw wachtwoord maakt oude tokens ongeldig.
    (Andere wijzigingen niet: de clients bewaren hun token tot het verloopt.)"""
    return hashlib.sha256(send.password_hash).hexdigest()[:16] if send.password_hash else ""


class SendTokens:
    ALGORITHM = "HS256"

    def __init__(self, settings: Settings) -> None:
        self.key = OctKey.import_key(
            derive_key(settings.secret_key.get_secret_value(), "vaultx/send-access-token/v1")
        )
        self.issuer = f"{settings.public_url}|send"

    def issue(self, send: VaultSend) -> str:
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "iat": now,
            "nbf": now,
            "exp": now + TOKEN_SECONDS,
            "send_id": str(send.id),
            "scope": ["api.send.access"],
            "pw": _pw(send),
        }
        return jwt.encode({"alg": self.ALGORITHM}, claims, self.key)

    def verify(self, token: str) -> dict[str, Any]:
        try:
            decoded = jwt.decode(token, self.key, algorithms=[self.ALGORITHM])
            jwt.JWTClaimsRegistry(
                iss={"essential": True, "value": self.issuer},
                exp={"essential": True},
                send_id={"essential": True},
                leeway=10,
            ).validate(decoded.claims)
        except (JoseError, ValueError) as exc:
            raise VaultAuthError("Ongeldig of verlopen Send-token") from exc
        return decoded.claims


def _send_error(error: str, kind: str, message: str) -> IdentityError:
    return IdentityError(error, message, kind, extra={"send_access_error_type": kind})


class SendService:
    """Beheer door de eigenaar, via een Bitwarden-client."""

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.accounts = VaultAccountRepository(db)
        self.passwords = SendPasswords(settings)
        self.audit = AuditService(db)

    async def purge(self, user_id: UUID | None = None) -> int:
        """Verwijdert Sends voorbij hun verwijderdatum (van één gebruiker, of allemaal)."""
        stmt = delete(VaultSend).where(VaultSend.deletion_date <= datetime.now(UTC))
        if user_id is not None:
            stmt = stmt.where(VaultSend.user_id == user_id)
        result = await self.db.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)

    async def list(self, user_id: UUID) -> list[VaultSend]:
        await self.purge(user_id)
        await self.db.commit()
        return list(
            (
                await self.db.scalars(
                    select(VaultSend).where(VaultSend.user_id == user_id).order_by(VaultSend.created_at)
                )
            ).all()
        )

    async def get(self, c: VaultCaller, send_id: UUID) -> VaultSend:
        send = await self.db.get(VaultSend, send_id)
        if send is None or send.user_id != c.account.user_id:
            raise NotFoundError("Send niet gevonden")
        return send

    async def _touch(self, c: VaultCaller) -> datetime:
        account = await self.accounts.lock(c.account.user_id)
        assert account is not None
        now = next_revision(account.revision_date)
        account.revision_date = now
        c.account = account
        return now

    def _validate(self, body: SendInput, existing: VaultSend | None) -> None:
        if body.type == FILE:
            raise InvalidOperationError(FILE_UNSUPPORTED)
        if body.type != TEXT:
            raise InvalidOperationError("Dit soort Send ondersteunt VaultX niet; enkel tekst.")
        if existing is not None and existing.type != body.type:
            raise InvalidOperationError("Het soort van een Send kan je niet wijzigen")
        if body.emails and body.emails.strip():
            raise InvalidOperationError(
                "Een Send met e-mailverificatie kan VaultX niet versturen (geen mailserver). Gebruik een"
                " wachtwoord."
            )
        if not body.key or not body.name:
            raise InvalidOperationError("Naam en sleutel van de Send ontbreken")
        if body.text is None:
            raise InvalidOperationError("Een tekst-Send zonder tekst")
        for value in (body.name, body.notes, body.key, body.text):
            if value is not None and len(value) > MAX_ENC_LENGTH:
                raise InvalidOperationError("De Send is te groot")
        now = datetime.now(UTC)
        deletion = _utc(body.deletion_date)
        if deletion is None or deletion <= now:
            raise InvalidOperationError("Kies een verwijderdatum in de toekomst")
        if deletion > now + timedelta(days=MAX_DELETION_DAYS, minutes=5):
            raise InvalidOperationError(f"Een Send blijft hoogstens {MAX_DELETION_DAYS} dagen bewaard")
        expiration = _utc(body.expiration_date)
        if expiration is not None and expiration > deletion:
            raise InvalidOperationError("De vervaldatum moet vóór de verwijderdatum liggen")
        if body.max_access_count is not None and body.max_access_count < 1:
            raise InvalidOperationError("Het maximum aantal keer openen moet minstens 1 zijn")

    def _apply(self, send: VaultSend, body: SendInput) -> None:
        send.type = body.type
        send.name = body.name
        send.notes = body.notes
        send.key = body.key
        send.text = body.text
        send.text_hidden = body.hidden
        send.max_access_count = body.max_access_count
        send.expiration_date = _utc(body.expiration_date)
        send.deletion_date = _utc(body.deletion_date)  # type: ignore[assignment]
        send.disabled = body.disabled
        send.hide_email = body.hide_email
        # Geen wachtwoord meegestuurd: het bestaande blijft (weghalen gaat via remove-password).
        # Een client die de vingerafdruk terugstuurt, wijzigt ook niets.
        if body.password and body.password != password_marker(send):
            send.password_hash = self.passwords.hash(body.password)
            send.failed_password_count = 0
            send.locked_until = None

    async def _record(self, c: VaultCaller, action: str, send: VaultSend, **details: Any) -> None:
        await self.audit.record(
            action,
            c.actor,
            target_type="vault_send",
            target_id=send.id,
            details={"client": c.client_label, **details},
        )

    async def create(self, c: VaultCaller, body: SendInput) -> VaultSend:
        self._validate(body, None)
        now = await self._touch(c)
        send = VaultSend(user_id=c.account.user_id, revision_date=now, created_at=now, access_count=0)
        self._apply(send, body)
        self.db.add(send)
        await self.db.flush()
        await self._record(c, "vault.send.create", send, password=send.password_hash is not None)
        await publish(
            self.db,
            c.account.user_id,
            PushType.SYNC_SEND_CREATE,
            item_id=send.id,
            revision=now,
            context=c.device.identifier,
        )
        await self.db.commit()
        return send

    async def update(self, c: VaultCaller, send_id: UUID, body: SendInput) -> VaultSend:
        send = await self.get(c, send_id)
        self._validate(body, send)
        now = await self._touch(c)
        self._apply(send, body)
        send.revision_date = now
        await self._record(c, "vault.send.update", send)
        await self._push(c, PushType.SYNC_SEND_UPDATE, send, now)
        await self.db.commit()
        return send

    async def remove_password(self, c: VaultCaller, send_id: UUID) -> VaultSend:
        send = await self.get(c, send_id)
        now = await self._touch(c)
        send.password_hash = None
        send.failed_password_count = 0
        send.locked_until = None
        send.revision_date = now
        await self._record(c, "vault.send.remove_password", send)
        await self._push(c, PushType.SYNC_SEND_UPDATE, send, now)
        await self.db.commit()
        return send

    async def delete(self, c: VaultCaller, send_id: UUID) -> None:
        send = await self.get(c, send_id)
        now = await self._touch(c)
        await self._record(c, "vault.send.delete", send)
        await self._push(c, PushType.SYNC_SEND_DELETE, send, now)
        await self.db.delete(send)
        await self.db.commit()

    async def _push(self, c: VaultCaller, type_: PushType, send: VaultSend, now: datetime) -> None:
        await publish(
            self.db, c.account.user_id, type_, item_id=send.id, revision=now, context=c.device.identifier
        )


class SendAccessService:
    """Openen van een Send door wie de link heeft (zonder account)."""

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.passwords = SendPasswords(settings)
        self.tokens = SendTokens(settings)
        self.audit = AuditService(db)

    @staticmethod
    def available(send: VaultSend | None, now: datetime) -> bool:
        if send is None or send.disabled:
            return False
        if send.deletion_date <= now:
            return False
        if send.expiration_date is not None and send.expiration_date <= now:
            return False
        return send.max_access_count is None or send.access_count < send.max_access_count

    async def _load(self, send_id: UUID | None, *, lock: bool = False) -> VaultSend | None:
        if send_id is None:
            return None
        stmt = select(VaultSend).where(VaultSend.id == send_id)
        if lock:
            stmt = stmt.with_for_update()
        return await self.db.scalar(stmt.execution_options(populate_existing=True))

    async def _check_password(self, send: VaultSend, proof: str | None, now: datetime) -> str | None:
        """None als het mag; anders het soort fout (``password_hash_b64_required``/``..._invalid``)."""
        if send.password_hash is None:
            return None
        if send.locked_until is not None and send.locked_until > now:
            return "locked"
        if not proof:
            return "password_hash_b64_required"
        if self.passwords.check(send.password_hash, proof):
            send.failed_password_count = 0
            send.locked_until = None
            return None
        send.failed_password_count += 1
        if send.failed_password_count >= MAX_FAILED_PASSWORDS:
            send.failed_password_count = 0
            send.locked_until = now + timedelta(minutes=LOCK_MINUTES)
        await self.db.commit()
        return "password_hash_b64_invalid"

    async def token(self, raw_id: str, password_hash_b64: str | None, email: str | None) -> tuple[str, int]:
        if not raw_id:
            raise _send_error("invalid_request", "send_id_required", "send_id ontbreekt")
        now = datetime.now(UTC)
        send = await self._load(parse_access_id(raw_id), lock=True)
        if not self.available(send, now):
            raise _send_error("invalid_grant", "send_id_invalid", "Deze Send bestaat niet (meer)")
        assert send is not None
        problem = await self._check_password(send, password_hash_b64, now)
        if problem == "locked":
            raise _send_error(
                "invalid_grant",
                "password_hash_b64_invalid",
                f"Te veel foute wachtwoorden. Probeer het over {LOCK_MINUTES} minuten opnieuw.",
            )
        if problem == "password_hash_b64_required":
            raise _send_error("invalid_request", problem, "Deze Send vraagt een wachtwoord")
        if problem:
            raise _send_error("invalid_grant", problem, "Fout wachtwoord")
        await self.db.commit()
        return self.tokens.issue(send), TOKEN_SECONDS

    async def open(self, bearer: str, meta: RequestMeta) -> tuple[VaultSend, VaultAccount]:
        claims = self.tokens.verify(bearer)
        try:
            send_id = UUID(str(claims["send_id"]))
        except ValueError as exc:
            raise VaultAuthError("Ongeldig Send-token") from exc
        send = await self._load(send_id, lock=True)
        now = datetime.now(UTC)
        stale = send is not None and send.password_hash is not None and claims.get("pw") != _pw(send)
        if not self.available(send, now) or send is None or stale:
            raise NotFoundError("Deze Send bestaat niet (meer)")
        return await self._count(send, meta)

    async def open_legacy(
        self, raw_id: str, password_hash_b64: str | None, meta: RequestMeta
    ) -> tuple[VaultSend, VaultAccount]:
        """Oud pad (``POST /api/sends/access/{id}`` met het wachtwoord in de body)."""
        now = datetime.now(UTC)
        send = await self._load(parse_access_id(raw_id), lock=True)
        if not self.available(send, now) or send is None:
            raise NotFoundError("Deze Send bestaat niet (meer)")
        problem = await self._check_password(send, password_hash_b64, now)
        if problem == "password_hash_b64_required":
            raise VaultAuthError("Deze Send vraagt een wachtwoord")
        if problem:
            raise InvalidOperationError("Fout wachtwoord")
        return await self._count(send, meta)

    async def _count(self, send: VaultSend, meta: RequestMeta) -> tuple[VaultSend, VaultAccount]:
        send.access_count += 1
        account = await self.db.get(VaultAccount, send.user_id)
        assert account is not None
        await self.audit.record(
            "vault.send.access",
            Actor.anonymous(meta),
            target_type="vault_send",
            target_id=send.id,
            details={"access_count": send.access_count},
        )
        await publish(self.db, send.user_id, PushType.SYNC_SEND_UPDATE, item_id=send.id)
        await self.db.commit()
        return send, account
