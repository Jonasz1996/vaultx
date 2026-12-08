"""Backlog 165: archiveren vanuit de Bitwarden-apps (`PUT /api/ciphers/archive` en `/unarchive`)."""

from __future__ import annotations

import os

from tests.bw_crypto import wrap_for
from tests.test_vault import bearer, enroll, login_item
from tests.test_vault_orgs import BASE, _enc, _org_cipher, _person


async def _item(c, account, h, name: str) -> str:
    r = await c.post("/api/ciphers", json=login_item(account, name, "u", "pw"), headers=h)
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def test_archive_and_unarchive_own_items(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account)
    a, b, trashed = [await _item(c, account, h, n) for n in ("Grafana", "Proxmox", "Oud")]
    assert (await c.put(f"/api/ciphers/{trashed}/delete", headers=h)).status_code == 200
    before = (await c.get("/api/accounts/revision-date", headers=h)).json()

    r = await c.put("/api/ciphers/archive", json={"ids": [a, b, trashed]}, headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["object"] == "list" and sorted(x["id"] for x in data["data"]) == sorted([a, b])
    assert all(x["archivedDate"] for x in data["data"])
    assert (await c.get("/api/accounts/revision-date", headers=h)).json() > before
    sync = {x["id"]: x for x in (await c.get("/api/sync", headers=h)).json()["ciphers"]}
    assert sync[a]["archivedDate"] and sync[b]["archivedDate"] and sync[trashed]["archivedDate"] is None

    # Al gearchiveerd of in de prullenbak: niets te doen, met een duidelijke melding.
    r = await c.put("/api/ciphers/archive", json={"ids": [a, trashed]}, headers=h)
    assert r.status_code == 400 and "Niets gearchiveerd" in r.json()["message"]

    r = await c.put(f"/api/ciphers/{a}/unarchive", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == a and r.json()["archivedDate"] is None
    r = await c.put(f"/api/ciphers/{a}/unarchive", headers=h)
    assert r.status_code == 400
    r = await c.put("/api/ciphers/unarchive", json={"ids": [b]}, headers=h)
    assert r.status_code == 200 and r.json()["data"][0]["archivedDate"] is None
    r = await c.put(f"/api/ciphers/{b}/archive", headers=h)
    assert r.status_code == 200 and r.json()["archivedDate"]

    # Een item van iemand anders bestaat niet voor jou.
    other = await make_client()
    other_acc = await enroll(other, "piet")
    oh = await bearer(other, other_acc, identifier="dev-piet")
    assert (await other.put(f"/api/ciphers/{a}/archive", headers=oh)).status_code == 400

    audit = (await admin.get("/api/v1/audit", params={"action": "vault.item."})).json()["items"]
    acts = [e["action"] for e in audit if e["action"] in ("vault.item.archive", "vault.item.unarchive")]
    assert sorted(acts) == ["vault.item.archive"] * 3 + ["vault.item.unarchive"] * 2


async def test_shared_vault_items_are_not_archived(admin, make_client):
    """Bitwarden archiveert per persoon, ook in een gedeelde kluis; dat kent VaultX nog niet."""
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    olga, olga_acc, olga_pl, olga_bw = await _person(make_client, "olga", ["vaultx:acme:admin"])
    org_key = os.urandom(64)
    body = {"key": wrap_for(olga_pl["public_key"], org_key), "collection_name": _enc(org_key, "Algemeen")}
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 204
    [view] = (await olga.get(BASE)).json()
    shared = await _org_cipher(org["id"], org_key, "wifi", [view["collections"][0]["id"]])
    r = await olga.put("/api/ciphers/archive", json={"ids": [shared]}, headers=olga_bw)
    assert r.status_code == 400 and "gedeelde kluis" in r.json()["message"]
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    assert next(x for x in sync["ciphers"] if x["id"] == shared)["archivedDate"] is None
