"""N1: export van de NPM- en Authentik-config naar JSON, zonder geheimen."""

from __future__ import annotations

import json
from datetime import datetime

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.services.config_export import claim_nightly, scrub
from tests.test_sso_migration import _npm_setup


def test_scrub_removes_secrets_at_every_depth():
    data = {
        "name": "pve",
        "client_secret": "s3cr3t",
        "meta": {"certificate_key": "-----BEGIN PRIVATE KEY-----", "letsencrypt_email": "x@y.z"},
        # gitleaks:allow: enkel de kop van een sleutel, verzonnen; scrub moet ze wissen
        "items": [{"username": "jonas", "password": "pw"}, {"api_token": "t"}],
        "dns_provider_credentials": "dns_cloudflare_api_token = abc",
    }
    assert scrub(data) == {
        "name": "pve",
        "meta": {"letsencrypt_email": "x@y.z"},
        "items": [{"username": "jonas"}, {}],
    }


async def test_export_npm_and_authentik_without_secrets(admin, fake_npm, fake_authentik):
    await _npm_setup(admin, fake_npm, fake_authentik, ["status.domain.be"])
    fake_npm.hosts[0]["advanced_config"] = "# eigen config\nlocation /x { return 204; }"
    fake_npm.certificates = [
        {
            "id": 1,
            "provider": "letsencrypt",
            "nice_name": "domain.be",
            "domain_names": ["*.domain.be"],
            "meta": {"certificate_key": "-----BEGIN PRIVATE KEY-----"},
        }
    ]
    fake_npm.objects["access-lists"] = [
        {"id": 3, "name": "LAN", "items": [{"username": "jonas", "password": "geheim"}], "clients": []}
    ]
    fake_authentik.add_oauth2_provider({"name": "Proxmox", "client_secret": "heel-geheim"})

    r = await admin.post_json("/api/v1/config-exports", {})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["status"] == "ok" and out["errors"] == [], out
    assert out["summary"]["npm"]["proxy_hosts"] == 1 and out["summary"]["npm"]["certificates"] == 1
    assert out["summary"]["authentik"]["providers_oauth2"] == 1

    listing = (await admin.get("/api/v1/config-exports")).json()
    assert [e["id"] for e in listing["items"]] == [out["id"]] and listing["hour"] == 3

    d = await admin.get(f"/api/v1/config-exports/{out['id']}/download")
    assert d.status_code == 200 and "attachment" in d.headers["content-disposition"]
    raw = d.text
    for secret in ("heel-geheim", "PRIVATE KEY", 'geheim"', "npm-secret", "npm-token"):
        assert secret not in raw, secret
    data = json.loads(raw)
    assert data["format"] == "vaultx-config-export/1"
    [npm] = data["npm"]
    assert npm["proxy_hosts"][0]["advanced_config"].startswith("# eigen config")
    assert npm["access_lists"][0]["items"] == [{"username": "jonas"}]
    assert data["authentik"]["providers_oauth2"][0]["name"] == "Proxmox"
    # Enkel wat standaard uit staat (Pushmeldingen op gsm #298, Bitwarden-apps via Authentik #300,
    # Nieuwere versie #308); de rest staat aan.
    assert sorted(data["vaultx"]["plugins"]["disabled"]) == [
        "bitwarden-sso",
        "crashrapporten",
        "inloggen-met-apparaat",
        "kluis-passkey",
        "links-archief",
        "links-controle",
        "links-delen",
        "links-linkwarden",
        "links-rss",
        "notities-publiceren",
        "push",
        "tweestap-mogelijk",
        "uitnodigen",
        "updates",
    ]
    assert data["vaultx"]["plugins"]["states"]["push"] == {
        "enabled": False,
        "switched_on": False,
        "source": "standaard",
    }
    assert data["vaultx"]["plugins"]["states"]["links"] == {
        "enabled": True,
        "switched_on": True,
        "source": "standaard",
    }
    actions = [e["action"] for e in (await admin.get("/api/v1/audit")).json()["items"]]
    assert "config_export.create" in actions and "config_export.download" in actions


async def test_export_reports_partial_when_authentik_is_down(admin, fake_npm, fake_authentik):
    await _npm_setup(admin, fake_npm, fake_authentik, ["status.domain.be"])
    fake_authentik.down = True
    out = (await admin.post_json("/api/v1/config-exports", {})).json()
    assert out["status"] == "partial" and any(e.startswith("Authentik") for e in out["errors"]), out


async def test_only_admins(make_client, admin):
    user = await make_client()
    await user.login("jonas")
    assert (await user.get("/api/v1/config-exports")).status_code == 403
    assert (await user.post_json("/api/v1/config-exports", {})).status_code == 403


async def test_nightly_claim_once_per_day_after_the_hour(clean_db):
    settings = get_settings()
    today = datetime.now().astimezone()
    async with get_sessionmaker()() as db:
        assert await claim_nightly(db, settings, today.replace(hour=1)) is None, "voor 3 uur niet"
    async with get_sessionmaker()() as db:
        assert await claim_nightly(db, settings, today.replace(hour=4)) is not None
    async with get_sessionmaker()() as db:
        assert await claim_nightly(db, settings, today.replace(hour=5)) is None, "vandaag al gedaan"


async def test_failed_nightly_export_warns_on_dashboard(admin, fake_npm, fake_authentik):
    from app.services.config_export import nightly_round

    fake_authentik.down = True
    settings = get_settings().model_copy(update={"config_export_hour": 0})
    from app.services.authentik_client import AuthentikClient
    from tests.conftest import AUTHENTIK_TOKEN

    def factory() -> AuthentikClient:
        return AuthentikClient("http://authentik.test", AUTHENTIK_TOKEN, transport=fake_authentik.transport)

    row = await nightly_round(settings, authentik_factory=factory)
    assert row is not None and row.status == "failed", row.errors
    [w] = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert w["kind"] == "config_export" and w["link"] == "/config-exports"


async def test_export_keeps_disabled_plugins(admin, fake_npm, fake_authentik):
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"authentik": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    out = (await admin.post_json("/api/v1/config-exports", {})).json()
    data = json.loads((await admin.get(f"/api/v1/config-exports/{out['id']}/download")).text)
    plugins = data["vaultx"]["plugins"]
    assert {"authentik", "ldap", "sso-migratie"} <= set(plugins["disabled"])
    assert plugins["states"]["authentik"]["source"] == "vaultx"
    assert plugins["states"]["ldap"] == {"enabled": False, "switched_on": True, "source": "standaard"}
