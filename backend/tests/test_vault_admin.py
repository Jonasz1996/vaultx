"""Backlog 30: kluisoverzicht voor beheerders, zonder inhoud."""

from __future__ import annotations

from uuid import UUID

from app.core.db import get_sessionmaker
from app.models import WebAuthnCredential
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
    assert j["unlock_passkeys"] == 0
    # De beheerder zelf heeft geen kluis: staat onderaan, zonder kluisgegevens.
    a = body["items"][-1]
    assert a["has_vault"] is False and a["items"] == 0 and a["kdf"] is None
    assert body["totals"] == {
        "users": 3,
        "vaults": 2,
        "with_2fa": 0,
        "without_2fa": 2,
        "with_unlock_passkey": 0,
    }
    # Nooit inhoud of sleutels in het antwoord.
    assert "geheim" not in r.text and acc.email not in str(body["totals"])
    for key in ("user_key", "private_key", "master_password_hash", "public_key"):
        assert key not in r.text

    only = (await admin.get(URL, params={"only_vault": "true"})).json()
    assert only["total"] == 2
    found = (await admin.get(URL, params={"q": "BOB"})).json()
    assert [i["email"] for i in found["items"]] == ["bob@example.com"]


async def _key(user_id: str, scope: str, name: str, wrapped: str | None = None) -> None:
    async with get_sessionmaker()() as db:
        db.add(
            WebAuthnCredential(
                user_id=UUID(user_id),
                scope=scope,
                name=name,
                credential_id=f"{scope}-{name}".encode(),
                public_key=b"cose",
                wrapped_user_key=wrapped,
            )
        )
        await db.commit()


async def test_vault_overview_counts_unlock_passkeys(admin, make_client):
    """Backlog 274: per kluis hoeveel passkeys hem openen zonder master password, los van de sleutels
    voor de tweede stap en die van het VaultX-login. Nooit hun namen."""
    await _person(make_client, "jonas", [])
    await _person(make_client, "bob", [])
    ids = {i["email"]: i["user_id"] for i in (await admin.get(URL)).json()["items"]}
    jonas = ids["jonas@example.com"]
    await _key(jonas, "vault", "YubiKey-kluis")
    await _key(jonas, "login", "YubiKey-login")
    await _key(jonas, "unlock", "iPhone-van-iemand", "2.aaaa|bbbb|cccc")
    await _key(jonas, "unlock", "Windows-Hello-thuis", "2.dddd|eeee|ffff")
    # Zonder ingepakte user key opent een passkey niets: telt niet mee.
    await _key(jonas, "unlock", "Half-gekoppeld")

    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    by_mail = {i["email"]: i for i in r.json()["items"]}
    j, b = by_mail["jonas@example.com"], by_mail["bob@example.com"]
    assert (j["security_keys"], j["unlock_passkeys"]) == (1, 2)
    assert (b["security_keys"], b["unlock_passkeys"]) == (0, 0)
    totals = r.json()["totals"]
    assert totals["with_unlock_passkey"] == 1 and totals["with_2fa"] == 1
    for name in ("YubiKey", "iPhone", "Windows-Hello", "Half-gekoppeld", "aaaa", "dddd"):
        assert name not in r.text
