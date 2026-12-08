"""SSO-beheer (plugin sso-beheer): overzicht per app, Authentik-app, autofill-account, Invuller-lijst."""

from __future__ import annotations

from tests.fake_authentik import FakeAuthentik
from tests.test_plugins import _put
from tests.test_sso_migration import _breakglass, _cipher, _manual_app, _org, _vault


async def _put_json(c, url: str, body: dict):
    return await c.request("PUT", url, json=body, headers=c.mutating_headers())


async def _setup(admin, fake_authentik: FakeAuthentik):
    org = await _org(admin, fake_authentik)
    npm = await _manual_app(admin, org, "NPM", "https://npm.jbogaert.be", "nginx-proxy-manager")
    pve = await _manual_app(admin, org, "Proxmox", "https://pve.jbogaert.be:8006", "proxmox")
    # .../sso-migration -> .../sso-beheer
    return org, npm.rsplit("/", 1)[0] + "/sso-beheer", pve.rsplit("/", 1)[0] + "/sso-beheer", pve


async def test_overview_autofill_and_invuller_list(admin, fake_authentik):
    _, npm, pve, pve_migration = await _setup(admin, fake_authentik)
    account, h = await _vault(admin)

    r = await admin.get("/api/v1/sso-beheer")
    assert r.status_code == 200, r.text
    data = r.json()
    rows = {i["name"]: i for i in data["items"]}
    assert data["counts"] == {
        "sso": 0,
        "lokaal": 2,
        "autofill": 0,
        "zonder_autofill": 2,
        "zonder_noodlogin": 0,
    }
    assert rows["NPM"]["sso"] is False and rows["NPM"]["method"]["current"] == "local"
    assert rows["NPM"]["autofill"] == {"cipher_id": None, "present": False, "set_at": None}
    assert rows["Proxmox"]["hosts"] == ["pve.jbogaert.be:8006"]

    # Autofill-account voor NPM: een login-item uit de eigen kluis (enkel het id gaat mee).
    cid = await _cipher(admin, account, h, "NPM beheer")
    r = await _put_json(admin, f"{npm}/autofill", {"cipher_id": cid})
    assert r.status_code == 200, r.text
    rows = {i["name"]: i for i in (await admin.get("/api/v1/sso-beheer")).json()["items"]}
    assert rows["NPM"]["autofill"]["cipher_id"] == cid and rows["NPM"]["autofill"]["present"]

    r = await admin.get("/api/vaultx/autofill-accounts", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"accounts": [{"app": "NPM", "cipher_id": cid, "hosts": ["npm.jbogaert.be"]}]}

    # Een item dat niet van jou is, of geen login: geweigerd.
    r = await _put_json(admin, f"{npm}/autofill", {"cipher_id": "00000000-0000-0000-0000-000000000001"})
    assert r.status_code == 422 and "jouw kluis" in r.text

    # Item naar de prullenbak: het overzicht toont dat het ontbreekt, de Invuller krijgt het niet meer.
    r = await admin.request("PUT", f"/api/ciphers/{cid}/delete", headers=h)
    assert r.status_code == 200, r.text
    rows = {i["name"]: i for i in (await admin.get("/api/v1/sso-beheer")).json()["items"]}
    assert rows["NPM"]["autofill"]["cipher_id"] == cid and not rows["NPM"]["autofill"]["present"]
    assert (await admin.get("/api/vaultx/autofill-accounts", headers=h)).json() == {"accounts": []}

    # Wissen.
    r = await _put_json(admin, f"{npm}/autofill", {"cipher_id": None})
    assert r.status_code == 200
    rows = {i["name"]: i for i in (await admin.get("/api/v1/sso-beheer")).json()["items"]}
    assert rows["NPM"]["autofill"]["cipher_id"] is None

    # Noodlogin komt uit de SSO-migratie.
    await _breakglass(admin, pve_migration, account, h)
    rows = {i["name"]: i for i in (await admin.get("/api/v1/sso-beheer")).json()["items"]}
    b = rows["Proxmox"]["breakglass"]
    assert b["username"] == "breakglass" and b["present"] and b["tested_at"]


async def test_authentik_slug(admin, fake_authentik):
    _, npm, pve, _ = await _setup(admin, fake_authentik)
    r = await _put_json(admin, pve, {"authentik_slug": "Proxmox VE"})
    assert r.status_code == 422 and "slug" in r.text
    r = await _put_json(admin, pve, {"authentik_slug": "proxmoxve", "notes": "realm authentik"})
    assert r.status_code == 200, r.text
    rows = {i["name"]: i for i in (await admin.get("/api/v1/sso-beheer")).json()["items"]}
    a = rows["Proxmox"]["authentik"]
    assert a["slug"] == "proxmoxve" and a["source"] == "handmatig"
    assert a["url"].endswith("/if/admin/#/core/applications/proxmoxve")
    assert rows["Proxmox"]["notes"] == "realm authentik"
    assert rows["NPM"]["authentik"] == {"slug": None, "source": None, "vaultx_slug": None, "url": None}
    # Leeg maken.
    r = await _put_json(admin, pve, {"authentik_slug": ""})
    rows = {i["name"]: i for i in (await admin.get("/api/v1/sso-beheer")).json()["items"]}
    assert rows["Proxmox"]["authentik"]["slug"] is None


async def test_member_cannot_set_slug_but_plugin_off_hides_everything(admin, make_client, fake_authentik):
    _, npm, _, _ = await _setup(admin, fake_authentik)
    account, h = await _vault(admin)
    cid = await _cipher(admin, account, h, "NPM beheer")
    assert (await _put_json(admin, f"{npm}/autofill", {"cipher_id": cid})).status_code == 200

    # Een gewone gebruiker zonder lidmaatschap ziet de app niet.
    other = await make_client()
    await other.login("bob")
    assert (await _put_json(other, npm, {"authentik_slug": "npm"})).status_code == 404

    # SSO-migratie uit = SSO-beheer uit (hangt ervan af): 404, en de Invuller krijgt een lege lijst.
    r = await _put(admin, {"sso-migratie": False})
    assert r.status_code == 200, r.text
    assert (await admin.get("/api/v1/sso-beheer")).status_code == 404
    assert (await admin.get("/api/vaultx/autofill-accounts", headers=h)).json() == {"accounts": []}


# ---------------------------------------------------------------- echte stand uit Authentik (7/12)

import httpx  # noqa: E402

from app.services import sso_live, sso_plugins  # noqa: E402


def _authentik_like_jonas(fake: FakeAuthentik) -> None:
    """Zoals in zijn SSO-documentatie: met de hand gemaakt in Authentik, niet via VaultX."""
    pve = fake.add_oauth2_provider(
        {
            "name": "proxmoxve",
            "client_type": "confidential",
            "redirect_uris": [{"matching_mode": "strict", "url": "https://pve.jbogaert.be:8006"}],
        }
    )
    fake.add_app("proxmoxve", pve["pk"], name="Proxmox VE", launch="https://pve.jbogaert.be:8006")
    opn = fake.add_oauth2_provider(
        {
            "name": "opnsense-fw2",
            "client_type": "public",
            "redirect_uris": [
                {
                    "matching_mode": "strict",
                    "url": "https://firewall2.jbogaert.be/authentik-sso/callback.php",
                },
                {"matching_mode": "strict", "url": "https://192.168.10.3/authentik-sso/callback.php"},
            ],
        }
    )
    fake.add_app("opnsense-fw2", opn["pk"], name="OPNsense fw2")
    g = fake.add_group("firewall-admins")
    fake.bind("opnsense-fw2", group=g["pk"])
    saml = fake.add_saml_provider("zabbixsaml", "https://zabbix.jbogaert.be/index_sso.php?acs")
    fake.add_app("zabbixsaml", saml["pk"], name="Zabbix")
    # Home Assistant (integratie sso_login): enkel voor de groep homeassistant-admins, dus voor het
    # serviceaccount van VaultX verborgen in de gewone applicatielijst.
    ha = fake.add_oauth2_provider(
        {
            "name": "home-assistant",
            "client_type": "confidential",
            "redirect_uris": [
                {"matching_mode": "strict", "url": "https://ha.jbogaert.be/auth/sso_login/callback"}
            ],
        }
    )
    fake.add_app("home-assistant", ha["pk"], name="Home Assistant", launch="https://ha.jbogaert.be")
    fake.bind("home-assistant", group=fake.add_group("homeassistant-admins")["pk"])
    fake.policy_hidden.add("home-assistant")
    # TrueCommand: de lijst toont hem nooit (bv. token zonder rechten op die app), de provider wel.
    tc = fake.add_saml_provider("truecommandsaml", "https://truecommand.jbogaert.be/saml/acs")
    fake.add_app("truecommandsaml", tc["pk"], name="TrueCommand")
    fake.list_hidden.add("truecommandsaml")


def _http(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url.endswith("/.well-known/openid-configuration"):
        return httpx.Response(200, json={"issuer": url})
    if "/application/saml/" in url:
        return httpx.Response(404)
    if request.url.host == "firewall2.jbogaert.be" and request.url.path == "/authentik-sso/login.php":
        return httpx.Response(302, headers={"location": "https://auth/application/o/authorize/?x=1"})
    if request.url.host == "firewall2.jbogaert.be":
        return httpx.Response(200, text='<form><input type="password" name="passwordfld"></form>')
    if request.url.host == "ha.jbogaert.be" and request.url.path == "/auth/providers":
        providers = [{"name": "Home Assistant Local", "type": "homeassistant"}]
        return httpx.Response(200, json={"providers": providers})
    if request.url.host == "ha.jbogaert.be" and request.method == "OPTIONS":
        return httpx.Response(403, text="CORS preflight request failed")
    return httpx.Response(200, text="ok")


async def test_live_state_from_authentik_matches_catalog_and_lists_the_rest(
    admin, fake_authentik, monkeypatch
):
    await _setup(admin, fake_authentik)
    _authentik_like_jonas(fake_authentik)
    monkeypatch.setattr(sso_live, "HTTP_TRANSPORT", httpx.MockTransport(_http))
    monkeypatch.setattr(sso_plugins, "HTTP_TRANSPORT", httpx.MockTransport(_http))

    data = (await admin.get("/api/v1/sso-beheer")).json()
    assert data["authentik_live"] is True and data["authentik_error"] is None
    rows = {i["name"]: i for i in data["items"]}
    # Proxmox uit de catalogus is gekoppeld op host: SSO volgens Authentik.
    pve = rows["Proxmox"]
    assert pve["source"] == "catalogus" and pve["sso"]
    assert pve["method"]["label"] == "OIDC" and pve["authentik"]["slug"] == "proxmoxve"
    assert [a["slug"] for a in pve["authentik_apps"]] == ["proxmoxve"]
    # Apps die enkel in Authentik staan, staan er ook in.
    assert rows["OPNsense fw2"]["source"] == "authentik" and rows["OPNsense fw2"]["application_id"] is None
    assert rows["OPNsense fw2"]["authentik_apps"][0]["groups"] == ["firewall-admins"]
    assert rows["Zabbix"]["method"]["label"] == "SAML"
    assert not rows["NPM"]["sso"]
    ha = rows["Home Assistant"]
    assert ha["sso"] and ha["authentik_apps"][0]["groups"] == ["homeassistant-admins"]
    assert ha["authentik_apps"][0]["launch_url"] == "https://ha.jbogaert.be"
    tc = rows["TrueCommand"]["authentik_apps"][0]  # naam uit assigned_application_name van de provider
    assert tc["method"] == "saml" and tc["groups_known"] is False
    assert data["authentik_counts"]["applicaties"] == 5 and data["authentik_warnings"] == []
    # De OPNsense-knop herkend aan de redirect URI, op twee adressen, en Home Assistant (sso_login);
    # nog niet geregistreerd.
    det = data["detected_plugins"]
    assert {(d["plugin_key"], d["host"], d["registered"]) for d in det} == {
        ("opnsense-authentik", "firewall2.jbogaert.be", False),
        ("opnsense-authentik", "192.168.10.3", False),
        ("home-assistant-sso", "ha.jbogaert.be", False),
    }
    opn = next(d for d in det if d["plugin_key"] == "opnsense-authentik")
    assert opn["client_id"] == "client-" + str(fake_authentik.applications["opnsense-fw2"]["provider"])

    # Werkt het?
    r = await admin.post_json("/api/v1/sso-beheer/check", {})
    assert r.status_code == 200, r.text
    res = {x["slug"]: x for x in r.json()["results"]}
    assert res["proxmoxve"]["status"] == "let_op"  # geen groep gekoppeld
    assert res["opnsense-fw2"]["status"] == "ok"
    assert res["zabbixsaml"]["status"] == "fout"

    # Registreren als al geïnstalleerd: VaultX controleert meteen de loginpagina.
    r = await admin.post_json(
        "/api/v1/sso-plugins/targets",
        {
            "plugin_key": "opnsense-authentik",
            "name": "firewall2",
            "host": "firewall2.jbogaert.be",
            "web_url": "https://firewall2.jbogaert.be",
            "settings": {
                "client_id": "opnsense-fw2",
                "user_map": "jonas=Jonas",
                "issuer": "https://authentik.jbogaert.be/application/o/opnsense-fw2/",
            },
            "already_installed": True,
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "verouderd"  # werkt, versie onbekend tot VaultX zelf uitrolt
    # Home Assistant registreren: ClusterForge rolt uit, VaultX controleert meteen.
    r = await admin.post_json(
        "/api/v1/sso-plugins/targets",
        {
            "plugin_key": "home-assistant-sso",
            "name": "Home Assistant",
            "host": "ha.jbogaert.be",
            "web_url": "https://ha.jbogaert.be",
            "settings": {"client_id": "home-assistant"},
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "geinstalleerd" and r.json()["last_error"] is None
    det = (await admin.get("/api/v1/sso-beheer")).json()["detected_plugins"]
    assert {d["host"]: d["registered"] for d in det} == {
        "firewall2.jbogaert.be": True,
        "192.168.10.3": False,
        "ha.jbogaert.be": True,
    }


async def test_change_settings_in_authentik_with_preview(admin, fake_authentik):
    await _setup(admin, fake_authentik)
    _authentik_like_jonas(fake_authentik)
    fake_authentik.add_group("pve-admins")
    url = "/api/v1/sso-beheer/authentik/proxmoxve"
    change = {
        "redirect_uris": ["https://pve.jbogaert.be:8006", "https://192.168.10.10:8006"],
        "groups": ["pve-admins"],
    }
    r = await admin.post_json(url + "/preview", change)
    assert r.status_code == 200, r.text
    assert r.json()["applied"] is False
    assert r.json()["steps"] == [
        "Redirect URI's: + https://192.168.10.10:8006",
        "Groep pve-admins toegang geven",
    ]
    pk = fake_authentik.applications["proxmoxve"]["provider"]
    assert len(fake_authentik.providers[pk]["redirect_uris"]) == 1  # dry-run wijzigt niets

    r = await _put_json(admin, url, change)
    assert r.status_code == 200 and r.json()["applied"], r.text
    assert [u["url"] for u in fake_authentik.providers[pk]["redirect_uris"]] == change["redirect_uris"]
    assert fake_authentik.bindings_for("proxmoxve")

    # Geen groep meer = iedereen: geweigerd. Onbekende groep: geweigerd. Geen redirect URI: geweigerd.
    for body, text in (
        ({"groups": []}, "minstens één groep"),
        ({"groups": ["bestaat-niet"]}, "bestaat niet"),
        ({"redirect_uris": []}, "minstens één redirect"),
        ({"external_host": "https://x"}, "forward-auth"),
    ):
        r = await admin.post_json(url + "/preview", body)
        assert r.status_code == 422 and text in r.text, (body, r.text)
