"""Sends: tekst of een bestand delen via een link, zoals Bitwarden Send.

Beheer gebeurt door de eigenaar met een gewone Bitwarden-client (GET/POST/PUT/DELETE /api/sends).
Openen kan iedereen met de link, in twee stappen zoals de huidige clients het doen:

1. ``/identity/connect/token`` met ``grant_type=send_access`` en het id uit de link, eventueel met
   het wachtwoordbewijs (``password_hash_b64``: PBKDF2 van het wachtwoord met de sleutel uit de link
   als salt). VaultX geeft een kort Send-token;
2. ``POST /api/sends/access`` met dat token geeft de versleutelde inhoud. Elke opening telt mee voor
   het maximum aantal keer openen.

Een bestand-Send gaat zoals een bijlage: de client kondigt naam en grootte aan
(``POST /api/sends/file/v2``), uploadt de versleutelde inhoud (``POST /api/sends/{id}/file/{fileId}``)
en wie de link heeft, vraagt met het Send-token een korte download-URL op
(``POST /api/sends/access/file/{fileId}``). Pas dat telt als een keer openen, zoals bij Bitwarden.
Bestanden tellen mee in hetzelfde opslagquotum als bijlagen.

De sleutel om te ontsleutelen zit enkel in het #-deel van de link en komt nooit bij de server.

Eenmalig (VaultX, backlog 119): de webkluis kan een Send als *eenmalig* maken (``vaultxOnce``).
Die opent maar één keer; daarna wist VaultX de versleutelde inhoud (tekst meteen, een bestand na de
download) en meldt het via ntfy. De rij zelf blijft tot de verwijderdatum, zodat de eigenaar ziet
wanneer de link geopend werd. Een Send met een maximum aantal keer openen vraagt op de publieke
pagina eerst een klik, zodat een linkvoorbeeld of virusscanner hem niet opgebruikt.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import OctKey
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.errors import InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.core.security import derive_key
from app.models import VaultAccount, VaultAttachment, VaultSend
from app.repositories import VaultAccountRepository
from app.services.audit import AuditService
from app.services.notes import check_enc_file, check_enc_name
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
# Aangekondigd maar nooit geüpload: na zo lang opruimen (zoals bij bijlagen).
PENDING_HOURS = 1
DOWNLOAD_SECONDS = 5 * 60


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
    file_name: str | None = None
    file_length: int | None = None
    # None: ongewijzigd laten (de Bitwarden-clients kennen dit veld niet).
    once: bool | None = None


class SendFileLinks:
    """Korte, ondertekende download-URL voor het bestand van een Send (zonder login te gebruiken)."""

    def __init__(self, settings: Settings) -> None:
        self.base = settings.public_url
        self.key = derive_key(settings.secret_key.get_secret_value(), "vaultx/send-file-download/v1")

    def _sig(self, file_id: UUID, expires: int) -> str:
        return hmac.new(self.key, f"{file_id}:{expires}".encode(), hashlib.sha256).hexdigest()

    def url(self, send: VaultSend, seconds: int = DOWNLOAD_SECONDS) -> str:
        assert send.file_id is not None
        expires = int(time.time()) + seconds
        token = f"{expires}.{self._sig(send.file_id, expires)}"
        return f"{self.base}/api/sends/{send.id}/{send.file_id}/download?token={token}"

    def check(self, file_id: UUID, token: str) -> bool:
        expires_raw, _unused, sig = token.partition(".")
        if not expires_raw.isdigit() or int(expires_raw) < time.time():
            return False
        return hmac.compare_digest(sig, self._sig(file_id, int(expires_raw)))

    def upload_url(self, send: VaultSend) -> str:
        return f"{self.base}/api/sends/{send.id}/file/{send.file_id}"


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
            raise VaultAuthError(_("Invalid or expired Send token")) from exc
        return decoded.claims


def consumed(send: VaultSend) -> bool:
    """Eenmalige Send die al geopend is: de inhoud is (of wordt zo meteen) gewist."""
    return send.once and send.access_count >= (send.max_access_count or 1)


@dataclass(slots=True)
class Opened:
    """Wat wie de link heeft te zien krijgt: los van de rij, want een eenmalige Send wordt meteen
    gewist. Dezelfde namen als op VaultSend, voor de JSON van de route."""

    id: UUID
    type: int
    name: str
    text: str | None
    text_hidden: bool
    file_id: UUID | None
    file_name: str | None
    file_size: int | None
    expiration_date: datetime | None
    hide_email: bool
    owner_email: str

    @classmethod
    def of(cls, send: VaultSend, owner: VaultAccount) -> Opened:
        return cls(
            id=send.id,
            type=send.type,
            name=send.name,
            text=send.text,
            text_hidden=send.text_hidden,
            file_id=send.file_id,
            file_name=send.file_name,
            file_size=send.file_size,
            expiration_date=send.expiration_date,
            hide_email=send.hide_email,
            owner_email=owner.email,
        )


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
        now = datetime.now(UTC)
        stale_upload = (
            (VaultSend.type == FILE)
            & VaultSend.file_uploaded_at.is_(None)
            & (VaultSend.created_at < now - timedelta(hours=PENDING_HOURS))
        )
        stmt = delete(VaultSend).where(or_(VaultSend.deletion_date <= now, stale_upload))
        if user_id is not None:
            stmt = stmt.where(VaultSend.user_id == user_id)
        result = await self.db.execute(stmt)
        # Eenmalig bestand waarvan de download-URL gevraagd werd maar nooit gebruikt: toch wissen.
        wipe = (
            update(VaultSend)
            .where(
                VaultSend.once.is_(True),
                VaultSend.type == FILE,
                VaultSend.access_count >= 1,
                VaultSend.file_data.is_not(None),
                VaultSend.last_access_at < now - timedelta(seconds=DOWNLOAD_SECONDS + 60),
            )
            .values(file_data=None, file_size=0)
        )
        if user_id is not None:
            wipe = wipe.where(VaultSend.user_id == user_id)
        await self.db.execute(wipe)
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

    async def status(self, user_id: UUID) -> list[dict[str, Any]]:
        """Voor het overzicht van open links in de webkluis: wat de Bitwarden-API niet geeft."""
        return [
            {
                "id": str(s.id),
                "once": s.once,
                "createdAt": s.created_at.isoformat(),
                "lastAccessAt": s.last_access_at.isoformat() if s.last_access_at else None,
                "contentGone": consumed(s),
            }
            for s in await self.list(user_id)
        ]

    async def get(self, c: VaultCaller, send_id: UUID) -> VaultSend:
        send = await self.db.get(VaultSend, send_id)
        if send is None or send.user_id != c.account.user_id:
            raise NotFoundError(_("Send not found"))
        return send

    async def _touch(self, c: VaultCaller) -> datetime:
        account = await self.accounts.lock(c.account.user_id)
        assert account is not None
        now = next_revision(account.revision_date)
        account.revision_date = now
        c.account = account
        return now

    def _validate(self, body: SendInput, existing: VaultSend | None) -> None:
        if body.type not in (TEXT, FILE):
            raise InvalidOperationError(_("VaultX doesn't support this kind of Send; only text or a file."))
        if existing is not None and existing.type != body.type:
            raise InvalidOperationError(_("You can't change the kind of a Send"))
        if existing is not None and consumed(existing):
            raise InvalidOperationError(
                _("This one-time Send has already been opened and its content erased. Create a new Send.")
            )
        if body.emails and body.emails.strip():
            raise InvalidOperationError(
                _("VaultX can't send a Send with email verification (no mail server). Use a password.")
            )
        if not body.key or not body.name:
            raise InvalidOperationError(_("Name and key of the Send are missing"))
        if body.type == TEXT and body.text is None:
            raise InvalidOperationError(_("A text Send without text"))
        if body.type == FILE and existing is None:
            # Enkel bij het aanmaken: een bestaand bestand vervang je niet (zoals bij Bitwarden).
            check_enc_name(body.file_name or "")
            max_bytes = self.settings.vault_attachment_max_mb * 1024 * 1024
            if not body.file_length or body.file_length <= 0 or body.file_length > max_bytes:
                raise InvalidOperationError(
                    _(
                        "Files through Send may be at most {vault_attachment_max_mb} MB",
                        vault_attachment_max_mb=self.settings.vault_attachment_max_mb,
                    )
                )
        for value in (body.name, body.notes, body.key, body.text):
            if value is not None and len(value) > MAX_ENC_LENGTH:
                raise InvalidOperationError(_("The Send is too big"))
        now = datetime.now(UTC)
        deletion = _utc(body.deletion_date)
        if deletion is None or deletion <= now:
            raise InvalidOperationError(_("Choose a deletion date in the future"))
        if deletion > now + timedelta(days=MAX_DELETION_DAYS, minutes=5):
            raise InvalidOperationError(
                _("A Send is kept at most {MAX_DELETION_DAYS} days", MAX_DELETION_DAYS=MAX_DELETION_DAYS)
            )
        expiration = _utc(body.expiration_date)
        if expiration is not None and expiration > deletion:
            raise InvalidOperationError(_("The expiration date must be before the deletion date"))
        if body.max_access_count is not None and body.max_access_count < 1:
            raise InvalidOperationError(_("The maximum access count must be at least 1"))

    def _apply(self, send: VaultSend, body: SendInput) -> None:
        send.type = body.type
        send.name = body.name
        send.notes = body.notes
        send.key = body.key
        send.text = body.text if body.type == TEXT else None
        send.text_hidden = body.hidden if body.type == TEXT else False
        send.max_access_count = body.max_access_count
        if body.once is not None:
            send.once = body.once
        if send.once and body.once:
            send.max_access_count = 1  # eenmalig is altijd hoogstens één keer
        elif send.max_access_count != 1:
            send.once = False  # een Bitwarden-app zette een ander maximum: niet meer eenmalig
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
        if body.type != TEXT:
            raise InvalidOperationError(_("You create a file Send through /api/sends/file/v2"))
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

    async def _usage(self, user_id: UUID) -> int:
        """Bijlagen en bestanden via Send samen: één quotum, zoals de grens die je al kent."""
        attachments = await self.db.scalar(
            select(func.coalesce(func.sum(VaultAttachment.size), 0)).where(VaultAttachment.user_id == user_id)
        )
        sends = await self.db.scalar(
            select(func.coalesce(func.sum(VaultSend.file_size), 0)).where(VaultSend.user_id == user_id)
        )
        return int(attachments or 0) + int(sends or 0)

    async def create_file(self, c: VaultCaller, body: SendInput) -> VaultSend:
        """Bestand-Send aankondigen; de inhoud volgt met :meth:`upload`."""
        if body.type != FILE:
            raise InvalidOperationError(_("Expected a file Send (type 1)"))
        self._validate(body, None)
        now = await self._touch(c)  # lockt het account: quotum en revisie in één keer
        await self.purge(c.account.user_id)
        quota = self.settings.vault_attachment_storage_mb * 1024 * 1024
        if await self._usage(c.account.user_id) + (body.file_length or 0) > quota:
            raise InvalidOperationError(
                _("Your storage for attachments and files is full; delete other attachments or Sends first")
            )
        send = VaultSend(user_id=c.account.user_id, revision_date=now, created_at=now, access_count=0)
        self._apply(send, body)
        send.file_id = uuid4()
        send.file_name = body.file_name
        send.file_size = body.file_length
        self.db.add(send)
        await self.db.flush()
        await self.db.commit()
        return send

    async def _file_send(self, c: VaultCaller, send_id: UUID, file_id: UUID) -> VaultSend:
        send = await self.get(c, send_id)
        if send.type != FILE or send.file_id != file_id:
            raise NotFoundError(_("Send not found"))
        return send

    async def renew(self, c: VaultCaller, send_id: UUID, file_id: UUID) -> VaultSend:
        send = await self._file_send(c, send_id, file_id)
        if send.file_uploaded_at is not None:
            raise InvalidOperationError(_("This file has already been uploaded"))
        return send

    async def upload(self, c: VaultCaller, send_id: UUID, file_id: UUID, data: bytes) -> None:
        send = await self._file_send(c, send_id, file_id)
        if send.file_uploaded_at is not None:
            raise InvalidOperationError(_("This file has already been uploaded"))
        check_enc_file(data)
        if len(data) != send.file_size:
            raise InvalidOperationError(_("The size of the file doesn't match what was announced"))
        now = await self._touch(c)
        send.file_data = data
        send.file_uploaded_at = now
        send.revision_date = now
        await self._record(
            c, "vault.send.create", send, password=send.password_hash is not None, size=len(data)
        )
        await publish(
            self.db,
            c.account.user_id,
            PushType.SYNC_SEND_CREATE,
            item_id=send.id,
            revision=now,
            context=c.device.identifier,
        )
        await self.db.commit()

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
        if send.type == FILE and send.file_uploaded_at is None:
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

    async def token(
        self, raw_id: str, password_hash_b64: str | None, email: str | None
    ) -> tuple[str, int, dict[str, Any]]:
        """Kort Send-token, plus wat de VaultX-pagina vooraf wil weten (telt nog niet als openen):
        hoe vaak de link nog werkt en of hij eenmalig is. De Bitwarden-clients negeren die velden."""
        if not raw_id:
            raise _send_error("invalid_request", "send_id_required", _("send_id is missing"))
        now = datetime.now(UTC)
        send = await self._load(parse_access_id(raw_id), lock=True)
        if not self.available(send, now):
            raise _send_error("invalid_grant", "send_id_invalid", _("This Send doesn't exist (any more)"))
        assert send is not None
        problem = await self._check_password(send, password_hash_b64, now)
        if problem == "locked":
            raise _send_error(
                "invalid_grant",
                "password_hash_b64_invalid",
                _(
                    "Too many wrong passwords. Try again in {LOCK_MINUTES} minutes.",
                    LOCK_MINUTES=LOCK_MINUTES,
                ),
            )
        if problem == "password_hash_b64_required":
            raise _send_error("invalid_request", problem, _("This Send asks for a password"))
        if problem:
            raise _send_error("invalid_grant", problem, _("Wrong password"))
        await self.db.commit()
        remaining = None if send.max_access_count is None else send.max_access_count - send.access_count
        hints = {"vaultx_once": bool(send.once), "vaultx_remaining": remaining}
        return self.tokens.issue(send), TOKEN_SECONDS, hints

    async def open(self, bearer: str, meta: RequestMeta) -> Opened:
        claims = self.tokens.verify(bearer)
        try:
            send_id = UUID(str(claims["send_id"]))
        except ValueError as exc:
            raise VaultAuthError(_("Invalid Send token")) from exc
        send = await self._load(send_id, lock=True)
        now = datetime.now(UTC)
        stale = send is not None and send.password_hash is not None and claims.get("pw") != _pw(send)
        if not self.available(send, now) or send is None or stale:
            raise NotFoundError(_("This Send doesn't exist (any more)"))
        if send.type == FILE:
            # Een bestand telt pas mee bij het downloaden (zoals Bitwarden).
            account = await self.db.get(VaultAccount, send.user_id)
            assert account is not None
            await self.db.commit()
            return Opened.of(send, account)
        return await self._count(send, meta)

    async def _open_bearer(self, bearer: str) -> VaultSend:
        claims = self.tokens.verify(bearer)
        try:
            send_id = UUID(str(claims["send_id"]))
        except ValueError as exc:
            raise VaultAuthError(_("Invalid Send token")) from exc
        send = await self._load(send_id, lock=True)
        stale = send is not None and send.password_hash is not None and claims.get("pw") != _pw(send)
        if not self.available(send, datetime.now(UTC)) or send is None or stale:
            raise NotFoundError(_("This Send doesn't exist (any more)"))
        return send

    async def open_file(self, bearer: str, file_id: UUID, meta: RequestMeta) -> tuple[VaultSend, str]:
        """Download-URL voor het bestand; dit telt als een keer openen."""
        send = await self._open_bearer(bearer)
        if send.type != FILE or send.file_id != file_id:
            raise NotFoundError(_("This Send doesn't exist (any more)"))
        await self._count(send, meta)
        return send, SendFileLinks(self.settings).url(send)

    async def open_file_legacy(
        self, send_id: UUID, file_id: UUID, password_hash_b64: str | None, meta: RequestMeta
    ) -> tuple[VaultSend, str]:
        """Oud pad (``POST /api/sends/{id}/access/file/{fileId}`` met het wachtwoord in de body)."""
        now = datetime.now(UTC)
        send = await self._load(send_id, lock=True)
        if not self.available(send, now) or send is None or send.type != FILE or send.file_id != file_id:
            raise NotFoundError(_("This Send doesn't exist (any more)"))
        problem = await self._check_password(send, password_hash_b64, now)
        if problem == "password_hash_b64_required":
            raise VaultAuthError(_("This Send asks for a password"))
        if problem:
            raise InvalidOperationError(_("Wrong password"))
        await self._count(send, meta)
        return send, SendFileLinks(self.settings).url(send)

    async def download(self, send_id: UUID, file_id: UUID, token: str) -> bytes:
        if not SendFileLinks(self.settings).check(file_id, token):
            raise NotFoundError(_("File not found or link expired"))
        send = await self.db.scalar(
            select(VaultSend)
            .options(undefer(VaultSend.file_data))
            .where(VaultSend.id == send_id, VaultSend.file_id == file_id)
        )
        # Ook na het laatste toegelaten openen nog downloaden met de URL van die keer.
        if send is None or send.file_data is None or send.disabled or send.deletion_date <= datetime.now(UTC):
            raise NotFoundError(_("File not found or link expired"))
        data = send.file_data
        if consumed(send):
            # Eenmalig: na deze download is het bestand weg (ook het quotum komt vrij).
            send.file_data = None
            send.file_size = 0
            await self.db.commit()
        return data

    async def open_legacy(self, raw_id: str, password_hash_b64: str | None, meta: RequestMeta) -> Opened:
        """Oud pad (``POST /api/sends/access/{id}`` met het wachtwoord in de body)."""
        now = datetime.now(UTC)
        send = await self._load(parse_access_id(raw_id), lock=True)
        if not self.available(send, now) or send is None:
            raise NotFoundError(_("This Send doesn't exist (any more)"))
        problem = await self._check_password(send, password_hash_b64, now)
        if problem == "password_hash_b64_required":
            raise VaultAuthError(_("This Send asks for a password"))
        if problem:
            raise InvalidOperationError(_("Wrong password"))
        return await self._count(send, meta)

    async def _count(self, send: VaultSend, meta: RequestMeta) -> Opened:
        send.access_count += 1
        send.last_access_at = datetime.now(UTC)
        account = await self.db.get(VaultAccount, send.user_id)
        assert account is not None
        opened = Opened.of(send, account)
        if consumed(send) and send.type == TEXT:
            send.text = None  # eenmalig: de tekst is opgehaald, de server vergeet ze meteen
        await self.audit.record(
            "vault.send.access",
            Actor.anonymous(meta),
            target_type="vault_send",
            target_id=send.id,
            details={"access_count": send.access_count},
        )
        await publish(self.db, send.user_id, PushType.SYNC_SEND_UPDATE, item_id=send.id)
        await self.db.commit()
        if send.once:
            from app.services import ntfy

            # Geen naam of inhoud: die kent de server niet, en wie de link opende evenmin.
            ntfy.later(
                self.settings,
                f"send-geopend:{send.id}",
                _("One-time link opened"),
                _(
                    "A one-time link (Send) from a vault was opened and no longer works; the content "
                    "was erased from the server. Wasn't that the intended person? Share it again and "
                    "change what was in it."
                ),
                priority=ntfy.INFO,
                tags=("link",),
                click="/vault",
            )
        return opened
