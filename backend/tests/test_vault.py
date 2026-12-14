"""Fase 2: kluis voor Bitwarden-clients (activeren, inloggen, sync, items, mappen)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from tests.bw_crypto import Account, new_enrollment, unwrap_user_key

PASSWORD = "correct horse battery staple"


async def enroll(client, sub: str, email: str | None = None) -> Account:
    await client.login(sub, email=email)
    account, payload = new_enrollment(email or f"{sub}@example.com", PASSWORD)
    r = await client.post_json("/api/v1/me/vault", payload)
    assert r.status_code == 201, r.text
    return account


async def token(client, email: str, password_hash: str, identifier: str = "dev-1", **extra) -> httpx.Response:
    form = {
        "grant_type": "password",
        "username": email,
        "password": password_hash,
        "scope": "api offline_access",
        "client_id": "cli",
        "deviceType": "25",
        "deviceIdentifier": identifier,
        "deviceName": "linux",
        **extra,
    }
    return await client.post("/identity/connect/token", data=form)


async def bearer(client, account: Account, identifier: str = "dev-1") -> dict[str, str]:
    r = await token(client, account.email, account.password_hash, identifier)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def jwt_claims(access_token: str) -> dict:
    body = access_token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def login_item(account: Account, name: str, username: str, password: str, **extra) -> dict:
    return {
        "type": 1,
        "name": account.enc(name),
        "notes": None,
        "favorite": False,
        "folderId": None,
        "organizationId": None,
        "reprompt": 0,
        "login": {
            "username": account.enc(username),
            "password": account.enc(password),
            "uris": [{"uri": account.enc("https://grafana.example.com"), "match": None}],
            "totp": None,
        },
        "fields": [],
        **extra,
    }


async def test_status_and_enroll(make_client):
    c = await make_client()
    await c.login("jonas", email="Jonas@Example.com")
    st = (await c.get("/api/v1/me/vault")).json()
    assert st["enrolled"] is False
    assert st["email"] == "jonas@example.com"
    assert st["blocked_reason"] is None

    account, payload = new_enrollment("jonas@example.com", PASSWORD)
    r = await c.post_json("/api/v1/me/vault", {**payload, "salt": "other@example.com"})
    assert r.status_code == 422
    r = await c.post_json("/api/v1/me/vault", {**payload, "kdf_iterations": 100_000})
    assert r.status_code == 422
    r = await c.post_json("/api/v1/me/vault", {**payload, "user_key": "not-an-encstring"})
    assert r.status_code == 422
    # Zonder CSRF-header geweigerd (cookie-authenticatie)
    r = await c.post("/api/v1/me/vault", json=payload)
    assert r.status_code == 403

    r = await c.post_json("/api/v1/me/vault", payload)
    assert r.status_code == 201, r.text
    st = r.json()
    assert st["enrolled"] is True and st["kdf_iterations"] == 600_000
    r = await c.post_json("/api/v1/me/vault", payload)
    assert r.status_code == 409


async def test_email_belongs_to_one_vault(make_client):
    a = await make_client()
    await enroll(a, "alice", email="shared@example.com")
    b = await make_client()
    await b.login("bob", email="shared@example.com")
    st = (await b.get("/api/v1/me/vault")).json()
    assert st["blocked_reason"]
    _, payload = new_enrollment("shared@example.com", PASSWORD)
    r = await b.post_json("/api/v1/me/vault", payload)
    assert r.status_code == 409


PBKDF2_DEFAULT = {"kdfType": 0, "iterations": 600000, "memory": None, "parallelism": None}
ARGON2_DEFAULT = {"kdfType": 1, "iterations": 3, "memory": 64, "parallelism": 4}


async def test_prelogin_does_not_reveal_accounts(make_client):
    c = await make_client()
    await enroll(c, "jonas")
    for path in ("/identity/accounts/prelogin/password", "/identity/accounts/prelogin"):
        known = (await c.post(path, json={"email": "Jonas@example.com"})).json()
        assert known["kdfSettings"] == PBKDF2_DEFAULT
        assert known["salt"] == "jonas@example.com"
        assert known["kdfIterations"] == 600000

        # Backlog 157: een onbekend adres krijgt een van de instellingen die een echt account heeft,
        # vast per adres (hoofdletters en spaties maken geen verschil), met het adres als salt.
        unknown = (await c.post(path, json={"email": "nobody@example.com"})).json()
        again = (await c.post(path, json={"email": " Nobody@Example.com "})).json()
        assert unknown == again
        assert unknown["kdfSettings"] in (PBKDF2_DEFAULT, ARGON2_DEFAULT)
        assert unknown["salt"] == "nobody@example.com"
        assert unknown["kdf"] == unknown["kdfSettings"]["kdfType"]
        assert unknown["kdfIterations"] == unknown["kdfSettings"]["iterations"]
        assert unknown["kdfMemory"] == unknown["kdfSettings"]["memory"]


async def test_prelogin_of_unknown_addresses_mixes_pbkdf2_and_argon2(make_client):
    """Een account met Argon2id valt niet meer op: onbekende adressen krijgen soms ook Argon2id."""
    c = await make_client()
    seen = []
    for n in range(30):
        r = await c.post("/identity/accounts/prelogin/password", json={"email": f"x{n}@example.com"})
        assert r.status_code == 200
        seen.append(r.json()["kdfSettings"])
    assert PBKDF2_DEFAULT in seen and ARGON2_DEFAULT in seen
    assert all(s in (PBKDF2_DEFAULT, ARGON2_DEFAULT) for s in seen)


async def test_prelogin_of_an_argon2_account_returns_its_own_settings(make_client):
    from app.services.vault_auth import unknown_prelogin

    c = await make_client()
    await c.login("argon")
    account, payload = new_enrollment("argon@example.com", PASSWORD)
    payload |= {"kdf": 1, "kdf_iterations": 4, "kdf_memory": 128, "kdf_parallelism": 2}
    assert (await c.post_json("/api/v1/me/vault", payload)).status_code == 201
    pre = (await c.post("/identity/accounts/prelogin/password", json={"email": "argon@example.com"})).json()
    assert pre["kdfSettings"] == {"kdfType": 1, "iterations": 4, "memory": 128, "parallelism": 2}

    # Het antwoord voor een onbekend adres hangt af van de serversleutel, niet enkel van het adres.
    picks = {unknown_prelogin("a" * 40, f"y{n}@example.com").kdf for n in range(30)}
    other = {unknown_prelogin("b" * 40, f"y{n}@example.com").kdf for n in range(30)}
    assert picks == other == {0, 1}
    assert [unknown_prelogin("a" * 40, f"y{n}@example.com").kdf for n in range(30)] != [
        unknown_prelogin("b" * 40, f"y{n}@example.com").kdf for n in range(30)
    ]


async def test_login_returns_keys_and_jwt(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    anon = await make_client()

    r = await token(anon, account.email, "d3Jvbmc=")
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_grant"
    assert r.json()["ErrorModel"]["Message"]
    r = await token(anon, "nobody@example.com", account.password_hash)
    assert r.status_code == 400

    r = await token(anon, "JONAS@example.com", account.password_hash)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token_type"] == "Bearer" and body["refresh_token"]
    assert body["Kdf"] == 0 and body["KdfIterations"] == 600000
    unlock = body["UserDecryptionOptions"]["MasterPasswordUnlock"]
    assert unlock["salt"] == "jonas@example.com"
    # De client kan de user key uitpakken met zijn master key
    assert unwrap_user_key(account.mkey, body["Key"]) == account.user_key
    assert body["AccountKeys"]["publicKeyEncryptionKeyPair"]["wrappedPrivateKey"] == body["PrivateKey"]
    claims = jwt_claims(body["access_token"])
    me = (await c.get("/api/v1/me")).json()
    assert claims["sub"] == me["id"]
    assert claims["email"] == "jonas@example.com"
    assert claims["premium"] is True

    # Refresh levert een nieuw access token voor hetzelfde apparaat
    r = await anon.post(
        "/identity/connect/token",
        data={"grant_type": "refresh_token", "refresh_token": body["refresh_token"], "client_id": "cli"},
    )
    assert r.status_code == 200, r.text
    assert jwt_claims(r.json()["access_token"])["device"] == claims["device"]

    st = (await c.get("/api/v1/me/vault")).json()
    assert [d["type_name"] for d in st["devices"]] == ["Linux-CLI"]


async def test_sync_and_item_lifecycle(admin, make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account)

    sync = (await c.get("/api/sync", headers=h)).json()
    assert sync["ciphers"] == [] and sync["folders"] == []
    assert sync["profile"]["email"] == "jonas@example.com"
    assert sync["profile"]["key"]
    rev0 = (await c.get("/api/accounts/revision-date", headers=h)).json()

    folder = (await c.post("/api/folders", json={"name": account.enc("Infra")}, headers=h)).json()
    item = login_item(account, "Grafana", "admin", "s3cret!", folderId=folder["id"])
    r = await c.post("/api/ciphers", json=item, headers=h)
    assert r.status_code == 200, r.text
    cipher = r.json()
    assert cipher["folderId"] == folder["id"]
    assert account.dec(cipher["name"]) == "Grafana"
    assert account.dec(cipher["login"]["password"]) == "s3cret!"
    assert (await c.get("/api/accounts/revision-date", headers=h)).json() > rev0

    # Bijwerken met een verouderde revisiedatum wordt geweigerd
    stale = {
        **login_item(account, "Grafana", "admin", "nieuw"),
        "lastKnownRevisionDate": "2020-01-01T00:00:00Z",
    }
    r = await c.put(f"/api/ciphers/{cipher['id']}", json=stale, headers=h)
    assert r.status_code == 400
    assert "message" in r.json()
    fresh = {
        **login_item(account, "Grafana", "admin", "nieuw"),
        "lastKnownRevisionDate": cipher["revisionDate"],
    }
    r = await c.put(f"/api/ciphers/{cipher['id']}", json=fresh, headers=h)
    assert r.status_code == 200, r.text
    assert account.dec(r.json()["login"]["password"]) == "nieuw"
    assert r.json()["folderId"] is None

    # Prullenbak, terugzetten, definitief verwijderen
    assert (await c.put(f"/api/ciphers/{cipher['id']}/delete", headers=h)).status_code == 200
    synced = (await c.get("/api/sync", headers=h)).json()["ciphers"]
    assert synced[0]["deletedDate"] is not None
    assert (await c.put(f"/api/ciphers/{cipher['id']}/restore", headers=h)).json()["deletedDate"] is None
    assert (await c.delete(f"/api/ciphers/{cipher['id']}", headers=h)).status_code == 200
    assert (await c.get(f"/api/ciphers/{cipher['id']}", headers=h)).status_code == 404

    # Map verwijderen
    assert (await c.delete(f"/api/folders/{folder['id']}", headers=h)).status_code == 200
    assert (await c.get("/api/sync", headers=h)).json()["folders"] == []

    st = (await c.get("/api/v1/me/vault")).json()
    assert st["item_count"] == 0

    actions = [
        e["action"] for e in (await admin.get("/api/v1/audit", params={"action": "vault."})).json()["items"]
    ]
    assert {
        "vault.enroll",
        "vault.login",
        "vault.item.create",
        "vault.item.update",
        "vault.item.delete",
    } <= set(actions)


async def test_unknown_fields_survive_round_trip(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account)
    item = login_item(account, "Note", "", "", type=2, secureNote={"type": 0}, futureField={"x": 1})
    item.pop("login")
    r = await c.post("/api/ciphers", json=item, headers=h)
    assert r.status_code == 200, r.text
    got = (await c.get(f"/api/ciphers/{r.json()['id']}", headers=h)).json()
    assert got["type"] == 2 and got["secureNote"] == {"type": 0} and got["futureField"] == {"x": 1}

    r = await c.post(
        "/api/ciphers", json={**item, "organizationId": "00000000-0000-0000-0000-000000000001"}, headers=h
    )
    assert r.status_code == 400


async def test_users_cannot_see_each_others_items(make_client):
    a = await make_client()
    alice = await enroll(a, "alice")
    ha = await bearer(a, alice)
    cipher = (await a.post("/api/ciphers", json=login_item(alice, "x", "y", "z"), headers=ha)).json()

    b = await make_client()
    bob = await enroll(b, "bob")
    hb = await bearer(b, bob)
    assert (await b.get(f"/api/ciphers/{cipher['id']}", headers=hb)).status_code == 404
    assert (await b.put(f"/api/ciphers/{cipher['id']}/delete", headers=hb)).status_code == 404
    assert (await b.get("/api/sync", headers=hb)).json()["ciphers"] == []


async def test_bad_tokens_rejected(make_client):
    c = await make_client()
    assert (await c.get("/api/sync")).status_code == 401
    assert (await c.get("/api/sync", headers={"Authorization": "Bearer nope"})).status_code == 401
    account = await enroll(c, "jonas")
    h = await bearer(c, account)
    forged = h["Authorization"][:-4] + "AAAA"
    assert (await c.get("/api/sync", headers={"Authorization": forged})).status_code == 401


async def test_revoked_device_and_deactivated_user_lose_access(admin, make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    r = await token(c, account.email, account.password_hash, "dev-1")
    refresh = r.json()["refresh_token"]
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    h2 = await bearer(c, account, "dev-2")

    devices = (await c.get("/api/v1/me/vault")).json()["devices"]
    assert len(devices) == 2
    r = await c.post_json(f"/api/v1/me/vault/devices/{devices[0]['id']}/revoke", {})
    assert r.status_code == 200 and r.json()["revoked_at"]
    statuses = {
        (await c.get("/api/sync", headers=h)).status_code,
        (await c.get("/api/sync", headers=h2)).status_code,
    }
    assert statuses == {200, 401}

    # Gedeactiveerd in VaultX: tokens, refresh en nieuwe logins werken niet meer
    me = (await c.get("/api/v1/me")).json()
    r = await admin.patch_json(f"/api/v1/users/{me['id']}", {"is_active": False})
    assert r.status_code == 200
    assert (await c.get("/api/sync", headers=h2)).status_code == 401
    r = await c.post(
        "/identity/connect/token",
        data={"grant_type": "refresh_token", "refresh_token": refresh, "client_id": "cli"},
    )
    assert r.status_code == 400
    r = await token(c, account.email, account.password_hash, "dev-3")
    assert r.status_code == 400
    assert "gedeactiveerd" in r.json()["ErrorModel"]["Message"]


async def test_reset_invalidates_tokens(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account)
    r = await c.post_json("/api/v1/me/vault/reset", {"master_password_hash": account.password_hash})
    assert r.status_code == 204
    assert (await c.get("/api/sync", headers=h)).status_code == 401
    assert (await c.get("/api/v1/me/vault")).json()["enrolled"] is False
    # Daarna opnieuw activeren kan
    _, payload = new_enrollment("jonas@example.com", "ander wachtwoord")
    assert (await c.post_json("/api/v1/me/vault", payload)).status_code == 201


async def test_reset_needs_master_password_or_fresh_login(make_client):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.core.db import get_sessionmaker
    from app.models import UserSession

    async def login_age(minutes: int) -> None:
        async with get_sessionmaker()() as db:
            created = datetime.now(UTC) - timedelta(minutes=minutes)
            await db.execute(update(UserSession).values(created_at=created))
            await db.commit()

    c = await make_client()
    account = await enroll(c, "jonas")
    # Fout master password: geweigerd, de kluis blijft
    wrong = base64.b64encode(b"x" * 32).decode()
    assert wrong != account.password_hash
    r = await c.post_json("/api/v1/me/vault/reset", {"master_password_hash": wrong})
    assert r.status_code == 422
    # Zonder master password: enkel kort na een nieuwe login (master password vergeten)
    await login_age(30)
    r = await c.post_json("/api/v1/me/vault/reset", {})
    assert r.status_code == 403
    assert (await c.get("/api/v1/me/vault")).json()["enrolled"] is True
    await login_age(1)
    assert (await c.post_json("/api/v1/me/vault/reset", {})).status_code == 204
    assert (await c.get("/api/v1/me/vault")).json()["enrolled"] is False


async def test_lockout_after_failed_logins(make_client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "vault_max_failed_logins", 3)
    c = await make_client()
    account = await enroll(c, "jonas")
    for _ in range(3):
        assert (await token(c, account.email, "d3Jvbmc=")).status_code == 400
    r = await token(c, account.email, account.password_hash)
    assert r.status_code == 400
    assert r.json()["error_description"] == "account_locked"


async def test_config_and_registration(make_client):
    c = await make_client()
    cfg = (await c.get("/api/config")).json()
    assert cfg["server"]["name"] == "VaultX"
    assert cfg["environment"]["identity"].endswith("/identity")
    assert cfg["settings"]["disableUserRegistration"] is True
    r = await c.post("/identity/accounts/register/send-verification-email", json={"email": "x@example.com"})
    assert r.status_code == 400
    assert "/vault" in r.json()["message"]
    r = await c.post("/identity/connect/token", data={"grant_type": "implicit", "client_id": "x"})
    assert r.json()["error"] == "unsupported_grant_type"
    # authorization_code is enkel voor de Bitwarden-apps via Authentik (backlog 177).
    r = await c.post("/identity/connect/token", data={"grant_type": "authorization_code", "client_id": "x"})
    assert r.json()["error"] == "invalid_client"
    # client_credentials (`bw login --apikey`) bestaat sinds backlog 22, maar zonder geheim: geweigerd.
    r = await c.post("/identity/connect/token", data={"grant_type": "client_credentials", "client_id": "x"})
    assert r.json()["error"] == "invalid_request"


@pytest.mark.parametrize("path", ["/api/v1/me/vault"])
async def test_vault_api_requires_login(make_client, path):
    c = await make_client()
    assert (await c.get(path)).status_code == 401


async def test_user_key_id_backfill(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account)
    assert (await c.get("/api/sync", headers=h)).json()["userDecryption"]["userKeyId"] is None
    r = await c.post("/api/accounts/key-management/user-key-id", json={"userKeyId": "a1b2-c3"}, headers=h)
    assert r.status_code == 200, r.text
    assert (await c.get("/api/sync", headers=h)).json()["userDecryption"]["userKeyId"] == "a1b2-c3"
    r = await c.post("/api/accounts/key-management/user-key-id", json={"userKeyId": "<script>"}, headers=h)
    assert r.status_code == 400


async def test_enroll_needs_verified_email(admin, make_client):
    """Controle 2, punt 10: geen kluis op een e-mailadres dat Authentik niet als geverifieerd meldt."""
    c = await make_client()
    await c.login("mallory", email="jonas@example.com", extra={"email_verified": False})
    st = (await c.get("/api/v1/me/vault")).json()
    assert "geverifieerd" in (st["blocked_reason"] or "")
    _, payload = new_enrollment("jonas@example.com", PASSWORD)
    r = await c.post_json("/api/v1/me/vault", payload)
    assert r.status_code == 422 and "geverifieerd" in r.text
    # Zodra Authentik het adres als geverifieerd meldt, lukt het wel.
    await c.login("mallory", email="jonas@example.com")
    assert (await c.post_json("/api/v1/me/vault", payload)).status_code == 201


async def test_client_version_per_device(make_client):
    """Backlog 86: de Bitwarden-apps melden hun versie (Bitwarden-Client-Version) bij login en verversen."""
    c = await make_client()
    account = await enroll(c, "versie")
    form = {
        "grant_type": "password",
        "username": account.email,
        "password": account.password_hash,
        "scope": "api offline_access",
        "client_id": "browser",
        "deviceType": "8",
        "deviceIdentifier": "edge-1",
        "deviceName": "edge",
    }
    r = await c.post(
        "/identity/connect/token",
        data=form,
        headers={"Bitwarden-Client-Version": "2026.11.0", "Bitwarden-Client-Name": "browser"},
    )
    assert r.status_code == 200, r.text
    refresh = r.json()["refresh_token"]
    devices = (await c.get("/api/v1/me/vault")).json()["devices"]
    assert [(d["client_version"], d["client_name"]) for d in devices] == [("2026.11.0", "browser")]

    # Bijgewerkte extensie: verversen zet de nieuwe versie; rommel verandert niets.
    data = {"grant_type": "refresh_token", "client_id": "browser", "refresh_token": refresh}
    r = await c.post("/identity/connect/token", data=data, headers={"Bitwarden-Client-Version": "<b>"})
    assert r.status_code == 200, r.text
    assert (await c.get("/api/v1/me/vault")).json()["devices"][0]["client_version"] == "2026.11.0"
    r = await c.post("/identity/connect/token", data=data, headers={"Bitwarden-Client-Version": "2026.12.1"})
    assert r.status_code == 200, r.text
    dev = (await c.get("/api/v1/me/vault")).json()["devices"][0]
    assert (dev["client_version"], dev["client_name"]) == ("2026.12.1", "browser")

    # Zonder header (oude client): geen versie, geen fout.
    r = await c.post(
        "/identity/connect/token", data={**form, "deviceIdentifier": "cli-1", "deviceName": "cli"}
    )
    assert r.status_code == 200, r.text
    by_name = {d["name"]: d["client_version"] for d in (await c.get("/api/v1/me/vault")).json()["devices"]}
    assert by_name == {"edge": "2026.12.1", "cli": None}


def _bitwarden_tested_script():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "bitwarden_tested.py"
    spec = importlib.util.spec_from_file_location("bitwarden_tested", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tested_bitwarden_version_matches_ci():
    import re
    from pathlib import Path

    from app.services.vault_auth import BITWARDEN_TESTED

    root = Path(__file__).resolve().parents[2]
    pinned = (root / ".github" / "bitwarden-cli-version").read_text().strip()
    assert pinned == BITWARDEN_TESTED, (
        "BITWARDEN_TESTED in vault_auth.py gelijk zetten met .github/bitwarden-cli-version "
        "(python .github/scripts/bitwarden_tested.py <versie> doet beide)"
    )
    assert _bitwarden_tested_script().current(root) == BITWARDEN_TESTED
    # De docs noemen dezelfde geteste versie (het script hoogt ze mee op).
    mentions = _bitwarden_tested_script().doc_mentions(root)
    assert set(mentions) == set(_bitwarden_tested_script().DOCS)
    for rel, found in mentions.items():
        assert found and set(found) == {BITWARDEN_TESTED}, f"{rel} noemt {found}"
    # CI leest de versie uit dat bestand; geen tweede vaste versie in een workflow (backlog 112: die
    # mag de workflow die ophoogt niet pushen). De CI-workflows staan enkel in de ontwikkelrepo.
    ci = root / ".github" / "workflows" / "ci.yml"
    if not ci.exists():
        return
    for wf in (root / ".github" / "workflows").glob("*.yml"):
        assert not re.findall(r"@bitwarden/cli@[0-9]", wf.read_text()), f"vaste versie in {wf.name}"
    # Zonder installatiescripts (backlog 180, CVE-2026-42994: malware in een preinstall-script).
    assert (
        'npm install -g --ignore-scripts "@bitwarden/cli@$(cat .github/bitwarden-cli-version)"'
        in ci.read_text()
    )


def test_bitwarden_tested_script_bumps_both_together(tmp_path):
    """Backlog 112: de workflow bitwarden-latest hoogt de geteste versie op met dit script."""
    import shutil
    from pathlib import Path

    import pytest

    script = _bitwarden_tested_script()
    root = Path(__file__).resolve().parents[2]
    for rel in (script.VERSION_FILE, script.AUTH_FILE, *script.DOCS):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / rel, tmp_path / rel)
    old = script.current(tmp_path)

    def others() -> dict[str, list[str]]:
        """Versies in de docs buiten de plaatsen van DOCS (historische vermeldingen)."""
        return {
            rel: sorted(script.VERSION.findall(pattern.sub("", (tmp_path / rel).read_text())))
            for rel, pattern in script.DOCS.items()
        }

    history = others()
    assert any(history.values())  # docs/bitwarden.md: "CLI 2026.9.1 weigert in te loggen ..."
    year = int(old.split(".")[0])
    newer = f"{year + 1}.1.0"

    assert script.main([old, "--root", str(tmp_path)]) == 0  # al de geteste versie: niets
    assert script.bump(newer, tmp_path) is True
    assert (tmp_path / script.VERSION_FILE).read_text() == f"{newer}\n"
    assert f'BITWARDEN_TESTED = "{newer}"' in (tmp_path / script.AUTH_FILE).read_text()
    assert script.current(tmp_path) == newer
    # De docs gaan mee; een historische vermelding (andere zin) blijft staan.
    assert all(found and set(found) == {newer} for found in script.doc_mentions(tmp_path).values())
    assert others() == history
    # Ouder, onzin of iets dat in een branchnaam of shell kan ontsnappen: weigeren, niets wijzigen.
    for bad in (old, "latest", f"{newer};echo x", "2026.1", "1.2.3", f"{newer}\nx"):
        with pytest.raises(script.Fout):
            script.bump(bad, tmp_path)
        assert script.main([bad, "--root", str(tmp_path)]) == 1
    assert script.current(tmp_path) == newer
    # Lopen de twee bestanden uiteen, dan weigert het script ook.
    (tmp_path / script.VERSION_FILE).write_text(f"{old}\n")
    with pytest.raises(script.Fout, match="verschillen"):
        script.current(tmp_path)


async def test_old_bitwarden_client_is_flagged(make_client):
    """Backlog 99: een Bitwarden-app ouder dan de versie die CI test, krijgt een melding."""
    from app.services.vault_auth import BITWARDEN_TESTED, bitwarden_outdated

    assert bitwarden_outdated("2025.1.0", "browser") and bitwarden_outdated("2026.9.0-beta", "cli")
    assert not bitwarden_outdated(BITWARDEN_TESTED, "browser")
    assert not bitwarden_outdated("2027.1.0", "browser") and not bitwarden_outdated(None, "browser")
    assert not bitwarden_outdated("0.1.0", "vaultx-sync")  # VaultX Sync heeft eigen versies

    c = await make_client()
    account = await enroll(c, "oud")
    for ident, version in (("oud-1", "2024.6.0"), ("nieuw-1", "2099.1.0")):
        r = await c.post(
            "/identity/connect/token",
            data={
                "grant_type": "password",
                "username": account.email,
                "password": account.password_hash,
                "scope": "api offline_access",
                "client_id": "desktop",
                "deviceType": "7",
                "deviceIdentifier": ident,
                "deviceName": ident,
            },
            headers={"Bitwarden-Client-Version": version, "Bitwarden-Client-Name": "desktop"},
        )
        assert r.status_code == 200, r.text
    devices = {d["name"]: d for d in (await c.get("/api/v1/me/vault")).json()["devices"]}
    assert devices["oud-1"]["outdated"] and devices["oud-1"]["tested_version"] == BITWARDEN_TESTED
    assert not devices["nieuw-1"]["outdated"] and devices["nieuw-1"]["tested_version"] is None
