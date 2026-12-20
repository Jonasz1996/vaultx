"""VaultX: FastAPI-applicatie."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__, plugins
from app.api import auth, bitwarden, health, linkwarden
from app.api.v1 import api_router
from app.core.compression import VaultGZipMiddleware
from app.core.config import get_settings
from app.core.context import RequestIdMiddleware
from app.core.cors import DashboardCORSMiddleware
from app.core.crash import CrashReportMiddleware
from app.core.db import dispose_engine
from app.core.errors import install_error_handlers
from app.core.headers import SecurityHeadersMiddleware
from app.core.i18n import LocaleMiddleware
from app.core.logging import configure_logging
from app.core.schema_guard import SchemaGuardMiddleware
from app.services import (
    app_monitor,
    audit_check,
    integrations,
    key_rotation,
    link_archive,
    link_check,
    link_feeds,
    media_sync,
    nodes,
    ntfy,
    push_relay,
    sso_plugins,
    verloop,
)
from app.services.access_requests import start_expirer, stop_expirer
from app.services.audit_retention import start_retention, stop_retention
from app.services.config_export import start_exporter, stop_exporter
from app.services.integrations import IntegrationRefreshMiddleware
from app.services.ldap_monitor import start_monitor, stop_monitor
from app.services.metrics import MetricsMiddleware
from app.services.npm_scheduler import start_scheduler, stop_scheduler
from app.services.oidc import OIDCProvider
from app.services.vault_push import NotificationHub
from app.services.vault_trash import start_trash, stop_trash

log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.environment == "production":
        for problem in settings.insecure_settings():
            log.warning("Unsafe setting: %s", problem)
    if not hasattr(app.state, "oidc"):
        app.state.oidc = OIDCProvider(settings)
    # Integratie-instellingen uit de database (Instellingen > Integraties) vóór de achtergrondtaken.
    await integrations.refresh(settings)
    await plugins.refresh(settings)
    # Deze node melden (commit, versie), voor doctor en het dashboard (backlog 141).
    heartbeat = nodes.start_heartbeat()
    scheduler = start_scheduler(settings)
    exporter = start_exporter(settings)
    retention = start_retention(settings)
    audit_checker = audit_check.start_scheduler(settings)
    trash = start_trash(settings) if settings.vault_enabled else None
    apps_monitor = app_monitor.start_monitor(settings, getattr(app.state, "npm_prober", None))
    ldap_monitor = start_monitor(settings, getattr(app.state, "ldap_connection_factory", None))
    media = media_sync.start_scheduler(settings)
    sso_check = sso_plugins.start_scheduler(settings)
    meldingen = ntfy.start_scheduler(settings)
    herinneringen = verloop.start_scheduler(settings, getattr(app.state, "authentik_client_factory", None))
    expirer = start_expirer(settings, getattr(app.state, "authentik_client_factory", None))
    feeds = link_feeds.start_scheduler(settings)
    copies = link_archive.start_scheduler(settings)
    checks = link_check.start_scheduler(settings)
    rotations = key_rotation.start_scheduler(settings)
    if settings.vault_enabled and not hasattr(app.state, "vault_hub"):
        app.state.vault_hub = NotificationHub(settings.database_url)
        app.state.vault_hub.start()
    try:
        yield
    finally:
        if hasattr(app.state, "vault_hub"):
            await app.state.vault_hub.stop()
        await stop_scheduler(scheduler)
        await nodes.stop_heartbeat(heartbeat)
        await stop_monitor(ldap_monitor)
        await stop_exporter(exporter)
        await stop_retention(retention)
        await audit_check.stop_scheduler(audit_checker)
        await stop_trash(trash)
        await app_monitor.stop_monitor(apps_monitor)
        await stop_expirer(expirer)
        await media_sync.stop_scheduler(media)
        await sso_plugins.stop_scheduler(sso_check)
        await ntfy.stop_scheduler(meldingen)
        await verloop.stop_scheduler(herinneringen)
        await link_feeds.stop_scheduler(feeds)
        await link_archive.stop_scheduler(copies)
        await link_check.stop_scheduler(checks)
        await key_rotation.stop_scheduler(rotations)
        await _drain_background()
        await app.state.oidc.aclose()
        await dispose_engine()


DRAIN_SECONDS = 10


async def _drain_background() -> None:
    """Meldingen die nog onderweg zijn (ntfy, pushrelay) krijgen samen 10 s bij het afsluiten.
    Daarna stopt VaultX toch: een melding houdt nooit een herstart tegen."""
    try:
        async with asyncio.timeout(DRAIN_SECONDS):
            await ntfy.drain()
            await push_relay.drain()
    except TimeoutError:
        log.warning("Shutdown: not all notifications were gone within %s s", DRAIN_SECONDS)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="VaultX",
        version=__version__,
        description=(
            "VaultX: identity (Authentik/OIDC), multi-tenancy, audit, NPM connector, application "
            "catalog and a personal vault that works with the official Bitwarden® clients. Not "
            "affiliated with Bitwarden, Inc."
        ),
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(IntegrationRefreshMiddleware)
    app.add_middleware(SchemaGuardMiddleware)
    app.add_middleware(VaultGZipMiddleware)
    # Binnen RequestIdMiddleware: een crashrapport krijgt het request-ID.
    app.add_middleware(CrashReportMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(MetricsMiddleware)
    app.add_middleware(DashboardCORSMiddleware, origins=settings.dashboard_origins)
    # Outermost: the language of the request (X-VaultX-Locale, Accept-Language), also for errors
    # from the other middleware.
    app.add_middleware(LocaleMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(api_router)
    # Backlog 262: de Linkwarden-API voor de Linkwarden-extensie (/api/linkwarden/api/v1/...).
    app.include_router(linkwarden.router)
    # Bitwarden-compatibele endpoints (/identity, /api/...) na de eigen API, zodat
    # /api/v1 altijd voorrang heeft.
    app.include_router(bitwarden.router)
    return app


app = create_app()
