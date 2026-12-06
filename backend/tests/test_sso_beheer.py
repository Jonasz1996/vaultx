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
