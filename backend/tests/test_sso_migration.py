"""SSO-migratie per app: huidige en aanbevolen methode, break-glass, dry-run, omzetten, volgorde."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.sso_recipes import app_kind, recipe_for
from tests.bw_crypto import new_enrollment
from tests.fake_authentik import FakeAuthentik
from tests.fake_npm import proxy_host
from tests.test_vault import PASSWORD, bearer, login_item

OUTPOST = "http://authentik-server:9000"


def _app(name: str, url: str | None = None, app_type: str | None = None):
    return SimpleNamespace(name=name, url=url, app_type=app_type, hosts=[], auth_method="unknown")


@pytest.mark.parametrize(
    ("name", "url", "app_type", "kind", "method"),
    [
        ("Proxmox", "https://pve.jbogaert.be", "proxmox", "proxmox", "oidc"),
        ("PBS", "https://pbs.jbogaert.be", "proxmox", "pbs", "oidc"),
        ("Proxmox Backup", "https://backup.lan:8007", None, "pbs", "oidc"),
        ("OPNsense", "https://fw.lan", "opnsense", "opnsense", "ldap"),
        ("TrueNAS", "https://nas.jbogaert.be", None, "truenas", "ldap"),
        ("NAS", "https://nas.jbogaert.be", None, "truenas", "ldap"),
        ("Opslag", "https://storage.lan", "truenas", "truenas", "ldap"),
        ("FreeNAS", "https://192.168.10.20", None, "truenas", "ldap"),
        ("NPM", "https://npm.jbogaert.be", "nginx-proxy-manager", "nginx-proxy-manager", "forward_auth"),
        ("Uptime Kuma", "https://status.jbogaert.be", None, "uptime-kuma", "forward_auth"),
        ("Pentest-dashboard", "https://pentest.jbogaert.be", None, "pentest-dashboard", "forward_auth"),
        ("Homepage", "https://home.jbogaert.be", None, "homepage", "oidc"),
        ("cssthema", "https://css.jbogaert.be", None, "cssthema", "oidc"),
        ("Grafana", "https://grafana.jbogaert.be", "grafana", "grafana", "oidc"),
        ("Authentik", "https://authentik.jbogaert.be", "authentik", "authentik", "keep_local"),
        ("Iets eigens", "https://iets.jbogaert.be", None, None, "forward_auth"),
    ],
)
def test_recommended_methods(name, url, app_type, kind, method):
    a = _app(name, url, app_type)
    assert app_kind(a) == kind
    assert recipe_for(a)[1].method == method


def test_opnsense_goes_last_and_proxmox_redirect_is_the_origin():
    assert recipe_for(_app("OPNsense", app_type="opnsense"))[1].last
    from app.services.sso_recipes import suggested_redirects

    a = _app("Proxmox", "https://pve.jbogaert.be:8006/", "proxmox")
    assert suggested_redirects(a, recipe_for(a)[1]) == ["https://pve.jbogaert.be:8006"]


async def _org(admin, fake_authentik: FakeAuthentik) -> dict:
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    fake_authentik.add_group("vaultx:acme")
    return org


async def _manual_app(admin, org, name, url, app_type=None) -> str:
    body = {"name": name, "url": url, "app_type": app_type}
    a = (await admin.post_json(f"/api/v1/organizations/{org['id']}/applications", body)).json()
    return f"/api/v1/organizations/{org['id']}/applications/{a['id']}/sso-migration"


async def _vault(admin) -> tuple:
    """De kluis van de beheerder activeren; geeft (account, bearer-headers)."""
    account, payload = new_enrollment("admin@example.com", PASSWORD)
    r = await admin.post_json("/api/v1/me/vault", payload)
    assert r.status_code == 201, r.text
    return account, await bearer(admin, account)


async def _cipher(admin, account, h, name="Break-glass: app") -> str:
    r = await admin.post("/api/ciphers", json=login_item(account, name, "breakglass", "geheim"), headers=h)
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def _breakglass(admin, base, account, h, *, tested=True) -> dict:
    cid = await _cipher(admin, account, h)
    r = await admin.post_json(f"{base}/breakglass", {"username": "breakglass", "cipher_id": cid})
    assert r.status_code == 200, r.text
    if tested:
        r = await admin.post_json(f"{base}/breakglass/tested", {})
        assert r.status_code == 200, r.text
    return r.json()


def _codes(plan_or_row) -> dict[str, str]:
    checks = plan_or_row.get("checks", plan_or_row.get("blockers"))
    return {c["code"]: c["level"] for c in checks}


async def test_overview_shows_current_recommended_and_status(admin, fake_authentik):
    org = await _org(admin, fake_authentik)
    await _manual_app(admin, org, "Proxmox", "https://pve.jbogaert.be", "proxmox")
    await _manual_app(admin, org, "OPNsense", "https://fw.jbogaert.be", "opnsense")
    r = await admin.get("/api/v1/sso-migration")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["authentik_configured"] is True
    assert data["counts"] == {"local": 2, "sso_active": 0, "local_disabled": 0}
    rows = {i["name"]: i for i in data["items"]}
    pve = rows["Proxmox"]
    assert pve["current_method"] == "local" and pve["current_label"] == "lokaal"
    assert pve["recommended_method"] == "oidc" and pve["target_method"] == "oidc"
    assert pve["suggested_redirect_uris"] == ["https://pve.jbogaert.be"]
    assert pve["breakglass"]["suggested_username"] == "breakglass@pve"
    assert pve["can_migrate"] is False and "breakglass_missing" in _codes(pve)
    opn = rows["OPNsense"]
    assert opn["last"] and opn["target_method"] == "ldap"
    assert _codes(opn)["opnsense_last"] == "block"


async def test_breakglass_gate_dry_run_and_oidc_migration(admin, fake_authentik):
    org = await _org(admin, fake_authentik)
    base = await _manual_app(admin, org, "Proxmox", "https://pve.jbogaert.be", "proxmox")
    body = {"redirect_uris": ["https://pve.jbogaert.be"]}

    # Zonder break-glass: dry-run blokkeert en omzetten wordt geweigerd.
    plan = (await admin.post_json(f"{base}/preview", body)).json()
    assert not plan["can_apply"] and _codes(plan)["breakglass_missing"] == "block"
    assert (await admin.post_json(f"{base}/apply", body)).status_code == 422
    assert not fake_authentik.oauth2()

    account, h = await _vault(admin)
    row = await _breakglass(admin, base, account, h, tested=False)
    assert row["breakglass"]["present"] and row["breakglass"]["tested_at"] is None
    plan = (await admin.post_json(f"{base}/preview", body)).json()
    assert _codes(plan) == {"breakglass_untested": "block"}

    await admin.post_json(f"{base}/breakglass/tested", {})
    plan = (await admin.post_json(f"{base}/preview", body)).json()
    assert plan["can_apply"], plan
    assert plan["method"] == "oidc" and plan["groups"] == ["vaultx:acme"]
    assert any("OAuth2/OpenID-provider" in s for s in plan["steps"])
    assert any("Realms" in s for s in plan["app_steps"])
    assert not fake_authentik.oauth2(), "dry-run wijzigt niets"

    r = await admin.post_json(f"{base}/apply", body)
    assert r.status_code == 200, r.text
    out = r.json()
    [provider] = fake_authentik.oauth2()
    assert out["provider"] == provider["name"] == "VaultX login: pve.jbogaert.be"
    assert provider["redirect_uris"] == [{"matching_mode": "strict", "url": "https://pve.jbogaert.be"}]
    m = out["migration"]
    assert m["status"] == "sso_active" and m["current_method"] == "oidc" and m["auto_login"]

    # Een tweede keer omzetten kan niet; lokaal uitzetten wel.
    plan = (await admin.post_json(f"{base}/preview", body)).json()
    assert "already_sso" in _codes(plan)
    r = await admin.post_json(f"{base}/status", {"status": "local_disabled"})
    assert r.status_code == 200 and r.json()["status"] == "local_disabled"

    actions = [e["action"] for e in (await admin.get("/api/v1/audit")).json()["items"]]
    for a in ("sso_migration.breakglass", "sso_migration.breakglass_tested", "sso_migration.apply"):
        assert a in actions
    counts = (await admin.get("/api/v1/sso-migration")).json()["counts"]
    assert counts == {"local": 0, "sso_active": 0, "local_disabled": 1}


async def test_breakglass_must_be_in_my_vault_and_still_exist(admin, make_client, fake_authentik):
    org = await _org(admin, fake_authentik)
    base = await _manual_app(admin, org, "Homepage", "https://home.jbogaert.be")
    account, h = await _vault(admin)

    # Een item uit iemand anders kluis telt niet.
    other = await make_client()
    await other.login("bob")
    bob, payload = new_enrollment("bob@example.com", PASSWORD)
    assert (await other.post_json("/api/v1/me/vault", payload)).status_code == 201
    bob_item = await _cipher(other, bob, await bearer(other, bob))
    r = await admin.post_json(f"{base}/breakglass", {"username": "x", "cipher_id": bob_item})
    assert r.status_code == 422

    await _breakglass(admin, base, account, h)
    row = (await admin.get(base)).json()
    assert row["breakglass"]["present"] and row["breakglass"]["tested_at"]
    assert "breakglass_missing" not in _codes(row)

    # Item in de prullenbak: niet meer omzetten.
    r = await admin.put(f"/api/ciphers/{row['breakglass']['cipher_id']}/delete", headers=h)
    assert r.status_code in (200, 204), r.text
    row = (await admin.get(base)).json()
    assert not row["breakglass"]["present"] and _codes(row)["breakglass_gone"] == "block"
    r = await admin.post_json(f"{base}/status", {"status": "local_disabled"})
    assert r.status_code == 422


async def test_opnsense_only_after_the_rest_and_ldap_waits_for_next_step(admin, fake_authentik):
    org = await _org(admin, fake_authentik)
    opn = await _manual_app(admin, org, "OPNsense", "https://fw.jbogaert.be", "opnsense")
    kuma = await _manual_app(admin, org, "Uptime Kuma", "https://status.jbogaert.be")
    account, h = await _vault(admin)
    await _breakglass(admin, opn, account, h)

    row = (await admin.get(opn)).json()
    assert "Uptime Kuma" in next(b["message"] for b in row["blockers"] if b["code"] == "opnsense_last")

    # Kuma bewust lokaal laten: dan mag OPNsense, maar LDAP komt pas in de volgende stap.
    r = await admin.put(kuma, json={"target_method": "keep_local"}, headers=admin.mutating_headers())
    assert r.status_code == 200 and r.json()["target_overridden"]
    row = (await admin.get(opn)).json()
    assert "opnsense_last" not in _codes(row)
    plan = (await admin.post_json(f"{opn}/preview", {})).json()
    assert _codes(plan) == {"ldap_not_ready": "block"}
    assert any("LDAP" in s for s in plan["app_steps"])

    # Terug naar de aanbeveling.
    r = await admin.put(kuma, json={"target_method": None}, headers=admin.mutating_headers())
    assert r.json()["target_method"] == "forward_auth" and not r.json()["target_overridden"]


async def _npm_setup(admin, fake_npm, fake_authentik, domains):
    fake_npm.hosts = [
        proxy_host(1, domains, forward_host="kuma", forward_port=3001, certificate_id=1, ssl_forced=True)
    ]
    org = await _org(admin, fake_authentik)
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
        "write_enabled": True,
        "authentik_outpost_url": OUTPOST,
    }
    conn = (await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)).json()
    nbase = f"/api/v1/organizations/{org['id']}/npm-connections/{conn['id']}"
    assert (await admin.post_json(f"{nbase}/sync", {})).status_code == 200
    [a] = (await admin.get("/api/v1/catalog")).json()
    return f"/api/v1/organizations/{org['id']}/applications/{a['id']}/sso-migration"


async def test_forward_auth_migration_through_npm(admin, fake_npm, fake_authentik):
    base = await _npm_setup(admin, fake_npm, fake_authentik, ["status.domain.be"])
    row = (await admin.get(base)).json()
    assert row["target_method"] == "forward_auth" and row["hosts"] == ["status.domain.be"]
    account, h = await _vault(admin)
    await _breakglass(admin, base, account, h)

    plan = (await admin.post_json(f"{base}/preview", {})).json()
    assert plan["can_apply"], plan
    assert plan["host"]["domain"] == "status.domain.be" and plan["modified_on"]
    assert not fake_npm.puts, "dry-run wijzigt niets"

    r = await admin.post_json(f"{base}/apply", {"expected_modified_on": plan["modified_on"]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["change_status"] == "applied" and len(fake_npm.puts) == 1
    assert out["migration"]["status"] == "sso_active"
    assert out["migration"]["current_method"] == "forward_auth"


async def test_forward_auth_never_locks_vaultx_out_of_npm(admin, fake_npm, fake_authentik):
    base = await _npm_setup(admin, fake_npm, fake_authentik, ["npm.lan"])
    row = (await admin.get(base)).json()
    assert row["target_method"] == "forward_auth"
    assert _codes(row)["npm_self_lockout"] == "block"


async def test_only_org_managers(admin, make_client, fake_authentik):
    org = await _org(admin, fake_authentik)
    base = await _manual_app(admin, org, "Homepage", "https://home.jbogaert.be")
    viewer = await make_client()
    await viewer.login("eve")
    assert (await viewer.get("/api/v1/sso-migration")).json()["items"] == []
    assert (await viewer.get(base)).status_code == 404


async def test_apps_gone_from_npm_are_stale(admin, fake_npm, fake_authentik):
    """Backlog 1/12 (c): een app waarvan geen proxy host meer in NPM staat (bv. Plex) is verouderd."""
    base = await _npm_setup(admin, fake_npm, fake_authentik, ["plex.domain.be"])
    org_id = base.split("/")[4]
    await _manual_app(admin, {"id": org_id}, "Eigen app", "https://eigen.domain.be")
    row = (await admin.get(base)).json()
    assert row["stale"] is False and row["stale_since"] is None

    fake_npm.hosts = []  # Plex is weg uit NPM
    [conn] = (await admin.get(f"/api/v1/organizations/{org_id}/npm-connections")).json()
    r = await admin.post_json(f"/api/v1/organizations/{org_id}/npm-connections/{conn['id']}/sync", {})
    assert r.status_code == 200, r.text

    data = (await admin.get("/api/v1/sso-migration")).json()
    rows = {i["name"]: i for i in data["items"]}
    stale = [i for i in data["items"] if i["stale"]]
    assert len(stale) == 1 and stale[0]["stale_since"] and stale[0]["hosts"] == []
    assert rows["Eigen app"]["stale"] is False  # zonder NPM-host: nooit verouderd
    assert data["stale"] == 1
    assert sum(data["counts"].values()) == 1  # enkel de eigen app telt mee


async def test_proxmox_cluster_nodes_are_one_app(admin, fake_authentik):
    """Backlog 1/12 (a): nodes van één Proxmox-cluster zijn één rij (één realm, één breakglass@pve)."""
    org = await _org(admin, fake_authentik)
    for name, url in (
        ("pve2", "https://pve2.jbogaert.be:8006"),
        ("pve1", "https://pve1.jbogaert.be:8006"),
        ("pve-3", "https://pve-3.jbogaert.be"),
        ("Lab", "https://192.168.20.5:8006"),
    ):
        await _manual_app(admin, org, name, url, "proxmox")
    await _manual_app(admin, org, "PBS", "https://pbs.jbogaert.be:8007", "proxmox")
    data = (await admin.get("/api/v1/sso-migration")).json()
    rows = {i["name"]: i for i in data["items"]}
    assert set(rows) == {"pve1", "Lab", "PBS"}  # pve2 en pve-3 hangen onder pve1
    assert sorted(n["name"] for n in rows["pve1"]["cluster"]) == ["pve-3", "pve2"]
    assert rows["pve1"]["suggested_redirect_uris"] == [
        "https://pve1.jbogaert.be:8006",
        "https://pve2.jbogaert.be:8006",
        "https://pve-3.jbogaert.be",
    ]
    assert rows["pve1"]["breakglass"]["suggested_username"] == "breakglass@pve"
    assert rows["Lab"]["cluster"] == [] and rows["PBS"]["cluster"] == []
    assert sum(data["counts"].values()) == 3

    node = rows["pve1"]["cluster"][0]
    base = f"/api/v1/organizations/{org['id']}/applications/{node['application_id']}"
    one = (await admin.get(f"{base}/sso-migration")).json()
    assert one["cluster_of"] == rows["pve1"]["application_id"]


async def test_forward_auth_app_with_native_oidc_still_offers_oidc(admin, fake_npm, fake_authentik):
    """Bug 1/12: Homepage met forward-auth stond op 'Omgezet'; native OIDC moet nog kunnen."""
    fake_npm.hosts = [
        proxy_host(
            1,
            ["homepage.domain.be"],
            forward_host="homepage",
            forward_port=3000,
            advanced_config="auth_request /outpost.goauthentik.io/auth/nginx;",
        ),
        proxy_host(
            2,
            ["status.domain.be"],
            forward_host="kuma",
            forward_port=3001,
            advanced_config="auth_request /outpost.goauthentik.io/auth/nginx;",
        ),
    ]
    org = await _org(admin, fake_authentik)
    body = {"name": "NPM", "base_url": "http://npm.lan:81", "identity": "admin@example.com"}
    body["secret"] = "npm-secret"
    conn = (await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)).json()
    nbase = f"/api/v1/organizations/{org['id']}/npm-connections/{conn['id']}"
    assert (await admin.post_json(f"{nbase}/sync", {})).status_code == 200

    rows = {i["kind"]: i for i in (await admin.get("/api/v1/sso-migration")).json()["items"]}
    home = rows["homepage"]
    assert home["current_method"] == "forward_auth" and home["target_method"] == "oidc"
    assert home["status"] == "local" and home["upgrade_pending"]  # nog om te zetten naar OIDC
    assert home["suggested_redirect_uris"] == ["http://homepage.domain.be/api/auth/oidc/callback"]
    # Een app waarvan forward-auth het doel is, blijft gewoon 'omgezet'.
    assert rows["uptime-kuma"]["status"] == "sso_active"

    base = f"/api/v1/organizations/{org['id']}/applications/{home['application_id']}/sso-migration"
    account, h = await _vault(admin)
    await _breakglass(admin, base, account, h)
    req = {"redirect_uris": home["suggested_redirect_uris"]}
    plan = (await admin.post_json(f"{base}/preview", req)).json()
    assert "already_sso" not in _codes(plan)
    assert _codes(plan)["forward_auth_stays"] == "warn"
    # Backlog 71: zolang de app nog lokaal aanmeldt, is er geen dubbele login.
    assert home["double_login"] == [] and rows["uptime-kuma"]["double_login"] == []
    await admin.post_json(f"{base}/breakglass/tested", {})
    assert (await admin.post_json(f"{base}/preview", req)).json()["can_apply"]
    r = await admin.post_json(f"{base}/apply", req)
    assert r.status_code == 200, r.text
    # Nu meldt Homepage zelf via Authentik aan én staat forward-auth er nog: dubbele login.
    rows = {i["kind"]: i for i in (await admin.get("/api/v1/sso-migration")).json()["items"]}
    assert rows["homepage"]["double_login"] == ["homepage.domain.be"]
    assert rows["uptime-kuma"]["double_login"] == []


def test_wger_and_rustdesk_are_recognised():
    """Backlog 80: open punten uit Jonas' SSO-documentatie."""
    from app.models import Application
    from app.services.sso_recipes import recipe_for

    wger = Application(name="Wger", url="https://wger.example.org")
    kind, r = recipe_for(wger)
    assert kind == "wger" and r.method == "forward_auth"
    assert any("AUTH_PROXY_HEADER=HTTP_X_AUTHENTIK_USERNAME" in s for s in r.app_steps)
    desk = Application(name="Remote", url="https://hbbs.example.org")
    kind, r = recipe_for(desk)
    assert kind == "rustdesk" and r.method == "keep_local" and "Server Pro" in r.reason
