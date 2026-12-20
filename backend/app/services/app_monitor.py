"""Bewaking van de apps achter NPM (F5): bereikbaarheid en Authentik-bescherming per proxy host.

Elke VAULTX_APP_CHECK_INTERVAL_MINUTES vraagt VaultX elke actieve proxy host op via NPM, zoals een
bezoeker zonder sessie (zie npm_probe.py). Het oordeel:

- `down`: geen antwoord (time-out, verbinding geweigerd);
- `maintenance`: 503 met Retry-After, een onderhoudspagina (backlog 259): geen alarm;
- `error`: een andere 5xx (nginx bereikt de app of de outpost niet);
- `unprotected`: VaultX zette Authentik voor deze host, maar een bezoeker zonder sessie wordt niet
  naar Authentik doorgestuurd (de bescherming werkt niet);
- `ok`: al de rest.

Een `down` of `error` komt pas op het dashboard na twee mislukte controles op rij (geen alarm bij
een herstart); `unprotected` meteen. Een wissel (werkt -> stuk -> werkt) staat in de auditlog als
`app.health`.

Daarnaast, zonder netwerk: een host met een Authentik-bescherming van VaultX waarvan de NPM-sync
zegt dat er geen forward-auth meer op staat, is "gedrift" (iemand paste de host buiten VaultX aan).
Dat toont het dashboard ook (zie audit_query.py).

Met meerdere nodes claimt een node elke host eerst met een atomaire UPDATE op check_at.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.i18n import _
from app.models import AuthentikProtection, DiscoveredHost, NpmChange, NpmChangeStatus, NpmConnection
from app.services import job_runs
from app.services.audit import AuditService
from app.services.npm_probe import Prober, ProbeResult, ProbeTarget, make_prober
from app.services.principal import Actor

log = logging.getLogger(__name__)
ALERT_AFTER = 2  # mislukte controles op rij voor down/error op het dashboard komt
OK_KINDS = {"ok", "maintenance"}  # geen alarm: een onderhoudspagina staat er met opzet


async def vaultx_protected(db: AsyncSession, hosts: list[DiscoveredHost]) -> set:
    """Ids van de hosts waar VaultX Authentik voor zette en het sindsdien niet weghaalde.

    Twee bronnen: een Authentik-bescherming uit fase 4 (eigen provider), of de laatste geslaagde
    protect/unprotect van de host in het NPM-journaal (ook SSO-migratie via forward-auth).
    """
    if not hosts:
        return set()
    pairs = {(h.connection_id, h.npm_id): h.id for h in hosts}
    conns = {c for c, _unused in pairs}
    out: set = set()
    for c, n in (
        await db.execute(
            select(AuthentikProtection.connection_id, AuthentikProtection.npm_id).where(
                AuthentikProtection.connection_id.in_(conns)
            )
        )
    ).all():
        if (c, n) in pairs:
            out.add(pairs[(c, n)])
    last: dict[tuple, str] = {}
    for c, n, action in (
        await db.execute(
            select(NpmChange.connection_id, NpmChange.npm_id, NpmChange.action)
            .where(
                NpmChange.connection_id.in_(conns),
                NpmChange.object_type == "proxy_host",
                NpmChange.status == NpmChangeStatus.applied.value,
                NpmChange.action.in_(("protect", "unprotect")),
            )
            .order_by(NpmChange.created_at)
        )
    ).all():
        last[(c, n)] = action
    out |= {pairs[k] for k, action in last.items() if action == "protect" and k in pairs}
    return out


def target_for(conn: NpmConnection, host: DiscoveredHost) -> ProbeTarget | None:
    domain = next((d for d in host.domain_names or [] if "*" not in d), None)
    if not domain:
        return None
    address = conn.probe_host or urlsplit(conn.base_url).hostname or ""
    return ProbeTarget(
        scheme="https" if host.ssl else "http",
        address=address,
        port=conn.probe_https_port if host.ssl else conn.probe_http_port,
        domain=domain,
    )


def judge(result: ProbeResult, protected: bool) -> tuple[str, str]:
    """(soort, uitleg) voor één controle."""
    if result.error:
        return "down", _("not reachable ({error})", error=result.error)
    if result.maintenance_page:
        return "maintenance", _(
            "maintenance page (503, Retry-After {retry_after})", retry_after=result.retry_after
        )
    if result.server_error:
        return "error", _(
            "returns {status}: nginx doesn't reach the app or the Authentik outpost", status=result.status
        )
    if protected and not result.authentik_redirect:
        return (
            "unprotected",
            _(
                "Authentik protection doesn't work: a visitor without a session gets {value}",
                value=result.summary(),
            ),
        )
    return "ok", result.summary()


async def _check_one(host_id, cutoff: datetime, prober: Prober) -> bool:
    async with get_sessionmaker()() as db:
        claimed = await db.execute(
            update(DiscoveredHost)
            .where(
                DiscoveredHost.id == host_id,
                or_(DiscoveredHost.check_at.is_(None), DiscoveredHost.check_at < cutoff),
            )
            .values(check_at=datetime.now(UTC))
            .returning(DiscoveredHost.id)
        )
        if claimed.scalar_one_or_none() is None:  # een andere node was sneller
            await db.rollback()
            return False
        await db.commit()
        host = await db.get(DiscoveredHost, host_id)
        if host is None:
            return False
        conn = await db.get(NpmConnection, host.connection_id)
        protected = host.id in await vaultx_protected(db, [host])
        target = target_for(conn, host) if conn is not None else None
        await db.commit()  # geen open transactie tijdens het netwerkverkeer
        if target is None:
            return False
        result = await prober(target)
        kind, message = judge(result, protected)
        host = await db.get(DiscoveredHost, host_id)
        if host is None:
            return False
        before_ok = host.check_ok
        now = datetime.now(UTC)
        host.check_at = now
        host.check_kind = kind
        host.check_message = message[:2000]
        host.check_ok = kind in OK_KINDS
        if host.check_ok:
            host.check_failures = 0
            host.check_failing_since = None
        else:
            host.check_failures = (host.check_failures or 0) + 1
            host.check_failing_since = host.check_failing_since or now
        if before_ok != host.check_ok and not (before_ok is None and host.check_ok):
            await AuditService(db).record(
                "app.health",
                Actor.system("app-check"),
                outcome="success" if host.check_ok else "failure",
                organization_id=host.organization_id,
                target_type="npm_host",
                target_id=host.id,
                details={"domain": target.domain, "kind": kind, "message": message[:300]},
            )
        await db.commit()
        if not host.check_ok:
            log.info("Host %s: %s", target.domain, message)
        return True


async def check_due_hosts(settings: Settings, prober: Prober | None = None) -> int:
    """Controleert elke actieve host waarvan de laatste controle ouder is dan het interval."""
    interval = timedelta(minutes=settings.app_check_interval_minutes or 15)
    cutoff = datetime.now(UTC) - interval * 0.9
    prober = prober or make_prober(settings.npm_http_timeout_seconds)
    async with get_sessionmaker()() as db:
        due = (
            await db.scalars(
                select(DiscoveredHost.id)
                .join(NpmConnection, NpmConnection.id == DiscoveredHost.connection_id)
                .where(
                    NpmConnection.enabled.is_(True),
                    DiscoveredHost.removed_at.is_(None),
                    DiscoveredHost.ignored.is_(False),
                    DiscoveredHost.enabled.is_(True),
                    DiscoveredHost.application_id.is_not(None),
                    or_(DiscoveredHost.check_at.is_(None), DiscoveredHost.check_at < cutoff),
                )
            )
        ).all()
    done = 0
    sem = asyncio.Semaphore(4)

    async def one(host_id) -> None:
        nonlocal done
        async with sem:
            try:
                if await _check_one(host_id, cutoff, prober):
                    done += 1
            except Exception:
                log.exception("Check of host %s failed", host_id)

    await asyncio.gather(*(one(h) for h in due))
    return done


def alerting():
    """Voorwaarde voor hosts die op het dashboard horen."""
    return and_(
        DiscoveredHost.check_ok.is_(False),
        DiscoveredHost.removed_at.is_(None),
        DiscoveredHost.ignored.is_(False),
        DiscoveredHost.enabled.is_(True),
        or_(DiscoveredHost.check_kind == "unprotected", DiscoveredHost.check_failures >= ALERT_AFTER),
    )


async def run_monitor(settings: Settings, prober: Prober | None = None) -> None:
    period = settings.app_check_interval_minutes * 60
    await asyncio.sleep(min(90, period))  # laat de app en de eerste NPM-sync eerst lopen
    while True:
        try:
            from app import plugins

            if not await plugins.skip_round("npm", settings):
                async with job_runs.track("app-bewaking"):
                    await check_due_hosts(settings, prober)
        except Exception:
            log.exception("App monitoring: round failed")
        await asyncio.sleep(period)


def start_monitor(settings: Settings, prober: Prober | None = None) -> asyncio.Task | None:
    if settings.app_check_interval_minutes <= 0:
        return None
    return asyncio.create_task(run_monitor(settings, prober), name="app-monitor")


async def stop_monitor(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
