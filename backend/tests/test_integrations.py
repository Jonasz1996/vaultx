"""Instellingen > Integraties: Authentik-token, ntfy en HIBP in VaultX zelf (standalone)."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import AuditLog, IntegrationSetting
from app.services import integrations

TOKEN = "nieuw-authentik-token-uit-de-ui-1234"


async def _put(c, body: dict) -> httpx.Response:
    return await c.request("PUT", "/api/v1/integrations", json=body, headers=c.mutating_headers())


def _field(groups: list[dict], key: str) -> dict:
    return next(f for g in groups for f in g["fields"] if f["key"] == key)


async def test_admin_sets_authentik_token_encrypted_with_env_fallback(admin, make_client):
    settings = get_settings()
    env_token = settings.authentik_api_token.get_secret_value()
    r = await admin.get("/api/v1/integrations")
    assert r.status_code == 200
    tok = _field(r.json()["groups"], "authentik_api_token")
    assert tok["source"] == "env" and tok["is_set"] and "value" not in tok
    assert env_token not in r.text  # een geheim komt nooit terug

    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"authentik_api_token": TOKEN, "authentik_api_url": "https://ak.example.org/"}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    assert sorted(r.json()["changed"]) == ["authentik_api_token", "authentik_api_url"]
    assert settings.authentik_api_token.get_secret_value() == TOKEN
    assert settings.authentik_base_url == "https://ak.example.org"
    groups = r.json()["groups"]
    assert _field(groups, "authentik_api_token")["source"] == "vaultx"
    assert _field(groups, "authentik_api_token")["hint"] == "…1234"
    assert TOKEN not in r.text

    async with get_sessionmaker()() as db:
        row = await db.get(IntegrationSetting, "authentik_api_token")
        assert TOKEN.encode() not in row.value_ciphertext  # versleuteld
        audit = (
            await db.execute(select(AuditLog).where(AuditLog.action == "integration.updated"))
        ).scalar_one()
        assert TOKEN not in str(audit.details)

    # Een andere node (nieuw geladen): ziet dezelfde waarde.
    integrations._apply(settings, {})
    assert settings.authentik_api_token.get_secret_value() == env_token
    async with get_sessionmaker()() as db:
        await integrations.load(db, settings)
    assert settings.authentik_api_token.get_secret_value() == TOKEN

    # Wissen: terug naar de env-variabele.
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"clear": ["authentik_api_token", "authentik_api_url"]},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200
    assert settings.authentik_api_token.get_secret_value() == env_token
    assert settings.authentik_base_url == "http://authentik.test"

    # Geen beheerder: niets zien of wijzigen.
    bob = await make_client()
    await bob.login("bob")
    assert (await bob.get("/api/v1/integrations")).status_code == 403


async def test_validation_and_bool(admin):
    settings = get_settings()
    bad = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"ntfy_url": "ntfy.sh/topic"}},
        headers=admin.mutating_headers(),
    )
    assert bad.status_code == 422 or bad.status_code == 400
    unknown = await admin.request(
        "PUT", "/api/v1/integrations", json={"values": {"secret_key": "x"}}, headers=admin.mutating_headers()
    )
    assert unknown.status_code in (400, 422)
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"hibp_enabled": False}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200
    assert settings.hibp_enabled is False


async def test_connection_tests(admin, app):
    r = await admin.post_json("/api/v1/integrations/authentik/test", {})
    assert r.status_code == 200 and r.json()["ok"], r.json()

    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "Token invalid/expired"})

    app.state.authentik_test_transport = httpx.MockTransport(refuse)
    r = await admin.post_json(
        "/api/v1/integrations/authentik/test", {"url": "https://ak.example.org", "token": "fout"}
    )
    assert r.status_code == 200 and not r.json()["ok"]

    sent: list[httpx.Request] = []

    def ntfy(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"id": "x"})

    app.state.ntfy_transport = httpx.MockTransport(ntfy)
    r = await admin.post_json("/api/v1/integrations/ntfy/test", {})
    assert not r.json()["ok"]  # nog geen URL
    await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"ntfy_url": "https://ntfy.example.org/vaultx", "ntfy_token": "tk_geheim1234567"}},
        headers=admin.mutating_headers(),
    )
    r = await admin.post_json("/api/v1/integrations/ntfy/test", {})
    assert r.json()["ok"], r.json()
    assert str(sent[0].url) == "https://ntfy.example.org/vaultx"
    assert sent[0].headers["authorization"] == "Bearer tk_geheim1234567"


@pytest.mark.parametrize("key", ["authentik_api_token", "ntfy_token"])
async def test_secret_is_never_returned(admin, key):
    await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {key: "zeer-geheim-0000-9999"}},
        headers=admin.mutating_headers(),
    )
    r = await admin.get("/api/v1/integrations")
    assert "zeer-geheim-0000" not in r.text


async def test_npm_connections_listed_and_tested(admin, fake_npm):
    from tests.test_npm_catalog import _conn, _org, _seed

    _seed(fake_npm)
    org = await _org(admin)
    conn = await _conn(admin, org)
    r = await admin.get("/api/v1/integrations/npm")
    [c] = r.json()["connections"]
    assert c["base_url"] == "http://npm.lan:81" and c["organization"] == "Acme"
    assert "npm-secret" not in r.text

    r = await admin.post_json("/api/v1/integrations/npm/test", {"connection_id": conn["id"]})
    assert r.json()["ok"], r.json()
    assert "proxy host(s) zichtbaar" in r.json()["message"]

    # Nieuwe gegevens testen vóór het bewaren; een account met 2FA krijgt een duidelijke uitleg.
    new = {"base_url": "http://npm.lan:81", "identity": "admin@example.com", "secret": "npm-secret"}
    fake_npm.requires_2fa = True
    r = await admin.post_json("/api/v1/integrations/npm/test", new)
    assert not r.json()["ok"] and "apart account voor VaultX zonder 2FA" in r.json()["message"]
    fake_npm.requires_2fa = False
    assert (await admin.post_json("/api/v1/integrations/npm/test", {"base_url": "x"})).status_code == 422


async def test_test_buttons_time_out(admin, app):
    import asyncio

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json={})

    app.state.test_timeout = 0.2
    app.state.authentik_test_transport = httpx.MockTransport(slow)
    body = {"url": "https://authentik.jbogaert.be", "token": "x"}
    r = await admin.post_json("/api/v1/integrations/authentik/test", body)
    assert r.json() == {
        "ok": False,
        "message": "Geen verbinding met https://authentik.jbogaert.be (time-out na 0.2 s)",
    }
    app.state.ntfy_transport = httpx.MockTransport(slow)
    r = await admin.post_json("/api/v1/integrations/ntfy/test", {"url": "https://ntfy.example.org/x"})
    assert r.json()["message"] == "Geen verbinding met https://ntfy.example.org/x (time-out na 0.2 s)"
