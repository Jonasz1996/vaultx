"""Pushmeldingen naar de Bitwarden-apps op Android en iPhone, via de relay van Bitwarden (backlog 176).

De extensie, de desktop-app en de webkluis horen een wijziging via de WebSocket van VaultX
(``vault_push``). De apps op een gsm niet: daar lopen live meldingen bij Bitwarden via Google en
Apple, over de pushrelay van Bitwarden. Een zelf gehoste server mag die relay gebruiken met een
installatie-id en -sleutel van bitwarden.com/host (regio VS of EU), zoals Vaultwarden.

Zo werkt het, enkel met de plugin ``push`` aan en een id en sleutel ingesteld:

1. De app meldt haar pushtoken (``PUT /api/devices/identifier/{id}/token``). VaultX bewaart het bij
   het apparaat en meldt het aan bij de relay (``POST /push/register``) met een eigen willekeurige
   id (``push_uuid``), nooit de id van het apparaat in VaultX.
2. Verandert er iets in een kluis, dan zet ``vault_push.publish`` de melding klaar; na de commit
   (nooit bij een rollback) stuurt de node die de wijziging deed ze één keer naar ``/push/send``.
   De relay stuurt ze naar elke aangemelde gsm van die gebruiker, behalve het apparaat dat de
   wijziging deed. De app haalt het item daarna zelf op, met haar eigen token.
3. Afmelden (een apparaat op *Mijn kluis*, overal afmelden, een nieuw master password, de kluis
   wissen, een gedeactiveerd account): de gsm's die bij de relay staan, krijgen eerst de afmelding
   (de app meldt zich dan meteen af) en verdwijnen daarna uit de relay (``/push/delete``).

Naar Bitwarden gaan enkel: de installatie-id, willekeurige id's (gebruiker, apparaat, item), het
type apparaat en wijziging, een datum en het pushtoken. Nooit namen, e-mailadressen of inhoud. Een
fout bij Bitwarden houdt nooit een wijziging tegen: alles gebeurt na de commit, met een korte timeout,
en de app synchroniseert ook zonder melding (bij openen en met *Nu synchroniseren*).
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.background import Background
from app.core.config import Settings, get_settings
from app.core.i18n import _
from app.models import VaultDevice
from app.services.vault_push import AUTH_TYPES, CIPHER_TYPES, FOLDER_TYPES, SEND_TYPES, PushType

log = logging.getLogger(__name__)

# Regio's zoals Bitwarden ze documenteert (Configure Push Relay): relay en identity.
REGIONS: dict[int, tuple[str, str, str]] = {
    1: ("https://push.bitwarden.com", "https://identity.bitwarden.com", "VS"),
    2: ("https://push.bitwarden.eu", "https://identity.bitwarden.eu", "EU"),
}
# Bitwarden DeviceType: Android en iOS krijgen pushmeldingen (zoals Vaultwarden).
PUSH_DEVICE_TYPES = frozenset({0, 1})
TIMEOUT = 5.0
# Zoveel verschillende meldingen voor één gebruiker in één transactie: dan één "synchroniseer alles".
MAX_PER_COMMIT = 5
# Tests zetten hier een httpx.MockTransport; None = het netwerk.
TRANSPORT: httpx.AsyncBaseTransport | None = None

_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class RelayError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class RelayConfig:
    installation_id: str
    installation_key: str
    region: int
    relay_uri: str
    identity_uri: str

    @property
    def tag(self) -> str:
        """Bij welke installatie een apparaat aangemeld is (kolom push_registered_for)."""
        return f"{self.region}:{self.installation_id.lower()}"

    @property
    def region_label(self) -> str:
        return REGIONS[self.region][2]


def make_config(
    settings: Settings,
    *,
    installation_id: str | None = None,
    installation_key: str | None = None,
    region: int | None = None,
) -> RelayConfig | None:
    """De instellingen (of die uit het formulier van Integraties), of None als id of sleutel ontbreekt."""
    iid = (installation_id or settings.push_installation_id or "").strip()
    saved_key = settings.push_installation_key.get_secret_value() if settings.push_installation_key else ""
    key = (installation_key or saved_key or "").strip()
    if not iid or not key or not _UUID.match(iid):
        return None
    reg = region if region in REGIONS else (settings.push_region if settings.push_region in REGIONS else 1)
    relay, identity, _unused = REGIONS[reg]
    return RelayConfig(
        installation_id=iid,
        installation_key=key,
        region=reg,
        relay_uri=(settings.push_relay_uri or relay).rstrip("/"),
        identity_uri=(settings.push_identity_uri or identity).rstrip("/"),
    )


def relay_config(settings: Settings | None = None) -> RelayConfig | None:
    """None als de plugin uit staat of id en sleutel ontbreken: dan gaat er niets naar buiten."""
    settings = settings or get_settings()
    if not plugins.is_enabled("push", settings):
        return None
    return make_config(settings)


def is_registered(device: VaultDevice, settings: Settings | None = None) -> bool:
    """Krijgt dit apparaat nu pushmeldingen (voor de apparatenlijst op Mijn kluis)?"""
    cfg = relay_config(settings)
    return bool(
        cfg and device.push_token and device.revoked_at is None and device.push_registered_for == cfg.tag
    )


# --- de relay aanspreken -----------------------------------------------------------------------

_tokens: dict[tuple[str, str], tuple[str, float]] = {}
_last: dict[str, Any] | None = None


def last_result() -> dict[str, Any] | None:
    """Laatste poging op deze node: {"at", "ok", "message"} (voor doctor push)."""
    return _last


def _note(ok: bool, message: str) -> None:
    global _last
    _last = {"at": datetime.now(UTC), "ok": ok, "message": message}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, transport=TRANSPORT)


async def fetch_token(client: httpx.AsyncClient, cfg: RelayConfig, *, cached: bool = True) -> str:
    """Een API-token voor de relay (client credentials met scope api.push), de helft van zijn
    geldigheid bewaard, zoals Vaultwarden."""
    key = (cfg.identity_uri, f"{cfg.installation_id}:{hash(cfg.installation_key)}")
    hit = _tokens.get(key)
    if cached and hit and hit[1] > time.monotonic():
        return hit[0]
    try:
        r = await client.post(
            f"{cfg.identity_uri}/connect/token",
            data={
                "grant_type": "client_credentials",
                "scope": "api.push",
                "client_id": f"installation.{cfg.installation_id}",
                "client_secret": cfg.installation_key,
            },
            headers={"Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise RelayError(
            _(
                "{identity_uri} not reachable ({name__})",
                identity_uri=cfg.identity_uri,
                name__=type(exc).__name__,
            )
        ) from exc
    if r.status_code in (400, 401):
        raise RelayError(
            _(
                (
                    "Bitwarden ({region_label}) refuses the installation id or key (HTTP {status_code}). "
                    "Check them, and whether the region is right."
                ),
                region_label=cfg.region_label,
                status_code=r.status_code,
            )
        )
    if r.status_code != 200:
        raise RelayError(
            _(
                "{identity_uri} answers HTTP {status_code}",
                identity_uri=cfg.identity_uri,
                status_code=r.status_code,
            )
        )
    try:
        data = r.json()
        token = str(data["access_token"])
        expires = int(data.get("expires_in") or 3600)
    except (ValueError, KeyError, TypeError) as exc:
        raise RelayError(_("{identity_uri} returned no usable token", identity_uri=cfg.identity_uri)) from exc
    _tokens[key] = (token, time.monotonic() + max(30, expires // 2))
    return token


async def _post(client: httpx.AsyncClient, cfg: RelayConfig, path: str, body: dict[str, Any]) -> None:
    for attempt in (1, 2):
        token = await fetch_token(client, cfg)
        try:
            r = await client.post(
                f"{cfg.relay_uri}{path}",
                json=body,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise RelayError(
                _("{relay_uri} not reachable ({name__})", relay_uri=cfg.relay_uri, name__=type(exc).__name__)
            ) from exc
        if r.status_code == 401 and attempt == 1:
            # Token intussen ongeldig: één keer een nieuw.
            _tokens.clear()
            continue
        if r.status_code >= 400:
            raise RelayError(
                _(
                    "{path}: HTTP {status_code} from the relay ({region_label})",
                    path=path,
                    status_code=r.status_code,
                    region_label=cfg.region_label,
                )
            )
        return


async def register(client: httpx.AsyncClient, cfg: RelayConfig, device: VaultDevice) -> None:
    """Meldt een gsm aan bij de relay; zet ``push_registered_for`` bij succes."""
    if device.push_uuid is None:
        device.push_uuid = uuid.uuid4()
    await _post(
        client,
        cfg,
        "/push/register",
        {
            "deviceId": str(device.push_uuid),
            "pushToken": device.push_token,
            "userId": str(device.user_id),
            "type": device.type,
            "identifier": device.identifier,
            "installationId": cfg.installation_id,
        },
    )
    device.push_registered_for = cfg.tag


async def unregister(client: httpx.AsyncClient, cfg: RelayConfig, device: VaultDevice) -> None:
    if device.push_uuid is not None and device.push_registered_for == cfg.tag:
        await _post(client, cfg, "/push/delete", {"id": str(device.push_uuid)})
    device.push_registered_for = None


def _when(raw: str | None) -> str:
    try:
        moment = datetime.fromisoformat(raw) if raw else datetime.now(UTC)
    except ValueError:
        moment = datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def relay_body(msg: dict[str, Any]) -> dict[str, Any]:
    """Melding uit ``vault_push.publish`` naar het formaat van ``/push/send`` (zoals Vaultwarden)."""
    type_ = PushType(msg["t"])
    user = msg["u"]
    when = _when(msg.get("r"))
    payload: dict[str, Any]
    if type_ in CIPHER_TYPES:
        payload = {
            "id": msg.get("i"),
            "userId": user,
            "organizationId": None,
            "collectionIds": None,
            "revisionDate": when,
        }
    elif type_ in FOLDER_TYPES or type_ in SEND_TYPES:
        payload = {"id": msg.get("i"), "userId": user, "revisionDate": when}
    elif type_ in AUTH_TYPES:
        # Inloggen met apparaat: de gsm toont "Probeer je in te loggen?" en haalt de aanvraag zelf op.
        payload = {"id": msg.get("i"), "userId": user}
    else:
        payload = {"userId": user, "date": when}
    return {
        "userId": user,
        "organizationId": None,
        "deviceId": None,
        # Het apparaat dat de wijziging deed, krijgt geen melding.
        "identifier": msg.get("c"),
        "type": int(type_),
        "payload": payload,
        "clientType": None,
        "installationId": None,
    }


def bodies_for(msgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dubbels weg; meer dan MAX_PER_COMMIT verschillende: één SyncCiphers. (Afmelden gaat apart,
    zie ``_deliver_user``.)"""
    seen: set[tuple[Any, ...]] = set()
    unique: list[dict[str, Any]] = []
    for m in msgs:
        key = (m["t"], m.get("i"), m.get("c"))
        if key not in seen:
            seen.add(key)
            unique.append(m)
    if len(unique) > MAX_PER_COMMIT:
        first = unique[0]
        unique = [
            {
                "u": first["u"],
                "t": int(PushType.SYNC_CIPHERS),
                "i": None,
                "r": first.get("r"),
                "c": first.get("c"),
            }
        ]
    return [relay_body(m) for m in unique]


async def registrations(db: AsyncSession, user_id: UUID) -> list[list[str]]:
    """Welke apparaten van deze gebruiker staan bij een relay: [[push_uuid, tag], ...]. Bij afmelden
    vóór de commit opgevraagd, zodat ze ook na het wissen van een kluis (rijen weg) nog afgemeld raken."""
    rows = await db.execute(
        select(VaultDevice.push_uuid, VaultDevice.push_registered_for).where(
            VaultDevice.user_id == user_id,
            VaultDevice.push_registered_for.is_not(None),
            VaultDevice.push_uuid.is_not(None),
        )
    )
    return [[str(push_uuid), tag] for push_uuid, tag in rows.all()]


async def sync_registrations(
    db: AsyncSession, client: httpx.AsyncClient, cfg: RelayConfig, user_id: UUID
) -> list[VaultDevice]:
    """Brengt de aanmeldingen bij de relay voor één gebruiker in orde en geeft de gsm's terug die
    meldingen krijgen. Afgemelde apparaten verdwijnen uit de relay, nieuwe tokens worden aangemeld."""
    rows = (
        (
            await db.execute(
                select(VaultDevice).where(
                    VaultDevice.user_id == user_id,
                    or_(VaultDevice.push_token.is_not(None), VaultDevice.push_registered_for.is_not(None)),
                )
            )
        )
        .scalars()
        .all()
    )
    active: list[VaultDevice] = []
    for device in rows:
        try:
            if device.revoked_at is not None or not device.push_token or device.type not in PUSH_DEVICE_TYPES:
                if device.push_registered_for is not None:
                    await unregister(client, cfg, device)
                if device.revoked_at is not None:
                    device.push_token = None
                continue
            if device.push_registered_for != cfg.tag:
                await register(client, cfg, device)
            active.append(device)
        except RelayError as exc:
            log.warning("Push relay: registering or unregistering device failed: %s", exc.message)
            _note(False, exc.message)
    return active


async def _deliver_user(
    db: AsyncSession, client: httpx.AsyncClient, cfg: RelayConfig, user_id: UUID, msgs: list[dict[str, Any]]
) -> tuple[int, int]:
    """Eén gebruiker: (gsm's die meldingen krijgen, verstuurde meldingen)."""
    # Een melding voor één apparaat (afmelden op Mijn kluis) kan de relay niet gericht sturen: die
    # brengt enkel de aanmeldingen in orde, zodat het apparaat uit de relay verdwijnt.
    broadcast = [m for m in msgs if not m.get("d")]
    logout = next((m for m in broadcast if m["t"] == PushType.LOG_OUT), None)
    listed = {
        push_uuid
        for m in broadcast
        if m["t"] == PushType.LOG_OUT
        for push_uuid, tag in m.get("reg") or ()
        if tag == cfg.tag
    }
    sent = 0
    if logout is not None and listed:
        # Eerst afmelden: wie net afgemeld werd, staat nog bij de relay en hoort het zo; de app meldt
        # zich dan meteen af.
        await _post(client, cfg, "/push/send", relay_body(logout))
        sent += 1
    active = await sync_registrations(db, client, cfg, user_id)
    if listed:
        # Apparaten die met een gewiste kluis verdwenen: enkel nog bij de relay afmelden.
        still = {
            str(u)
            for u in (
                await db.execute(
                    select(VaultDevice.push_uuid).where(VaultDevice.push_uuid.in_([UUID(x) for x in listed]))
                )
            ).scalars()
        }
        for push_uuid in sorted(listed - still):
            try:
                await _post(client, cfg, "/push/delete", {"id": push_uuid})
            except RelayError as exc:
                log.warning("Push relay: unregistering device failed: %s", exc.message)
                _note(False, exc.message)
    rest = [m for m in broadcast if m["t"] != PushType.LOG_OUT]
    if active and rest:
        # Zoals Vaultwarden: deviceId is de relay-id van het apparaat dat de wijziging deed (als dat
        # zelf een gsm met pushmeldingen is); de relay houdt daarmee bij welke gsm's nog leven.
        acting = {d.identifier: str(d.push_uuid) for d in active}
        for body in bodies_for(rest):
            body["deviceId"] = acting.get(body["identifier"])
            await _post(client, cfg, "/push/send", body)
            sent += 1
    return len(active), sent


async def deliver(pending: list[dict[str, Any]]) -> None:
    """Na een commit: de meldingen naar de relay (in een eigen sessie, nooit in het request)."""
    from app.core.db import get_sessionmaker

    cfg = relay_config()
    if cfg is None:
        return
    by_user: dict[str, list[dict[str, Any]]] = {}
    for msg in pending:
        by_user.setdefault(msg["u"], []).append(msg)
    try:
        async with get_sessionmaker()() as db, _client() as client:
            # Per gebruiker: een fout bij de een (bv. een gedeelde kluis) houdt de anderen niet tegen.
            for user, msgs in by_user.items():
                try:
                    active, sent = await _deliver_user(db, client, cfg, UUID(user), msgs)
                except RelayError as exc:
                    log.warning("Push relay: %s", exc.message)
                    _note(False, exc.message)
                    continue
                finally:
                    # Wat al aan- of afgemeld is, blijft bewaard, ook als een latere stap faalde.
                    await db.commit()
                if sent:
                    _note(
                        True,
                        _(
                            (
                                "{sent} notification(s) to {active} phone(s) through the relay "
                                "({region_label})"
                            ),
                            sent=sent,
                            active=active,
                            region_label=cfg.region_label,
                        ),
                    )
    except Exception as exc:  # noqa: BLE001 - een melding mag nooit iets anders breken
        log.warning("Push relay: notification not sent (%s)", type(exc).__name__)
        _note(False, _("notification not sent ({name__})", name__=type(exc).__name__))


async def refresh_device(user_id: UUID) -> None:
    """Na een nieuw of gewist pushtoken: meteen aan- of afmelden bij de relay."""
    from app.core.db import get_sessionmaker

    cfg = relay_config()
    if cfg is None:
        return
    try:
        async with get_sessionmaker()() as db, _client() as client:
            active = await sync_registrations(db, client, cfg, user_id)
            await db.commit()
        if active:
            _note(
                True,
                _(
                    "{value} phone(s) registered with the relay ({region_label})",
                    value=len(active),
                    region_label=cfg.region_label,
                ),
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("Push relay: registration failed (%s)", type(exc).__name__)


# --- taken na de commit ------------------------------------------------------------------------

_background = Background("Pushrelay")


def schedule(pending: list[dict[str, Any]]) -> None:
    """Vanuit ``after_commit`` (zie vault_push): versturen zonder het request op te houden."""
    _background.spawn(deliver(pending))


def schedule_refresh(user_id: UUID) -> None:
    _background.spawn(refresh_device(user_id))


async def drain() -> None:
    """Voor tests en bij het afsluiten: wachten tot alles verstuurd is (zie :class:`Background`)."""
    await _background.drain()
