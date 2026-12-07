"""Gedeelde kluizen deel 2: items van een organisatie vanuit de Bitwarden-apps (rechten per collectie)."""

from __future__ import annotations

import os

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import VaultCipherVersion
from tests.bw_crypto import wrap_for
from tests.test_vault_orgs import BASE, _enc, _person


async def _setup(admin, make_client):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    ops = (
        await admin.post_json(f"/api/v1/organizations/{org['id']}/teams", {"slug": "ops", "name": "Ops"})
    ).json()
    dev = (
        await admin.post_json(f"/api/v1/organizations/{org['id']}/teams", {"slug": "dev", "name": "Dev"})
    ).json()
    olga, _, olga_pl, olga_bw = await _person(make_client, "olga", ["vaultx:acme:admin"])
    bob, bob_acc, bob_pl, bob_bw = await _person(make_client, "bob", ["vaultx:acme/ops", "vaultx:acme/dev"])
    key = os.urandom(64)
    body = {"key": wrap_for(olga_pl["public_key"], key), "collection_name": _enc(key, "Algemeen")}
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 204
    [view] = (await olga.get(BASE)).json()
    bob_id = next(m["user_id"] for m in view["members"] if m["name"].lower() == "bob")
    r = await olga.post_json(
        f"{BASE}/{org['id']}/members/{bob_id}/confirm", {"key": wrap_for(bob_pl["public_key"], key)}
    )
    assert r.status_code == 204
    cols = {}
    for name, team, ro in (("Servers", ops, False), ("Docs", dev, True)):
        r = await olga.post_json(
            f"{BASE}/{org['id']}/collections",
            {"name": _enc(key, name), "access": [{"team_id": team["id"], "read_only": ro}]},
        )
        cols[name] = r.json()["id"]
    return org, key, cols, (olga, olga_bw), (bob, bob_acc, bob_bw)


def _item(key: bytes, name: str, org_id: str | None, **extra) -> dict:
    return {
        "type": 1,
        "name": _enc(key, name),
        "organizationId": org_id,
        "login": {"username": _enc(key, "root"), "password": _enc(key, "geheim")},
        **extra,
    }


async def test_create_edit_and_rights_per_collection(admin, make_client):
    org, key, cols, (olga, olga_bw), (bob, _, bob_bw) = await _setup(admin, make_client)

    # Bob maakt een item in Servers (bewerken mag); in Docs (alleen lezen) niet; zonder collectie niet.
    url = "/api/ciphers/create"
    r = await bob.post(
        url, json={"cipher": _item(key, "pve", org["id"]), "collectionIds": [cols["Docs"]]}, headers=bob_bw
    )
    assert r.status_code == 403, r.text
    r = await bob.post(
        url, json={"cipher": _item(key, "pve", org["id"]), "collectionIds": []}, headers=bob_bw
    )
    assert r.status_code == 400
    r = await bob.post(
        url, json={"cipher": _item(key, "pve", org["id"]), "collectionIds": [cols["Servers"]]}, headers=bob_bw
    )
    assert r.status_code == 200, r.text
    item = r.json()
    assert item["organizationId"] == org["id"] and item["collectionIds"] == [cols["Servers"]] and item["edit"]
    iid = item["id"]

    # Olga (beheerder) ziet het, zet het ook in Docs; Bob kan het nog altijd bewerken (Servers).
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    assert iid in {x["id"] for x in sync["ciphers"]}
    r = await olga.put(
        f"/api/ciphers/{iid}/collections_v2",
        json={"collectionIds": [cols["Servers"], cols["Docs"]]},
        headers=olga_bw,
    )
    assert r.status_code == 200 and set(r.json()["cipher"]["collectionIds"]) == {
        cols["Servers"],
        cols["Docs"],
    }

    got = (await bob.get(f"/api/ciphers/{iid}", headers=bob_bw)).json()
    rev = got["revisionDate"]
    upd = _item(key, "pve nieuw", org["id"], lastKnownRevisionDate=rev)
    r = await bob.put(f"/api/ciphers/{iid}", json=upd, headers=bob_bw)
    assert r.status_code == 200, r.text
    # Een tweede opslag van dezelfde oude kopie: geweigerd.
    assert (await bob.put(f"/api/ciphers/{iid}", json=upd, headers=bob_bw)).status_code == 400
    async with get_sessionmaker()() as db:
        versions = (
            await db.scalars(select(VaultCipherVersion).where(VaultCipherVersion.cipher_id == iid))
        ).all()
        assert [str(v.organization_id) for v in versions] == [org["id"]]
        assert versions[0].user_id is None

    # Nieuwere Bitwarden-clients sturen de revisie op hele seconden: de actuele kopie mag, dezelfde
    # kopie daarna niet meer (de nieuwe revisie ligt in een latere seconde).
    rev = r.json()["revisionDate"]
    whole = {**upd, "lastKnownRevisionDate": rev.split(".")[0].removesuffix("Z") + "Z"}
    r2 = await bob.put(f"/api/ciphers/{iid}", json=whole, headers=bob_bw)
    assert r2.status_code == 200, r2.text
    assert r2.json()["revisionDate"].split(".")[0] > rev.split(".")[0]
    assert (await bob.put(f"/api/ciphers/{iid}", json=whole, headers=bob_bw)).status_code == 400

    # Bob haalt het uit Servers (mag hij), Docs blijft (alleen lezen, niet zijn keuze): daarna alleen lezen.
    r = await bob.put(f"/api/ciphers/{iid}/collections_v2", json={"collectionIds": []}, headers=bob_bw)
    assert r.status_code == 200, r.text
    assert r.json()["cipher"]["collectionIds"] == [cols["Docs"]] and r.json()["cipher"]["edit"] is False
    assert (
        await bob.put(f"/api/ciphers/{iid}", json=_item(key, "x", org["id"]), headers=bob_bw)
    ).status_code == 403
    assert (await bob.put(f"/api/ciphers/{iid}/delete", headers=bob_bw)).status_code == 403

    # Olga: prullenbak, terug, definitief weg.
    assert (await olga.put(f"/api/ciphers/{iid}/delete", headers=olga_bw)).status_code == 200
    r = await olga.put(f"/api/ciphers/{iid}/restore", headers=olga_bw)
    assert r.status_code == 200 and r.json()["deletedDate"] is None
    assert (await olga.delete(f"/api/ciphers/{iid}", headers=olga_bw)).status_code == 200
    assert (await olga.get(f"/api/ciphers/{iid}", headers=olga_bw)).status_code == 404


async def test_share_personal_item(admin, make_client):
    org, key, cols, (olga, olga_bw), (bob, bob_acc, bob_bw) = await _setup(admin, make_client)
    personal = {
        "type": 1,
        "name": bob_acc.enc("mijn nas"),
        "login": {"username": bob_acc.enc("admin"), "password": bob_acc.enc("pw")},
    }
    r = await bob.post("/api/ciphers", json=personal, headers=bob_bw)
    pid = r.json()["id"]
    rev = r.json()["revisionDate"]

    shared = _item(key, "nas", org["id"], lastKnownRevisionDate=rev)
    r = await bob.put(
        f"/api/ciphers/{pid}/share", json={"cipher": shared, "collectionIds": [cols["Docs"]]}, headers=bob_bw
    )
    assert r.status_code == 403, "Docs is alleen lezen"
    r = await bob.put(
        f"/api/ciphers/{pid}/share",
        json={"cipher": shared, "collectionIds": [cols["Servers"]]},
        headers=bob_bw,
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"] == pid and r.json()["organizationId"] == org["id"]

    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    assert pid in {x["id"] for x in sync["ciphers"] if x["organizationId"]}
    sync = (await bob.get("/api/sync", headers=bob_bw)).json()
    mine = [x for x in sync["ciphers"] if x["id"] == pid]
    assert len(mine) == 1 and mine[0]["organizationId"] == org["id"]

    # Een buitenstaander kan het item niet opvragen, bewerken of verwijderen.
    eve, _, _, eve_bw = await _person(make_client, "eve", [])
    assert (await eve.get(f"/api/ciphers/{pid}", headers=eve_bw)).status_code == 404
    assert (
        await eve.put(f"/api/ciphers/{pid}", json=_item(key, "x", None), headers=eve_bw)
    ).status_code == 404
    await eve.delete(f"/api/ciphers/{pid}", headers=eve_bw)
    assert (await olga.get(f"/api/ciphers/{pid}", headers=olga_bw)).status_code == 200

    # In een organisatie zonder lidmaatschap kan je niets maken.
    r = await eve.post(
        "/api/ciphers/create",
        json={"cipher": _item(key, "x", org["id"]), "collectionIds": [cols["Servers"]]},
        headers=eve_bw,
    )
    assert r.status_code == 404
