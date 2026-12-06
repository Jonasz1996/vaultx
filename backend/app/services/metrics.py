"""Metrics in Prometheus-tekstformaat voor bewaking (ClusterForge, Prometheus, Uptime Kuma).

Enkel tellingen en toestanden, nooit inhoud, namen van kluisitems of e-mailadressen. Verzoeken
worden per node geteld (in het geheugen van dit proces); de rest komt uit de gedeelde database,
dus elke node geeft daar dezelfde cijfers.
"""

from __future__ import annotations

import socket
import time
from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import __version__
from app.models import (
    LdapSetup,
    NpmConnection,
    Organization,
    User,
    UserSession,
    VaultAccount,
    VaultAttachment,
    VaultCipher,
    VaultOrg,
)
from app.services.doctor import migration_state

# Paden met een eigen duurmeting: de dure of drukke verzoeken van de Bitwarden-apps.
TIMED = {"/api/sync": "sync", "/identity/connect/token": "login"}


class RequestStats:
    """Verzoeken van deze node sinds de start, per statusklasse, plus duur van sync en login."""

    def __init__(self) -> None:
        self.started = time.time()
        self.by_status: Counter[str] = Counter()
        self.duration_sum: Counter[str] = Counter()
        self.duration_count: Counter[str] = Counter()

    def observe(self, path: str, status: int, seconds: float) -> None:
        self.by_status[f"{status // 100}xx"] += 1
        name = TIMED.get(path)
        if name:
            self.duration_sum[name] += seconds
            self.duration_count[name] += 1


REQUESTS = RequestStats()


class MetricsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status = {"code": 500}

        async def capture(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            REQUESTS.observe(scope.get("path", ""), status["code"], time.perf_counter() - start)


def _label(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class _Out:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.seen: set[str] = set()

    def metric(self, name: str, kind: str, help_: str, value: float, **labels: object) -> None:
        if name not in self.seen:
            self.seen.add(name)
            self.lines.append(f"# HELP {name} {help_}")
            self.lines.append(f"# TYPE {name} {kind}")
        lbl = ",".join(f'{k}="{_label(v)}"' for k, v in labels.items())
        self.lines.append(f"{name}{{{lbl}}} {value:g}" if lbl else f"{name} {value:g}")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def _ts(value: datetime | None) -> float:
    return value.timestamp() if value else 0


async def render(db: AsyncSession) -> str:
    out = _Out()
    out.metric("vaultx_info", "gauge", "Versie en node", 1, version=__version__, node=socket.gethostname())
    out.metric("vaultx_process_start_time_seconds", "gauge", "Start van dit proces", REQUESTS.started)

    current = {r[0] for r in (await db.execute(text("SELECT version_num FROM alembic_version"))).all()}
    state = migration_state(current)
    out.metric(
        "vaultx_migrations_ok", "gauge", "1 als het schema op de migratie van deze code staat", state == "ok"
    )

    now = datetime.now(UTC)
    users = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(User.is_active.is_(True)),
                func.count().filter(User.locked_until.is_not(None) & (User.locked_until > now)),
            ).select_from(User)
        )
    ).one()
    for state_, n in (("total", users[0]), ("active", users[1]), ("locked", users[2])):
        out.metric("vaultx_users", "gauge", "Gebruikers", n, state=state_)
    sessions = await db.scalar(
        select(func.count())
        .select_from(UserSession)
        .where(UserSession.revoked_at.is_(None), UserSession.expires_at > now)
    )
    out.metric("vaultx_sessions_active", "gauge", "Actieve websessies", sessions or 0)
    out.metric(
        "vaultx_vault_accounts",
        "gauge",
        "Geactiveerde kluizen",
        await db.scalar(select(func.count()).select_from(VaultAccount)) or 0,
    )
    items = (
        await db.execute(
            select(
                func.count().filter(VaultCipher.user_id.is_not(None)),
                func.count().filter(VaultCipher.organization_id.is_not(None)),
            ).where(VaultCipher.deleted_at.is_(None))
        )
    ).one()
    out.metric("vaultx_vault_items", "gauge", "Kluisitems buiten de prullenbak", items[0], owner="personal")
    out.metric("vaultx_vault_items", "gauge", "Kluisitems buiten de prullenbak", items[1], owner="shared")
    att = await db.scalar(select(func.coalesce(func.sum(VaultAttachment.size), 0)))
    out.metric("vaultx_vault_attachment_bytes", "gauge", "Opslag van bijlagen", int(att or 0))
    out.metric(
        "vaultx_shared_vaults",
        "gauge",
        "Aangezette gedeelde kluizen",
        await db.scalar(select(func.count()).select_from(VaultOrg)) or 0,
    )

    from app.core.config import get_settings
    from app.services import media_sync

    media = await media_sync.health(db, get_settings())
    if media["enabled"] and media["configured"]:
        out.metric(
            "vaultx_media_sync_ok",
            "gauge",
            "1 als de laatste snapshot naar media lukte (-1: nog geen poging)",
            -1 if media["last_ok"] is None else int(media["last_ok"]),
        )
        out.metric(
            "vaultx_media_sync_last_success_timestamp_seconds",
            "gauge",
            "Laatste gelukte snapshot naar media",
            _ts(media["last_success_at"]),
        )
        if media["size_bytes"] is not None:
            out.metric(
                "vaultx_media_sync_last_size_bytes",
                "gauge",
                "Grootte van de laatste gelukte snapshot naar media",
                media["size_bytes"],
            )
        out.metric(
            "vaultx_media_sync_verify_ok",
            "gauge",
            "1 als de laatste controle van de snapshot (media-verify) lukte (-1: nog nooit)",
            -1 if media["last_verify_ok"] is None else int(media["last_verify_ok"]),
        )
        out.metric(
            "vaultx_media_sync_last_verify_timestamp_seconds",
            "gauge",
            "Laatste controle van de snapshot op media",
            _ts(media["last_verify_at"]),
        )

    for cn in (await db.scalars(select(NpmConnection).order_by(NpmConnection.name))).all():
        labels = {"connection": cn.name}
        out.metric(
            "vaultx_npm_sync_ok",
            "gauge",
            "1 als de laatste NPM-sync lukte",
            cn.last_sync_status == "ok",
            **labels,
        )
        out.metric(
            "vaultx_npm_sync_last_timestamp_seconds",
            "gauge",
            "Laatste NPM-sync",
            _ts(cn.last_sync_at),
            **labels,
        )

    rows = (
        await db.execute(
            select(Organization.slug, LdapSetup).join(
                Organization, Organization.id == LdapSetup.organization_id
            )
        )
    ).all()
    for slug, setup in rows:
        ok = -1 if setup.last_check_ok is None else int(setup.last_check_ok)
        out.metric(
            "vaultx_ldap_outpost_ok",
            "gauge",
            "1 als de laatste controle van de LDAP-outpost lukte, 0 bij een fout, -1 nog niet gecontroleerd",
            ok,
            organization=slug,
        )
        out.metric(
            "vaultx_ldap_outpost_last_check_timestamp_seconds",
            "gauge",
            "Laatste controle van de LDAP-outpost",
            _ts(setup.last_check_at),
            organization=slug,
        )

    for klass in ("2xx", "3xx", "4xx", "5xx"):
        out.metric(
            "vaultx_http_requests_total",
            "counter",
            "Verzoeken op deze node",
            REQUESTS.by_status[klass],
            status=klass,
        )
    for name in sorted(set(TIMED.values())):
        out.metric(
            "vaultx_request_duration_seconds_sum",
            "counter",
            "Totale duur",
            REQUESTS.duration_sum[name],
            endpoint=name,
        )
        out.metric(
            "vaultx_request_duration_seconds_count",
            "counter",
            "Aantal gemeten verzoeken",
            REQUESTS.duration_count[name],
            endpoint=name,
        )
    return out.text()
