"""Testinfrastructuur: echte PostgreSQL + fake OIDC-provider over HTTP.

Vereist een PostgreSQL-database in VAULTX_TEST_DATABASE_URL (zie README).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio

from app.services.login_attempts import (
    AUTH_REQUEST_IP,
    AUTH_RESPONSE_IP,
    IDENTITY_IP,
    LDAP_TEST,
    PRELOGIN_IP,
)
from tests.fake_authentik import TOKEN as AUTHENTIK_TOKEN
from tests.fake_authentik import FakeAuthentik
from tests.fake_ldap import FakeLdap
from tests.fake_npm import FakeNPM
from tests.fake_oidc import FakeOIDCProvider

BACKEND = Path(__file__).resolve().parents[1]
TEST_DB = os.environ.get(
    "VAULTX_TEST_DATABASE_URL", "postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_test"
)
PUBLIC_URL = "http://testserver"
# Tweede adres waarop de webapp ook mag inloggen (VAULTX_EXTRA_ORIGINS).
EXTRA_ORIGIN = "http://vaultx.lan:8080"

FAKE = FakeOIDCProvider()
FAKE.start()

os.environ.update(
    {
        "VAULTX_DATABASE_URL": TEST_DB,
        "VAULTX_SECRET_KEY": "test-secret-key-test-secret-key-0123456789",
        "VAULTX_PUBLIC_URL": PUBLIC_URL,
        "VAULTX_EXTRA_ORIGINS": "HTTP://VaultX.lan:8080/ ,",
        "VAULTX_OIDC_ISSUER": FAKE.issuer,
        "VAULTX_OIDC_CLIENT_ID": FAKE.client_id,
        "VAULTX_OIDC_CLIENT_SECRET": FAKE.client_secret,
        "VAULTX_OIDC_ADMIN_GROUPS": "vaultx-admins",
        # De meeste tests loggen meerdere nieuwe gebruikers in; test_identity_link test de keuze.
        "VAULTX_OIDC_AUTO_CREATE": "true",
        "VAULTX_OIDC_NEW_ACCOUNTS": "true",
        "VAULTX_COOKIE_SECURE": "false",
        "VAULTX_LOG_LEVEL": "WARNING",
        # The server speaks English and translates with app/locales (app/core/i18n.py). The tests
        # check the Dutch texts, so the installation's default language here is nl; tests/test_i18n.py
        # checks English and the choice of language.
        "VAULTX_DEFAULT_LOCALE": "nl",
        "VAULTX_NPM_SYNC_INTERVAL_MINUTES": "0",
        "VAULTX_AUTHENTIK_API_URL": "http://authentik.test",
        "VAULTX_AUTHENTIK_API_TOKEN": AUTHENTIK_TOKEN,
        # Integratie-instellingen uit de database bij elke request opnieuw lezen.
        "VAULTX_INTEGRATION_REFRESH_SECONDS": "0",
    }
)

from app.core.config import get_settings  # noqa: E402
from app.core.db import get_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.authentik_client import AuthentikClient  # noqa: E402
from app.services.npm_client import NPMClient  # noqa: E402
from app.services.oidc import OIDCProvider  # noqa: E402

TABLES = (
    "access_requests, crash_reports, config_exports, ldap_setups, sso_migrations, app_logins, "
    "authentik_protections, "
    "npm_changes, inventory_apps, user_identities, integration_settings, plugin_states, sso_plugin_targets, "
    "vault_ciphers, vault_folders, vault_devices, vault_accounts, "
    "npm_hosts, npm_connections, applications, "
    "user_sessions, memberships, teams, organizations, users, audit_logs, audit_checkpoints, "
    "audit_chain_checks, ntfy_states, ntfy_outbox, expiry_reminders, vault_expiry_marks, "
    "vault_leak_marks, vault_leak_checks, "
    "vaultx_nodes, vault_cipher_archives, vaultx_releases, vaultx_release_seen, vault_note_tombstones, "
    "twofa_directory, background_runs"
)


@pytest.fixture(scope="session", autouse=True)
def migrated_db() -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        check=True,
        env={**os.environ, "VAULTX_DATABASE_URL": TEST_DB},
        capture_output=True,
    )


@pytest_asyncio.fixture(autouse=True)
async def clean_db(migrated_db: None):
    from sqlalchemy import text

    async with get_engine().begin() as conn:
        # De audit-trigger verbiedt TRUNCATE; enkel in tests schakelen we triggers uit.
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    yield
    # Waarden uit Instellingen > Integraties niet laten doorlekken naar de volgende test.
    from app.services import integrations

    integrations._apply(get_settings(), {})
    from app import plugins

    plugins.reset_cache()


@pytest.fixture(autouse=True)
def github_offline():
    """De plugin updates (backlog 184) vraagt in tests nooit echt GitHub: zonder eigen transport
    antwoordt "GitHub" met 503. Een test die meer wil, zet zelf updates.TRANSPORT."""
    from app.services import component_updates, hibp, sso_beheer, updates

    updates.TRANSPORT = httpx.MockTransport(lambda request: httpx.Response(503))
    updates.forget()
    component_updates.forget()
    sso_beheer.forget_live()
    hibp.clear_cache()
    yield
    updates.TRANSPORT = None
    updates.forget()
    component_updates.forget()
    sso_beheer.forget_live()
    hibp.clear_cache()


@pytest.fixture(autouse=True)
def push_relay_offline():
    """De pushrelay van Bitwarden (backlog 176) wordt in tests nooit echt aangesproken: zonder eigen
    transport antwoordt "Bitwarden" met 503. Een test die meer wil, zet zelf push_relay.TRANSPORT."""
    from app.services import push_relay

    push_relay.TRANSPORT = httpx.MockTransport(lambda request: httpx.Response(503))
    push_relay._tokens.clear()
    push_relay._last = None
    yield
    push_relay.TRANSPORT = None
    push_relay._tokens.clear()
    push_relay._last = None


@pytest.fixture(autouse=True)
def live_sync_offline():
    """De proef van doctor live-sync (backlog 160) gaat in tests nooit het netwerk op: standaard
    antwoordt "de hub" met 401 en zijn kenmerk. Een test die meer wil, zet zelf een transport."""
    from app.services import live_sync

    def hub(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, headers={live_sync.HUB_HEADER: "1"})

    live_sync.TRANSPORT = httpx.MockTransport(hub)
    yield
    live_sync.TRANSPORT = None


# Zoals de nginx op de nodes de webapp uitlevert (deploy/debian/nginx-vaultx.conf), met HSTS van NPM.
GOOD_PROXY_HEADERS = {
    "content-security-policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
        "report-uri /api/v1/csp-report; report-to csp"
    ),
    "reporting-endpoints": 'csp="/api/v1/csp-report"',
    "strict-transport-security": "max-age=63072000",
}


@pytest.fixture(autouse=True)
def proxy_check_offline():
    """De proef van doctor proxy (backlog 167) gaat in tests nooit het netwerk op: standaard ziet
    "VaultX" het schema van de publieke URL en krijgt de webapp de headers van de nodes."""
    from app.services import proxy_check

    def proxy(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200, json={"status": "ok", "service": "vaultx", "proto": request.url.scheme}
            )
        return httpx.Response(200, headers=GOOD_PROXY_HEADERS, text="<!doctype html>")

    proxy_check.TRANSPORT = httpx.MockTransport(proxy)
    yield
    proxy_check.TRANSPORT = None


@pytest.fixture(scope="session")
def fake_oidc() -> FakeOIDCProvider:
    return FAKE


@pytest.fixture
def fake_npm() -> FakeNPM:
    return FakeNPM()


@pytest.fixture
def fake_authentik() -> FakeAuthentik:
    return FakeAuthentik()


@pytest.fixture
def fake_ldap() -> FakeLdap:
    return FakeLdap()


class NtfyBox:
    """Nep-ntfy-server: ``sent`` = de JSON-bodies die aankwamen, ``status`` != 200 = weigeren."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        import json

        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "nee"})
        if request.method == "GET":  # doctor: /v1/health
            return httpx.Response(200, json={"healthy": True})
        self.sent.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "x"})

    def titles(self) -> list[str]:
        return [m["title"] for m in self.sent]

    async def drain(self) -> None:
        from app.services import ntfy

        await ntfy.drain()


@pytest_asyncio.fixture
async def ntfy_box(monkeypatch):
    """Melden aan (plugin ntfy staat standaard aan) naar een nep-server, zoals ClusterForge het zet:
    server + token, topic standaard vaultx."""
    from pydantic import SecretStr

    from app.services import ntfy

    box = NtfyBox()
    settings = get_settings()
    monkeypatch.setattr(settings, "ntfy_url", "https://ntfy.example.org")
    monkeypatch.setattr(settings, "ntfy_token", SecretStr("tk_testtoken0000000000000000000"))
    monkeypatch.setattr(settings, "ntfy_topic", None)
    monkeypatch.setattr(ntfy, "TRANSPORT", httpx.MockTransport(box.handler))
    ntfy.reset()
    yield box
    await ntfy.drain()
    ntfy.reset()


@pytest_asyncio.fixture
async def app(fake_npm: FakeNPM, fake_authentik: FakeAuthentik, fake_ldap: FakeLdap):
    application = create_app()
    application.state.oidc = OIDCProvider(get_settings())
    application.state.npm_client_factory = lambda conn: NPMClient(
        conn.base_url, verify_tls=conn.verify_tls, transport=fake_npm.transport
    )
    application.state.npm_prober = fake_npm.probe
    application.state.npm_probe_settle = 0.0
    application.state.upstream_checker = fake_npm.check_upstream
    application.state.authentik_client_factory = lambda: AuthentikClient(
        "http://authentik.test", AUTHENTIK_TOKEN, transport=fake_authentik.transport
    )
    application.state.ldap_connection_factory = fake_ldap.factory
    LDAP_TEST.reset()
    IDENTITY_IP.reset()
    PRELOGIN_IP.reset()
    AUTH_REQUEST_IP.reset()
    AUTH_RESPONSE_IP.reset()
    yield application
    await application.state.oidc.aclose()


class VaultXClient(httpx.AsyncClient):
    """httpx-client tegen de ASGI-app, met hulpfuncties voor login."""

    fake: FakeOIDCProvider

    async def login(
        self,
        sub: str,
        *,
        email: str | None = None,
        groups: list[str] | None = None,
        name: str | None = None,
        next: str = "/",
        extra: dict[str, Any] | None = None,
    ) -> httpx.Response:
        self.fake.next_claims = {
            "sub": sub,
            "email": email or f"{sub}@example.com",
            "email_verified": True,
            "preferred_username": sub,
            "name": name or sub.title(),
            "groups": groups or [],
            **(extra or {}),
        }
        r = await self.get("/auth/login", params={"next": next})
        assert r.status_code == 303, r.text
        async with httpx.AsyncClient() as idp:
            r2 = await idp.get(r.headers["location"])
        assert r2.status_code == 302
        callback = urlsplit(r2.headers["location"])
        return await self.get(f"{callback.path}?{callback.query}")

    def mutating_headers(self) -> dict[str, str]:
        return {"X-VaultX-CSRF": "1"}

    async def post_json(self, url: str, data: Any) -> httpx.Response:
        return await self.post(url, json=data, headers=self.mutating_headers())

    async def patch_json(self, url: str, data: Any) -> httpx.Response:
        return await self.patch(url, json=data, headers=self.mutating_headers())

    async def delete_(self, url: str) -> httpx.Response:
        return await self.delete(url, headers=self.mutating_headers())


@pytest_asyncio.fixture
async def make_client(app):
    clients: list[VaultXClient] = []

    async def factory(base_url: str = PUBLIC_URL) -> VaultXClient:
        c = VaultXClient(transport=httpx.ASGITransport(app=app), base_url=base_url)
        c.fake = FAKE
        clients.append(c)
        return c

    yield factory
    for c in clients:
        await c.aclose()


@pytest_asyncio.fixture
async def admin(make_client) -> VaultXClient:
    c = await make_client()
    r = await c.login("admin", groups=["vaultx-admins"])
    assert r.status_code == 303
    return c
