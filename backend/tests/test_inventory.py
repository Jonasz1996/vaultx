"""Backlog 50: apps uit ClusterForge, en welke apps geen login hebben."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from app.services.inventory import origin_key

CF = "/api/v1/inventory/clusterforge"
APPS = "/api/v1/me/vault/apps"
SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[2] / "docs" / "contract" / "clusterforge-inventory.schema.json"
    ).read_text()
)
BODY = {
    "apps": [
        {
            "id": "grafana",
            "name": "Grafana",
            "url": "https://grafana.lan",
            "group": "monitoring",
            "login": "app",
        },
        {"id": "kuma", "name": "Uptime Kuma", "url": "http://192.168.10.20:3001", "login": "app"},
        {"id": "homepage", "name": "Homepage", "url": "https://home.lan", "login": "none"},
    ]
}


async def _mark(c, key: str, no_login: bool) -> int:
    r = await c.put(f"{APPS}/mark", json={"key": key, "no_login": no_login}, headers=c.mutating_headers())
    return r.status_code


async def _key(admin) -> dict[str, str]:
    r = await admin.post_json("/api/v1/me/api-keys", {"name": "ClusterForge", "expires_in_days": 365})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_origin_key():
    assert origin_key("https://Grafana.lan/login") == "grafana.lan:443"
    assert origin_key("grafana.lan") == "grafana.lan:443"
    assert origin_key("http://10.0.0.1:3001/x") == "10.0.0.1:3001"
    assert origin_key("http://kuma.lan") == "kuma.lan:80"
    assert origin_key("https://") is None


def test_schema_matches_example():
    Draft202012Validator.check_schema(SCHEMA)
    v = Draft202012Validator(SCHEMA)
    assert not list(v.iter_errors(BODY))
    assert list(v.iter_errors({"apps": [{"id": "x", "name": "X", "url": "ftp://x"}]}))
    assert list(v.iter_errors({"apps": [{"id": "x", "name": "X", "url": "https://x", "login": "misschien"}]}))


async def test_clusterforge_sync_and_vault_apps(admin, make_client):
    headers = await _key(admin)
    bot = await make_client()
    r = await bot.put(CF, json=BODY, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"added": 3, "updated": 0, "removed": 0, "total": 3}

    # Nog eens hetzelfde: niets veranderd. Daarna één weg, één gewijzigd.
    assert (await bot.put(CF, json=BODY, headers=headers)).json()["added"] == 0
    changed = {"apps": [{**BODY["apps"][0], "name": "Grafana 11"}, BODY["apps"][2]]}
    assert (await bot.put(CF, json=changed, headers=headers)).json() == {
        "added": 0,
        "updated": 1,
        "removed": 1,
        "total": 2,
    }
    listed = (await bot.get(CF, headers=headers)).json()
    assert [a["id"] for a in listed] == ["grafana", "homepage"]

    # Een app uit de catalogus met hetzelfde adres komt er maar één keer in.
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    apps_url = f"/api/v1/organizations/{org['id']}/applications"
    for name, url in (("Grafana (NPM)", "https://grafana.lan/"), ("Wiki", "https://wiki.lan")):
        r = await admin.post_json(apps_url, {"name": name, "url": url})
        assert r.status_code == 201, r.text

    apps = (await admin.get(APPS)).json()
    assert apps["clusterforge_synced_at"]
    by = {a["name"]: a for a in apps["apps"]}
    assert set(by) == {"Grafana 11", "Homepage", "Wiki"}
    assert by["Grafana 11"]["source"] == "clusterforge" and by["Grafana 11"]["group"] == "monitoring"
    assert by["Homepage"]["no_login"] and not by["Homepage"]["marked"]
    assert by["Wiki"]["source"] == "catalog" and not by["Wiki"]["no_login"]

    # Zelf markeren als 'geen login', en weer ongedaan maken.
    key = by["Wiki"]["key"]
    assert (
        await admin.put(f"{APPS}/mark", json={"key": key, "no_login": True}, headers=admin.mutating_headers())
    ).status_code == 204
    assert (
        await admin.put(f"{APPS}/mark", json={"key": key, "no_login": True}, headers=admin.mutating_headers())
    ).status_code == 204
    wiki = next(a for a in (await admin.get(APPS)).json()["apps"] if a["key"] == key)
    assert wiki["no_login"] and wiki["marked"]
    assert (
        await admin.put(
            f"{APPS}/mark", json={"key": key, "no_login": False}, headers=admin.mutating_headers()
        )
    ).status_code == 204
    wiki = next(a for a in (await admin.get(APPS)).json()["apps"] if a["key"] == key)
    assert not wiki["no_login"]
    r = await admin.put(
        f"{APPS}/mark", json={"key": "iets", "no_login": True}, headers=admin.mutating_headers()
    )
    assert r.status_code == 422

    audit = (await admin.get("/api/v1/audit", params={"action": "inventory.clusterforge.sync"})).json()
    assert audit["items"][0]["details"]["removed"] == 1


async def test_clusterforge_only_for_admins_and_valid_input(admin, make_client):
    headers = await _key(admin)
    bad = await make_client()
    for body in (
        {"apps": [{"id": "x", "name": "X", "url": "grafana.lan"}]},
        {
            "apps": [
                {"id": "x", "name": "X", "url": "https://a"},
                {"id": "x", "name": "Y", "url": "https://b"},
            ]
        },
    ):
        assert (await bad.put(CF, json=body, headers=headers)).status_code == 422

    user = await make_client()
    await user.login("bob")
    r = await user.post_json("/api/v1/me/api-keys", {"name": "x", "expires_in_days": 30})
    bob = {"Authorization": f"Bearer {r.json()['token']}"}
    assert (await user.put(CF, json=BODY, headers=bob)).status_code == 403
    assert (await user.get(CF, headers=bob)).status_code == 403
    assert (await bad.put(CF, json=BODY)).status_code == 401

    # Een gewone gebruiker ziet de apps van ClusterForge niet, enkel de catalogus van zijn organisaties.
    assert (await bad.put(CF, json=BODY, headers=headers)).status_code == 200
    mine = (await user.get(APPS)).json()
    assert mine == {"apps": [], "clusterforge_synced_at": None}
