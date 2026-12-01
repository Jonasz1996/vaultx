"""SSO stap 3 (FR-606): inloggen in VaultX met een LDAP-bind op de outpost van Authentik, plus groepensync."""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.services.ldap_login import ATTEMPTS, groups_from_member_of
from tests.fake_authentik import FakeAuthentik
from tests.fake_ldap import FakeLdap
from tests.test_ldap_outpost import _setup

CSRF = {"X-VaultX-CSRF": "1"}


@pytest.fixture(autouse=True)
def _clear_attempts():
    ATTEMPTS.reset()
    yield
    ATTEMPTS.reset()


async def _ready(admin, fake_authentik: FakeAuthentik, fake_ldap: FakeLdap) -> dict:
    org, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    assert (await admin.post_json(f"{base}/test", {})).json()["ok"]
    return org


async def _ldap(c, login: str, password: str, **extra):
    return await c.post("/auth/ldap", json={"login": login, "password": password, **extra}, headers=CSRF)


def test_groups_from_member_of():
    dns = [
        "cn=vaultx:thuis,ou=groups,dc=x",
        "cn=vaultx-admins,ou=groups,dc=x",
        "ou=raar",
        "cn=a\\,b,ou=g",
        "cn=caf\\c3\\a9,ou=g",
    ]
    assert groups_from_member_of(dns) == ["a,b", "café", "vaultx-admins", "vaultx:thuis"]


async def test_methods_only_once_outpost_is_tested(admin, make_client, fake_authentik, fake_ldap):
    c = await make_client()
    assert (await c.get("/auth/methods")).json()["ldap"] is False
    assert (await _ldap(c, "jonas", "x")).status_code == 404
    org, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    assert (await c.get("/auth/methods")).json()["ldap"] is False  # nog niet getest
    await admin.post_json(f"{base}/test", {})
    assert (await c.get("/auth/methods")).json()["ldap"] is True


async def test_login_creates_account_and_syncs_groups(admin, make_client, fake_authentik, fake_ldap):
    org = await _ready(admin, fake_authentik, fake_ldap)
    c = await make_client()
    r = await _ldap(c, "jonas", "authentik-wachtwoord", next="/notes")
    assert r.status_code == 200, r.text
    assert r.json()["redirect_url"] == "/notes"
    me = (await c.get("/api/v1/me")).json()
    assert me["username"] == "jonas" and me["email"] == "jonas@example.com"
    assert [m["organization_id"] for m in me["memberships"]] == [org["id"]]
    assert not me["is_admin"]
    # Uitloggen: geen Authentik-sessie om af te sluiten.
    r = await c.post("/auth/logout", headers=CSRF)
    assert r.json()["redirect_url"] == "/login?logged_out=1"
    audit = (await admin.get("/api/v1/audit", params={"action": "auth.login"})).json()["items"]
    assert any(a["details"].get("method") == "ldap" and a["outcome"] == "success" for a in audit), audit


async def test_same_account_as_oidc_and_admin_group(admin, make_client, fake_authentik, fake_ldap):
    await _ready(admin, fake_authentik, fake_ldap)
    fake_ldap.add_group("vaultx-admins")
    fake_ldap.add_user("piet", "pw-piet", groups=("vaultx-admins",), uid="sub-piet")
    oidc = await make_client()
    await oidc.login("sub-piet", email="piet@example.com")
    first = (await oidc.get("/api/v1/me")).json()
    assert not first["is_admin"]

    c = await make_client()
    assert (await _ldap(c, "piet", "pw-piet")).status_code == 200
    me = (await c.get("/api/v1/me")).json()
    assert me["id"] == first["id"], "LDAP en OIDC horen op hetzelfde account uit te komen"
    assert me["is_admin"], "vaultx-admins via memberOf maakt beheerder, zoals de OIDC-groepen"


async def test_wrong_password_mfa_code_and_lockout(admin, make_client, fake_authentik, fake_ldap):
    await _ready(admin, fake_authentik, fake_ldap)
    fake_ldap.add_user("mfa", "geheim;123456", groups=("vaultx:thuis",))
    c = await make_client()
    assert (await _ldap(c, "mfa", "geheim")).status_code == 401
    assert (await _ldap(c, "mfa", "geheim", code=" 123456 ")).status_code == 200

    other = await make_client()
    for _ in range(5):
        r = await _ldap(other, "jonas", "fout")
        assert r.status_code == 401 and r.json()["detail"] == "Gebruikersnaam of wachtwoord is onjuist"
    assert (await _ldap(other, "jonas", "authentik-wachtwoord")).status_code == 429


async def test_login_with_email_uses_bind_account(admin, make_client, fake_authentik, fake_ldap):
    await _ready(admin, fake_authentik, fake_ldap)
    c = await make_client()
    assert (await _ldap(c, "jonas@example.com", "authentik-wachtwoord")).status_code == 200
    assert (await c.get("/api/v1/me")).json()["username"] == "jonas"
    assert (await _ldap(c, "niemand@example.com", "x")).status_code == 401


async def test_outpost_down_and_disabled(admin, make_client, fake_authentik, fake_ldap, monkeypatch):
    await _ready(admin, fake_authentik, fake_ldap)
    c = await make_client()
    fake_ldap.up = False
    r = await _ldap(c, "jonas", "authentik-wachtwoord")
    assert r.status_code == 502 and "VaultX-wachtwoord" in r.json()["detail"]
    fake_ldap.up = True
    monkeypatch.setattr(get_settings(), "ldap_login_enabled", False)
    assert (await c.get("/auth/methods")).json()["ldap"] is False
    assert (await _ldap(c, "jonas", "authentik-wachtwoord")).status_code == 404


async def test_ldap_from_settings_without_outpost_page(make_client, fake_ldap, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ldap_url", "ldaps://ldap.lan:636")
    monkeypatch.setattr(s, "ldap_base_dn", "dc=jbogaert,dc=be")
    fake_ldap.add_user("jonas", "pw")
    c = await make_client()
    assert (await c.get("/auth/methods")).json()["ldap"] is True
    assert (await _ldap(c, "jonas", "pw")).status_code == 200
    assert fake_ldap.calls[-1] == ("ldaps://ldap.lan:636", "cn=jonas,ou=users,dc=jbogaert,dc=be")
    # Zonder bind-account kan VaultX een e-mailadres niet opzoeken.
    r = await _ldap(c, "jonas@example.com", "pw")
    assert r.status_code == 401 and "gebruikersnaam" in r.json()["detail"]


async def test_no_takeover_via_email_or_username(admin, make_client, fake_authentik, fake_ldap):
    # Een e-mailadres of gebruikersnaam kan een gebruiker in Authentik soms zelf wijzigen: daarop
    # koppelt VaultX nooit, enkel op de uid.
    await _ready(admin, fake_authentik, fake_ldap)
    victim = await make_client()
    await victim.login("slachtoffer@example.com", email="slachtoffer@example.com")
    victim_id = (await victim.get("/api/v1/me")).json()["id"]
    fake_ldap.add_user("aanvaller", "pw", mail="slachtoffer@example.com", uid="uid-aanvaller")
    c = await make_client()
    assert (await _ldap(c, "aanvaller", "pw")).status_code == 200
    assert (await c.get("/api/v1/me")).json()["id"] != victim_id


async def test_unknown_identity_never_gets_an_account(
    admin, make_client, fake_authentik, fake_ldap, monkeypatch
):
    """Backlog 1/12: via LDAP ook geen nieuw account zonder koppeling, wel een duidelijke fout."""
    await _ready(admin, fake_authentik, fake_ldap)
    monkeypatch.setattr(get_settings(), "oidc_new_accounts", False)
    c = await make_client()
    r = await _ldap(c, "jonas", "authentik-wachtwoord")
    assert r.status_code == 401 and "koppel" in r.json()["detail"]
    users = (await admin.get("/api/v1/users")).json()["items"]
    assert all(u["username"] != "jonas" for u in users)
