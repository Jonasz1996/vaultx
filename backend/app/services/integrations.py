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
from app.core.i18n import N_, _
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
    "authentik": N_("Authentik API"),
    "login": N_("Logging in through Authentik"),
    "ntfy": N_("Notifications (ntfy)"),
    "hibp": N_("Have I Been Pwned"),
    "push": N_("Push notifications on phones (Bitwarden relay)"),
    "media": N_("Sync with media"),
    "over": N_("About & updates"),
    "taal": N_("Language"),
}

FIELDS: tuple[FieldDef, ...] = (
    FieldDef(
        "authentik_api_url",
        "authentik",
        N_("Authentik URL"),
        "url",
        N_("E.g. https://authentik.example.com. Empty = scheme and host of the OIDC issuer."),
    ),
    FieldDef(
        "authentik_api_token",
        "authentik",
        N_("API token"),
        "secret",
        N_(
            "Token of a service account (Directory > Tokens and App passwords, intent API). Needed for "
            "the SSO migration, Protect with Authentik and the LDAP outpost."
        ),
    ),
    FieldDef(
        "authentik_public_url",
        "authentik",
        N_("Public URL"),
        "url",
        N_("How browsers and apps reach Authentik. Empty = like the URL above."),
    ),
    FieldDef("authentik_verify_tls", "authentik", N_("Verify the TLS certificate"), "bool"),
    FieldDef(
        "oidc_new_accounts",
        "login",
        N_("Allow new accounts through Authentik"),
        "bool",
        N_(
            "Off (recommended): an unknown Authentik account can only link to an existing account; an "
            "administrator creates new accounts. On: the choice screen also offers 'New VaultX "
            "account'."
        ),
    ),
    FieldDef(
        "ntfy_url",
        "ntfy",
        N_("Server"),
        "url",
        N_(
            "E.g. http://ntfy.lan or https://ntfy.example.com (ClusterForge sets NTFY_URL). Empty = "
            "notifications are off. A full topic URL such as https://ntfy.sh/my-secret-topic works too "
            "(then without a topic below)."
        ),
        placeholder="https://ntfy.example.com",
    ),
    FieldDef(
        "ntfy_token",
        "ntfy",
        N_("Access token"),
        "secret",
        N_("Write token of the app account (app-vaultx). Without a token, notifications are off."),
    ),
    FieldDef(
        "ntfy_topic",
        "ntfy",
        N_("Topic"),
        "text",
        N_("Empty = vaultx. The token may only write to vaultx and vaultx-*."),
        pattern=r"^[A-Za-z0-9_-]{1,64}$",
        placeholder="vaultx",
    ),
    FieldDef(
        "ntfy_min_priority",
        "ntfy",
        N_("Minimum priority"),
        "choice",
        N_(
            "Notifications with a lower priority are not sent. Fixed table for all apps: 5 service "
            "down or data loss, 4 degraded or backup failed, 3 warning, 2 info, 1 success/noise."
        ),
        options=(
            (1, N_("1 success/noise")),
            (2, N_("2 info")),
            (3, N_("3 warning")),
            (4, N_("4 degraded/backup failed")),
            (5, N_("5 service down/data loss")),
        ),
    ),
    FieldDef(
        "ntfy_exports",
        "ntfy",
        N_("Notify on a full export"),
        "bool",
        N_(
            "On (recommended): priority 3 when someone exports the whole Configs vault, all notes or "
            "an emergency kit, without name or content. If it wasn't you, someone else is using your "
            "session."
        ),
    ),
    FieldDef(
        "ntfy_infra",
        "ntfy",
        N_("Also report infrastructure (without ClusterForge)"),
        "bool",
        N_(
            "Off (recommended): ClusterForge reports service down, backups, host certificates and the "
            "LDAP outpost. Only switch this on when VaultX runs without ClusterForge."
        ),
    ),
    FieldDef(
        "hibp_enabled",
        "hibp",
        N_("Look up leaked passwords"),
        "bool",
        N_("Password health asks api.pwnedpasswords.com (only 5 characters of the hash)."),
    ),
    FieldDef(
        "push_region",
        "push",
        N_("Region"),
        "choice",
        N_("The Data Region you chose on bitwarden.com/host: bitwarden.com (US) or bitwarden.eu (EU)."),
        options=((1, N_("US (bitwarden.com)")), (2, N_("EU (bitwarden.eu)"))),
    ),
    FieldDef(
        "push_installation_id",
        "push",
        N_("Installation id"),
        "text",
        N_("Free to request on bitwarden.com/host, with an e-mail address of yours."),
        pattern=r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$",
        placeholder="00000000-0000-0000-0000-000000000000",
    ),
    FieldDef(
        "push_installation_key",
        "push",
        N_("Installation key"),
        "secret",
        N_("Belongs to that installation id. Without id and key nothing goes to Bitwarden."),
    ),
    FieldDef(
        "media_sync_url",
        "media",
        N_("Media URL"),
        "url",
        N_(
            "E.g. https://media.example.com. Now and then VaultX puts an encrypted, read-only snapshot "
            "of your vaults and notes there (docs/media-sync.md)."
        ),
    ),
    FieldDef("media_sync_token", "media", N_("Media token"), "secret", N_("Created in media for VaultX.")),
    FieldDef(
        "media_sync_passphrase",
        "media",
        N_("Snapshot passphrase"),
        "secret",
        N_(
            "Encrypts the whole snapshot (on top of the vault encryption). Keep it outside VaultX as "
            "well (for example in your emergency kit): without it nobody can open the snapshot, not "
            "even you."
        ),
    ),
    FieldDef(
        "default_locale",
        "taal",
        N_("Default language"),
        "text",
        N_(
            "Language of the web interface for anyone who didn't choose one (every user chooses under "
            "their own name). en = English, nl = Nederlands. Empty = VAULTX_DEFAULT_LOCALE (default "
            "en)."
        ),
        pattern=r"^[a-z]{2}(-[A-Z]{2})?$",
        placeholder="en",
    ),
    FieldDef(
        "releases_url",
        "over",
        N_("Releases on GitHub"),
        "url",
        N_(
            "The repository with the VaultX releases, e.g. https://github.com/<organization>/vaultx. "
            "About & updates only asks it when an administrator clicks Check. Empty = "
            "VAULTX_UPDATES_REPO."
        ),
        placeholder="https://github.com/<organisatie>/vaultx",
    ),
    FieldDef(
        "docs_url",
        "over",
        N_("Documentation"),
        "url",
        N_(
            "Link to the documentation (e.g. the GitHub Pages site). Empty = the docs/ folder of the "
            "repository above."
        ),
    ),
    FieldDef(
        "sponsor_url",
        "over",
        N_("GitHub Sponsors"),
        "url",
        N_(
            "Button *Sponsor on GitHub* at the bottom of About & updates, without pop-ups. Empty = "
            "VAULTX_SPONSOR_URL (by default the project's sponsor page)."
        ),
    ),
    FieldDef(
        "coffee_url",
        "over",
        N_("Buy me a coffee"),
        "url",
        N_(
            "Button *Buy me a coffee* at the bottom of About & updates, without pop-ups. Empty = "
            "VAULTX_COFFEE_URL (by default the project's page)."
        ),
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
            log.warning("Integration setting %s can't be decrypted (different VAULTX_SECRET_KEY?)", row.key)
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
            raise InvalidOperationError(_("{label}: on or off", label=fd.label))
        return value
    if fd.kind == "choice":
        allowed = [v for v, _unused in fd.options]
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        if isinstance(value, bool) or value not in allowed:
            raise InvalidOperationError(
                _("{label}: choose from {value}", label=fd.label, value=", ".join(map(str, allowed)))
            )
        return value
    if not isinstance(value, str):
        raise InvalidOperationError(_("{label}: text expected", label=fd.label))
    value = value.strip()
    if fd.kind == "text" and value and fd.pattern and not re.match(fd.pattern, value):
        if fd.key == "default_locale":
            raise InvalidOperationError(_("{label}: a language code such as en or nl", label=fd.label))
        if fd.key == "push_installation_id":
            raise InvalidOperationError(
                _("{label}: an id like 00000000-0000-0000-0000-000000000000", label=fd.label)
            )
        raise InvalidOperationError(_("{label}: only letters, digits, - and _", label=fd.label))
    if fd.kind == "url":
        value = value.rstrip("/")
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise InvalidOperationError(
                _("{label}: give an address that starts with http:// or https://", label=fd.label)
            )
    if not value:
        raise InvalidOperationError(_("{label}: empty; use 'clear' to use the env variable", label=fd.label))
    if len(value) > 4096:
        raise InvalidOperationError(_("{label}: too long", label=fd.label))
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
                raise InvalidOperationError(_("Unknown setting: {key}", key=key))
            row = await self.db.get(IntegrationSetting, key)
            if row is not None:
                await self.db.delete(row)
                changed.append(key)
        for key, value in values.items():
            fd = BY_KEY.get(key)
            if fd is None:
                raise InvalidOperationError(_("Unknown setting: {key}", key=key))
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
            log.warning("Integration settings not loaded: %s", type(exc).__name__)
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
