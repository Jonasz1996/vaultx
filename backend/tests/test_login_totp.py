"""Authenticator-app (TOTP) als tweede stap na het VaultX-wachtwoord, ook op het LAN-IP; en de
knop 'Inloggen via Authentik' op een adres waar Authentik zelf niet kan."""

from __future__ import annotations

import time

from app.core.config import get_settings
from app.services import totp
from tests.soft_webauthn import SoftKey
from tests.test_password_login import PW, create, pw_login
from tests.test_webauthn import add_login_key


def _next_code(secret: str, after: float = 0) -> str:
    return totp.code_at(secret, time.time() + after)


async def test_login_totp_on_the_lan_ip(admin, make_client):
    await create(admin)
    c = await make_client()
    assert (await pw_login(c, "carol")).status_code == 200
    assert (await c.get("/api/v1/me/security-keys")).json()["totp"] is False

    # Koppelen: wachtwoord, geheim, bevestigen met een code. Eerste tweede stap: herstelcode.
    assert (await c.post_json("/api/v1/me/login-totp/start", {"password": "fout"})).status_code == 422
    started = (await c.post_json("/api/v1/me/login-totp/start", {"password": PW})).json()
    assert started["uri"].startswith("otpauth://totp/") and started["secret"] in started["uri"]
    assert (await c.post_json("/api/v1/me/login-totp/confirm", {"code": "000000"})).status_code == 422
    r = await c.post_json("/api/v1/me/login-totp/confirm", {"code": _next_code(started["secret"])})
    assert r.status_code == 200, r.text
    recovery = r.json()["recovery_code"]
    assert recovery and (await c.get("/api/v1/me/security-keys")).json()["totp"] is True

    # Inloggen op het LAN-IP: na het wachtwoord een code, geen sleutelopties.
    lan = await make_client("http://192.168.1.160")
    step = (await pw_login(lan, "carol")).json()
    assert step["second_step"] == "security_key" and step["totp"] is True
    assert step["security_key_options"] is None
    bad = {"ticket": step["ticket"], "code": "123456"}
    r = await lan.post_json("/auth/password/second-step", bad)
    assert r.status_code == 401 and "code" in r.json()["detail"].lower()
    # De code van de koppelstap is gebruikt; de volgende tijdstap werkt wel.
    ok = {"ticket": step["ticket"], "code": _next_code(started["secret"], totp.PERIOD)}
    r = await lan.post_json("/auth/password/second-step", ok)
    assert r.status_code == 200, r.text
    assert (await lan.get("/api/v1/me")).json()["username"] == "carol"
    # Dezelfde code nog eens: geweigerd.
    again = await make_client("http://192.168.1.160")
    step = (await pw_login(again, "carol")).json()
    r = await again.post_json("/auth/password/second-step", {"ticket": step["ticket"], "code": ok["code"]})
    assert r.status_code == 401

    # Met een sleutel erbij: beide kunnen; de herstelcode blijft dezelfde.
    added = await add_login_key(c, SoftKey())
    assert added["recovery_code"] is None
    step = (await pw_login(await make_client(), "carol")).json()
    assert step["totp"] is True and step["security_key_options"]

    # Weghalen vraagt wachtwoord plus code of herstelcode; de sleutel blijft dan de tweede stap.
    r = await c.post_json("/api/v1/me/login-totp/remove", {"password": PW, "code": "000000"})
    assert r.status_code == 422
    r = await c.post_json("/api/v1/me/login-totp/remove", {"password": PW, "recovery_code": recovery})
    assert r.status_code == 204, r.text
    status = (await c.get("/api/v1/me/security-keys")).json()
    assert status["totp"] is False and len(status["keys"]) == 1
    step = (await pw_login(await make_client(), "carol")).json()
    assert step["totp"] is False and step["security_key_options"]

    audit = (await admin.get("/api/v1/audit", params={"action": "auth.2fa.enable"})).json()["items"]
    assert any(e["details"].get("method") == "authenticator-app" for e in audit)


async def test_recovery_code_and_cli_reset_clear_the_app(admin, make_client):
    from app import cli

    await create(admin)
    c = await make_client()
    await pw_login(c, "carol")
    started = (await c.post_json("/api/v1/me/login-totp/start", {"password": PW})).json()
    recovery = (
        await c.post_json("/api/v1/me/login-totp/confirm", {"code": _next_code(started["secret"])})
    ).json()["recovery_code"]

    # Herstelcode bij het inloggen: binnen, en de tweede stap staat uit.
    c2 = await make_client()
    step = (await pw_login(c2, "carol")).json()
    r = await c2.post_json(
        "/auth/password/second-step", {"ticket": step["ticket"], "recovery_code": recovery}
    )
    assert r.status_code == 200
    assert (await c2.get("/api/v1/me/security-keys")).json()["totp"] is False
    assert "redirect_url" in (await pw_login(await make_client(), "carol")).json()

    # CLI reset-login-2fa haalt ook de app weg.
    started = (await c2.post_json("/api/v1/me/login-totp/start", {"password": PW})).json()
    await c2.post_json("/api/v1/me/login-totp/confirm", {"code": _next_code(started["secret"])})
    assert await cli.reset_login_two_factor("carol") == "carol"
    assert "redirect_url" in (await pw_login(await make_client(), "carol")).json()


async def test_authentik_button_on_the_lan_ip(make_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "public_url", "https://vaultx.example.com")
    lan = await make_client("http://192.168.1.160")
    m = (await lan.get("/auth/methods")).json()
    assert m["authentik"] is False and m["authentik_url"] == "https://vaultx.example.com/login"
    assert m["auto_redirect"] is False and m["silent"] is False, "nooit vanzelf doorsturen"


async def test_me_says_whether_the_password_has_a_second_step(admin, make_client):
    """Jonas 14/12 (vóór publicatie): de webinterface vraagt een beheerder met een wachtwoord maar
    zonder tweede stap om er een in te stellen; /me zegt of er een is (app of sleutel)."""
    await create(admin)
    c = await make_client()
    await pw_login(c, "carol")
    assert (await c.get("/api/v1/me")).json()["login_second_factor"] is False
    started = (await c.post_json("/api/v1/me/login-totp/start", {"password": PW})).json()
    r = await c.post_json("/api/v1/me/login-totp/confirm", {"code": _next_code(started["secret"])})
    assert r.status_code == 200, r.text
    assert (await c.get("/api/v1/me")).json()["login_second_factor"] is True

    # Een beveiligingssleutel telt ook.
    await create(admin, username="dave", email="dave@example.com")
    d = await make_client()
    await pw_login(d, "dave")
    assert (await d.get("/api/v1/me")).json()["login_second_factor"] is False
    await add_login_key(d, SoftKey())
    assert (await d.get("/api/v1/me")).json()["login_second_factor"] is True
