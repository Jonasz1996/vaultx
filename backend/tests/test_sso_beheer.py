"""SSO-beheer (plugin sso-beheer): overzicht per app, Authentik-app, autofill-account, Invuller-lijst."""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.fake_authentik import FakeAuthentik
from tests.test_plugins import _put
from tests.test_sso_migration import _breakglass, _cipher, _manual_app, _org, _vault


async def _put_json(c, url: str, body: dict):
    return await c.request("PUT", url, json=body, headers=c.mutating_headers())


async def _setup(admin, fake_authentik: FakeAuthentik):
    org = await _org(admin, fake_authentik)
    npm = await _manual_app(admin, org, "NPM", "https://npm.example.com", "nginx-proxy-manager")
    pve = await _manual_app(admin, org, "Proxmox", "https://pve.example.com:8006", "proxmox")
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
    assert rows["Proxmox"]["hosts"] == ["pve.example.com:8006"]

    # Autofill-account voor NPM: een login-item uit de eigen kluis (enkel het id gaat mee).
    cid = await _cipher(admin, account, h, "NPM beheer")
    r = await _put_json(admin, f"{npm}/autofill", {"cipher_id": cid})
    assert r.status_code == 200, r.text
    rows = {i["name"]: i for i in (await admin.get("/api/v1/sso-beheer")).json()["items"]}
    assert rows["NPM"]["autofill"]["cipher_id"] == cid and rows["NPM"]["autofill"]["present"]

    r = await admin.get("/api/vaultx/autofill-accounts", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"accounts": [{"app": "NPM", "cipher_id": cid, "hosts": ["npm.example.com"]}]}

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
            "redirect_uris": [{"matching_mode": "strict", "url": "https://pve.example.com:8006"}],
        }
    )
    fake.add_app("proxmoxve", pve["pk"], name="Proxmox VE", launch="https://pve.example.com:8006")
    opn = fake.add_oauth2_provider(
        {
            "name": "opnsense-fw2",
            "client_type": "public",
            "redirect_uris": [
                {
                    "matching_mode": "strict",
                    "url": "https://firewall2.example.com/authentik-sso/callback.php",
                },
                {"matching_mode": "strict", "url": "https://192.168.1.3/authentik-sso/callback.php"},
            ],
        }
    )
    fake.add_app("opnsense-fw2", opn["pk"], name="OPNsense fw2")
    g = fake.add_group("firewall-admins")
    fake.bind("opnsense-fw2", group=g["pk"])
    saml = fake.add_saml_provider("zabbixsaml", "https://zabbix.example.com/index_sso.php?acs")
    fake.add_app("zabbixsaml", saml["pk"], name="Zabbix")
    # Home Assistant (integratie sso_login): enkel voor de groep homeassistant-admins, dus voor het
    # serviceaccount van VaultX verborgen in de gewone applicatielijst.
    ha = fake.add_oauth2_provider(
        {
            "name": "home-assistant",
            "client_type": "confidential",
            "redirect_uris": [
                {"matching_mode": "strict", "url": "https://ha.example.com/auth/sso_login/callback"}
            ],
        }
    )
    fake.add_app("home-assistant", ha["pk"], name="Home Assistant", launch="https://ha.example.com")
    fake.bind("home-assistant", group=fake.add_group("homeassistant-admins")["pk"])
    fake.policy_hidden.add("home-assistant")
    # TrueCommand: de lijst toont hem nooit (bv. token zonder rechten op die app), de provider wel.
    tc = fake.add_saml_provider("truecommandsaml", "https://truecommand.example.com/saml/acs")
    fake.add_app("truecommandsaml", tc["pk"], name="TrueCommand")
    fake.list_hidden.add("truecommandsaml")


def _http(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url.endswith("/.well-known/openid-configuration"):
        return httpx.Response(200, json={"issuer": url})
    if "/application/saml/" in url:
        return httpx.Response(404)
    if request.url.host == "firewall2.example.com" and request.url.path == "/authentik-sso/login.php":
        return httpx.Response(302, headers={"location": "https://auth/application/o/authorize/?x=1"})
    if request.url.host == "firewall2.example.com":
        return httpx.Response(200, text='<form><input type="password" name="passwordfld"></form>')
    if request.url.host == "ha.example.com" and request.url.path == "/auth/providers":
        providers = [{"name": "Home Assistant Local", "type": "homeassistant"}]
        return httpx.Response(200, json={"providers": providers})
    if request.url.host == "ha.example.com" and request.method == "OPTIONS":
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
    assert ha["authentik_apps"][0]["launch_url"] == "https://ha.example.com"
    tc = rows["TrueCommand"]["authentik_apps"][0]  # naam uit assigned_application_name van de provider
    assert tc["method"] == "saml" and tc["groups_known"] is False
    assert data["authentik_counts"]["applicaties"] == 5 and data["authentik_warnings"] == []
    # De OPNsense-knop herkend aan de redirect URI, op twee adressen, en Home Assistant (sso_login);
    # nog niet geregistreerd.
    det = data["detected_plugins"]
    assert {(d["plugin_key"], d["host"], d["registered"]) for d in det} == {
        ("opnsense-authentik", "firewall2.example.com", False),
        ("opnsense-authentik", "192.168.1.3", False),
        ("home-assistant-sso", "ha.example.com", False),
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
            "host": "firewall2.example.com",
            "web_url": "https://firewall2.example.com",
            "settings": {
                "client_id": "opnsense-fw2",
                "user_map": "jonas=Jonas",
                "issuer": "https://authentik.example.com/application/o/opnsense-fw2/",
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
            "host": "ha.example.com",
            "web_url": "https://ha.example.com",
            "settings": {"client_id": "home-assistant"},
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "geinstalleerd" and r.json()["last_error"] is None
    det = (await admin.get("/api/v1/sso-beheer")).json()["detected_plugins"]
    assert {d["host"]: d["registered"] for d in det} == {
        "firewall2.example.com": True,
        "192.168.1.3": False,
        "ha.example.com": True,
    }


async def test_check_in_batches_and_one_odd_app_never_fails_the_rest(admin, fake_authentik, monkeypatch):
    """Webcheck 13/12: POST /sso-beheer/check gaf een 500 voor alle 95 apps en de kolom "Werkt" bleef op
    "controleren…" staan. Nu vraagt de pagina in stukken, en een vreemde, trage of falende app wordt
    een "let op" bij die app; de rest wordt gewoon gecontroleerd."""
    import asyncio

    await _setup(admin, fake_authentik)
    _authentik_like_jonas(fake_authentik)

    def oidc(slug: str, redirect: str, mode: str = "strict", launch: str | None = None) -> None:
        prov = fake_authentik.add_oauth2_provider(
            {
                "name": slug,
                "client_type": "confidential",
                "redirect_uris": [{"matching_mode": mode, "url": redirect}],
            }
        )
        fake_authentik.add_app(slug, prov["pk"], name=slug.title(), launch=launch)

    oidc("regex-app", "https://.*\\.example\\.com/callback", mode="regex")
    oidc("idna", "https://idna.example.com/cb", launch="https://exämple..com/")
    oidc("traag", "https://traag.example.com/cb", launch="https://traag.example.com")
    oidc("boem", "https://boem.example.com/cb", launch="https://boem.example.com")

    async def web(request: httpx.Request) -> httpx.Response:
        if request.url.host == "traag.example.com":
            await asyncio.sleep(5)  # bv. een app die eindeloos streamt of nooit antwoordt
        if request.url.host == "boem.example.com":
            raise RuntimeError("onverwacht")
        return _http(request)

    monkeypatch.setattr(sso_live, "HTTP_TRANSPORT", httpx.MockTransport(web))
    monkeypatch.setattr(sso_live, "APP_TIMEOUT", 0.5)

    # Het overzicht leest Authentik; de stukken daarna lezen Authentik niet opnieuw.
    assert (await admin.get("/api/v1/sso-beheer")).status_code == 200
    reads = len(fake_authentik.requests)
    wanted = ["traag", "boem", "regex-app", "idna", "proxmoxve", "weg", "proxmoxve"]
    r = await admin.post_json("/api/v1/sso-beheer/check", {"slugs": wanted})
    assert r.status_code == 200, r.text
    assert r.json()["error"] is None
    res = {x["slug"]: x for x in r.json()["results"]}
    # Volgorde zoals gevraagd, een dubbele één keer.
    assert list(res) == ["traag", "boem", "regex-app", "idna", "proxmoxve", "weg"]
    msgs = {slug: [c["message"] for c in x["checks"]] for slug, x in res.items()}
    # Elke controle heeft een code; de Nederlandse tekst van de pagina is dezelfde als die van de server.
    for x in res.values():
        for c in x["checks"]:
            assert _nl_check(c) == c["message"], c
    # Traag: wat al gecontroleerd was blijft staan, dan "afgebroken".
    assert res["traag"]["status"] == "let_op"
    assert msgs["traag"][0] == "OIDC-discovery van Authentik antwoordt"
    assert msgs["traag"][-1].startswith("Controle afgebroken na 0.5 s")
    assert res["boem"]["status"] == "let_op" and msgs["boem"][-1] == "Controle mislukt (RuntimeError)"
    # Een regex als redirect URI is geen adres om te proberen; een ongeldige hostnaam is "ongeldig adres".
    assert not any("bereikbaar" in m or "mislukt" in m for m in msgs["regex-app"])
    assert "App niet bereikbaar vanaf VaultX (ongeldig adres)" in msgs["idna"]
    assert res["proxmoxve"]["status"] == "let_op" and "Geen groep gekoppeld" in msgs["proxmoxve"][-2]
    assert msgs["weg"] == ["Niet (meer) gevonden in Authentik; vernieuw de pagina"]
    assert len(fake_authentik.requests) == reads

    # Een wijziging via VaultX wist het geheugen: de volgende controle ziet de nieuwe groep.
    fake_authentik.add_group("pve-admins")
    url = "/api/v1/sso-beheer/authentik/proxmoxve"
    assert (await _put_json(admin, url, {"groups": ["pve-admins"]})).json()["applied"]
    r = await admin.post_json("/api/v1/sso-beheer/check", {"slugs": ["proxmoxve"]})
    assert r.json()["results"][0]["status"] == "ok", r.text

    # Hoogstens 25 apps per aanroep; Authentik plat = een foutmelding, geen 500.
    r = await admin.post_json("/api/v1/sso-beheer/check", {"slugs": [f"app{i}" for i in range(26)]})
    assert r.status_code == 422
    from app.services import sso_beheer

    sso_beheer.forget_live()
    fake_authentik.down = True
    r = await admin.post_json("/api/v1/sso-beheer/check", {"slugs": ["proxmoxve"]})
    assert r.status_code == 200 and r.json()["results"] == [], r.text
    assert r.json()["error"].startswith("Authentik lezen lukte niet: Applicaties lezen")


async def test_change_settings_in_authentik_with_preview(admin, fake_authentik):
    await _setup(admin, fake_authentik)
    _authentik_like_jonas(fake_authentik)
    fake_authentik.add_group("pve-admins")
    url = "/api/v1/sso-beheer/authentik/proxmoxve"
    change = {
        "redirect_uris": ["https://pve.example.com:8006", "https://192.168.1.10:8006"],
        "groups": ["pve-admins"],
    }
    r = await admin.post_json(url + "/preview", change)
    assert r.status_code == 200, r.text
    assert r.json()["applied"] is False
    assert r.json()["steps"] == [
        "Redirect URI's: + https://192.168.1.10:8006",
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


LOCALES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "i18n" / "locales"


def _nl_check(check: dict) -> str:
    """De tekst die de pagina in het Nederlands toont voor een controle (sso.checks.<code>)."""
    text = json.loads((LOCALES / "nl.json").read_text())["sso"]["checks"][check["code"]]
    return re.sub(r"\{(\w+)\}", lambda m: str(check["vars"][m.group(1)]), text)


def test_every_check_code_has_a_text_in_each_language() -> None:
    """Webcheck 13/12: in het Engels bleef de pagina Nederlands. De controles hebben nu een code en
    de pagina toont de tekst in de taal van de gebruiker; elke code moet in elke taal bestaan."""
    source = Path(sso_live.__file__).read_text()
    codes = set(re.findall(r'(?:add|_check)\(\s*"(?:ok|let_op|fout)",\s*"(\w+)"', source))
    assert {"oidc_ok", "app_down", "timeout", "failed", "not_found"} <= codes
    for code in ("nl", "en"):
        texts = json.loads((LOCALES / f"{code}.json").read_text())["sso"]["checks"]
        assert codes <= set(texts), (code, codes - set(texts))
