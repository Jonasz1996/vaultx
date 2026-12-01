"""Standalone (1/12): de loginpagina stuurt een IP-adres of LAN-naam nooit door, ook niet naar
de domeinnaam of naar Authentik. Vroeger (#69) ging plain http op een IP naar de https-naam."""

from __future__ import annotations

from app.core.config import get_settings


async def test_never_redirects_away_from_an_ip_or_lan_name(make_client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "public_url", "https://vaultx.example.com")
    monkeypatch.setattr(s, "http_redirect", True)  # oude env-waarde: doet niets meer
    monkeypatch.setattr(s, "oidc_auto_redirect", True)
    monkeypatch.setattr(s, "oidc_silent_login", True)
    monkeypatch.setattr(
        s, "extra_origins", ["https://192.168.115.160", "http://192.168.115.157", "https://vaultx.lan"]
    )
    for base in (
        "https://192.168.115.160",
        "http://192.168.115.160",
        "http://192.168.115.157",
        "http://[fd00::160]",
        "https://vaultx.lan",
    ):
        c = await make_client(base)
        m = (await c.get("/auth/methods")).json()
        assert m["redirect_to"] is None, base
        assert m["auto_redirect"] is False, base
        assert m["silent"] is False, base
        assert m["password"] is True, base  # lokaal inloggen kan altijd

    # Op de publieke naam blijft de automatische Authentik-login zoals ingesteld.
    pub = await make_client("https://vaultx.example.com")
    m = (await pub.get("/auth/methods")).json()
    assert m["auto_redirect"] is True and m["silent"] is True and m["redirect_to"] is None
