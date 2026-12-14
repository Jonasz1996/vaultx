"""SSO stap 2: LDAP-outpost van Authentik vanuit VaultX (provider, applicatie, bind-account, outpost)."""

from __future__ import annotations

from sqlalchemy import text

from app.core.db import get_engine
from app.services.ldap_outpost import suggested_base_dn
from app.services.login_attempts import LDAP_TEST
from tests.fake_authentik import FakeAuthentik
from tests.fake_ldap import FakeLdap
from tests.test_sso_migration import _breakglass, _manual_app, _vault

BASE_DN = "dc=example,dc=com"
BODY = {"base_dn": BASE_DN, "access": "organization", "ldap_url": "ldaps://192.168.1.162:636"}


def test_suggested_base_dn():
    assert suggested_base_dn("https://authentik.example.com") == "dc=example,dc=com"
    assert suggested_base_dn("http://127.0.0.1:9000") == "dc=ldap,dc=goauthentik,dc=io"
    assert suggested_base_dn("https://auth.home.example.org") == "dc=home,dc=example,dc=org"


async def _org(admin, fake_authentik: FakeAuthentik) -> tuple[dict, str]:
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    fake_authentik.add_group("vaultx:thuis")
    return org, f"/api/v1/organizations/{org['id']}/ldap"


def _codes(plan) -> dict[str, str]:
    return {c["code"]: c["level"] for c in plan["checks"]}


async def _setup(admin, fake_authentik, fake_ldap: FakeLdap) -> tuple[dict, str, dict]:
    org, base = await _org(admin, fake_authentik)
    r = await admin.post_json(base, BODY)
    assert r.status_code == 201, r.text
    setup = r.json()
    # De echte outpost kent het bind-account met zijn app-wachtwoord; hier zetten we dat klaar.
    [user] = fake_authentik.users.values()
    fake_ldap.add_group("vaultx:thuis")
    fake_ldap.add_user(user["username"], user["token"])
    fake_ldap.add_user("jonas", "authentik-wachtwoord", groups=("vaultx:thuis",))
    return org, base, setup


async def test_dry_run_then_setup_creates_everything_with_minimal_rights(admin, fake_authentik):
    _, base = await _org(admin, fake_authentik)
    state = (await admin.get(base)).json()
    assert state["configured"] and state["setup"] is None
    assert state["suggested_base_dn"] == "dc=ldap,dc=goauthentik,dc=io"  # test-Authentik op 127.0.0.1

    plan = (await admin.post_json(f"{base}/preview", BODY)).json()
    assert plan["can_apply"], plan
    assert plan["groups"] == ["vaultx:thuis"] and plan["bind_username"] == "vaultx-ldap-bind-thuis"
    assert any("LDAP-provider 'VaultX LDAP'" in s for s in plan["steps"])
    assert any("docker compose" in s for s in plan["steps"])
    assert not [p for p in fake_authentik.providers.values() if p["type"] == "ldap"], "dry-run wijzigt niets"

    r = await admin.post_json(base, BODY)
    assert r.status_code == 201, r.text
    setup = r.json()
    [provider] = [p for p in fake_authentik.providers.values() if p["type"] == "ldap"]
    assert provider["base_dn"] == BASE_DN and provider["bind_mode"] == "cached" and provider["mfa_support"]
    assert setup["bind_dn"] == f"cn=vaultx-ldap-bind-thuis,ou=users,{BASE_DN}"
    assert setup["application_slug"] == "vaultx-ldap-thuis"
    app = fake_authentik.applications["vaultx-ldap-thuis"]
    assert app["provider"] == provider["pk"]
    # Binden: de groep van de organisatie, en het bind-account zelf.
    assert fake_authentik.bindings_for("vaultx-ldap-thuis") == ["vaultx:thuis"]
    [user] = fake_authentik.users.values()
    assert any(b.get("user") == user["pk"] for b in fake_authentik.bindings)
    # Enkel zoeken in deze provider, geen andere rechten.
    [role] = fake_authentik.roles.values()
    assert role["name"] == "vaultx-ldap-bind-thuis" and role["users"] == [user["pk"]]
    assert fake_authentik.object_permissions == [
        {
            "role": role["pk"],
            "permissions": ["authentik_providers_ldap.search_full_directory"],
            "model": "authentik_providers_ldap.ldapprovider",
            "object_pk": str(provider["pk"]),
        }
    ]
    outpost = fake_authentik.outposts[setup["outpost_pk"]]
    assert outpost["type"] == "ldap" and outpost["providers"] == [provider["pk"]]
    assert outpost["config"]["authentik_host"].startswith("http://127.0.0.1")

    # Het bindwachtwoord staat versleuteld.
    async with get_engine().connect() as conn:
        raw = (await conn.execute(text("SELECT bind_secret_ciphertext FROM ldap_setups"))).scalar_one()
    assert user["token"].encode() not in raw

    # Een tweede keer opzetten kan niet.
    assert _codes((await admin.post_json(f"{base}/preview", BODY)).json())["ldap_exists"] == "block"


async def test_deployment_snippet_config_and_audit(admin, fake_authentik, fake_ldap):
    _, base, setup = await _setup(admin, fake_authentik, fake_ldap)
    r = await admin.get(f"{base}/deployment")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store, no-transform"
    dep = r.json()
    token = fake_authentik.tokens[f"ak-outpost-{setup['outpost_pk']}-api"]
    assert token in dep["compose"] and "ghcr.io/goauthentik/ldap:2026.8.3" in dep["compose"]

    cfg = (await admin.get(f"{base}/config")).json()
    [user] = fake_authentik.users.values()
    assert cfg["bind_password"] == user["token"]
    assert cfg["bind_dn"] == setup["bind_dn"] and cfg["users_dn"] == f"ou=users,{BASE_DN}"
    assert "OPNsense" in cfg["text"] and "TrueNAS" in cfg["text"] and "Port value: 636" in cfg["text"]
    actions = [e["action"] for e in (await admin.get("/api/v1/audit")).json()["items"]]
    for a in ("ldap.setup", "ldap.deployment_viewed", "ldap.config_viewed"):
        assert a in actions


async def test_bind_test_button(admin, fake_authentik, fake_ldap):
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    r = await admin.post_json(f"{base}/test", {})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["ok"] and res["users"] == 2 and res["groups"] == 1, res
    assert "jonas" in res["sample_users"]
    assert fake_ldap.calls[-1] == (
        "ldaps://192.168.1.162:636",
        "cn=vaultx-ldap-bind-thuis,ou=users,dc=example,dc=com",
    )

    # Ook een gewone gebruiker laten binden, zoals OPNsense dat doet.
    res = (
        await admin.post_json(f"{base}/test", {"username": "jonas", "password": "authentik-wachtwoord"})
    ).json()
    assert res["user_ok"] is True
    res = (await admin.post_json(f"{base}/test", {"username": "jonas", "password": "fout"})).json()
    assert res["ok"] and res["user_ok"] is False

    state = (await admin.get(base)).json()["setup"]
    assert state["last_test_ok"] is True

    # Geen manier om wachtwoorden in Authentik te raden: na 5 fouten even niet meer.
    for _ in range(4):
        await admin.post_json(f"{base}/test", {"username": "jonas", "password": "fout"})
    r = await admin.post_json(f"{base}/test", {"username": "jonas", "password": "authentik-wachtwoord"})
    assert r.status_code == 429, r.text
    LDAP_TEST.reset()

    fake_ldap.up = False
    res = (await admin.post_json(f"{base}/test", {})).json()
    assert not res["ok"] and "niet bereikbaar" in res["message"]
    assert (await admin.get(base)).json()["setup"]["last_test_ok"] is False


async def test_failure_rolls_back_authentik(admin, fake_authentik):
    _, base = await _org(admin, fake_authentik)
    fake_authentik.fail["POST /outposts/instances/"] = (400, {"name": ["iets klopt niet"]})
    r = await admin.post_json(base, BODY)
    assert r.status_code == 502, r.text
    assert "draaide terug" in r.json()["detail"]
    assert not [p for p in fake_authentik.providers.values() if p["type"] == "ldap"]
    assert "vaultx-ldap-thuis" not in fake_authentik.applications
    assert not fake_authentik.users and not fake_authentik.roles
    assert (await admin.get(base)).json()["setup"] is None


async def test_remove_cleans_up_authentik(admin, fake_authentik, fake_ldap):
    _, base, setup = await _setup(admin, fake_authentik, fake_ldap)
    r = await admin.post_json(f"{base}/remove", {})
    assert r.status_code == 200 and r.json() is None, r.text
    assert setup["outpost_pk"] not in fake_authentik.outposts
    assert not [p for p in fake_authentik.providers.values() if p["type"] == "ldap"]
    assert not fake_authentik.users and "vaultx-ldap-thuis" not in fake_authentik.applications
    assert not fake_authentik.roles and not fake_authentik.object_permissions


async def test_ldap_app_migrates_once_outpost_is_tested(admin, fake_authentik, fake_ldap):
    org, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    nas = await _manual_app(admin, org, "TrueNAS", "https://nas.example.com", "truenas")
    account, h = await _vault(admin)
    await _breakglass(admin, nas, account, h)

    plan = (await admin.post_json(f"{nas}/preview", {})).json()
    assert {c["code"] for c in plan["checks"]} == {"ldap_untested"}
    await admin.post_json(f"{base}/test", {})
    plan = (await admin.post_json(f"{nas}/preview", {})).json()
    assert plan["can_apply"], plan
    r = await admin.post_json(f"{nas}/apply", {})
    assert r.status_code == 200, r.text
    m = r.json()["migration"]
    assert m["status"] == "sso_active" and m["current_method"] == "ldap"


async def test_only_org_managers(admin, make_client, fake_authentik):
    _, base = await _org(admin, fake_authentik)
    other = await make_client()
    await other.login("eve")
    assert (await other.get(base)).status_code == 404
