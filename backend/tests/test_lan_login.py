"""Strenge modus (VAULTX_PASSWORD_LOGIN_LAN_ONLY=true, de oude SSO stap 4): van buitenaf enkel
Authentik. De standaard (wachtwoord van buitenaf met tweede stap) staat in test_external_login.py."""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.core.network import lan_host
from app.services.ldap_login import ATTEMPTS
from tests.test_ldap_login import _ldap, _ready
from tests.test_password_login import PW, create, pw_login

OUTSIDE = "https://vaultx.jbogaert.be"
LAN = "https://192.168.115.160"
NPM = "192.168.115.10"


@pytest.fixture(autouse=True)
def _public(admin, monkeypatch):
    # Na het aanmelden van admin (dat loopt via het testadres): VaultX staat nu op een domeinnaam.
    monkeypatch.setattr(get_settings(), "public_url", OUTSIDE)
    monkeypatch.setattr(get_settings(), "password_login_lan_only", True)
    ATTEMPTS.reset()


def test_lan_host():
    for host in ("192.168.115.160", "10.0.0.1", "127.0.0.1", "testserver", "vaultx.lan", "nas.home.arpa"):
        assert lan_host(host), host
    for host in ("vaultx.jbogaert.be", "8.8.8.8", "", None):
        assert not lan_host(host), host


async def test_outside_only_authentik(admin, make_client):
    await create(admin)
    c = await make_client(OUTSIDE)
    m = (await c.get("/auth/methods")).json()
    assert m["authentik"] and not m["password"] and not m["ldap"]
    assert m["lan_only"] and m["auto_redirect"], m
    r = await pw_login(c, "carol")
    assert r.status_code == 403 and "thuisnetwerk" in r.json()["detail"]
    r = await c.post_json("/auth/password/reset-request", {"login": "carol"})
    assert r.status_code == 403
    # Een header van buitenaf maakt er geen LAN van zonder vertrouwde proxy.
    r = await c.post(
        "/auth/password",
        json={"login": "carol", "password": PW},
        headers={"X-VaultX-CSRF": "1", "X-Forwarded-For": "192.168.10.5"},
    )
    assert r.status_code == 403
    audit = (await admin.get("/api/v1/audit", params={"action": "auth.login"})).json()["items"]
    assert any(a["outcome"] == "denied" and "buitenaf" in a["details"].get("reason", "") for a in audit)


async def test_lan_address_keeps_password_login(admin, make_client):
    await create(admin)
    c = await make_client(LAN)
    m = (await c.get("/auth/methods")).json()
    assert m["password"] and not m["lan_only"] and not m["auto_redirect"]
    r = await pw_login(c, "carol")
    assert r.status_code == 200, r.text
    assert (await c.get("/api/v1/me")).json()["username"] == "carol"

    # Dezelfde sessie van buitenaf gebruiken lukt niet: daar enkel Authentik.
    token = c.cookies.get(get_settings().session_cookie_name)
    out = await make_client(OUTSIDE)
    r = await out.get("/api/v1/me", headers={"Cookie": f"{get_settings().session_cookie_name}={token}"})
    assert r.status_code == 401
    # Een Authentik-sessie werkt van buitenaf wel.
    assert (await admin.get("/api/v1/me")).status_code == 200


async def test_lan_client_behind_trusted_proxy(admin, make_client, monkeypatch):
    await create(admin)
    monkeypatch.setattr(get_settings(), "trusted_proxies", [NPM])
    c = await make_client(OUTSIDE)
    lan = {"X-VaultX-CSRF": "1", "X-Forwarded-For": f"192.168.10.5, {NPM}"}
    assert (await c.get("/auth/methods", headers=lan)).json()["password"]
    r = await c.post("/auth/password", json={"login": "carol", "password": PW}, headers=lan)
    assert r.status_code == 200, r.text
    # Iemand van buitenaf die zelf een LAN-adres in de header zet: NPM voegt het echte IP toe.
    spoof = {"X-VaultX-CSRF": "1", "X-Forwarded-For": f"192.168.10.5, 8.8.8.8, {NPM}"}
    r = await c.post("/auth/password", json={"login": "carol", "password": PW}, headers=spoof)
    assert r.status_code == 403
    # Enkel NPM zelf, zonder client erachter: ook niet.
    r = await c.post(
        "/auth/password", json={"login": "carol", "password": PW}, headers={"X-VaultX-CSRF": "1"}
    )
    assert r.status_code == 403


async def test_ldap_login_lan_only(admin, make_client, fake_authentik, fake_ldap):
    await _ready(admin, fake_authentik, fake_ldap)
    out = await make_client(OUTSIDE)
    assert (await _ldap(out, "jonas", "authentik-wachtwoord")).status_code == 403
    lan = await make_client(LAN)
    assert (await lan.get("/auth/methods")).json()["ldap"]
    assert (await _ldap(lan, "jonas", "authentik-wachtwoord")).status_code == 200


async def test_default_allows_outside_with_second_step_only(admin, make_client, monkeypatch):
    await create(admin)
    monkeypatch.setattr(get_settings(), "password_login_lan_only", False)
    c = await make_client(OUTSIDE)
    m = (await c.get("/auth/methods")).json()
    assert m["password"] and m["mfa_outside"] and not m["lan_only"] and not m["auto_redirect"]
    r = await pw_login(c, "carol")
    assert r.status_code == 403 and "tweede stap" in r.json()["detail"]


async def test_extra_origin_domain_is_not_lan(admin, make_client, monkeypatch):
    # Een domeinnaam in VAULTX_EXTRA_ORIGINS kan publiek zijn: geen uitzondering daarvoor.
    await create(admin)
    monkeypatch.setattr(get_settings(), "extra_origins", ["https://vaultx2.jbogaert.be"])
    c = await make_client("https://vaultx2.jbogaert.be")
    m = (await c.get("/auth/methods")).json()
    assert m["authentik"] and not m["password"] and m["lan_only"]
    assert (await pw_login(c, "carol")).status_code == 403
