"""Backlog 165: archiveren vanuit de Bitwarden-apps (`PUT /api/ciphers/archive` en `/unarchive`)."""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.db import get_sessionmaker
from app.models import VaultCipherArchive
from tests.test_vault import bearer, enroll, login_item
from tests.test_vault_org_ciphers import _item as _org_item
from tests.test_vault_org_ciphers import _setup
from tests.test_vault_orgs import _person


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


async def test_shared_vault_items_are_archived_per_person(admin, make_client):
    """Backlog 168: zoals Bitwarden archiveert ieder een item van een gedeelde kluis voor zichzelf,
    ook met enkel leesrecht. De anderen zien het gewoon; het item zelf krijgt geen nieuwe revisie."""
    org, key, cols, (olga, olga_bw), (bob, bob_acc, bob_bw) = await _setup(admin, make_client)
    create = {"cipher": _org_item(key, "wifi", org["id"]), "collectionIds": [cols["Docs"]]}
    r = await olga.post("/api/ciphers/create", json=create, headers=olga_bw)
    assert r.status_code == 200, r.text
    iid, rev = r.json()["id"], r.json()["revisionDate"]

    def item(sync: dict) -> dict:
        return next(x for x in sync["ciphers"] if x["id"] == iid)

    before = (await bob.get("/api/accounts/revision-date", headers=bob_bw)).json()
    r = await bob.put(f"/api/ciphers/{iid}/archive", headers=bob_bw)  # Docs: alleen lezen voor Bob
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["archivedDate"] and out["collectionIds"] == [cols["Docs"]] and out["edit"] is False
    assert (await bob.get("/api/accounts/revision-date", headers=bob_bw)).json() > before
    assert item((await bob.get("/api/sync", headers=bob_bw)).json())["archivedDate"]
    theirs = item((await olga.get("/api/sync", headers=olga_bw)).json())
    assert theirs["archivedDate"] is None and theirs["revisionDate"] == rev
    assert (await bob.get(f"/api/ciphers/{iid}", headers=bob_bw)).json()["archivedDate"]
    assert (await olga.get(f"/api/ciphers/{iid}", headers=olga_bw)).json()["archivedDate"] is None
    r = await bob.put("/api/ciphers/archive", json={"ids": [iid]}, headers=bob_bw)
    assert r.status_code == 400 and "Niets gearchiveerd" in r.json()["message"]

    # Olga bewerkt het item, ook met een archiefdatum in haar opslag: het archief van Bob blijft,
    # het hare verandert niet.
    edit = _org_item(key, "wifi 2", org["id"], archivedDate="2026-12-01T00:00:00Z", lastKnownRevisionDate=rev)
    r = await olga.put(f"/api/ciphers/{iid}", json=edit, headers=olga_bw)
    assert r.status_code == 200 and r.json()["archivedDate"] is None
    assert item((await bob.get("/api/sync", headers=bob_bw)).json())["archivedDate"]

    # Samen met een eigen item in één keer; dan weer uit het archief.
    mine = await _item(bob, bob_acc, bob_bw, "Mijn NAS")
    r = await bob.put("/api/ciphers/unarchive", json={"ids": [iid]}, headers=bob_bw)
    assert r.status_code == 200 and r.json()["data"][0]["archivedDate"] is None
    r = await bob.put("/api/ciphers/archive", json={"ids": [mine, iid]}, headers=bob_bw)
    assert r.status_code == 200, r.text
    assert sorted(x["id"] for x in r.json()["data"]) == sorted([mine, iid])
    assert all(x["archivedDate"] for x in r.json()["data"])
    assert item((await olga.get("/api/sync", headers=olga_bw)).json())["archivedDate"] is None

    # Wie het item niet ziet, archiveert niets.
    eve, _, _, eve_bw = await _person(make_client, "eve", [])
    r = await eve.put(f"/api/ciphers/{iid}/archive", headers=eve_bw)
    assert r.status_code == 400

    audit = (await admin.get("/api/v1/audit", params={"action": "vault.item.archive"})).json()["items"]
    shared = [e for e in audit if e["target_id"] == iid]
    assert len(shared) == 2 and all(e["details"]["enkel_voor_jou"] for e in shared)
    assert all(e["organization_id"] == org["id"] for e in shared)

    # Definitief weg: het archief van Bob gaat mee (ON DELETE CASCADE).
    assert (await olga.delete(f"/api/ciphers/{iid}", headers=olga_bw)).status_code == 200
    async with get_sessionmaker()() as db:
        assert (await db.scalar(select(func.count()).select_from(VaultCipherArchive))) == 0


async def test_archived_when_shared_or_created_stays_with_that_person(admin, make_client):
    """Een gearchiveerd eigen item delen, of een item gearchiveerd aanmaken in een gedeelde kluis: het
    staat enkel in het archief van wie het deed (backlog 168)."""
    org, key, cols, (olga, olga_bw), (bob, bob_acc, bob_bw) = await _setup(admin, make_client)
    pid = await _item(bob, bob_acc, bob_bw, "Oude NAS")
    r = await bob.put(f"/api/ciphers/{pid}/archive", headers=bob_bw)
    rev = r.json()["revisionDate"]
    shared = _org_item(key, "Oude NAS", org["id"], lastKnownRevisionDate=rev)
    r = await bob.put(
        f"/api/ciphers/{pid}/share",
        json={"cipher": shared, "collectionIds": [cols["Servers"]]},
        headers=bob_bw,
    )
    assert r.status_code == 200, r.text
    assert r.json()["organizationId"] == org["id"] and r.json()["archivedDate"]
    assert (
        next(x for x in (await olga.get("/api/sync", headers=olga_bw)).json()["ciphers"] if x["id"] == pid)[
            "archivedDate"
        ]
        is None
    )

    create = {
        "cipher": _org_item(key, "archief", org["id"], archivedDate="2026-12-01T00:00:00Z"),
        "collectionIds": [cols["Servers"]],
    }
    r = await bob.post("/api/ciphers/create", json=create, headers=bob_bw)
    assert r.status_code == 200 and r.json()["archivedDate"]
    assert (await olga.get(f"/api/ciphers/{r.json()['id']}", headers=olga_bw)).json()["archivedDate"] is None
