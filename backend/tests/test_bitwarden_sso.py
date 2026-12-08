"""Backlog 177: Bitwarden-apps via Authentik (eenmalige aanmelding, plugin bitwarden-sso)."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.core.security import new_token, pkce_challenge
from app.models import AuditLog, VaultSsoCode
from app.services import bitwarden_sso
from tests.conftest import EXTRA_ORIGIN, PUBLIC_URL
from tests.test_bitwarden_parity import _enable_2fa
from tests.test_vault import enroll, token

CLI = "http://localhost:8065"


async def _plugin(admin, on: bool = True) -> None:
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"bitwarden-sso": on}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text


def _authorize_params(client_id: str, redirect_uri: str, state: str, verifier: str) -> dict[str, str]:
    """Zoals de clients van Bitwarden /connect/authorize opbouwen (sso.component.ts, SsoUtils.kt)."""
    return {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "api offline_access",
        "state": state,
        "code_challenge": pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "response_mode": "query",
        "domain_hint": "vaultx",
        "ssoToken": "token-uit-prevalidate",
    }


async def _sso(
    browser,
    sub: str,
    *,
    client_id: str = "cli",
    redirect_uri: str = CLI,
    state: str | None = None,
    verifier: str | None = None,
    idp: dict | None = None,
) -> tuple[httpx.Response, str, str]:
    """De browser van de app: authorize, Authentik (nep), callback. Geeft (antwoord, state, verifier)."""
    state = state or new_token(32)
    verifier = verifier or new_token(48)
    browser.fake.next_claims = {
        "sub": sub,
        "email": f"{sub}@example.com",
        "email_verified": True,
        "preferred_username": sub,
        "name": sub.title(),
        "groups": [],
        **(idp or {}),
    }
    r = await browser.get(
        "/identity/connect/authorize", params=_authorize_params(client_id, redirect_uri, state, verifier)
    )
    assert r.status_code == 303, r.text
    idp_query = parse_qs(urlsplit(r.headers["location"]).query)
    # Dezelfde callback als de webinterface: in Authentik verandert niets.
    assert idp_query["redirect_uri"] == [f"{PUBLIC_URL}/auth/callback"], r.headers["location"]
    async with httpx.AsyncClient() as idp_client:
        r2 = await idp_client.get(r.headers["location"])
    callback = urlsplit(r2.headers["location"])
    assert callback.path == "/auth/callback"
    return await browser.get(f"{callback.path}?{callback.query}"), state, verifier


def _back(r: httpx.Response, redirect_uri: str, state: str) -> str:
    """De terugkeer naar de app: zijn eigen adres, zijn eigen state en een code."""
    assert r.status_code == 303, r.text
    assert r.headers["location"].startswith(redirect_uri + "?"), r.headers["location"]
    q = parse_qs(urlsplit(r.headers["location"]).query)
    assert q["state"] == [state]
    assert q["scope"] == ["api offline_access"]
    assert q["iss"] == [PUBLIC_URL]
    return q["code"][0]


async def _redeem(c, code: str, verifier: str, *, client_id: str = "cli", redirect_uri: str = CLI, **extra):
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "code_verifier": verifier,
        "redirect_uri": redirect_uri,
        "scope": "api offline_access",
        "client_id": client_id,
        "deviceType": "25",
        "deviceIdentifier": "sso-dev-1",
        "deviceName": "linux",
        **extra,
    }
    return await c.post("/identity/connect/token", data=form)


async def test_off_by_default(make_client):
    c = await make_client()
    await enroll(c, "jonas")
    r = await c.get("/identity/sso/prevalidate", params={"domainHint": "vaultx"})
    assert r.status_code == 400
    assert "staat uit" in r.json()["message"]
    r = await c.get(
        "/identity/connect/authorize", params=_authorize_params("cli", CLI, new_token(), new_token(48))
    )
    assert r.status_code == 303 and r.headers["location"] == "/login?error=bitwarden_sso_off"
    r = await _redeem(c, "bestaat-niet", new_token(48))
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    # De apps vragen de SSO-identificatie: 404 = "vraag ze zelf", zonder foutmelding in de app.
    r = await c.post("/api/organizations/domain/sso/verified", json={"email": "jonas@example.com"})
    assert r.status_code == 404


async def test_apps_get_the_identifier_for_any_address(make_client, admin):
    """Backlog 178: de app vult de SSO-identificatie zelf in, voor elk adres hetzelfde antwoord."""
    await _plugin(admin)
    anon = await make_client()  # de app is nog niet aangemeld
    known = await anon.post("/api/organizations/domain/sso/verified", json={"email": "Admin@Example.com"})
    unknown = await anon.post("/api/organizations/domain/sso/verified", json={"email": "niemand@elders.be"})
    empty = await anon.post("/api/organizations/domain/sso/verified", json={})
    assert known.status_code == unknown.status_code == empty.status_code == 200, known.text
    [entry] = known.json()["data"]
    assert entry == {
        "organizationName": "VaultX",
        "organizationIdentifier": bitwarden_sso.IDENTIFIER,
        "domainName": "example.com",
        "object": "verifiedOrganizationDomainSsoDetails",
    }
    assert unknown.json()["data"][0]["organizationIdentifier"] == "vaultx"
    assert unknown.json()["data"][0]["domainName"] == "elders.be"
    assert empty.json()["data"][0]["domainName"] == ""


async def test_cli_logs_in_via_authentik_then_unlocks_with_master_password(make_client, admin):
    await _plugin(admin)
    jonas = await make_client()
    account = await enroll(jonas, "jonas")

    browser = await make_client()  # de browser die `bw login --sso` opent: geen sessie in VaultX
    r = await browser.get("/identity/sso/prevalidate", params={"domainHint": "eender-wat"})
    assert r.status_code == 200 and r.json()["token"]
    r, state, verifier = await _sso(browser, "jonas")
    code = _back(r, CLI, state)
    # Geen sessie in de webinterface voor die browser.
    assert (await browser.get("/api/v1/me")).status_code == 401

    app = await make_client()  # de CLI zelf
    r = await _redeem(app, code, verifier)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["access_token"] and body["refresh_token"]
    # De kluis blijft versleuteld: de app krijgt de versleutelde user key en vraagt het master password.
    from tests.bw_crypto import unwrap_user_key

    assert unwrap_user_key(account.mkey, body["Key"]) == account.user_key
    assert body["UserDecryptionOptions"]["HasMasterPassword"] is True
    assert body["UserDecryptionOptions"]["MasterPasswordUnlock"]["salt"] == account.email

    # Eenmalig: dezelfde code nog eens werkt niet.
    r = await _redeem(app, code, verifier)
    assert r.status_code == 400 and "ongeldig of verlopen" in r.json()["ErrorModel"]["Message"]

    devices = (await jonas.get("/api/v1/me/vault")).json()["devices"]
    assert [(d["name"], d["login_via"]) for d in devices] == [("linux", "authentik")]
    async with get_sessionmaker()() as db:
        rows = (
            (await db.execute(select(AuditLog).where(AuditLog.action == "vault.login").order_by(AuditLog.id)))
            .scalars()
            .all()
        )
        assert rows[-1].outcome == "success" and rows[-1].details["via"] == "authentik"
        assert (await db.execute(select(VaultSsoCode))).scalars().all() == []

    # Gewoon inloggen met het master password blijft werken en zegt dat ook.
    r = await token(app, account.email, account.password_hash, "pw-dev")
    assert r.status_code == 200, r.text
    devices = (await jonas.get("/api/v1/me/vault")).json()["devices"]
    assert sorted(d["login_via"] for d in devices) == ["authentik", "wachtwoord"]


async def test_redirects_are_fixed_per_app(make_client, admin):
    await _plugin(admin)
    jonas = await make_client()
    await enroll(jonas, "jonas")
    browser = await make_client()
    bad = [
        ("cli", "https://evil.example/cb"),
        ("cli", "http://localhost:9999"),
        ("cli", "bitwarden://sso-callback"),
        ("mobile", "https://evil.example/sso-callback"),
        ("desktop", "https://evil.example"),
        ("browser", "https://evil.example/sso-connector.html"),
        ("browser", f"{PUBLIC_URL}/andere-pagina.html"),
        ("web", f"{PUBLIC_URL}/sso-connector.html"),
        ("connector", CLI),
    ]
    for client_id, redirect in bad:
        params = _authorize_params(client_id, redirect, new_token(), new_token(48))
        r = await browser.get("/identity/connect/authorize", params=params)
        assert r.status_code == 303, (client_id, redirect)
        assert r.headers["location"] == "/login?error=bitwarden_sso_request", (client_id, redirect)
    # Ook zonder PKCE (S256) of met een rare state niet.
    params = _authorize_params("cli", CLI, new_token(), new_token(48)) | {"code_challenge_method": "plain"}
    r = await browser.get("/identity/connect/authorize", params=params)
    assert r.headers["location"] == "/login?error=bitwarden_sso_request"
    params = _authorize_params("cli", CLI, "kort", new_token(48))
    r = await browser.get("/identity/connect/authorize", params=params)
    assert r.headers["location"] == "/login?error=bitwarden_sso_request"

    ok = [
        ("mobile", "bitwarden://sso-callback"),
        ("desktop", "bitwarden://sso-callback"),
        ("desktop", "http://localhost:8070"),
        ("browser", f"{PUBLIC_URL}/sso-connector.html"),
        ("browser", f"{EXTRA_ORIGIN.lower()}/sso-connector.html"),
    ]
    for client_id, redirect in ok:
        # De extensie zet ":clientId=browser" in de state, de webpagina "_identifier=..." erachter.
        state = new_token(32) + ":clientId=browser_identifier=vaultx"
        r, state, verifier = await _sso(
            browser, "jonas", client_id=client_id, redirect_uri=redirect, state=state
        )
        code = _back(r, redirect, state)
        app = await make_client()
        # Een andere app of terugkeer-URL dan bij authorize: geweigerd, en de code vervalt.
        other = "mobile" if client_id != "mobile" else "cli"
        r = await _redeem(app, code, verifier, client_id=other, redirect_uri=redirect)
        assert r.status_code == 400, (client_id, redirect)
        r = await _redeem(app, code, verifier, client_id=client_id, redirect_uri=redirect)
        assert r.status_code == 400 and r.json()["error"] == "invalid_grant", (client_id, redirect)

        r, state, verifier = await _sso(browser, "jonas", client_id=client_id, redirect_uri=redirect)
        code = _back(r, redirect, state)
        r = await _redeem(app, code, verifier, client_id=client_id, redirect_uri=redirect)
        assert r.status_code == 200, (client_id, redirect, r.text)


async def test_wrong_verifier_burns_the_code(make_client, admin):
    await _plugin(admin)
    jonas = await make_client()
    await enroll(jonas, "jonas")
    browser = await make_client()
    r, state, verifier = await _sso(browser, "jonas")
    code = _back(r, CLI, state)
    app = await make_client()
    r = await _redeem(app, code, new_token(48))
    assert r.status_code == 400
    # Wie de code onderschepte, heeft de verifier niet; de echte app moet opnieuw beginnen.
    r = await _redeem(app, code, verifier)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


async def test_only_linked_accounts_with_a_vault(make_client, admin):
    await _plugin(admin)
    browser = await make_client()

    # Onbekende Authentik-identiteit: geen account, de app toont waarom.
    r, state, verifier = await _sso(browser, "vreemde")
    code = _back(r, CLI, state)
    app = await make_client()
    r = await _redeem(app, code, verifier)
    assert r.status_code == 400
    assert "hoort bij geen VaultX-account" in r.json()["ErrorModel"]["Message"]
    from app.models import User

    async with get_sessionmaker()() as db:
        users = (await db.execute(select(User.username))).scalars().all()
        assert "vreemde" not in users

    # Wel een account, nog geen kluis.
    bob = await make_client()
    await bob.login("bob")
    r, state, verifier = await _sso(browser, "bob")
    r = await _redeem(app, _back(r, CLI, state), verifier)
    assert r.status_code == 400 and "nog geen kluis" in r.json()["ErrorModel"]["Message"]

    # Gedeactiveerd in VaultX.
    carol = await make_client()
    await enroll(carol, "carol")
    carol_id = (await carol.get("/api/v1/me")).json()["id"]
    r = await admin.patch_json(f"/api/v1/users/{carol_id}", {"is_active": False})
    assert r.status_code == 200, r.text
    r, state, verifier = await _sso(browser, "carol")
    r = await _redeem(app, _back(r, CLI, state), verifier)
    assert r.status_code == 400 and "gedeactiveerd" in r.json()["ErrorModel"]["Message"]


async def test_vault_two_step_still_applies(make_client, admin):
    from app.services import totp

    await _plugin(admin)
    jonas = await make_client()
    account = await enroll(jonas, "jonas")
    secret, _ = await _enable_2fa(jonas, account)

    browser = await make_client()
    r, state, verifier = await _sso(browser, "jonas", idp={"amr": ["pwd", "mfa"]})
    code = _back(r, CLI, state)
    app = await make_client()
    r = await _redeem(app, code, verifier)
    assert r.status_code == 400 and "TwoFactorProviders2" in r.json(), r.text
    r = await _redeem(app, code, verifier, twoFactorToken="000000", twoFactorProvider="0")
    assert (
        r.status_code == 400 and r.json()["ErrorModel"]["Message"] == "De code is ongeldig. Probeer opnieuw."
    )
    # Met dezelfde code en de juiste tweede stap lukt het.
    r = await _redeem(
        app, code, verifier, twoFactorToken=totp.code_at(secret, time.time() + 30), twoFactorProvider="0"
    )
    assert r.status_code == 200, r.text
    async with get_sessionmaker()() as db:
        row = (
            (
                await db.execute(
                    select(AuditLog)
                    .where(AuditLog.action == "vault.login", AuditLog.outcome == "success")
                    .order_by(AuditLog.id.desc())
                )
            )
            .scalars()
            .first()
        )
        assert row.details["via"] == "authentik" and row.details["two_factor"] == "authenticator"
        assert row.details["idp_mfa"] is True


async def test_authentik_refuses(make_client, admin, fake_oidc):
    await _plugin(admin)
    jonas = await make_client()
    await enroll(jonas, "jonas")
    browser = await make_client()
    state, verifier = new_token(32), new_token(48)
    r = await browser.get(
        "/identity/connect/authorize", params=_authorize_params("cli", CLI, state, verifier)
    )
    assert r.status_code == 303
    idp = urlsplit(r.headers["location"])
    oidc_state = parse_qs(idp.query)["state"][0]
    # Authentik zegt nee (bv. geen toegang tot de app): terug met error in plaats van code.
    r = await browser.get("/auth/callback", params={"error": "access_denied", "state": oidc_state})
    code = _back(r, CLI, state)
    app = await make_client()
    r = await _redeem(app, code, verifier)
    assert r.status_code == 400
    message = r.json()["ErrorModel"]["Message"]
    assert "Authentik weigerde de aanmelding (access_denied)" in message


async def test_plugin_switched_off_between_authorize_and_token(make_client, admin):
    await _plugin(admin)
    jonas = await make_client()
    await enroll(jonas, "jonas")
    browser = await make_client()
    r, state, verifier = await _sso(browser, "jonas")
    code = _back(r, CLI, state)
    await _plugin(admin, on=False)
    app = await make_client()
    r = await _redeem(app, code, verifier)
    assert r.status_code == 400 and "staat uit" in r.json()["ErrorModel"]["Message"]


def test_check_request_unit():
    origins = {PUBLIC_URL}
    good = {
        "client_id": "browser",
        "redirect_uri": f"{PUBLIC_URL}/sso-connector.html",
        "state": "x" * 64 + ":clientId=browser_identifier=vaultx",
        "code_challenge": pkce_challenge("v" * 64),
        "code_challenge_method": "S256",
        "response_type": "code",
        "origins": origins,
    }
    pending = bitwarden_sso.check_request(**good)
    assert pending == {
        "c": "browser",
        "r": f"{PUBLIC_URL}/sso-connector.html",
        "s": good["state"],
        "p": good["code_challenge"],
    }
    assert bitwarden_sso.check_request(**(good | {"response_type": "token"})) is None
    assert bitwarden_sso.check_request(**(good | {"state": "a b" * 10})) is None
    assert bitwarden_sso.check_request(**(good | {"code_challenge": "kort"})) is None
    url = bitwarden_sso.redirect_url(
        {"r": "bitwarden://sso-callback", "s": "st:clientId=x"}, "c0de", PUBLIC_URL
    )
    assert url.startswith("bitwarden://sso-callback?code=c0de&state=st%3AclientId%3Dx&")


async def test_doctor_counts_who_can_use_it(make_client, admin):
    """Backlog 179: controle bitwarden-sso. Uit = geen finding; aan = hoeveel accounts en apps."""
    from app.core.config import get_settings
    from app.services.doctor import CHECKS, run_checks

    assert "bitwarden-sso" in CHECKS

    async def check() -> list:
        async with get_sessionmaker()() as db:
            found = await run_checks(db, get_settings(), only={"bitwarden-sso"})
        return [f for f in found if f.check == "bitwarden-sso"]

    assert await check() == []

    # Aan: de beheerder hangt aan Authentik maar heeft geen kluis. De tests draaien op http, dus ook
    # de waarschuwing dat de apps https willen.
    await _plugin(admin)
    found = await check()
    [warn] = [f for f in found if f.level == "warn"]
    assert "https" in warn.message and PUBLIC_URL in warn.message
    [f] = [f for f in found if f.level != "warn"]
    assert f.level == "info" and "nog geen enkel actief account met kluis" in f.message, f.message
    assert f"server-URL {PUBLIC_URL}" in f.message and "SSO-identificatie vaultx" in f.message

    jonas = await make_client()
    await enroll(jonas, "jonas")
    [f] = [f for f in await check() if f.level != "warn"]
    assert f.level == "ok" and f.message.startswith("1 account(s) met kluis"), f.message
    assert "0 app(s) deden dat al" in f.message

    browser = await make_client()
    r, state, verifier = await _sso(browser, "jonas")
    assert (await _redeem(await make_client(), _back(r, CLI, state), verifier)).status_code == 200
    [f] = [f for f in await check() if f.level != "warn"]
    assert f.level == "ok" and "1 app(s) deden dat al" in f.message, f.message
