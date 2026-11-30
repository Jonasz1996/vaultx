"""Backlog 27: het token-endpoint remt per IP-adres, naast de blokkering per account."""

from __future__ import annotations

from tests.test_vault_orgs import _person


async def test_identity_ip_limit(make_client):
    _, account, _, _ = await _person(make_client, "jonas", [])
    bot = await make_client()

    def form(password: str, user: str = "jonas@example.com") -> dict:
        return {
            "grant_type": "password",
            "username": user,
            "password": password,
            "client_id": "cli",
            "scope": "api offline_access",
            "deviceType": "8",
            "deviceIdentifier": "ip-test",
            "deviceName": "linux",
        }

    # Fouten verspreid over onbestaande accounts: de accountblokkering helpt niet, de IP-grens wel.
    for i in range(30):
        r = await bot.post("/identity/connect/token", data=form("fout", f"x{i}@example.com"))
        assert r.status_code == 400
    r = await bot.post("/identity/connect/token", data=form(account.password_hash))
    assert r.status_code == 400 and "vanaf dit adres" in r.text
    assert r.headers["retry-after"] == "900"

    # Een verlopen refresh token blijft werken als vraag (geen blokkering voor bestaande apparaten).
    r = await bot.post(
        "/identity/connect/token",
        data={"grant_type": "refresh_token", "refresh_token": "x", "client_id": "cli"},
    )
    assert r.status_code == 400 and "vanaf dit adres" not in r.text
