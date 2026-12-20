"""Verloopoverzicht (plugin ``verloopoverzicht``, backlog 121): alles wat verloopt op één pagina, met
herinneringen via ntfy 30, 7 en 1 dag vooraf en als het verlopen is, en *Opgelost* zodra het
vernieuwd is.

Bronnen:

- certificaten van NPM-hosts (plugin npm). Let's Encrypt vernieuwt NPM zelf zo'n 30 dagen vooraf,
  dus daar pas vanaf 14 dagen (dan liep het vernieuwen mis);
- certificaten in Authentik (plugin authentik); herinneringen enkel voor wat een provider of brand
  gebruikt;
- het API-token van VaultX in Authentik, als Authentik de vervaldatum prijsgeeft;
- API-sleutels (``vxk_``);
- kluisitems met een vervaldatum (veld ``vx:verloopt`` of een kaart). De webkluis geeft enkel het id
  van het item en de datum door (:class:`VaultExpiryMark`), nooit naam of inhoud.

Persoonlijke dingen (API-sleutels, kluisitems) ziet enkel de eigenaar, certificaten en Authentik enkel
een instantiebeheerder. Het ntfy-topic hoort bij de instantie: herinneringen gaan dus enkel over
dingen van instantiebeheerders.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from datetime import time as dtime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.config import Settings
from app.core.i18n import N_, _, _n
from app.models import ApiKey, DiscoveredHost, ExpiryReminder, User, VaultCipher, VaultExpiryMark
from app.services import job_runs, ntfy
from app.services.authentik_client import AuthentikClient, AuthentikError

log = logging.getLogger(__name__)

PLUGIN = "verloopoverzicht"
STAGES = (30, 7, 1, 0)  # dagen vooraf; 0 = verlopen
LE_STAGES = (14, 7, 1, 0)  # Let's Encrypt: NPM vernieuwt zelf, 14 dagen = het liep mis
ROUND_EVERY = 3600.0
LOCK_KEY = 7_302_451  # pg_try_advisory_xact_lock: één node tegelijk
AUTHENTIK_TTL = 600.0  # Authentik-gegevens zo lang bewaren voor de pagina
MAX_MARKS = 5000
SOURCES = ("veld", "kaart")

LABELS = {
    "npm-certificaat": N_("Certificate (NPM)"),
    "authentik-certificaat": N_("Certificate in Authentik"),
    "authentik-token": N_("VaultX's Authentik token"),
    "api-sleutel": N_("API key"),
    "kluisitem": N_("Vault item"),
    "noodtoegang": N_("Emergency access"),
}
# Wat er gebeurt als het verloopt; noodtoegang "gaat open" in plaats van te verlopen.
WORDING = {"noodtoegang": (N_("opens"), N_("is open"), N_("Opens on"), N_("Open since"))}
DEFAULT_WORDING = (N_("expires"), N_("expired"), N_("Expires on"), N_("Expired on"))
# Uitleg bij Opgelost als iets niet meer in de lijst staat.
GONE = {"noodtoegang": N_("The request has been handled (approved, denied or revoked).")}
GONE_DEFAULT = N_("No longer in the list (deleted, revoked or no longer in use).")

AuthentikFactory = Callable[[], AuthentikClient]


@dataclass(slots=True)
class Expiring:
    key: str  # soort plus id, zonder persoonsgegevens (ook de key van de ntfy-melding)
    kind: str  # een sleutel van LABELS
    name: str  # wat het is; leeg voor kluisitems (de naam is versleuteld)
    detail: str
    expires_at: datetime | None  # None = verloopt niet (of onbekend, zie detail)
    link: str
    remind: bool = True
    stages: tuple[int, ...] = STAGES
    # Prioriteit van de eerste herinnering (30 of 14 dagen, info); 7 en 1 dag zijn een waarschuwing,
    # verlopen is degraded (vaste prioriteitentabel, docs/ntfy.md).
    early_priority: int = ntfy.INFO
    # Verlopen = dienst plat of dataverlies (certificaat van een site, kluis overgenomen): 5.
    urgent_when_expired: bool = False
    cipher_id: UUID | None = None
    source: str | None = None
    # Een stap die vóór dit moment bereikt is, onthouden zonder melding (er ging net al een melding).
    quiet_until: datetime | None = None

    def as_dict(self, now: datetime) -> dict[str, Any]:
        days = None if self.expires_at is None else days_left(self.expires_at, now)
        return {
            "key": self.key,
            "kind": self.kind,
            "label": _(LABELS[self.kind]),
            "name": self.name,
            "detail": self.detail,
            "expires_at": self.expires_at,
            "days_left": days,
            "status": status(days),
            "link": self.link,
            "reminders": self.remind and self.expires_at is not None,
            "cipher_id": self.cipher_id,
            "source": self.source,
        }


@dataclass(slots=True)
class Collected:
    items: list[Expiring] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # Soorten die gelezen zijn: wat daarvan niet meer in de lijst staat, is echt weg.
    read: set[str] = field(default_factory=set)


# --- rekenen ------------------------------------------------------------------------------------


def days_left(expires_at: datetime, now: datetime) -> int:
    """Hele dagen tot het verloopt, naar boven afgerond (0 of minder = verlopen)."""
    return math.ceil((expires_at - now).total_seconds() / 86400)


def status(days: int | None) -> str:
    if days is None:
        return _("never")
    if days <= 0:
        return "verlopen"
    if days <= 7:
        return "dringend"
    if days <= 30:
        return "binnenkort"
    return "ok"


def stage_for(expires_at: datetime, now: datetime, stages: tuple[int, ...] = STAGES) -> int | None:
    """De strengste stap die al bereikt is: 0 als het verlopen is, anders de kleinste stap (in
    dagen) waar het binnen valt; None als het verder weg ligt dan de eerste stap."""
    days = (expires_at - now).total_seconds() / 86400
    if days <= 0:
        return 0 if 0 in stages else None
    inside = [s for s in stages if s > 0 and days <= s]
    return min(inside) if inside else None


# Certificaten van hosts en van Authentik: infra, meldt ClusterForge (tenzij VAULTX_NTFY_INFRA).
INFRA_KINDS = frozenset({"npm-certificaat", "authentik-certificaat"})


def priority_for(item: Expiring, stage: int) -> int:
    if stage == 0:
        return ntfy.PLAT if item.urgent_when_expired else ntfy.DEGRADED
    if stage <= 7:
        return ntfy.WAARSCHUWING
    return item.early_priority


def _when(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%d/%m/%Y")


def message(item: Expiring, stage: int, now: datetime) -> tuple[str, str]:
    assert item.expires_at is not None
    label = _(LABELS[item.kind])
    soon, done, soon_on, done_on = (_(w) for w in WORDING.get(item.kind, DEFAULT_WORDING))
    suffix = f": {item.name}" if item.name else ""
    if stage == 0:
        title = f"{label} {done}{suffix}"
        state = f"{done_on} {_when(item.expires_at)}."
    else:
        days = max(1, days_left(item.expires_at, now))
        title = f"{label} {soon}{suffix}"
        state = _n(
            "{on} {when} ({count} day left).",
            "{on} {when} ({count} days left).",
            days,
            on=soon_on,
            when=_when(item.expires_at),
        )
    return title, state + (f"\n{item.detail}" if item.detail else "")


def _end_of_day(d: date) -> datetime:
    """Een vervaldatum zonder uur (kluisitem): verlopen vanaf het einde van die dag."""
    return datetime.combine(d, dtime(23, 59, 59), tzinfo=UTC)


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


# --- bronnen ------------------------------------------------------------------------------------


async def _npm_certificates(db: AsyncSession, settings: Settings, out: Collected) -> None:
    if not plugins.is_enabled("npm", settings):
        return
    rows = await db.scalars(
        select(DiscoveredHost)
        .where(
            DiscoveredHost.removed_at.is_(None),
            DiscoveredHost.ignored.is_(False),
            DiscoveredHost.enabled.is_(True),
            DiscoveredHost.cert_expires_at.is_not(None),
        )
        .order_by(DiscoveredHost.cert_expires_at)
    )
    groups: dict[tuple, list[DiscoveredHost]] = {}
    for h in rows.all():
        groups.setdefault((h.connection_id, h.cert_id or h.cert_name), []).append(h)
    for (connection_id, cert), hosts in groups.items():
        h = hosts[0]
        le = h.cert_provider == "letsencrypt"
        domains = ", ".join(x.primary_domain for x in hosts[:3]) + (
            _(" and {value} others", value=len(hosts) - 3) if len(hosts) > 3 else ""
        )
        how = (
            _("Let's Encrypt: NPM renews it itself; if it's still here, check that port 80 is reachable.")
            if le
            else _("Uploaded yourself: upload a new certificate through Manage NPM.")
        )
        ref = cert if isinstance(cert, int) else ntfy.hashed(cert)
        out.items.append(
            Expiring(
                key=f"npm-cert:{connection_id}:{ref}",
                kind="npm-certificaat",
                name=h.cert_name or h.primary_domain,
                detail=_("Used by {domains}. {how}", domains=domains, how=how),
                expires_at=h.cert_expires_at,
                link=f"/npm/{h.organization_id}/{connection_id}/beheer?tab=certificate",
                stages=LE_STAGES if le else STAGES,
                early_priority=ntfy.WAARSCHUWING if le else ntfy.INFO,
                urgent_when_expired=True,
            )
        )
    out.read.add("npm-certificaat")


def default_authentik(settings: Settings) -> AuthentikClient:
    token = settings.authentik_api_token
    return AuthentikClient(
        settings.authentik_base_url,
        token.get_secret_value() if token else "",
        verify_tls=settings.authentik_verify_tls,
        timeout=min(settings.authentik_http_timeout_seconds, 10.0),
    )


# Wat in gebruik is: per soort provider de velden met een certificaat.
KEYPAIR_FIELDS = {
    "oauth2": ("signing_key", "encryption_key"),
    "saml": ("signing_kp", "verification_kp", "encryption_kp"),
    "ldap": ("certificate",),
    "proxy": ("certificate",),
}

_authentik_cache: dict[str, Any] = {}
# Hash van het token van VaultX -> identifier in Authentik. view_key maakt in Authentik een event
# ("secret viewed"), dus hoogstens één keer per node zoeken.
_token_ids: dict[str, str] = {}


def reset_cache() -> None:
    """Voor tests."""
    _authentik_cache.clear()
    _token_ids.clear()


async def _own_token(client: AuthentikClient, username: str, own_token: str) -> dict[str, Any] | None:
    """Het API-token waarmee VaultX Authentik aanspreekt. Heeft het account maar één API-token, dan is
    het dat (de API aanvaardt enkel API-tokens); anders de sleutels vergelijken."""
    tokens = (await client.api_tokens(username))[:20]
    fingerprint = ntfy.hashed(own_token)
    known = _token_ids.get(fingerprint)
    found = next((t for t in tokens if known and t.get("identifier") == known), None)
    if found is None and len(tokens) == 1:
        found = tokens[0]
    if found is None:
        for t in tokens:
            key = await client.token_key(str(t.get("identifier")))
            if key and hmac.compare_digest(key.encode(), own_token.encode()):
                found = t
                break
    if found is not None:
        _token_ids[fingerprint] = str(found.get("identifier"))
    return found


async def _authentik_read(client: AuthentikClient, own_token: str) -> tuple[list[Expiring], list[str]]:
    items: list[Expiring] = []
    notes: list[str] = []
    used: dict[str, list[str]] = {}
    for kind, fields in KEYPAIR_FIELDS.items():
        try:
            providers = await client.providers_of(kind)
        except AuthentikError as exc:
            notes.append(_("Providers ({kind}) can't be read: {message}", kind=kind, message=exc.message))
            continue
        for p in providers:
            for f in fields:
                if p.get(f):
                    used.setdefault(str(p[f]), []).append(str(p.get("name") or p.get("pk")))
    with contextlib.suppress(AuthentikError):  # oudere Authentik of geen rechten: niet erg
        for b in await client.list_all("/core/brands/"):
            if b.get("web_certificate"):
                brand = f"brand {b.get('domain') or ''}".strip()
                used.setdefault(str(b["web_certificate"]), []).append(brand)
    for kp in await client.list_all("/crypto/certificatekeypairs/", {"include_details": "true"}):
        expires = _parse(kp.get("cert_expiry"))
        if expires is None:
            continue
        users = used.get(str(kp.get("pk")), [])
        names = ", ".join(sorted(set(users))[:4]) + (_(" and more") if len(set(users)) > 4 else "")
        items.append(
            Expiring(
                key=f"authentik-cert:{kp.get('pk')}",
                kind="authentik-certificaat",
                name=str(kp.get("name") or kp.get("pk")),
                detail=(
                    _(
                        (
                            "Used by {names}. Renew it in Authentik (System > Certificates) and choose the "
                            "new one on those providers."
                        ),
                        names=names,
                    )
                    if users
                    else _("No provider uses this certificate: no reminders.")
                ),
                expires_at=expires,
                link="/verloop",
                remind=bool(users),
            )
        )
    # Het token van VaultX zelf: enkel te vinden door de sleutels van je eigen tokens te vergelijken.
    token_item = Expiring(
        key="authentik-token",
        kind="authentik-token",
        name="",
        detail="",
        expires_at=None,
        link="/instellingen/integraties",
    )
    try:
        me = await client.me()
        found = await _own_token(client, str(me.get("username") or ""), own_token)
        if found is None:
            token_item.detail = _(
                "Expiry date not found (no API token of this account): check it in Authentik."
            )
            token_item.remind = False
        elif found.get("expiring") and _parse(found.get("expires")):
            token_item.expires_at = _parse(found.get("expires"))
            token_item.detail = _(
                (
                    "Token '{value}'. Create a new one in time and put it in Integrations > Authentik "
                    "API (or VAULTX_AUTHENTIK_API_TOKEN)."
                ),
                value=found.get("identifier"),
            )
        else:
            token_item.detail = _("Token '{value}' doesn't expire.", value=found.get("identifier"))
    except AuthentikError as exc:
        token_item.detail = _("Expiry date can't be fetched: {message}", message=exc.message)
        token_item.remind = False
    items.append(token_item)
    return items, notes


async def _authentik(
    settings: Settings, out: Collected, factory: AuthentikFactory | None, *, refresh: bool
) -> None:
    if not (plugins.is_enabled("authentik", settings) and settings.authentik_api_enabled):
        return
    cached = _authentik_cache.get("data")
    if not refresh and cached and time.monotonic() - cached[0] < AUTHENTIK_TTL:
        items, notes = cached[1], cached[2]
    else:
        token = settings.authentik_api_token
        try:
            async with (factory or (lambda: default_authentik(settings)))() as client:
                items, notes = await _authentik_read(client, token.get_secret_value() if token else "")
        except AuthentikError as exc:
            out.errors.append(f"Authentik: {exc.message}")
            return
        _authentik_cache["data"] = (time.monotonic(), items, notes)
    out.items += items
    out.errors += [f"Authentik: {n}" for n in notes]
    out.read.update({"authentik-certificaat", "authentik-token"})


async def _api_keys(db: AsyncSession, settings: Settings, user_ids: list[UUID], out: Collected) -> None:
    if not plugins.is_enabled("dashboard-api", settings):  # daar horen de API-sleutels bij
        return
    if user_ids:
        rows = await db.scalars(
            select(ApiKey)
            .where(ApiKey.user_id.in_(user_ids), ApiKey.revoked_at.is_(None))
            .order_by(ApiKey.expires_at)
        )
        for k in rows.all():
            used = (
                _("last used on {value}", value=_when(k.last_used_at))
                if k.last_used_at
                else _("never used yet")
            )
            out.items.append(
                Expiring(
                    key=f"api-key:{k.id}",
                    kind="api-sleutel",
                    name=f"{k.name} ({k.prefix}…)",
                    detail=_(
                        "Personal API key, {used}. Create a new one on your account in time.", used=used
                    ),
                    expires_at=k.expires_at,
                    link=f"/users/{k.user_id}",
                )
            )
    out.read.add("api-sleutel")


async def _vault_marks(db: AsyncSession, user_ids: list[UUID], out: Collected) -> None:
    if user_ids:
        rows = await db.execute(
            select(VaultExpiryMark)
            .join(VaultCipher, VaultCipher.id == VaultExpiryMark.cipher_id)
            .where(VaultExpiryMark.user_id.in_(user_ids), VaultCipher.deleted_at.is_(None))
            .order_by(VaultExpiryMark.expires_on)
        )
        for (m,) in rows.all():
            what = _("the expiry date of a card") if m.source == "kaart" else _("the field vx:verloopt")
            out.items.append(
                Expiring(
                    key=f"kluis:{m.user_id}:{m.cipher_id}",
                    kind="kluisitem",
                    name="",
                    detail=(
                        _(
                            (
                                "An item in your vault ({what}). Open the expiry overview with the vault "
                                "unlocked to see which."
                            ),
                            what=what,
                        )
                    ),
                    expires_at=_end_of_day(m.expires_on),
                    link="/verloop",
                    cipher_id=m.cipher_id,
                    source=m.source,
                )
            )
    out.read.add("kluisitem")


async def _emergency(db: AsyncSession, settings: Settings, grantor_ids: list[UUID], out: Collected) -> None:
    """Lopende aanvragen voor noodtoegang tot je kluis (backlog 120): wanneer de vertrouwde persoon er
    zonder weigeren bij kan. De aanvraag zelf meldt vault_emergency al; hier enkel 1 dag vooraf en
    als ze open is."""
    from datetime import timedelta

    from app.models import VaultEmergencyAccess

    if not plugins.is_enabled("noodtoegang", settings):
        return
    if grantor_ids:
        rows = await db.scalars(
            select(VaultEmergencyAccess).where(
                VaultEmergencyAccess.grantor_id.in_(grantor_ids),
                VaultEmergencyAccess.status == "requested",
                VaultEmergencyAccess.requested_at.is_not(None),
            )
        )
        for r in rows.all():
            assert r.requested_at is not None
            takeover = r.access_type == "takeover"
            what = _("take over your vault (set a new master password)") if takeover else _("view your vault")
            out.items.append(
                Expiring(
                    key=f"noodtoegang-wacht:{r.id}:{int(r.requested_at.timestamp())}",
                    kind="noodtoegang",
                    name="",
                    detail=(
                        _(
                            (
                                "Your trusted person requested emergency access on {value}. Without a "
                                "denial they can then {what}. You can deny in the web vault (Emergency "
                                "access)."
                            ),
                            value=_when(r.requested_at),
                            what=what,
                        )
                    ),
                    expires_at=r.requested_at + timedelta(days=r.wait_days),
                    link="/vault",
                    stages=(1, 0),
                    urgent_when_expired=takeover,
                    quiet_until=r.requested_at + timedelta(hours=2),
                )
            )
    out.read.add("noodtoegang")


# --- overzicht (pagina) -------------------------------------------------------------------------


async def overview(
    db: AsyncSession,
    settings: Settings,
    user: User,
    *,
    refresh: bool = False,
    authentik_factory: AuthentikFactory | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    out = Collected()
    if user.is_admin:
        await _npm_certificates(db, settings, out)
        await _authentik(settings, out, authentik_factory, refresh=refresh)
    await _api_keys(db, settings, [user.id], out)
    await _vault_marks(db, [user.id], out)
    await _emergency(db, settings, [user.id], out)
    far = datetime.max.replace(tzinfo=UTC)
    out.items.sort(key=lambda i: (i.expires_at or far, LABELS[i.kind], i.name))
    marked = await db.scalar(
        select(func.max(VaultExpiryMark.updated_at)).where(VaultExpiryMark.user_id == user.id)
    )
    items = [i.as_dict(now) for i in out.items]
    if not ntfy.infra_on(settings):
        for i in items:
            if i["kind"] in INFRA_KINDS and i["reminders"]:
                i["reminders"], i["reminders_by"] = False, "clusterforge"
    return {
        "items": items,
        "errors": out.errors,
        "is_admin": bool(user.is_admin),
        # Herinneringen gaan via ntfy, en enkel over dingen van instantiebeheerders.
        "reminders": ntfy.active(settings) and bool(user.is_admin),
        "vault_marks_updated_at": marked,
    }


async def set_marks(db: AsyncSession, user_id: UUID, marks: list[tuple[UUID, date, str]]) -> int:
    """De vervaldata van de kluisitems van deze gebruiker vervangen door wat de webkluis doorgeeft.
    Enkel items die de gebruiker ziet (eigen items en items van gedeelde kluizen) tellen; per item de
    vroegste datum."""
    from app.services.vault_orgs import visible_cipher_ids

    wanted: dict[UUID, tuple[date, str]] = {}
    for cipher_id, expires_on, source in marks[:MAX_MARKS]:
        if source not in SOURCES:
            continue
        old = wanted.get(cipher_id)
        if old is None or expires_on < old[0]:
            wanted[cipher_id] = (expires_on, source)
    allowed = await visible_cipher_ids(db, user_id, set(wanted))
    gone = delete(VaultExpiryMark).where(VaultExpiryMark.user_id == user_id)
    if allowed:
        gone = gone.where(VaultExpiryMark.cipher_id.not_in(allowed))
    await db.execute(gone)
    now = datetime.now(UTC)
    if allowed:
        stmt = pg_insert(VaultExpiryMark).values(
            [
                {
                    "user_id": user_id,
                    "cipher_id": cipher_id,
                    "expires_on": wanted[cipher_id][0],
                    "source": wanted[cipher_id][1],
                    "updated_at": now,
                }
                for cipher_id in sorted(allowed, key=str)
            ]
        )
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=["user_id", "cipher_id"],
                set_={
                    "expires_on": stmt.excluded.expires_on,
                    "source": stmt.excluded.source,
                    "updated_at": now,
                },
            )
        )
    await db.commit()
    return len(allowed)


# --- herinneringen (achtergrond) -----------------------------------------------------------------

KEY_KINDS = {
    "npm-cert": "npm-certificaat",
    "authentik-cert": "authentik-certificaat",
    "authentik-token": "authentik-token",
    "api-key": "api-sleutel",
    "kluis": "kluisitem",
    "noodtoegang-wacht": "noodtoegang",
}


def kind_of_key(key: str) -> str | None:
    """De soort (zoals in LABELS) van een herinneringskey."""
    return KEY_KINDS.get(key.split(":", 1)[0])


async def reminder_round(
    settings: Settings,
    *,
    authentik_factory: AuthentikFactory | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Elke stap (30/14, 7, 1 dag, verlopen) één keer melden via ntfy; een vernieuwing of iets dat
    weg is geeft *Opgelost*. Doet niets als de plugin uit staat of ntfy niet ingesteld is: dan blijft
    ook de stand staan, zodat de herinneringen komen zodra ntfy werkt."""
    from app.core.db import get_sessionmaker

    if not plugins.is_enabled(PLUGIN, settings) or not ntfy.active(settings):
        return {}
    now = now or datetime.now(UTC)
    async with get_sessionmaker()() as db:
        if not await db.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOCK_KEY}):
            return {}
        admins = list(
            (await db.scalars(select(User.id).where(User.is_admin.is_(True), User.is_active.is_(True)))).all()
        )
        out = Collected()
        await _npm_certificates(db, settings, out)
        await _authentik(settings, out, authentik_factory, refresh=True)
        await _api_keys(db, settings, admins, out)
        await _vault_marks(db, admins, out)
        await _emergency(db, settings, admins, out)
        items = {i.key: i for i in out.items if i.remind and i.expires_at is not None}
        rows = {r.key: r for r in (await db.scalars(select(ExpiryReminder))).all()}
        sent = closed = 0
        infra = ntfy.infra_on(settings)
        for key, item in items.items():
            assert item.expires_at is not None
            row = rows.get(key)
            if not infra and item.kind in INFRA_KINDS:
                # Certificaten zijn infra: die meldt ClusterForge (rolverdeling 8/12). De pagina toont
                # ze wel. Stond er nog een herinnering open, dan één keer sluiten.
                if row is not None and row.stage is not None:
                    if await ntfy.resolved(settings, key, _(ntfy.HANDOVER), click=item.link):
                        closed += 1
                    row.stage, row.updated_at = None, now
                continue
            stage = stage_for(item.expires_at, now, item.stages)
            if row is None:
                row = ExpiryReminder(key=key, expires_at=item.expires_at, stage=None, updated_at=now)
                db.add(row)
            elif row.expires_at != item.expires_at:
                renewed = item.expires_at > row.expires_at
                if row.stage is not None and (renewed or stage is None):
                    # Vernieuwd: Opgelost, en de stap waar het nu in valt niet opnieuw melden.
                    if await ntfy.resolved(
                        settings,
                        key,
                        _("Renewed: now expires on {value}.", value=_when(item.expires_at)),
                        click=item.link,
                    ):
                        closed += 1
                    row.expires_at, row.stage, row.updated_at = item.expires_at, stage, now
                    continue
                row.expires_at = item.expires_at
            if stage is not None and (row.stage is None or stage < row.stage):
                if item.quiet_until is not None and now < item.quiet_until:
                    row.stage, row.updated_at = stage, now  # er ging net al een melding over
                    continue
                title, body = message(item, stage, now)
                if await ntfy.problem(
                    settings,
                    key,
                    title,
                    body,
                    priority=priority_for(item, stage),
                    tags=("warning",) if stage == 0 else ("hourglass_flowing_sand",),
                    click=item.link,
                    renotify=True,
                ):
                    sent += 1
                row.stage = stage
            row.updated_at = now
        for key, row in rows.items():
            if key in items or kind_of_key(key) not in out.read:
                continue  # nog in de lijst, of de bron kon niet gelezen worden (dan niets besluiten)
            gone = _(GONE.get(kind_of_key(key) or "", _(GONE_DEFAULT)))
            if row.stage is not None and await ntfy.resolved(settings, key, gone):
                closed += 1
            await db.delete(row)
        await db.commit()
    return {"items": len(items), "sent": sent, "resolved": closed}


async def run_scheduler(settings: Settings, authentik_factory: AuthentikFactory | None = None) -> None:
    await asyncio.sleep(90)  # laat de app eerst opstarten (en ntfy zijn eerste ronde)
    last = float("-inf")
    while True:
        try:
            if not await plugins.skip_round(PLUGIN, settings) and time.monotonic() - last >= ROUND_EVERY:
                last = time.monotonic()
                async with job_runs.track("verloop"):
                    await reminder_round(settings, authentik_factory=authentik_factory)
        except Exception as exc:  # noqa: BLE001
            log.warning("Expiry round failed: %s", type(exc).__name__)
        await asyncio.sleep(300)


def start_scheduler(settings: Settings, authentik_factory: AuthentikFactory | None = None) -> asyncio.Task:
    return asyncio.create_task(run_scheduler(settings, authentik_factory), name="verloop")


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
