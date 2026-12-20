"""Export van de config van NPM en Authentik naar JSON (N1).

Elke nacht (vanaf VAULTX_CONFIG_EXPORT_HOUR, lokale tijd van de server) leest VaultX van elke
actieve NPM-koppeling de proxy hosts (met Advanced-config), redirection hosts, 404-hosts, streams,
access lists en de certificaatlijst, en uit Authentik de applicaties, providers (OAuth2, proxy,
LDAP), outposts, groepen en bindings. Het resultaat staat in `config_exports`, dus de nachtelijke
databasedump neemt het mee.

Geheimen gaan er nooit in: private keys, client secrets, wachtwoorden, tokens en
DNS-credentials worden weggelaten (zie `scrub`). Wie de config terugzet, vult die opnieuw in.

Met meerdere nodes neemt een advisory lock de beslissing: enkel de node die de lock heeft en geen
export van vandaag vindt, maakt er een.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.i18n import _
from app.core.security import open_secret
from app.models import ConfigExport
from app.repositories import NpmConnectionRepository
from app.services import job_runs
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.npm import ClientFactory, default_client_factory
from app.services.npm_client import NPMClient, NPMError

log = logging.getLogger(__name__)

AuthentikFactory = Callable[[], AuthentikClient]
LOCK_KEY = 7_302_411  # pg_advisory_xact_lock voor de nachtelijke export
FORMAT = "vaultx-config-export/1"

NPM_LISTS: dict[str, tuple[str, str | None]] = {
    "proxy_hosts": ("proxy-hosts", None),
    "redirection_hosts": ("redirection-hosts", None),
    "dead_hosts": ("dead-hosts", None),
    "streams": ("streams", None),
    "access_lists": ("access-lists", "items,clients"),
}
AUTHENTIK_LISTS: dict[str, tuple[str, dict[str, str] | None]] = {
    "applications": ("/core/applications/", None),
    "providers_oauth2": ("/providers/oauth2/", None),
    "providers_proxy": ("/providers/proxy/", None),
    "providers_ldap": ("/providers/ldap/", None),
    "outposts": ("/outposts/instances/", None),
    "groups": ("/core/groups/", {"include_users": "false"}),
    "bindings": ("/policies/bindings/", None),
}

# Velden die nooit in een export horen (op elk niveau, hoofdletterongevoelig).
SECRET_FIELDS = {
    "client_secret",
    "password",
    "secret",
    "token",
    "key",
    "private_key",
    "certificate_key",
    "dns_provider_credentials",
}
SECRET_SUFFIXES = ("_secret", "_password", "_token", "_private_key")


def scrub(value: Any) -> Any:
    """Kopie zonder geheimen: velden met een geheime naam verdwijnen, op elke diepte."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            name = str(k).lower()
            if name in SECRET_FIELDS or name.endswith(SECRET_SUFFIXES):
                continue
            out[k] = scrub(v)
        return out
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


class ConfigExportService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        npm_factory: ClientFactory | None = None,
        authentik_factory: AuthentikFactory | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.npm_factory = npm_factory or default_client_factory(settings)
        self.authentik_factory = authentik_factory or self._default_authentik

    def _default_authentik(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    # ------------------------------------------------------------ verzamelen

    async def _npm(self, errors: list[str]) -> tuple[list[dict[str, Any]], dict[str, int]]:
        out: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        conns = await NpmConnectionRepository(self.db).list_enabled()
        info = [(c, c.name, c.base_url, c.identity, c.secret_ciphertext, c.organization_id) for c in conns]
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        for conn, name, base_url, identity, ciphertext, org_id in info:
            entry: dict[str, Any] = {
                "connection_id": str(conn.id),
                "organization_id": str(org_id),
                "name": name,
                "base_url": base_url,
            }
            try:
                secret = open_secret(
                    self.settings.secret_key.get_secret_value(), ciphertext, f"npm:{conn.id}"
                )
            except Exception:  # noqa: BLE001 - InvalidTag, ValueError
                errors.append(_("NPM {name}: the stored password can't be decrypted", name=name))
                out.append(entry)
                continue
            client: NPMClient = self.npm_factory(conn)
            try:
                await client.login(identity, secret)
                entry["version"] = await client.version()
                for key, (path, expand) in NPM_LISTS.items():
                    try:
                        entry[key] = scrub(await client.list_objects(path, expand=expand))
                        counts[key] = counts.get(key, 0) + len(entry[key])
                    except NPMError as exc:
                        errors.append(f"NPM {name}, {key}: {exc}")
                try:
                    entry["certificates"] = scrub(await client.certificates())
                    counts["certificates"] = counts.get("certificates", 0) + len(entry["certificates"])
                except NPMError as exc:
                    errors.append(f"NPM {name}, certificates: {exc}")
            except NPMError as exc:
                errors.append(f"NPM {name}: {exc}")
            except Exception as exc:  # noqa: BLE001 - netwerkfouten
                errors.append(f"NPM {name}: {type(exc).__name__}: {exc}")
            finally:
                await client.aclose()
            out.append(entry)
        return out, counts

    async def _authentik(self, errors: list[str]) -> tuple[dict[str, Any] | None, dict[str, int]]:
        if not self.settings.authentik_api_enabled:
            return None, {}
        out: dict[str, Any] = {"url": self.settings.authentik_public_base}
        counts: dict[str, int] = {}
        try:
            async with self.authentik_factory() as client:
                out["version"] = await client.version()
                for key, (path, params) in AUTHENTIK_LISTS.items():
                    try:
                        out[key] = scrub(await client.list_all(path, params))
                        counts[key] = len(out[key])
                    except AuthentikError as exc:
                        errors.append(f"Authentik, {key}: {exc.message}")
        except AuthentikError as exc:
            errors.append(f"Authentik: {exc.message}")
        except Exception as exc:  # noqa: BLE001 - netwerkfouten
            errors.append(f"Authentik: {type(exc).__name__}: {exc}")
        return out, counts

    async def _plugins(self) -> dict[str, Any]:
        from app import plugins

        await plugins.load(self.db)
        rows = plugins.overview(self.settings)
        return {
            "disabled": [r["key"] for r in rows if not r["enabled"]],
            "states": {
                r["key"]: {"enabled": r["enabled"], "switched_on": r["switched_on"], "source": r["source"]}
                for r in rows
            },
        }

    async def run(self, export_id: UUID) -> ConfigExport:
        """Vult een export (status running) en zet de status."""
        errors: list[str] = []
        npm, npm_counts = await self._npm(errors)
        authentik, ak_counts = await self._authentik(errors)
        row = await self.db.get(ConfigExport, export_id)
        if row is None:
            raise RuntimeError(_("export disappeared"))
        row.data = {
            "format": FORMAT,
            "created_at": row.created_at.isoformat(),
            "npm": npm,
            "authentik": authentik,
            # Welke plugins aan of uit staan (en waarom), zodat een herbouwde VaultX dezelfde krijgt.
            "vaultx": {"plugins": await self._plugins()},
        }
        row.summary = {
            "npm_connections": len(npm),
            "npm": npm_counts,
            "authentik": ak_counts,
        }
        row.errors = errors
        anything = bool(npm_counts or ak_counts)
        row.status = "ok" if not errors else ("partial" if anything else "failed")
        row.finished_at = datetime.now(UTC)
        await self.db.commit()
        await self._prune()
        return row

    async def create(self, trigger: str) -> ConfigExport:
        row = ConfigExport(trigger=trigger, status="running", summary={}, errors=[], data={})
        self.db.add(row)
        await self.db.commit()
        return await self.run(row.id)

    async def _prune(self) -> None:
        keep = (
            select(ConfigExport.id)
            .order_by(ConfigExport.created_at.desc())
            .limit(self.settings.config_export_keep)
            .scalar_subquery()
        )
        # Een export die na een uur nog op "running" staat, is blijven hangen (node herstart).
        stuck = datetime.now(UTC) - timedelta(hours=1)
        await self.db.execute(
            delete(ConfigExport).where(
                ConfigExport.id.not_in(keep),
                (ConfigExport.status != "running") | (ConfigExport.created_at < stuck),
            )
        )
        await self.db.commit()


# ---------------------------------------------------------------- nachtelijke taak


def _due(last: datetime | None, now_local: datetime, hour: int) -> bool:
    if now_local.hour < hour:
        return False
    return last is None or last.astimezone(now_local.tzinfo).date() < now_local.date()


async def claim_nightly(db: AsyncSession, settings: Settings, now: datetime | None = None) -> UUID | None:
    """Maakt de export van vandaag aan als hij er nog niet is; None als het niet hoeft."""
    now_local = (now or datetime.now(UTC)).astimezone()
    async with db.begin():
        await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})
        last = await db.scalar(
            select(func.max(ConfigExport.created_at)).where(ConfigExport.trigger == "nightly")
        )
        if not _due(last, now_local, settings.config_export_hour):
            return None
        row = ConfigExport(trigger="nightly", status="running", summary={}, errors=[], data={})
        db.add(row)
        await db.flush()
        export_id = row.id
    return export_id


async def nightly_round(
    settings: Settings,
    npm_factory: ClientFactory | None = None,
    authentik_factory: AuthentikFactory | None = None,
    now: datetime | None = None,
) -> ConfigExport | None:
    async with get_sessionmaker()() as db:
        export_id = await claim_nightly(db, settings, now)
        if export_id is None:
            return None
        row = await ConfigExportService(db, settings, npm_factory, authentik_factory).run(export_id)
        if row.errors:
            log.warning("Config-export %s: %s", row.status, "; ".join(row.errors)[:500])
        return row


async def run_exporter(settings: Settings) -> None:
    await asyncio.sleep(60)  # laat de app eerst opstarten
    while True:
        try:
            from app import plugins

            if not await plugins.skip_round("config-backup", settings):
                async with job_runs.track("config-export"):
                    await nightly_round(settings)
        except Exception:
            log.exception("Config export: round failed")
        await asyncio.sleep(15 * 60)


def start_exporter(settings: Settings) -> asyncio.Task | None:
    if not settings.config_export_enabled:
        return None
    return asyncio.create_task(run_exporter(settings), name="config-export")


async def stop_exporter(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
