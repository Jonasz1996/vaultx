"""Backlog 268: pictogrammen van apps in Authentik, uit wat VaultX al van de apps kent."""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.services.icons import Icon
from tests.fake_authentik import FakeAuthentik
from tests.test_authentik_protect import (  # noqa: F401 - fixture: snelle controle na Authentik
    _apply,
    fast_probe,
)
from tests.test_authentik_protect import _setup as _npm_setup
from tests.test_sso_beheer import _authentik_like_jonas, _put_json, _setup

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
ICONS = "/api/v1/sso-beheer/pictogrammen"


@pytest.fixture
def https_vaultx(monkeypatch):
    monkeypatch.setattr(get_settings(), "public_url", "https://vaultx.example.com")


def _icons_for(app, domains: set[str]) -> None:
    async def fetch(domain, allow, upstreams=()):
        return Icon(PNG, "image/png") if domain in domains else None

    app.state.icon_fetcher = fetch


def _url(domain: str) -> str:
    return f"https://vaultx.example.com/icons/{domain}/icon.png"


async def test_apps_without_icon_get_the_vaultx_icon(app, admin, fake_authentik: FakeAuthentik, https_vaultx):
    await _setup(admin, fake_authentik)
    _authentik_like_jonas(fake_authentik)
    # Proxmox heeft al een eigen pictogram in Authentik: dat blijft.
    fake_authentik.applications["proxmoxve"]["meta_icon"] = "application-icons/proxmox.png"
    _icons_for(app, {"pve.example.com", "firewall2.example.com", "zabbix.example.com", "ha.example.com"})

    r = await admin.post_json(f"{ICONS}/preview", {})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["applied"] is False and data["errors"] == []
    # TrueCommand ziet het token enkel via de provider: ook zijn pictogram niet, dus niet aanraken.
    assert {a["slug"]: a["icon_url"] for a in data["apps"]} == {
        "opnsense-fw2": _url("firewall2.example.com"),
        "zabbixsaml": _url("zabbix.example.com"),
        "home-assistant": _url("ha.example.com"),
    }
    assert "meta_icon" not in fake_authentik.applications["zabbixsaml"]  # een voorbeeld wijzigt niets

    r = await _put_json(admin, ICONS, {})
    assert r.status_code == 200 and r.json()["applied"], r.text
    apps = fake_authentik.applications
    assert apps["zabbixsaml"]["meta_icon"] == _url("zabbix.example.com")
    assert apps["home-assistant"]["meta_icon"] == _url("ha.example.com")
    assert apps["proxmoxve"]["meta_icon"] == "application-icons/proxmox.png"
    assert "meta_icon" not in apps["truecommandsaml"]
    audit = await admin.get("/api/v1/audit", params={"action": "sso_beheer.authentik_icons"})
    slugs = sorted(audit.json()["items"][0]["details"]["slugs"])
    assert slugs == ["home-assistant", "opnsense-fw2", "zabbixsaml"]

    # Het overzicht toont de pictogrammen; nog eens: niets meer te doen.
    items = (await admin.get("/api/v1/sso-beheer")).json()["items"]
    live = {a["slug"]: a for i in items for a in i["authentik_apps"]}
    assert live["zabbixsaml"]["has_icon"] and live["zabbixsaml"]["icon_url"] == _url("zabbix.example.com")
    # Een eigen pictogram (een bestand in Authentik) telt mee, ook zonder adres om het hier te tonen.
    assert live["proxmoxve"]["has_icon"] and live["proxmoxve"]["icon_url"] is None
    assert (await admin.post_json(f"{ICONS}/preview", {})).json()["apps"] == []

    # Per app: een eigen pictogram blijft, een onzichtbare app ook.
    for slug, text in (("proxmoxve", "al een pictogram"), ("truecommandsaml", "applicatielijst")):
        r = await admin.post_json(f"/api/v1/sso-beheer/authentik/{slug}/preview", {"icon": True})
        assert r.status_code == 422 and text in r.text, (slug, r.text)


async def test_older_authentik_uses_set_icon_url(app, admin, fake_authentik: FakeAuthentik, https_vaultx):
    await _setup(admin, fake_authentik)
    _authentik_like_jonas(fake_authentik)
    fake_authentik.old_icon_api = True
    _icons_for(app, {"zabbix.example.com"})
    url = "/api/v1/sso-beheer/authentik/zabbixsaml"
    r = await admin.post_json(f"{url}/preview", {"icon": True})
    assert r.status_code == 200 and r.json()["steps"] == [f"Pictogram: {_url('zabbix.example.com')}"], r.text
    assert (await _put_json(admin, url, {"icon": True})).status_code == 200
    assert fake_authentik.applications["zabbixsaml"]["meta_icon"] == _url("zabbix.example.com")
    assert any(r.url.path.endswith("/zabbixsaml/set_icon_url/") for r in fake_authentik.requests)


async def test_no_icon_without_https_or_without_a_real_icon(app, admin, fake_authentik: FakeAuthentik):
    await _setup(admin, fake_authentik)
    _authentik_like_jonas(fake_authentik)
    _icons_for(app, {"zabbix.example.com"})
    # VaultX zonder https-adres: Authentik kan het pictogram niet tonen.
    assert (await admin.post_json(f"{ICONS}/preview", {})).json()["apps"] == []
    r = await admin.post_json("/api/v1/sso-beheer/authentik/zabbixsaml/preview", {"icon": True})
    assert r.status_code == 422 and "https" in r.text


async def test_new_apps_get_the_icon(app, admin, fake_npm, fake_authentik: FakeAuthentik, https_vaultx):
    """Beschermen met Authentik en automatische login: de nieuwe app krijgt het pictogram meteen."""
    _icons_for(app, {"grafana.domain.be"})
    fake_authentik.add_group("vaultx:acme")
    fake_authentik.add_group("vaultx:acme:admin")
    _org, _conn, base, hosts = await _npm_setup(admin, fake_npm, fake_authentik)
    _, change = await _apply(admin, base, hosts[1]["id"])
    assert change["status"] == "applied", change
    assert fake_authentik.applications["vaultx-grafana-domain-be"]["meta_icon"] == _url("grafana.domain.be")

    # Geen pictogram bekend (wiki): de app komt er gewoon, zonder pictogram.
    _, change = await _apply(admin, base, hosts[2]["id"])
    assert change["status"] == "applied", change
    [wiki] = [a for s, a in fake_authentik.applications.items() if "wiki" in s]
    assert "meta_icon" not in wiki


async def test_automatic_login_app_gets_the_icon(app, admin, fake_authentik: FakeAuthentik, https_vaultx):
    from tests.test_app_login import REDIRECT, _org_app

    _icons_for(app, {"wiki.domain.be"})
    _, _, base = await _org_app(admin, fake_authentik)
    r = await admin.post_json(f"{base}/login", {"redirect_uris": [REDIRECT]})
    assert r.status_code == 201, r.text
    [created] = fake_authentik.applications.values()
    assert created["meta_icon"] == _url("wiki.domain.be")
