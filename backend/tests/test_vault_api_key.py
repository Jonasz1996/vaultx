"""Backlog 22: `bw login --apikey` met een persoonlijke API-sleutel van de kluis."""

from __future__ import annotations

from tests.test_vault_orgs import _person


async def _apikey_login(client, client_id: str, secret: str, identifier: str = "server-1"):
    form = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": secret,
        "scope": "api",
        "deviceType": "8",
        "deviceIdentifier": identifier,
        "deviceName": "linux",
    }
    return await client.post("/identity/connect/token", data=form)


async def test_api_key_login(make_client):
    jonas, account, _, bw = await _person(make_client, "jonas", [])

    # Zonder juist master password geen sleutel.
    r = await jonas.post_json("/api/v1/me/vault/api-key", {"master_password_hash": "fout"})
    assert r.status_code == 422
    r = await jonas.post_json("/api/v1/me/vault/api-key", {"master_password_hash": account.password_hash})
    assert r.status_code == 200, r.text
    key = r.json()
    me = (await jonas.get("/api/v1/me")).json()
    assert key["client_id"] == f"user.{me['id']}" and len(key["client_secret"]) == 30

    # Opnieuw bekijken: dezelfde sleutel, ook via het Bitwarden-pad van de apps.
    r = await jonas.post_json("/api/v1/me/vault/api-key", {"master_password_hash": account.password_hash})
    assert r.json()["client_secret"] == key["client_secret"]
    r = await jonas.post(
        "/api/accounts/api-key", json={"masterPasswordHash": account.password_hash}, headers=bw
    )
    assert r.status_code == 200 and r.json()["apiKey"] == key["client_secret"]

    # Inloggen met de sleutel: een gewoon token met de versleutelde user key (unlock volgt lokaal).
    bot = await make_client()
    r = await _apikey_login(bot, key["client_id"], key["client_secret"])
    assert r.status_code == 200, r.text
    assert r.json()["Key"] and r.json()["access_token"]
    sync = await bot.get("/api/sync", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert sync.status_code == 200

    # Fout geheim, onbekende gebruiker of rommel: geweigerd.
    for cid, secret in (
        (key["client_id"], "x" * 30),
        ("user.00000000-0000-0000-0000-000000000000", key["client_secret"]),
        ("organization.abc", key["client_secret"]),
        ("rommel", key["client_secret"]),
    ):
        r = await _apikey_login(bot, cid, secret)
        assert r.status_code == 400 and r.json()["error"] == "invalid_client", (cid, r.text)

    # Vernieuwen: de oude sleutel werkt niet meer, de nieuwe wel.
    r = await jonas.post(
        "/api/accounts/rotate-api-key", json={"masterPasswordHash": account.password_hash}, headers=bw
    )
    new = r.json()["apiKey"]
    assert new != key["client_secret"]
    assert (await _apikey_login(bot, key["client_id"], key["client_secret"])).status_code == 400
    assert (await _apikey_login(bot, key["client_id"], new, "server-2")).status_code == 200

    # De sleutel staat versleuteld in de database, de audit noemt hem niet.
    audit = (await jonas.get("/api/v1/me/vault")).text
    assert new not in audit


async def test_api_key_lockout(make_client):
    jonas, account, _, _ = await _person(make_client, "jonas", [])
    key = (
        await jonas.post_json("/api/v1/me/vault/api-key", {"master_password_hash": account.password_hash})
    ).json()
    bot = await make_client()
    for _ in range(10):
        await _apikey_login(bot, key["client_id"], "y" * 30)
    r = await _apikey_login(bot, key["client_id"], key["client_secret"])
    assert r.status_code == 400 and "Te veel" in r.text
