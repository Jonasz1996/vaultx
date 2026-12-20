"""Backlog 221: een andere VAULTX_SECRET_KEY (terugzetting met een andere env-file, een nieuwe sleutel, of
een node met een andere sleutel).

Wat blijft werken: de kluis, sessies van de webapp, de Bitwarden-apps via hun refresh token, wachtwoord
en master password, herstelcodes. Wat opnieuw moet: wat VaultX zelf met de sleutel versleutelde
(Integraties, NPM, automatische login, LDAP-bind, authenticator-apps, API-sleutels) en wachtwoorden van
Sends. Nooit een interne fout, een onleesbaar geheim telt niet als foute poging, en `doctor` zegt wat
er niet opengaat. De geheimen worden via de echte code bewaard, zodat de contexten van de controle
mee nagekeken worden.
"""

from __future__ import annotations

import time

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.i18n import translate
from app.core.security import seal_secret
from app.models import AuditLog, LdapSetup, User, VaultAccount
from app.services import secret_check, totp
from app.services.doctor import INFO, OK, WARN, run_checks
from app.services.ldap_outpost import LdapOutpostService
from tests.test_app_login import REDIRECT, _org_app
from tests.test_bitwarden_parity import _enable_2fa
from tests.test_login_totp import _next_code
from tests.test_password_login import PW, create, pw_login
from tests.test_vault import enroll, token
from tests.test_vault_api_key import _apikey_login
from tests.test_vault_sends import _body, _open

OTHER = "een-heel-andere-sleutel-dan-voorheen-0123456789"


@pytest.fixture
def new_key(monkeypatch):
    """Zoals een herstart met een andere sleutel: VaultX leest de sleutel bij elke aanvraag."""

    def swap() -> None:
        monkeypatch.setattr(get_settings(), "secret_key", SecretStr(OTHER))

    return swap


async def _vault_account(email: str) -> VaultAccount:
    async with get_sessionmaker()() as db:
        user = await db.scalar(select(User).where(User.email == email))
        return await db.get(VaultAccount, user.id)


async def test_vault_sessions_and_apps_keep_working(make_client, new_key):
    c = await make_client()
    account = await enroll(c, "jonas")
    r = await token(c, account.email, account.password_hash)
    assert r.status_code == 200, r.text
    access, refresh = r.json()["access_token"], r.json()["refresh_token"]
    bw = {"Authorization": f"Bearer {access}"}
    note = {"type": 2, "name": "2.a|b|c", "secureNote": {"type": 0}}
    assert (await c.post("/api/ciphers", json=note, headers=bw)).status_code == 200
    send = (await c.post("/api/sends", json=_body(password="cHJvb2Y=", authType=1), headers=bw)).json()
    anon = await make_client()
    assert (await _open(anon, send["accessId"], "cHJvb2Y=")).status_code == 200

    new_key()

    # De sessie van de webapp staat als hash in de database: blijft geldig.
    assert (await c.get("/api/v1/me")).status_code == 200
    # Het access token is met de oude sleutel ondertekend; de app ververst het met haar refresh token
    # (ook een hash), zonder opnieuw in te loggen.
    assert (await c.get("/api/sync", headers=bw)).status_code == 401
    form = {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": "cli"}
    r = await c.post("/identity/connect/token", data=form)
    assert r.status_code == 200, r.text
    bw = {"Authorization": f"Bearer {r.json()['access_token']}"}
    sync = await c.get("/api/sync", headers=bw)
    assert sync.status_code == 200 and len(sync.json()["ciphers"]) == 1
    # Inloggen met het master password, zoals altijd.
    assert (await token(c, account.email, account.password_hash, "dev-2")).status_code == 200

    # Een Send met een wachtwoord gaat niet meer open (HMAC met een sleutel uit VAULTX_SECRET_KEY),
    # tot de eigenaar het wachtwoord opnieuw zet.
    assert (await _open(anon, send["accessId"], "cHJvb2Y=")).status_code == 400
    r = await c.put(f"/api/sends/{send['id']}", json=_body(password="cHJvb2Y=", authType=1), headers=bw)
    assert r.status_code == 200, r.text
    assert (await _open(await make_client(), send["accessId"], "cHJvb2Y=")).status_code == 200


async def test_vault_authenticator_needs_the_recovery_code(make_client, new_key):
    c = await make_client()
    account = await enroll(c, "jonas")
    secret, recovery = await _enable_2fa(c, account)
    # Een tweede account dat net een app aan het koppelen is.
    bob = await make_client()
    bob_account = await enroll(bob, "bob")
    r = await bob.post_json("/api/v1/me/vault/2fa/setup", {"master_password_hash": bob_account.password_hash})
    pending = r.json()["secret"]

    new_key()

    # Een juiste code is niet na te kijken: een uitleg (geen 500), en het telt niet als foute poging.
    for offset in range(11):
        code = totp.code_at(secret, time.time() + 30 * (offset + 1))
        r = await token(c, account.email, account.password_hash, twoFactorToken=code, twoFactorProvider="0")
        assert r.status_code == 400, r.text
        assert "VAULTX_SECRET_KEY" in r.json()["ErrorModel"]["Message"]
        assert "reset-vault-2fa" in r.json()["ErrorModel"]["Message"]
    stored = await _vault_account(account.email)
    assert stored.failed_logins == 0 and stored.locked_until is None
    # Uitzetten met een code kan dan ook niet, maar zegt waarom.
    body = {"master_password_hash": account.password_hash, "code": totp.code_at(secret)}
    r = await c.post_json("/api/v1/me/vault/2fa/disable", body)
    assert r.status_code == 422 and "herstelcode" in r.json()["detail"]
    # De herstelcode is een hash: werkt, en zet de tweede stap uit.
    r = await token(c, account.email, account.password_hash, twoFactorToken=recovery, twoFactorProvider="8")
    assert r.status_code == 200, r.text
    assert (await token(c, account.email, account.password_hash, "dev-3")).status_code == 200

    # De koppeling in afwachting: opnieuw beginnen.
    r = await bob.post_json("/api/v1/me/vault/2fa/enable", {"code": totp.code_at(pending)})
    assert r.status_code == 422 and "Begin opnieuw" in r.json()["detail"]
    _, _ = await _enable_2fa(bob, bob_account)

    async with get_sessionmaker()() as db:
        reasons = [
            a.details.get("reason")
            for a in await db.scalars(select(AuditLog).where(AuditLog.action == "vault.login"))
        ]
    assert "tweede stap niet te openen (VAULTX_SECRET_KEY)" in reasons


async def test_vaultx_login_authenticator_needs_the_recovery_code(admin, make_client, new_key):
    await create(admin)
    c = await make_client()
    await pw_login(c, "carol")
    started = (await c.post_json("/api/v1/me/login-totp/start", {"password": PW})).json()
    r = await c.post_json("/api/v1/me/login-totp/confirm", {"code": _next_code(started["secret"])})
    recovery = r.json()["recovery_code"]

    new_key()

    other = await make_client()
    step = (await pw_login(other, "carol")).json()
    assert step["totp"] is True
    for n in range(6):
        code = _next_code(started["secret"], totp.PERIOD * (n + 1))
        r = await other.post_json("/auth/password/second-step", {"ticket": step["ticket"], "code": code})
        assert r.status_code == 401 and "reset-login-2fa" in r.json()["detail"], r.text
    async with get_sessionmaker()() as db:
        carol = await db.scalar(select(User).where(User.username == "carol"))
        assert carol.failed_logins == 0 and carol.locked_until is None
    # Weghalen met een code: uitleg; met de herstelcode: lukt.
    r = await c.post_json("/api/v1/me/login-totp/remove", {"password": PW, "code": "123456"})
    assert r.status_code == 422 and "VAULTX_SECRET_KEY" in r.json()["detail"]
    r = await other.post_json(
        "/auth/password/second-step", {"ticket": step["ticket"], "recovery_code": recovery}
    )
    assert r.status_code == 200, r.text


async def test_api_key_says_to_renew(make_client, new_key):
    from tests.test_vault_orgs import _person

    jonas, account, _, _ = await _person(make_client, "jonas", [])
    key = (
        await jonas.post_json("/api/v1/me/vault/api-key", {"master_password_hash": account.password_hash})
    ).json()

    new_key()

    bot = await make_client()
    for _ in range(11):
        r = await _apikey_login(bot, key["client_id"], key["client_secret"])
        assert r.status_code == 400 and r.json()["error"] == "invalid_client"
        assert "Vernieuwen" in r.json()["ErrorModel"]["Message"]
    stored = await _vault_account(account.email)
    assert stored.failed_logins == 0 and stored.locked_until is None
    # Bekijken vervangt hem niet stilletjes (komt de oude sleutel terug, dan werkt hij weer).
    r = await jonas.post_json("/api/v1/me/vault/api-key", {"master_password_hash": account.password_hash})
    assert r.status_code == 422 and "Vernieuwen" in r.json()["detail"]
    r = await jonas.post_json(
        "/api/v1/me/vault/api-key", {"master_password_hash": account.password_hash, "rotate": True}
    )
    assert r.status_code == 200, r.text
    assert (await _apikey_login(bot, key["client_id"], r.json()["client_secret"])).status_code == 200


async def test_doctor_and_integrations_name_what_does_not_open(admin, make_client, fake_authentik, new_key):
    async def check():
        async with get_sessionmaker()() as db:
            [found] = await run_checks(db, get_settings(), only={"geheime-sleutel"})
        return found

    assert (await check()).level == INFO

    # Van elke soort één, bewaard via de code die ze ook gebruikt.
    org, _, base = await _org_app(admin, fake_authentik)
    assert (await admin.post_json(f"{base}/login", {"redirect_uris": [REDIRECT]})).status_code == 201
    npm = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "a@example.com",
        "secret": "npm-secret",
    }
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", npm)
    assert r.status_code == 201, r.text
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"oidc_new_accounts": True}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    async with get_sessionmaker()() as db:
        setup = LdapSetup(organization_id=org["id"], base_dn="dc=acme", access="organization")
        db.add(setup)
        await db.flush()
        svc = LdapOutpostService(db, get_settings())
        setup.bind_secret_ciphertext = seal_secret(
            get_settings().secret_key.get_secret_value(), "bind-pw", svc._context(setup.id)
        )
        await db.commit()
    c = await make_client()
    account = await enroll(c, "jonas")
    await _enable_2fa(c, account)
    await c.post_json("/api/v1/me/vault/api-key", {"master_password_hash": account.password_hash})
    await create(admin)
    carol = await make_client()
    await pw_login(carol, "carol")
    started = (await carol.post_json("/api/v1/me/login-totp/start", {"password": PW})).json()
    await carol.post_json("/api/v1/me/login-totp/confirm", {"code": _next_code(started["secret"])})

    async with get_sessionmaker()() as db:
        tallies = {t.kind.key: (t.total, t.unreadable) for t in await secret_check.scan(db, get_settings())}
    assert tallies == {k.key: (1, 0) for k in secret_check.KINDS}, "elke soort met de juiste context"
    found = await check()
    assert found.level == OK and found.message.startswith("7 ")

    new_key()

    found = await check()
    assert found.level == WARN, found
    assert found.message.startswith("7 van 7 geheimen gaan niet open")
    for kind in secret_check.KINDS:
        assert translate("nl", kind.label) in found.message
    assert "npm-secret" not in found.message and "bind-pw" not in found.message
    groups = (await admin.get("/api/v1/integrations")).json()["groups"]
    field = next(f for g in groups for f in g["fields"] if f["key"] == "oidc_new_accounts")
    assert field["source"] == "onleesbaar"
    # Opnieuw invullen lost het op.
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"oidc_new_accounts": True}},
        headers=admin.mutating_headers(),
    )
    field = next(f for g in r.json()["groups"] for f in g["fields"] if f["key"] == "oidc_new_accounts")
    assert field["source"] == "vaultx"
    async with get_sessionmaker()() as db:
        tallies = {t.kind.key: t.unreadable for t in await secret_check.scan(db, get_settings())}
    assert tallies["integraties"] == 0 and tallies["npm"] == 1
