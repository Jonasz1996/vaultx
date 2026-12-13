"""Backlog 264: de kluis ontgrendelen met een passkey (PRF), plugin ``kluis-passkey``.

De browser pakt de user key in met de uitvoer van PRF; de server ziet die uitvoer nooit. Hier speelt
``PRF`` die uitvoer: de test pakt zelf in en uit, zoals de webinterface (HKDF-Expand "enc" en "mac").
"""

from __future__ import annotations

import json
import os
import time

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import AuditLog, WebAuthnCredential
from app.services.passkey_unlock import PRF_SALT, b64url
from tests.bw_crypto import decrypt, encrypt, master_key, master_password_hash, stretch, unwrap_user_key
from tests.soft_webauthn import SoftKey
from tests.test_bitwarden_parity import _enable_2fa
from tests.test_link_archive import _plugins
from tests.test_vault import bearer, enroll, jwt_claims

VAULT = "/api/v1/me/vault"
BASE = f"{VAULT}/unlock-passkeys"
# Wat de passkey bij elke aanmelding voor de vaste invoer teruggeeft. Blijft in de browser.
PRF = os.urandom(32)
# Wat een browser in clientExtensionResults zou meesturen: de server mag het nergens bewaren.
LEAK = "PRF-UITVOER-DIE-NOOIT-OP-DE-SERVER-MAG-KOMEN"


def prf_wrap(user_key: bytes, prf: bytes = PRF) -> str:
    return encrypt(user_key, *stretch(prf))


def prf_unwrap(wrapped: str, prf: bytes = PRF) -> bytes:
    return decrypt(wrapped, *stretch(prf))


async def add_passkey(c, account, key: SoftKey, name: str = "Telefoon", **proof) -> dict:
    r = await c.post_json(f"{BASE}/options", {"master_password_hash": account.password_hash, **proof})
    assert r.status_code == 200, r.text
    body = r.json()
    options = body["options"]
    assert options["authenticatorSelection"]["userVerification"] == "required"
    assert options["authenticatorSelection"]["residentKey"] == "preferred"
    assert options["extensions"] == {"prf": {}} and body["prf_salt"]
    # De user key zoals /me/vault/unlock hem geeft: de browser opent hem met het master password.
    assert unwrap_user_key(account.mkey, body["user_key"]) == account.user_key
    credential = key.create(options, extension_results={"prf": {"enabled": True, "results": {"first": LEAK}}})
    r = await c.post_json(
        BASE, {"name": name, "credential": credential, "wrapped_user_key": prf_wrap(account.user_key)}
    )
    assert r.status_code == 201, r.text
    return r.json()


async def assertion(c, key: SoftKey) -> dict:
    r = await c.post_json(f"{BASE}/challenge", {})
    assert r.status_code == 200, r.text
    options = r.json()["options"]
    assert options["userVerification"] == "required"
    assert options["extensions"] == {"prf": {"eval": {"first": b64url(PRF_SALT)}}}
    answer = key.get(options)
    answer["clientExtensionResults"] = {"prf": {"results": {"first": LEAK}}}
    return answer


async def grant(c, email: str, answer: dict, *, client_id: str = "web", identifier: str = "webkluis-1"):
    return await c.post(
        "/identity/connect/token",
        data={
            "grant_type": "webauthn",
            "username": email,
            "deviceResponse": json.dumps(answer),
            "scope": "api offline_access",
            "client_id": client_id,
            "deviceType": "9",
            "deviceIdentifier": identifier,
            "deviceName": "VaultX-webkluis (Chrome)",
        },
    )


async def unlock_rows() -> list[WebAuthnCredential]:
    async with get_sessionmaker()() as db:
        return list(
            (await db.scalars(select(WebAuthnCredential).where(WebAuthnCredential.scope == "unlock"))).all()
        )


async def audit_rows() -> list[AuditLog]:
    async with get_sessionmaker()() as db:
        return list((await db.scalars(select(AuditLog).order_by(AuditLog.id))).all())


async def test_off_by_default(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    assert (await c.get(VAULT)).json()["unlock_passkeys"] == []
    r = await c.post_json(f"{BASE}/options", {"master_password_hash": account.password_hash})
    assert r.status_code == 404 and "staat uit" in r.text
    r = await grant(c, account.email, {"id": "x"})
    assert r.status_code == 400 and r.json()["error_description"] == "passkey_off"


async def test_add_and_unlock_the_web_vault(admin, make_client):
    await _plugins(admin, kluis_passkey=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    key = SoftKey(uv=True)
    added = await add_passkey(c, account, key)
    assert added["name"] == "Telefoon" and added["last_used_at"] is None
    status = (await c.get(VAULT)).json()
    assert [k["name"] for k in status["unlock_passkeys"]] == ["Telefoon"]
    assert status["security_keys"] == [] and status["two_factor_enabled"] is False
    assert [k["id"] for k in (await c.get(BASE)).json()] == [added["id"]]

    answer = await assertion(c, key)
    r = await grant(c, account.email, answer)
    assert r.status_code == 200, r.text
    body = r.json()
    # De ingepakte user key van deze passkey, en de gewone (met de master key) voor "master password
    # opnieuw vragen" en noodtoegang in de webkluis.
    assert prf_unwrap(body["VaultxPasskeyKey"]) == account.user_key
    assert unwrap_user_key(account.mkey, body["Key"]) == account.user_key
    assert jwt_claims(body["access_token"])["email"] == account.email
    sync = await c.get("/api/sync", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert sync.status_code == 200

    # Hetzelfde antwoord nog eens: geweigerd (replay).
    r = await grant(c, account.email, answer)
    assert r.status_code == 400 and r.json()["error_description"] == "invalid_passkey"

    device = next(
        d for d in (await c.get(VAULT)).json()["devices"] if d["name"] == "VaultX-webkluis (Chrome)"
    )
    assert device["login_via"] == "passkey"
    logins = [a for a in await audit_rows() if a.action == "vault.login"]
    assert logins[-2].outcome == "success" and logins[-2].details["via"] == "passkey"
    assert logins[-2].details["passkey"] == "Telefoon"
    assert logins[-1].outcome == "failure"
    [row] = await unlock_rows()
    assert row.last_used_at is not None and row.wrapped_user_key.startswith("2.")
    # De PRF-uitvoer staat nergens: niet bij de passkey, niet in de auditlog.
    assert all(LEAK not in json.dumps(a.details or {}) for a in await audit_rows())
    assert LEAK not in json.dumps({k: str(v) for k, v in vars(row).items()})


async def test_only_with_user_verification_and_prf(admin, make_client):
    await _plugins(admin, kluis_passkey=True)
    c = await make_client()
    account = await enroll(c, "jonas")

    async def try_add(key: SoftKey, results: dict, wrapped: str | None = None):
        r = await c.post_json(f"{BASE}/options", {"master_password_hash": account.password_hash})
        assert r.status_code == 200, r.text
        credential = key.create(r.json()["options"], extension_results=results)
        return await c.post_json(
            BASE,
            {
                "name": "x",
                "credential": credential,
                "wrapped_user_key": wrapped or prf_wrap(account.user_key),
            },
        )

    # Zonder pincode of biometrie (UV): niet.
    r = await try_add(SoftKey(), {"prf": {"enabled": True}})
    assert r.status_code == 422 and "kon niet gekoppeld" in r.json()["detail"]
    # Een passkey zonder PRF kan niets ontgrendelen.
    r = await try_add(SoftKey(uv=True), {"prf": {"enabled": False}})
    assert r.status_code == 422 and "PRF" in r.json()["detail"]
    # Iets anders dan een versleutelde sleutel.
    r = await try_add(SoftKey(uv=True), {"prf": {"enabled": True}}, wrapped="gewoon tekst")
    assert r.status_code == 422
    assert await unlock_rows() == []
    # Fout master password: geen opties, en het telt mee voor de vergrendeling.
    r = await c.post_json(
        f"{BASE}/options", {"master_password_hash": "d3Jvbmd3cm9uZ3dyb25nd3Jvbmd3cm9uZ3dyb25nIQ=="}
    )
    assert r.status_code == 422
    assert (await c.get(VAULT)).json()["unlock_passkeys"] == []


async def test_second_step_needed_when_two_step_login_is_on(admin, make_client):
    from app.services import totp

    await _plugins(admin, kluis_passkey=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    secret, _ = await _enable_2fa(c, account)
    # Anders omzeilt een nieuwe passkey de tweede stap van de kluis.
    r = await c.post_json(f"{BASE}/options", {"master_password_hash": account.password_hash})
    assert r.status_code == 422
    r = await c.post_json(
        f"{BASE}/options", {"master_password_hash": account.password_hash, "code": "123456"}
    )
    assert r.status_code == 422
    key = SoftKey(uv=True)
    await add_passkey(c, account, key, code=totp.code_at(secret, time.time() + 30))
    # Ontgrendelen vraagt daarna geen tweede stap: de sessie en de passkey met UV zijn er al twee.
    r = await grant(c, account.email, await assertion(c, key))
    assert r.status_code == 200, r.text


async def test_notes_unlock_counts_failures(admin, make_client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "vault_max_failed_logins", 3)
    await _plugins(admin, kluis_passkey=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    key = SoftKey(uv=True)
    await add_passkey(c, account, key)

    r = await c.post_json(f"{BASE}/unlock", {"credential": await assertion(c, key)})
    assert r.status_code == 200, r.text
    assert prf_unwrap(r.json()["wrapped_user_key"]) == account.user_key
    assert r.json()["key_generation"] == 1
    opened = [a for a in await audit_rows() if a.action == "vault.unlock"]
    assert opened[-1].details == {"via": "passkey", "passkey": "Telefoon"}

    # Een andere sleutel met hetzelfde id: de handtekening klopt niet.
    stranger = SoftKey(uv=True)
    stranger.credential_id = key.credential_id
    for _ in range(3):
        r = await c.post_json(f"{BASE}/unlock", {"credential": await assertion(c, stranger)})
        assert r.status_code == 422
    r = await c.post_json(f"{BASE}/unlock", {"credential": await assertion(c, key)})
    assert r.status_code == 403
    r = await grant(c, account.email, await assertion(c, key))
    assert r.status_code == 400 and r.json()["error_description"] == "account_locked"


async def test_password_change_and_reset_remove_passkeys(admin, make_client):
    from tests.bw_crypto import wrap_user_key

    await _plugins(admin, kluis_passkey=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    key = SoftKey(uv=True)
    await add_passkey(c, account, key)
    new_pw = "een nieuw en lang master password"
    mkey = master_key(new_pw, account.email)
    body = {
        "current_master_password_hash": account.password_hash,
        "kdf": 0,
        "kdf_iterations": 600000,
        "kdf_memory": None,
        "kdf_parallelism": None,
        "master_password_hash": master_password_hash(mkey, new_pw),
        "user_key": wrap_user_key(mkey, account.user_key),
    }
    assert (await c.post_json(f"{VAULT}/password", body)).status_code == 200
    assert (await c.get(VAULT)).json()["unlock_passkeys"] == []
    assert (await c.post_json(f"{BASE}/challenge", {})).status_code == 404
    assert await unlock_rows() == []

    account.password, account.mkey = new_pw, mkey
    await add_passkey(c, account, SoftKey(uv=True))
    r = await c.post_json(f"{VAULT}/reset", {"master_password_hash": account.password_hash})
    assert r.status_code == 204
    assert await unlock_rows() == []


async def test_remove_and_other_users(admin, make_client):
    await _plugins(admin, kluis_passkey=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    key = SoftKey(uv=True)
    added = await add_passkey(c, account, key)

    other = await make_client()
    other_account = await enroll(other, "carol")
    # Geen passkey: geen challenge. Andermans passkey weghalen: niet gevonden.
    assert (await other.post_json(f"{BASE}/challenge", {})).status_code == 404
    assert (await other.delete_(f"{BASE}/{added['id']}")).status_code == 404
    # Jonas' antwoord helpt niet om als Carol binnen te raken.
    r = await grant(c, other_account.email, await assertion(c, key))
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    # Onbekend adres en andere clients dan de webkluis: niet.
    r = await grant(c, "niemand@example.com", await assertion(c, key))
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    r = await grant(c, account.email, await assertion(c, key), client_id="cli")
    assert r.status_code == 400 and r.json()["error"] == "invalid_client"
    # Een Bitwarden-token is geen VaultX-sessie.
    h = await bearer(c, account)
    fresh = await make_client()
    assert (await fresh.post(f"{BASE}/challenge", headers=h)).status_code == 401

    assert (await c.delete_(f"{BASE}/{added['id']}")).status_code == 204
    assert (await c.get(VAULT)).json()["unlock_passkeys"] == []
    removed = [a for a in await audit_rows() if a.action == "vault.passkey_unlock.remove"]
    assert removed[-1].details == {"name": "Telefoon"}
    adds = [a for a in await audit_rows() if a.action == "vault.passkey_unlock.add"]
    assert adds[-1].details == {"name": "Telefoon", "passkey": False, "passkey_id": added["id"]}


async def test_key_rotation_and_emergency_takeover_remove_passkeys(admin, make_client):
    """Een nieuwe sleutel voor de kluis of een overgenomen kluis: de ingepakte user keys passen niet
    meer of horen bij iemand die de kluis niet meer heeft, dus de passkeys gaan weg."""
    from tests.bw_crypto import unwrap_with, wrap_for, wrap_user_key
    from tests.test_key_rotation import ROT, _private_key, _user_id, commit_body, reenc, stage_all
    from tests.test_vault_emergency import BASE as EMERGENCY
    from tests.test_vault_emergency import _grant
    from tests.test_vault_orgs import _person

    await _plugins(admin, kluis_passkey=True)
    jonas, account, _, _ = await _person(make_client, "jonas", [])
    await add_passkey(jonas, account, SoftKey(uv=True))
    old, new = account.user_key, os.urandom(64)
    rid = (await jonas.post_json(ROT, {"master_password_hash": account.password_hash})).json()["id"]
    await stage_all(jonas, rid, old, new)
    private_key = reenc(old, new, await _private_key(await _user_id(jonas)))
    r = await jonas.post_json(f"{ROT}/{rid}/commit", commit_body(account, new, private_key))
    assert r.status_code == 200, r.text
    assert await unlock_rows() == []

    account.user_key = new
    await add_passkey(jonas, account, SoftKey(uv=True))
    bob, bob_account, bob_payload, _ = await _person(make_client, "bob", [])
    row_id, cand = await _grant(jonas, account, "bob@example.com", wait_days=1)
    body = {
        "grantee_id": cand["user_id"],
        "wait_days": 1,
        "key_encrypted": wrap_for(cand["public_key"], account.user_key),
        "fingerprint": cand["fingerprint"],
        "access_type": "takeover",
    }
    assert (await jonas.post_json(EMERGENCY, body)).status_code == 201
    await bob.post_json(f"{EMERGENCY}/{row_id}/request", {})
    await jonas.post_json(f"{EMERGENCY}/{row_id}/decision", {"approve": True})
    params = (await bob.get(f"{EMERGENCY}/{row_id}/takeover")).json()
    user_key = unwrap_with(bob_account, bob_payload["private_key"], params["key_encrypted"])
    new_pw = "nieuw wachtwoord voor jonas"
    mkey = master_key(new_pw, params["salt"], params["iterations"])
    takeover = {
        "master_password_hash": master_password_hash(mkey, new_pw),
        "user_key": wrap_user_key(mkey, user_key),
    }
    assert len(await unlock_rows()) == 1
    r = await bob.post_json(f"{EMERGENCY}/{row_id}/takeover", takeover)
    assert r.status_code == 200, r.text
    assert await unlock_rows() == []
