"""Backlog 192: equivalente domeinen zoals Bitwarden (plugin domeinen)."""

from __future__ import annotations

import pytest

from app.core.errors import VaultXError
from app.services import vault_domains
from app.services.vault_domains import normalize_entry, normalize_groups
from tests.test_vault import bearer, enroll


def test_entries_are_normalized_like_the_apps_compare_them():
    assert normalize_entry(" Example.COM ") == "example.com"
    assert normalize_entry("https://Vault.Example.com:8443/login?x=1") == "vault.example.com"
    assert normalize_entry("vault.example.com/pad") == "vault.example.com"
    assert normalize_entry("192.168.1.10:8443") == "192.168.1.10"
    assert normalize_entry("[FE80::1]:443") == "fe80::1"
    assert normalize_entry("fe80::1") == "fe80::1"
    assert normalize_entry("bücher.de") == "xn--bcher-kva.de"
    assert normalize_entry("localhost") == "localhost"
    assert normalize_entry("example.com.") == "example.com"
    for bad in ("exa mple.com", "-bad.example.com", "a" * 300, "https://", "", "..", "a..b"):
        with pytest.raises(ValueError):
            normalize_entry(bad)
    for half_ip in ("192.168.1", "1.10", "192.168.001.010"):
        with pytest.raises(ValueError, match="geen geldig IP-adres"):
            normalize_entry(half_ip)


def test_groups_are_cleaned_with_clear_errors():
    assert normalize_groups(
        [["example.com", "EXAMPLE.com", "192.168.1.10", " "], [], ["", " "], ["a.example", "b.example"]]
    ) == [["example.com", "192.168.1.10"], ["a.example", "b.example"]]
    assert normalize_groups(None) == []
    with pytest.raises(VaultXError, match="Groep 2 heeft maar één domein"):
        normalize_groups([["a.example", "b.example"], ["c.example", "C.example"]])
    with pytest.raises(VaultXError, match="Groep 1: 'exa mple.com' is geen geldige domeinnaam"):
        normalize_groups([["exa mple.com", "b.example"]])
    with pytest.raises(VaultXError, match="Hoogstens 100 groepen"):
        normalize_groups([[f"a{i}.example", f"b{i}.example"] for i in range(101)])
    with pytest.raises(VaultXError, match="meer dan 50"):
        normalize_groups([[f"h{i}.example" for i in range(51)]])


async def test_bitwarden_api_sync_and_push(make_client, admin, monkeypatch):
    pushed: list[tuple] = []

    async def record(db, user_id, type_, **kw):
        pushed.append((user_id, int(type_), kw.get("context")))

    monkeypatch.setattr(vault_domains, "publish", record)
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account, identifier="dev-7")

    r = await c.get("/api/settings/domains", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"equivalentDomains": [], "globalEquivalentDomains": [], "object": "domains"}
    before = (await c.get("/api/accounts/revision-date", headers=h)).json()

    body = {
        "equivalentDomains": [["Example.com", "https://192.168.1.10/"], ["a.example", "b.example"]],
        "excludedGlobalEquivalentDomains": [2, 7],
    }
    r = await c.put("/api/settings/domains", json=body, headers=h)
    assert r.status_code == 200, r.text
    groups = [["example.com", "192.168.1.10"], ["a.example", "b.example"]]
    assert r.json()["equivalentDomains"] == groups
    assert r.json()["globalEquivalentDomains"] == []
    # De apps halen het bij hun volgende sync op: revisiedatum vooruit en een SyncSettings-melding.
    assert (await c.get("/api/accounts/revision-date", headers=h)).json() > before
    assert len(pushed) == 1 and pushed[0][1] == 10 and pushed[0][2] == "dev-7"

    sync = (await c.get("/api/sync", headers=h)).json()
    assert sync["domains"] == {
        "equivalentDomains": groups,
        "globalEquivalentDomains": [],
        "object": "domains",
    }
    assert (await c.get("/api/sync", params={"excludeDomains": "true"}, headers=h)).json()["domains"] is None

    # Dezelfde groepen opnieuw (ook via POST, zoals oudere apps): niets nieuws, geen melding.
    r = await c.post("/api/settings/domains", json={"equivalentDomains": groups}, headers=h)
    assert r.status_code == 200 and r.json()["equivalentDomains"] == groups
    assert len(pushed) == 1

    r = await c.put("/api/settings/domains", json={"equivalentDomains": [["enkel.example"]]}, headers=h)
    assert r.status_code == 400 and "minstens twee" in r.json()["message"]

    audit = (await admin.get("/api/v1/audit", params={"action": "vault.domains.update"})).json()["items"]
    assert len(audit) == 1 and audit[0]["details"]["groepen"] == 2 and audit[0]["details"]["domeinen"] == 4


async def test_web_vault_api_and_plugin_off(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account)

    assert (await c.get("/api/v1/me/vault/domains")).json() == {"groups": []}
    r = await c.request(
        "PUT",
        "/api/v1/me/vault/domains",
        json={"groups": [["vault.example.com", "192.168.1.10"]]},
        headers=c.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"groups": [["vault.example.com", "192.168.1.10"]]}
    assert (await c.request("PUT", "/api/v1/me/vault/domains", json={"groups": []})).status_code == 403
    r = await c.request(
        "PUT",
        "/api/v1/me/vault/domains",
        json={"groups": [["x y", "b.example"]]},
        headers=c.mutating_headers(),
    )
    assert r.status_code == 400 and "Groep 1" in r.json()["detail"]
    assert (await c.get("/api/settings/domains", headers=h)).json()["equivalentDomains"] == [
        ["vault.example.com", "192.168.1.10"]
    ]

    # Plugin uit: de apps zien geen groepen meer, bewaren kan niet, maar niets wordt gewist.
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"domeinen": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert (await c.get("/api/settings/domains", headers=h)).json()["equivalentDomains"] == []
    assert (await c.get("/api/sync", headers=h)).json()["domains"]["equivalentDomains"] == []
    put = await c.put("/api/settings/domains", json={"equivalentDomains": []}, headers=h)
    assert put.status_code == 404
    assert (await c.get("/api/v1/me/vault/domains")).status_code == 404

    await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"domeinen": True}}, headers=admin.mutating_headers()
    )
    assert (await c.get("/api/v1/me/vault/domains")).json() == {
        "groups": [["vault.example.com", "192.168.1.10"]]
    }
