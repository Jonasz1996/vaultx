"""Inloggen met apparaat (plugin ``inloggen-met-apparaat``, backlog 194), zoals Bitwarden en Vaultwarden.

Verloop (de Bitwarden-apps doen het zelf):

1. Op een toestel dat al eens aanmeldde, kiest de gebruiker *Inloggen met apparaat*. De app vraagt eerst
   ``GET /api/devices/knowndevice`` (enkel bij "ja" toont ze die knop), maakt dan een RSA-sleutelpaar en
   een toegangscode en stuurt ``POST /api/auth-requests`` zonder token: e-mailadres, publieke sleutel,
   toegangscode en haar deviceIdentifier.
2. VaultX meldt de aanvraag aan de andere toestellen van die kluis (hub type 15; met de plugin push ook
   aan de gsm's). Die tonen het toestel, het IP-adres, het tijdstip en de vingerafdrukzin van de
   publieke sleutel; het nieuwe toestel toont dezelfde zin.
3. Wie goedkeurt, versleutelt de user key met de publieke sleutel van het nieuwe toestel (RSA-OAEP,
   EncString type 4) en stuurt ``PUT /api/auth-requests/{id}``. VaultX ziet de user key dus nooit.
4. Het nieuwe toestel hoort het via de anonieme hub (``/notifications/anonymous-hub``) of vraagt het zelf
   op (``GET /api/auth-requests/{id}/response?code=``), opent de user key met zijn private sleutel en
   meldt aan met ``grant_type=password``, de toegangscode als wachtwoord en ``authRequest=<id>``
   (``VaultAuthService.auth_request_grant``). Daarna is de aanvraag op.

Regels, minstens zo streng als Bitwarden:

- enkel een bekend toestel (dat al eens aanmeldde en niet ingetrokken is) mag aanvragen, zoals Bitwarden
  met ``PasswordlessAuth.KnownDevicesOnly`` (standaard aan) en Vaultwarden;
- 15 minuten geldig, één keer bruikbaar, en enkel door het toestel dat aanvroeg;
- de tweede stap van de kluis blijft gelden (zoals Vaultwarden);
- snelheidsgrenzen per IP-adres en hoogstens ``MAX_OPEN`` open aanvragen per kluis;
- een fout op dit pad zonder token zegt niet of een account bestaat.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.errors import NotFoundError, TooManyAttemptsError, VaultXError
from app.core.security import hash_token
from app.models import User, VaultAuthRequest, VaultDevice
from app.repositories import VaultAccountRepository, VaultDeviceRepository
from app.schemas.bitwarden import iso
from app.services.audit import AuditService
from app.services.principal import Actor
from app.services.vault_auth import VaultCaller, device_type_name, normalize_email
from app.services.vault_push import PushType, publish

PLUGIN = "inloggen-met-apparaat"
LIFETIME = timedelta(minutes=15)
# Daarna verdwijnen oude aanvragen (bij de volgende aanvraag van dezelfde kluis).
KEEP = timedelta(days=1)
MAX_OPEN = 5
# De apps maken een toegangscode van 25 tekens; korter is te raden.
ACCESS_CODE_MIN, ACCESS_CODE_MAX = 16, 128
PUBLIC_KEY_MAX = 2048
KEY_MAX = 2048
# Bitwarden AuthRequestType: 0 = aanmelden en ontgrendelen. 1 (enkel ontgrendelen) en 2 (goedkeuring
# door een beheerder) horen bij Trusted Device Encryption, dat VaultX niet kent.
AUTHENTICATE_AND_UNLOCK = 0
# Het via-label in de apparatenlijst en de auditlog.
LOGIN_VIA = "toestel"

OFF = "Inloggen met apparaat staat uit op deze server (Instellingen > Plugins)."
UNKNOWN = (
    "Inloggen met apparaat kan enkel op een toestel waar je al eens aanmeldde bij deze kluis. Meld je "
    "hier eerst één keer aan met je master password."
)
LEGACY = (
    "Deze app keurt goed op de oude manier (met de master key). Werk de app bij, of keur goed in de "
    "webkluis van VaultX."
)
_ENC_TYPE_4 = re.compile(r"4\.[A-Za-z0-9+/]+={0,2}")


def is_on(settings: Settings | None = None) -> bool:
    return plugins.is_enabled(PLUGIN, settings)


def expires_at(row: VaultAuthRequest) -> datetime:
    return row.created_at + LIFETIME


def is_expired(row: VaultAuthRequest, now: datetime | None = None) -> bool:
    return (now or datetime.now(UTC)) >= expires_at(row)


def public_key_bytes(value: str) -> int:
    """Lengte in bytes van de RSA-sleutel (SPKI, base64) die een app stuurt; VaultXError als het geen
    bruikbare RSA-sleutel is (2048 tot 4096 bits)."""
    try:
        der = base64.b64decode(value, validate=True)
        key = serialization.load_der_public_key(der)
    except (binascii.Error, ValueError, TypeError):
        raise VaultXError("publicKey is geen publieke sleutel (SPKI, base64).") from None
    if not isinstance(key, rsa.RSAPublicKey) or not 2048 <= key.key_size <= 4096:
        raise VaultXError("publicKey moet een RSA-sleutel van 2048 tot 4096 bits zijn.")
    return key.key_size // 8


def check_key(key: str, public_key: str) -> None:
    """De user key, versleuteld voor de publieke sleutel van de aanvraag: EncString type 4 met precies
    één RSA-blok van die sleutel. Wat VaultX niet kan openen, kan het zo toch nakijken."""
    if len(key) > KEY_MAX or not _ENC_TYPE_4.fullmatch(key):
        raise VaultXError("key moet een EncString van type 4 zijn (RSA-OAEP met de publieke sleutel).")
    if len(base64.b64decode(key[2:])) != public_key_bytes(public_key):
        raise VaultXError("key is niet versleuteld met de publieke sleutel van deze aanvraag.")


def auth_request_json(row: VaultAuthRequest, settings: Settings, request_device_id: UUID | None) -> dict:
    """``AuthRequestResponseModel`` van Bitwarden. ``key`` enkel na goedkeuring; de app rekent zelf uit
    of de aanvraag verlopen is (15 minuten na ``creationDate``)."""
    return {
        "id": str(row.id),
        "publicKey": row.public_key,
        "requestDeviceType": device_type_name(row.device_type),
        "requestDeviceTypeValue": row.device_type,
        "requestDeviceIdentifier": row.device_identifier,
        "requestDeviceId": str(request_device_id) if request_device_id else None,
        "requestIpAddress": row.request_ip,
        "requestCountryName": None,
        "key": row.key if row.approved else None,
        "masterPasswordHash": None,
        "creationDate": iso(row.created_at),
        "requestApproved": row.approved,
        "responseDate": iso(row.response_date),
        "origin": urlsplit(settings.public_url).hostname,
        "object": "auth-request",
    }


def decode_request_email(value: str) -> str | None:
    """``X-Request-Email`` van ``knowndevice``: base64url, sinds 2026.2 soms met opvulling."""
    raw = value.strip().rstrip("=")
    if not raw or len(raw) > 512:
        return None
    try:
        return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None


class AuthRequestService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.accounts = VaultAccountRepository(db)
        self.devices = VaultDeviceRepository(db)
        self.audit = AuditService(db)

    async def known_device(self, email: str, identifier: str) -> bool:
        """Het echte antwoord op ``knowndevice``: meldde dit toestel al aan bij deze kluis (en is het niet
        ingetrokken)? Zonder de plugin altijd nee: dan tonen de apps de knop niet."""
        if not is_on(self.settings) or not identifier:
            return False
        account = await self.accounts.by_email(normalize_email(email))
        if account is None:
            return False
        device = await self.devices.by_identifier(account.user_id, identifier[:255])
        return device is not None and device.revoked_at is None

    async def device_ids(self, rows: list[VaultAuthRequest]) -> dict[tuple[UUID, str], UUID]:
        """De VaultX-id van het aanvragende toestel per aanvraag (requestDeviceId)."""
        if not rows:
            return {}
        found = await self.db.execute(
            select(VaultDevice.user_id, VaultDevice.identifier, VaultDevice.id).where(
                VaultDevice.user_id.in_({r.user_id for r in rows}),
                VaultDevice.identifier.in_({r.device_identifier for r in rows}),
            )
        )
        return {(u, i): d for u, i, d in found.all()}

    async def as_json(self, rows: list[VaultAuthRequest]) -> list[dict[str, Any]]:
        ids = await self.device_ids(rows)
        return [auth_request_json(r, self.settings, ids.get((r.user_id, r.device_identifier))) for r in rows]

    async def create(
        self,
        *,
        email: str,
        public_key: str,
        device_identifier: str,
        access_code: str,
        request_type: int,
        device_type: int | None,
        meta: RequestMeta,
    ) -> VaultAuthRequest:
        if request_type != AUTHENTICATE_AND_UNLOCK:
            raise VaultXError(
                "VaultX kent enkel aanmelden met een ander toestel van jezelf, geen goedkeuring door een "
                "beheerder (Trusted Device Encryption)."
            )
        if not ACCESS_CODE_MIN <= len(access_code) <= ACCESS_CODE_MAX:
            raise VaultXError(f"accessCode moet {ACCESS_CODE_MIN} tot {ACCESS_CODE_MAX} tekens hebben.")
        if len(public_key) > PUBLIC_KEY_MAX:
            raise VaultXError("publicKey is te lang.")
        public_key_bytes(public_key)
        now = datetime.now(UTC)
        account = await self.accounts.by_email(normalize_email(email))
        device = await self.devices.by_identifier(account.user_id, device_identifier) if account else None
        user = await self.db.get(User, account.user_id) if account else None
        reason = None
        if account is None or user is None:
            reason = "onbekend e-mailadres"
        elif device is None or device.revoked_at is not None:
            reason = "onbekend of ingetrokken toestel"
        elif device_type is not None and device_type != device.type:
            reason = "ander soort toestel dan bij de vorige aanmelding"
        elif not user.is_active:
            reason = "gebruiker gedeactiveerd"
        if reason is not None:
            await self.audit.record(
                "vault.auth_request.create",
                Actor.for_user(user, meta) if user is not None else Actor.anonymous(meta),
                outcome="failure",
                target_type="vault",
                target_id=account.user_id if account else None,
                details={
                    "reason": reason,
                    "client": device_type_name(device_type) if device_type is not None else "onbekend",
                },
            )
            await self.db.commit()
            raise VaultXError(UNKNOWN)
        assert account is not None and device is not None and user is not None

        # Opruimen: oude aanvragen van deze kluis, en een open aanvraag van dit toestel (opnieuw
        # versturen in de app) vervangt de vorige.
        await self.db.execute(
            delete(VaultAuthRequest).where(
                VaultAuthRequest.user_id == account.user_id, VaultAuthRequest.created_at < now - KEEP
            )
        )
        await self.db.execute(
            delete(VaultAuthRequest).where(
                VaultAuthRequest.user_id == account.user_id,
                VaultAuthRequest.device_identifier == device.identifier,
                VaultAuthRequest.approved.is_(None),
            )
        )
        still_open = await self.db.scalar(
            select(func.count())
            .select_from(VaultAuthRequest)
            .where(
                VaultAuthRequest.user_id == account.user_id,
                VaultAuthRequest.approved.is_(None),
                VaultAuthRequest.created_at > now - LIFETIME,
            )
        )
        if (still_open or 0) >= MAX_OPEN:
            await self.db.rollback()
            raise TooManyAttemptsError(
                f"Er staan al {MAX_OPEN} aanvragen open voor deze kluis. Keur ze goed of weiger ze op een "
                "ander toestel, of probeer het over een kwartier opnieuw.",
                retry_after=int(LIFETIME.total_seconds()),
            )
        row = VaultAuthRequest(
            user_id=account.user_id,
            device_identifier=device.identifier,
            device_type=device.type,
            request_ip=(meta.ip_address or None),
            public_key=public_key,
            access_code_hash=hash_token(access_code),
            created_at=now,
        )
        self.db.add(row)
        await self.db.flush()
        # Naar de andere toestellen (de hub en, met de plugin push, de gsm's); het aanvragende toestel
        # is de context en negeert ze.
        await publish(
            self.db, account.user_id, PushType.AUTH_REQUEST, item_id=row.id, context=device.identifier
        )
        await self.audit.record(
            "vault.auth_request.create",
            Actor.for_user(user, meta),
            target_type="vault",
            target_id=account.user_id,
            details={"client": device_type_name(device.type), "device": device.name, "request": str(row.id)},
        )
        await self.db.commit()
        return row

    async def pending(self, user_id: UUID) -> list[VaultAuthRequest]:
        now = datetime.now(UTC)
        rows = await self.db.scalars(
            select(VaultAuthRequest)
            .where(
                VaultAuthRequest.user_id == user_id,
                VaultAuthRequest.approved.is_(None),
                VaultAuthRequest.created_at > now - LIFETIME,
            )
            .order_by(VaultAuthRequest.created_at.desc())
        )
        return list(rows)

    async def pending_by_device(self, user_id: UUID) -> dict[str, VaultAuthRequest]:
        """De open aanvraag per toestel (deviceIdentifier), voor de apparatenlijst van de apps."""
        out: dict[str, VaultAuthRequest] = {}
        for row in await self.pending(user_id):
            out.setdefault(row.device_identifier, row)
        return out

    async def get(self, user_id: UUID, request_id: UUID) -> VaultAuthRequest:
        row = await self.db.get(VaultAuthRequest, request_id)
        if row is None or row.user_id != user_id:
            raise NotFoundError("Deze aanmeldaanvraag bestaat niet (meer).")
        return row

    async def respond(
        self,
        c: VaultCaller,
        request_id: UUID,
        *,
        approve: bool,
        key: str | None,
        master_password_hash: str | None,
        device_identifier: str,
    ) -> VaultAuthRequest:
        """Goedkeuren (met de user key, versleuteld voor het nieuwe toestel) of weigeren, vanaf een
        toestel dat aangemeld is bij dezelfde kluis. Een aanvraag krijgt één antwoord."""
        row = await self.db.scalar(
            select(VaultAuthRequest)
            .where(VaultAuthRequest.id == request_id, VaultAuthRequest.user_id == c.account.user_id)
            .with_for_update()
        )
        if row is None:
            raise NotFoundError("Deze aanmeldaanvraag bestaat niet (meer).")
        if device_identifier != c.device.identifier:
            raise VaultXError("deviceIdentifier hoort niet bij het toestel dat antwoordt.")
        if row.approved is not None:
            raise VaultXError("Deze aanmeldaanvraag is al beantwoord.")
        now = datetime.now(UTC)
        if is_expired(row, now):
            raise VaultXError(
                "Deze aanmeldaanvraag is verlopen (15 minuten). Vraag op het nieuwe toestel opnieuw aan."
            )
        if row.device_identifier == c.device.identifier:
            raise VaultXError("Een toestel keurt zijn eigen aanvraag niet goed.")
        if approve:
            if master_password_hash:
                raise VaultXError(LEGACY)
            if not key:
                raise VaultXError("key ontbreekt: de user key, versleuteld voor het nieuwe toestel.")
            check_key(key, row.public_key)
            row.key = key
        else:
            row.key = None
        row.approved = approve
        row.response_date = now
        row.response_device_id = c.device.id
        await self.db.flush()
        # Het nieuwe toestel hoort het via de anonieme hub (of vraagt het zelf op); de andere toestellen
        # sluiten hun vraag.
        await publish(
            self.db,
            c.account.user_id,
            PushType.AUTH_REQUEST_RESPONSE,
            item_id=row.id,
            context=c.device.identifier,
        )
        asking = await self.devices.by_identifier(row.user_id, row.device_identifier)
        await self.audit.record(
            "vault.auth_request.approve" if approve else "vault.auth_request.deny",
            c.actor,
            target_type="vault",
            target_id=c.account.user_id,
            details={
                "client": c.client_label,
                "device": asking.name if asking else row.device_identifier[:64],
                "device_type": device_type_name(row.device_type),
                "request_ip": row.request_ip,
                "request": str(row.id),
            },
        )
        await self.db.commit()
        return row

    async def response(self, request_id: UUID, code: str) -> tuple[VaultAuthRequest | None, bool]:
        """Voor het nieuwe toestel (zonder token): (de aanvraag, False) als de toegangscode klopt en ze
        nog geldt. Anders (None, fout) met fout = True enkel bij een bestaande aanvraag met een foute
        code: een gsm die na het verlopen nog even vraagt, is geen aanval."""
        row = await self.db.get(VaultAuthRequest, request_id)
        if row is None:
            return None, False
        if not hmac.compare_digest(row.access_code_hash, hash_token(code)):
            return None, True
        if is_expired(row) or row.authentication_date is not None:
            return None, False
        return row, False
