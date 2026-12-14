"""Integratie-instellingen in VaultX zelf (Instellingen > Integraties).

Een beheerder zet hier de Authentik-API (URL en token), ntfy en HIBP, zonder env-bestand of
ClusterForge. De waarden staan versleuteld (AES-GCM met VAULTX_SECRET_KEY) in de tabel
``integration_settings`` en winnen van de env-variabele met dezelfde naam; zonder rij geldt de
env-variabele (fallback). Elke node leest de tabel opnieuw na VAULTX_INTEGRATION_REFRESH_SECONDS,
en de node die opslaat meteen.

Technisch: de waarden komen als attributen op het Settings-object, zodat alle bestaande code
(``settings.authentik_api_token`` enz.) ze zonder wijziging gebruikt.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, env_names
from app.core.errors import InvalidOperationError
from app.core.security import open_secret, seal_secret
from app.models import IntegrationSetting
from app.services.audit import AuditService
from app.services.principal import Actor

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FieldDef:
    key: str
    group: str
    label: str
    kind: str  # url | secret | bool | text | choice
    help: str = ""
    # kind "choice": toegelaten waarden (int) met hun label
    options: tuple[tuple[int, str], ...] = ()
    # kind "text": toegelaten tekens (regex), en de waarde als het veld leeg is
    pattern: str | None = None
    placeholder: str = ""


GROUPS: dict[str, str] = {
    "authentik": "Authentik-API",
    "login": "Inloggen via Authentik",
    "ntfy": "Meldingen (ntfy)",
    "hibp": "Have I Been Pwned",
    "push": "Pushmeldingen op gsm (Bitwarden-relay)",
    "media": "Sync met media",
    "over": "Over & updates",
    "taal": "Taal",
}

FIELDS: tuple[FieldDef, ...] = (
    FieldDef(
        "authentik_api_url",
        "authentik",
        "URL van Authentik",
        "url",
        "Bv. https://authentik.example.com. Leeg = scheme en host van de OIDC-issuer.",
    ),
    FieldDef(
        "authentik_api_token",
        "authentik",
        "API-token",
        "secret",
        "Token van een serviceaccount (Directory > Tokens and App passwords, intent API). "
        "Nodig voor de SSO-migratie, Beschermen met Authentik en de LDAP-outpost.",
    ),
    FieldDef(
        "authentik_public_url",
        "authentik",
        "Publieke URL",
        "url",
        "Zoals browsers en apps Authentik bereiken. Leeg = zoals de URL hierboven.",
    ),
    FieldDef("authentik_verify_tls", "authentik", "TLS-certificaat controleren", "bool"),
    FieldDef(
        "oidc_new_accounts",
        "login",
        "Nieuwe accounts via Authentik toestaan",
        "bool",
        "Uit (aanbevolen): een onbekend Authentik-account kan enkel koppelen aan een bestaand account; "
        "nieuwe accounts maakt een beheerder aan. Aan: het keuzescherm biedt ook 'Nieuw VaultX-account'.",
    ),
    FieldDef(
        "ntfy_url",
        "ntfy",
        "Server",
        "url",
        "Bv. http://ntfy.lan of https://ntfy.example.com (ClusterForge zet NTFY_URL). Leeg = melden "
        "staat uit. Een volledige topic-URL "
        "zoals https://ntfy.sh/mijn-geheim-topic kan ook (dan zonder topic hieronder).",
        placeholder="https://ntfy.example.com",
    ),
    FieldDef(
        "ntfy_token",
        "ntfy",
        "Access token",
        "secret",
        "Schrijf-token van het app-account (app-vaultx). Zonder token staat melden uit.",
    ),
    FieldDef(
        "ntfy_topic",
        "ntfy",
        "Topic",
        "text",
        "Leeg = vaultx. Het token mag enkel schrijven op vaultx en vaultx-*.",
        pattern=r"^[A-Za-z0-9_-]{1,64}$",
        placeholder="vaultx",
    ),
    FieldDef(
        "ntfy_min_priority",
        "ntfy",
        "Minimale prioriteit",
        "choice",
        "Meldingen met een lagere prioriteit gaan niet weg. Vaste tabel voor alle apps: 5 dienst plat of "
        "dataverlies, 4 degraded of back-up mislukt, 3 waarschuwing, 2 info, 1 gelukt/ruis.",
        options=(
            (1, "1 gelukt/ruis"),
            (2, "2 info"),
            (3, "3 waarschuwing"),
            (4, "4 degraded/back-up mislukt"),
            (5, "5 dienst plat/dataverlies"),
        ),
    ),
    FieldDef(
        "ntfy_exports",
        "ntfy",
        "Melding bij een volledige export",
        "bool",
        "Aan (aanbevolen): prioriteit 3 als iemand de hele Configs-kluis, alle notities of een noodkit "
        "exporteert, zonder naam of inhoud. Was jij het niet, dan gebruikt iemand anders je sessie.",
    ),
    FieldDef(
        "ntfy_infra",
        "ntfy",
        "Ook infra melden (zonder ClusterForge)",
        "bool",
        "Uit (aanbevolen): dienst plat, back-ups, certificaten van hosts en de LDAP-outpost meldt "
        "ClusterForge. Enkel aanzetten als VaultX zonder ClusterForge draait.",
    ),
    FieldDef(
        "hibp_enabled",
        "hibp",
        "Gelekte wachtwoorden opzoeken",
        "bool",
        "Wachtwoordgezondheid vraagt api.pwnedpasswords.com (enkel 5 tekens van de hash).",
    ),
    FieldDef(
        "push_region",
        "push",
        "Regio",
        "choice",
        "De Data Region die je op bitwarden.com/host koos: bitwarden.com (VS) of bitwarden.eu (EU).",
        options=((1, "VS (bitwarden.com)"), (2, "EU (bitwarden.eu)")),
    ),
    FieldDef(
        "push_installation_id",
        "push",
        "Installatie-id",
        "text",
        "Gratis aan te vragen op bitwarden.com/host, met een e-mailadres van jou.",
        pattern=r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$",
        placeholder="00000000-0000-0000-0000-000000000000",
    ),
    FieldDef(
        "push_installation_key",
        "push",
        "Installatiesleutel",
        "secret",
        "Hoort bij die installatie-id. Zonder id en sleutel gaat er niets naar Bitwarden.",
    ),
    FieldDef(
        "media_sync_url",
        "media",
        "URL van media",
        "url",
        "Bv. https://media.example.com. VaultX zet daar af en toe een versleutelde, alleen-lezen "
        "snapshot van je kluizen en notities (docs/media-sync.md).",
    ),
    FieldDef("media_sync_token", "media", "Token van media", "secret", "Aangemaakt in media voor VaultX."),
    FieldDef(
        "media_sync_passphrase",
        "media",
        "Wachtzin voor de snapshot",
        "secret",
        "Versleutelt de hele snapshot (bovenop de kluisversleuteling). Bewaar ze ook buiten VaultX "
        "(bv. in je noodkit): zonder kan niemand de snapshot openen, ook jij niet.",
    ),
    FieldDef(
        "default_locale",
        "taal",
        "Standaardtaal",
        "text",
        "Taal van de webinterface voor wie zelf niets koos (elke gebruiker kiest zelf onder zijn naam). "
        "en = English, nl = Nederlands. Leeg = VAULTX_DEFAULT_LOCALE (standaard en).",
        pattern=r"^[a-z]{2}(-[A-Z]{2})?$",
        placeholder="en",
    ),
    FieldDef(
        "releases_url",
        "over",
        "Releases op GitHub",
        "url",
        "De repo waar de releases van VaultX staan, bv. https://github.com/<organisatie>/vaultx. "
        "Over & updates vraagt er enkel naar als een beheerder op Controleren klikt. Leeg = "
        "VAULTX_UPDATES_REPO.",
        placeholder="https://github.com/<organisatie>/vaultx",
    ),
    FieldDef(
        "docs_url",
        "over",
        "Documentatie",
        "url",
        "Link naar de documentatie (bv. de GitHub Pages-site). Leeg = de map docs/ van de repo hierboven.",
    ),
    FieldDef(
        "sponsor_url",
        "over",
        "GitHub Sponsors",
        "url",
        "Knop *Sponsor on GitHub* onderaan Over & updates, zonder pop-ups. Leeg = VAULTX_SPONSOR_URL "
        "(standaard de sponsorpagina van het project).",
    ),
    FieldDef(
        "coffee_url",
        "over",
        "Buy me a coffee",
        "url",
        "Knop *Buy me a coffee* onderaan Over & updates, zonder pop-ups. Leeg = VAULTX_COFFEE_URL "
        "(standaard de pagina van het project).",
    ),
)
BY_KEY = {f.key: f for f in FIELDS}

# Waarde van elk attribuut vóór VaultX er een databasewaarde op zette (de env-variabele of de
# standaard), en welke sleutels nu uit de database komen.
_env_values: dict[str, Any] = {}
_applied: set[str] = set()
_loaded_at: float = 0.0
# Bewaard in VaultX, maar niet te ontsleutelen met deze VAULTX_SECRET_KEY (backlog 221): dan geldt de
# env-variabele, en de pagina Integraties zegt dat de waarde opnieuw ingevuld moet worden.
_unreadable: set[str] = set()


def _context(key: str) -> str:
    return f"integration:{key}"


def env_value(settings: Settings, key: str) -> Any:
    return _env_values[key] if key in _applied else getattr(settings, key)


def _apply(settings: Settings, values: dict[str, Any]) -> None:
    for key in list(_applied - values.keys()):
        setattr(settings, key, _env_values.pop(key))
        _applied.discard(key)
    for key, value in values.items():
        if key not in _applied:
            _env_values[key] = getattr(settings, key)
            _applied.add(key)
        setattr(settings, key, value)


def _decode(fd: FieldDef, raw: Any) -> Any:
    if fd.kind == "secret":
        return SecretStr(raw) if raw else None
    if fd.kind == "bool":
        return bool(raw)
    if fd.kind == "choice":
        return int(raw)
    return raw or None


async def load(db: AsyncSession, settings: Settings) -> None:
    """De databasewaarden op het Settings-object zetten (en verwijderde terugzetten)."""
    global _loaded_at
    rows = (await db.execute(select(IntegrationSetting))).scalars().all()
    master = settings.secret_key.get_secret_value()
    values: dict[str, Any] = {}
    unreadable: set[str] = set()
    for row in rows:
        fd = BY_KEY.get(row.key)
        if fd is None:
            continue
        try:
            raw = json.loads(open_secret(master, row.value_ciphertext, _context(row.key)))
        except Exception:  # noqa: BLE001 - SealedSecretError: andere VAULTX_SECRET_KEY
            log.warning("Integratie-instelling %s niet te ontsleutelen (andere VAULTX_SECRET_KEY?)", row.key)
            unreadable.add(row.key)
            continue
        values[row.key] = _decode(fd, raw)
    _apply(settings, values)
    _unreadable.clear()
    _unreadable.update(unreadable)
    _loaded_at = time.monotonic()


def due(settings: Settings) -> bool:
    return time.monotonic() - _loaded_at >= settings.integration_refresh_seconds


def _clean(fd: FieldDef, value: Any) -> Any:
    if fd.kind == "bool":
        if not isinstance(value, bool):
            raise InvalidOperationError(f"{fd.label}: aan of uit")
        return value
    if fd.kind == "choice":
        allowed = [v for v, _ in fd.options]
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        if isinstance(value, bool) or value not in allowed:
            raise InvalidOperationError(f"{fd.label}: kies uit {', '.join(map(str, allowed))}")
        return value
    if not isinstance(value, str):
        raise InvalidOperationError(f"{fd.label}: tekst verwacht")
    value = value.strip()
    if fd.kind == "text" and value and fd.pattern and not re.match(fd.pattern, value):
        if fd.key == "default_locale":
            raise InvalidOperationError(f"{fd.label}: een taalcode zoals en of nl")
        if fd.key == "push_installation_id":
            raise InvalidOperationError(f"{fd.label}: een id zoals 00000000-0000-0000-0000-000000000000")
        raise InvalidOperationError(f"{fd.label}: enkel letters, cijfers, - en _")
    if fd.kind == "url":
        value = value.rstrip("/")
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise InvalidOperationError(f"{fd.label}: geef een adres dat met http:// of https:// begint")
    if not value:
        raise InvalidOperationError(f"{fd.label}: leeg; gebruik 'wissen' om de env-variabele te gebruiken")
    if len(value) > 4096:
        raise InvalidOperationError(f"{fd.label}: te lang")
    return value


class IntegrationService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    async def overview(self) -> list[dict[str, Any]]:
        from app import plugins

        await load(self.db, self.settings)
        rows = {r.key: r for r in (await self.db.execute(select(IntegrationSetting))).scalars().all()}
        # Een groep van een plugin die uit staat, verdwijnt van de pagina (de waarden blijven bewaard).
        owner = {g: p.key for p in plugins.PLUGINS for g in p.integration_groups}
        groups: list[dict[str, Any]] = []
        for gid, label in GROUPS.items():
            if gid in owner and not plugins.is_enabled(owner[gid], self.settings):
                continue
            fields = []
            for fd in (f for f in FIELDS if f.group == gid):
                row = rows.get(fd.key)
                env = env_value(self.settings, fd.key)
                env_set = bool(env.get_secret_value() if isinstance(env, SecretStr) else env)
                current = getattr(self.settings, fd.key)
                names = env_names(fd.key)
                item: dict[str, Any] = {
                    "key": fd.key,
                    "label": fd.label,
                    "kind": fd.kind,
                    "help": fd.help,
                    "env_name": " of ".join(names),
                    "source": ("onleesbaar" if fd.key in _unreadable else "vaultx")
                    if row
                    else ("env" if env_set or fd.kind in ("bool", "choice") else "leeg"),
                    "updated_at": row.updated_at.isoformat() if row else None,
                    "placeholder": fd.placeholder,
                }
                if fd.options:
                    item["options"] = [{"value": v, "label": lbl} for v, lbl in fd.options]
                if fd.kind == "secret":
                    # Een geheim komt nooit terug, enkel of het gezet is (en de laatste 4 tekens).
                    secret = current.get_secret_value() if current else ""
                    item["is_set"] = bool(secret)
                    item["hint"] = f"…{secret[-4:]}" if len(secret) >= 12 else None
                else:
                    item["value"] = current
                fields.append(item)
            groups.append({"id": gid, "label": label, "fields": fields})
        return groups

    async def update(
        self, actor: Actor, user_id: UUID | None, values: dict[str, Any], clear: list[str]
    ) -> list[str]:
        master = self.settings.secret_key.get_secret_value()
        changed: list[str] = []
        for key in clear:
            if key not in BY_KEY:
                raise InvalidOperationError(f"Onbekende instelling: {key}")
            row = await self.db.get(IntegrationSetting, key)
            if row is not None:
                await self.db.delete(row)
                changed.append(key)
        for key, value in values.items():
            fd = BY_KEY.get(key)
            if fd is None:
                raise InvalidOperationError(f"Onbekende instelling: {key}")
            if key in clear:
                continue
            sealed = seal_secret(master, json.dumps(_clean(fd, value)), _context(key))
            row = await self.db.get(IntegrationSetting, key)
            if row is None:
                row = IntegrationSetting(key=key, value_ciphertext=sealed)
                self.db.add(row)
            row.value_ciphertext = sealed
            row.updated_at = datetime.now(UTC)
            row.updated_by_user_id = user_id
            changed.append(key)
        if changed:
            # Nooit de waarden zelf in de auditlog, enkel welke instellingen wijzigden.
            await AuditService(self.db).record(
                "integration.updated",
                actor,
                target_type="integration",
                target_id=",".join(sorted({BY_KEY[k].group for k in changed})),
                details={"keys": sorted(changed), "cleared": sorted(k for k in clear if k in changed)},
            )
        await self.db.commit()
        await load(self.db, self.settings)
        return changed


_lock: Any = None


async def refresh(settings: Settings) -> None:
    """Opnieuw laden als het tijd is; een fout (bv. de tabel bestaat nog niet tijdens een update)
    houdt geen request tegen."""
    global _lock, _loaded_at
    import asyncio

    from app.core.db import get_sessionmaker

    if not due(settings):
        return
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        if not due(settings):
            return
        try:
            async with get_sessionmaker()() as db:
                await load(db, settings)
        except Exception as exc:  # noqa: BLE001
            log.warning("Integratie-instellingen niet geladen: %s", type(exc).__name__)
            _loaded_at = time.monotonic()


class IntegrationRefreshMiddleware:
    """Leest de integratie-instellingen opnieuw uit de database (hoogstens elke
    VAULTX_INTEGRATION_REFRESH_SECONDS), zodat een wijziging op één node ook op de andere geldt."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            from app import plugins
            from app.core.config import get_settings

            settings = get_settings()
            await refresh(settings)
            await plugins.refresh(settings)
        await self.app(scope, receive, send)
