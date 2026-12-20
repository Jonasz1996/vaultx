"""Grote update 18/12, punt 7: een herstelsleutel zet een nieuw master password zonder je items te
verliezen. VaultX ziet de sleutel nooit: enkel de ingepakte user key en een SHA-256 van het bewijs."""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import update

from app.core.db import get_sessionmaker
from app.models import VaultRecoveryKey
from tests.bw_crypto import decrypt, encrypt, master_key, master_password_hash, wrap_user_key
from tests.test_vault import bearer, enroll, login_item, token

URL = "/api/v1/me/vault/recovery-key"


def derive(raw: bytes) -> tuple[bytes, bytes]:
    """Zoals de webkluis (frontend/src/vault/recoveryKey.ts): HKDF-SHA256 zonder salt."""

    def hkdf(info: bytes, n: int) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=n, salt=None, info=info).derive(raw)

    return hkdf(b"vaultx-recovery-wrap", 64), hkdf(b"vaultx-recovery-auth", 32)


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


async def test_recovery_key_sets_a_new_master_password_and_keeps_the_items(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account)
    item = (
        await c.post("/api/ciphers", json=login_item(account, "NAS", "admin", "geheim"), headers=h)
    ).json()

    assert (await c.get(URL)).json() == {"exists": False, "valid": False, "created_at": None, "used_at": None}
    raw = os.urandom(32)
    wrap, auth = derive(raw)
    body = {
        "master_password_hash": account.password_hash,
        "enc_user_key": encrypt(account.user_key, wrap[:32], wrap[32:]),
        "auth": b64(auth),
    }
    wrong = {**body, "master_password_hash": master_password_hash(account.mkey, "fout")}
    assert (await c.post_json(URL, wrong)).status_code == 422
    r = await c.post_json(URL, body)
    assert r.status_code == 200, r.text
    assert r.json()["exists"] and r.json()["valid"]
    async with get_sessionmaker()() as db:
        row = await db.get(VaultRecoveryKey, (await c.get("/api/v1/me")).json()["id"])
        # Enkel een SHA-256 van het bewijs, niet het bewijs of de sleutel zelf.
        assert row.auth_hash == hashlib.sha256(auth).hexdigest()

    # Een foute sleutel: niets, en het telt.
    bad = {"auth": b64(derive(os.urandom(32))[1])}
    r = await c.post_json(f"{URL}/start", bad)
    assert r.status_code == 422 and ("not right" in r.text.lower() or "klopt niet" in r.text), r.text

    # De juiste: de ingepakte user key, die de browser met de herstelsleutel opent.
    r = await c.post_json(f"{URL}/start", {"auth": b64(auth)})
    assert r.status_code == 200, r.text
    assert decrypt(r.json()["enc_user_key"], wrap[:32], wrap[32:]) == account.user_key

    new_pw = "het nieuwe master password na herstel"
    mkey = master_key(new_pw, account.email)
    finish = {
        "auth": b64(auth),
        "kdf": 0,
        "kdf_iterations": 600_000,
        "master_password_hash": master_password_hash(mkey, new_pw),
        "user_key": wrap_user_key(mkey, account.user_key),
    }
    r = await c.post_json(f"{URL}/finish", finish)
    assert r.status_code == 200, r.text
    assert all(d["revoked_at"] for d in r.json()["devices"])
    # Oud master password weg, nieuw werkt, en het item is er nog (zelfde user key).
    assert (await token(c, account.email, account.password_hash)).status_code == 400
    r = await token(c, account.email, master_password_hash(mkey, new_pw), "dev-2")
    assert r.status_code == 200, r.text
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    sync = (await c.get("/api/sync", headers=h2)).json()
    assert [x["id"] for x in sync["ciphers"]] == [item["id"]]
    assert (await c.get(URL)).json()["used_at"]

    audit = (await admin.get("/api/v1/audit", params={"action": "vault.recovery_key.use"})).json()["items"]
    assert [a["outcome"] for a in audit] == ["success", "failure"], audit


async def test_recovery_key_needs_a_fresh_login_and_locks_after_five_wrong(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    raw = os.urandom(32)
    wrap, auth = derive(raw)
    body = {
        "master_password_hash": account.password_hash,
        "enc_user_key": encrypt(account.user_key, wrap[:32], wrap[32:]),
        "auth": b64(auth),
    }
    assert (await c.post_json(URL, body)).status_code == 200
    for _ in range(5):
        assert (await c.post_json(f"{URL}/start", {"auth": b64(os.urandom(32))})).status_code == 422
    r = await c.post_json(f"{URL}/start", {"auth": b64(auth)})
    assert r.status_code == 403, r.text

    # Na een sleutelrotatie (andere key_generation): ongeldig.
    async with get_sessionmaker()() as db:
        uid = (await c.get("/api/v1/me")).json()["id"]
        await db.execute(
            update(VaultRecoveryKey)
            .where(VaultRecoveryKey.user_id == uid)
            .values(key_generation=0, locked_until=None)
        )
        await db.commit()
    assert (await c.get(URL)).json()["valid"] is False
    r = await c.post_json(f"{URL}/start", {"auth": b64(auth)})
    assert r.status_code == 422 and ("rotation" in r.text.lower() or "rotatie" in r.text), r.text

    # Weghalen kan altijd.
    assert (await c.request("DELETE", URL, headers=c.mutating_headers())).status_code == 204
    assert (await c.get(URL)).json()["exists"] is False
