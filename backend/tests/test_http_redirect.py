"""Punt 5 (30/11): plain http op een IP-adres stuurt de webapp naar de https-domeinnaam."""

from __future__ import annotations

from app.core.config import get_settings


async def test_plain_http_on_an_ip_goes_to_the_public_https_name(make_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "public_url", "https://vaultx.example.com")
    lan = await make_client("http://192.168.115.160")
    assert (await lan.get("/auth/methods")).json()["redirect_to"] == "https://vaultx.example.com"
    v6 = await make_client("http://[fd00::160]")
    assert (await v6.get("/auth/methods")).json()["redirect_to"] == "https://vaultx.example.com"

    # https op het IP, de publieke naam zelf en een http-naam uit VAULTX_EXTRA_ORIGINS: niet.
    for base in ("https://192.168.115.160", "https://vaultx.example.com", "http://vaultx.lan:8080"):
        c = await make_client(base)
        assert (await c.get("/auth/methods")).json()["redirect_to"] is None, base

    # Uit te zetten, en nooit naar een http-publiek adres.
    monkeypatch.setattr(get_settings(), "http_redirect", False)
    assert (await lan.get("/auth/methods")).json()["redirect_to"] is None
    monkeypatch.setattr(get_settings(), "http_redirect", True)
    monkeypatch.setattr(get_settings(), "public_url", "http://vaultx.example.com")
    assert (await lan.get("/auth/methods")).json()["redirect_to"] is None
