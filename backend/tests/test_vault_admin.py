"""Backlog 30: kluisoverzicht voor beheerders, zonder inhoud."""

from __future__ import annotations

from tests.bw_crypto import encrypt
from tests.test_vault_orgs import _person

URL = "/api/v1/admin/vaults"


async def test_vault_overview_for_admins_only(admin, make_client):
    jonas, acc, _, bw = await _person(make_client, "jonas", [])
    await _person(make_client, "bob", [])
    secret = encrypt(b"geheim-item", acc.user_key[:32], acc.user_key[32:])
    for _ in range(2):
        r = await jonas.post("/api/ciphers", json={"type": 1, "name": secret, "login": {}}, headers=bw)
        assert r.status_code == 200, r.text

    # Gewone gebruikers zien niets.
    assert (await jonas.get(URL)).status_code == 403

    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    body = r.json()
    by_mail = {i["email"]: i for i in body["items"]}
    j = by_mail["jonas@example.com"]
    assert j["has_vault"] and j["items"] == 2 and j["devices"] == 1 and j["last_sync_at"]
    assert j["totp"] is False and j["security_keys"] == 0 and j["kdf"].startswith(("PBKDF2", "Argon2id"))
    # De beheerder zelf heeft geen kluis: staat onderaan, zonder kluisgegevens.
    a = body["items"][-1]
    assert a["has_vault"] is False and a["items"] == 0 and a["kdf"] is None
    assert body["totals"] == {"users": 3, "vaults": 2, "with_2fa": 0, "without_2fa": 2}
    # Nooit inhoud of sleutels in het antwoord.
    assert "geheim" not in r.text and acc.email not in str(body["totals"])
    for key in ("user_key", "private_key", "master_password_hash", "public_key"):
        assert key not in r.text

    only = (await admin.get(URL, params={"only_vault": "true"})).json()
    assert only["total"] == 2
    found = (await admin.get(URL, params={"q": "BOB"})).json()
    assert [i["email"] for i in found["items"]] == ["bob@example.com"]
