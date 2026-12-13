"""Webcheck 13/12, bug 5: het echte IP van de bezoeker achter Cloudflare en NPM (auditlog, sessies, rate
limits, meldingen)."""

from __future__ import annotations

import httpx
from starlette.requests import Request

from app.core.config import get_settings
from app.core.network import client_ip, real_client_ip
from tests.conftest import FAKE, PUBLIC_URL, VaultXClient


def _request(peer: str | None, **headers: str) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(k.replace("_", "-").lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (peer, 443) if peer else None,
    }
    return Request(scope)


def test_cloudflare_connecting_ip_only_from_cloudflare():
    # Via Cloudflare: de nginx op de node ziet een adres van Cloudflare, Cloudflare zet het echte adres.
    assert client_ip(_request("162.158.10.20", cf_connecting_ip="203.0.113.7")) == "203.0.113.7"
    assert client_ip(_request("2606:4700::1", cf_connecting_ip="2001:db8::5")) == "2001:db8::5"
    # Rechtstreeks (of via NPM zonder Cloudflare): de header is van de bezoeker zelf en telt niet.
    assert client_ip(_request("198.51.100.4", cf_connecting_ip="203.0.113.7")) == "198.51.100.4"
    assert client_ip(_request("192.168.1.10", cf_connecting_ip="203.0.113.7")) == "192.168.1.10"
    # Van Cloudflare maar zonder (geldige) header: het adres zoals het is.
    assert client_ip(_request("162.158.10.20")) == "162.158.10.20"
    assert client_ip(_request("162.158.10.20", cf_connecting_ip="geen ip")) == "162.158.10.20"
    assert client_ip(_request(None)) is None
    assert client_ip(_request("testclient")) == "testclient"


def test_lan_check_also_looks_behind_cloudflare():
    settings = get_settings().model_copy(update={"trusted_proxies": ["192.168.1.0/24"]})
    via_cf = _request(
        "192.168.1.10", x_forwarded_for="203.0.113.9, 162.158.1.1", cf_connecting_ip="203.0.113.9"
    )
    assert str(real_client_ip(via_cf, settings)) == "203.0.113.9"
    no_header = _request("192.168.1.10", x_forwarded_for="203.0.113.9, 162.158.1.1")
    assert str(real_client_ip(no_header, settings)) == "162.158.1.1"


async def test_session_records_the_visitor_behind_cloudflare(app):
    transport = httpx.ASGITransport(app=app, client=("162.158.1.2", 50000))
    c = VaultXClient(transport=transport, base_url=PUBLIC_URL, headers={"CF-Connecting-IP": "203.0.113.7"})
    c.fake = FAKE
    try:
        await c.login("jonas")
        me = (await c.get("/api/v1/me")).json()
        r = await c.get(f"/api/v1/users/{me['id']}/sessions")
        assert r.status_code == 200, r.text
        assert [s["ip_address"] for s in r.json()] == ["203.0.113.7"]
    finally:
        await c.aclose()
