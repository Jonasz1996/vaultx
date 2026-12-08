"""Backlog 166 (Vaultwarden 1.37.4, CVE-2026-95814): een lid dat nog niet bevestigd is, mag niets met de
items van de gedeelde kluis, ook niet als zijn team toegang heeft tot een collectie of als hij beheerder
is. Bij Vaultwarden tot en met 1.37.3 keek de toegang tot collecties niet naar de status van het lid:
een niet-bevestigd of ingetrokken lid kon items lezen, wijzigen en wissen. In VaultX geeft enkel een
bewaarde (bevestigde) organisatiesleutel toegang. Een gedeactiveerd account: zie
test_vault.py::test_revoked_device_and_deactivated_user_lose_access."""

from __future__ import annotations

from tests.test_vault_org_attachments import _attach
from tests.test_vault_org_ciphers import _item, _setup
from tests.test_vault_orgs import BASE, _enc, _person

DENIED = (403, 404)


async def _olga_sees(olga, olga_bw, iid: str) -> dict:
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    [item] = [x for x in sync["ciphers"] if x["id"] == iid]
    return item


async def test_unconfirmed_members_cannot_touch_shared_items(admin, make_client):
    org, key, cols, (olga, olga_bw), (bob, _, bob_bw) = await _setup(admin, make_client)
    body = {"cipher": _item(key, "pve", org["id"]), "collectionIds": [cols["Servers"]]}
    r = await bob.post("/api/ciphers/create", json=body, headers=bob_bw)
    assert r.status_code == 200, r.text
    iid = r.json()["id"]
    r, aid = await _attach(bob, bob_bw, iid, key, "config.yml", b"inhoud")
    assert r.status_code == 200, r.text
    before = await _olga_sees(olga, olga_bw, iid)

    # Pete zit in team Ops (bewerken in Servers), Mia is beheerder: allebei nog niet bevestigd.
    pete, _, _, pete_bw = await _person(make_client, "pete", ["vaultx:acme/ops"])
    mia, _, _, mia_bw = await _person(make_client, "mia", ["vaultx:acme:admin"])
    [view] = (await olga.get(BASE)).json()
    pending = {m["name"].lower() for m in view["members"] if not m["confirmed"]}
    assert pending == {"pete", "mia"}

    for who, c, bw in (("pete", pete, pete_bw), ("mia", mia, mia_bw)):
        sync = (await c.get("/api/sync", headers=bw)).json()
        assert sync["profile"]["organizations"] == [] and sync["collections"] == [], who
        assert not [x for x in sync["ciphers"] if x["organizationId"]], who
        assert not [
            x for x in (await c.get("/api/ciphers", headers=bw)).json()["data"] if x["organizationId"]
        ]
        assert (await c.get("/api/collections", headers=bw)).json()["data"] == []

        calls = [
            ("GET", f"/api/ciphers/{iid}", None),
            ("GET", f"/api/ciphers/{iid}/details", None),
            ("PUT", f"/api/ciphers/{iid}", _item(key, "overschreven", org["id"])),
            ("PUT", f"/api/ciphers/{iid}/partial", {"folderId": None, "favorite": True}),
            ("PUT", f"/api/ciphers/{iid}/collections_v2", {"collectionIds": [cols["Docs"]]}),
            ("PUT", f"/api/ciphers/{iid}/delete", None),
            ("PUT", f"/api/ciphers/{iid}/restore", None),
            ("DELETE", f"/api/ciphers/{iid}", None),
            ("GET", f"/api/ciphers/{iid}/attachment/{aid}", None),
            ("GET", f"/api/ciphers/{iid}/attachment/{aid}/renew", None),
            ("DELETE", f"/api/ciphers/{iid}/attachment/{aid}", None),
            (
                "POST",
                f"/api/ciphers/{iid}/attachment/v2",
                {"fileName": _enc(key, "x.txt"), "key": _enc(key, "k" * 64), "fileSize": 10},
            ),
            ("GET", f"/api/organizations/{org['id']}/export", None),
        ]
        for method, path, payload in calls:
            r = await c.request(method, path, json=payload, headers=bw)
            assert r.status_code in DENIED, (who, method, path, r.status_code, r.text)

        # Een nieuw item in de gedeelde kluis, of een eigen item erheen delen: geweigerd.
        r = await c.post(
            "/api/ciphers/create",
            json={"cipher": _item(key, "nieuw", org["id"]), "collectionIds": [cols["Servers"]]},
            headers=bw,
        )
        assert r.status_code in DENIED, (who, r.text)
        own = (await c.post("/api/ciphers", json=_item(key, "eigen", None), headers=bw)).json()["id"]
        r = await c.put(
            f"/api/ciphers/{own}/share",
            json={"cipher": _item(key, "eigen", org["id"]), "collectionIds": [cols["Servers"]]},
            headers=bw,
        )
        assert r.status_code in DENIED, (who, r.text)

        # Bulk: wissen, archiveren en verplaatsen slaan een vreemd item over of weigeren (400/404).
        for method, path, payload in (
            ("PUT", "/api/ciphers/delete", {"ids": [iid]}),
            ("POST", "/api/ciphers/delete", {"ids": [iid]}),
            ("PUT", "/api/ciphers/archive", {"ids": [iid]}),
            ("PUT", "/api/ciphers/move", {"ids": [iid], "folderId": None}),
        ):
            r = await c.request(method, path, json=payload, headers=bw)
            assert r.status_code in (200, 400, *DENIED), (who, path, r.status_code)

    # Bij Olga is er niets veranderd: zelfde item, niet gewist, bijlage er nog.
    after = await _olga_sees(olga, olga_bw, iid)
    assert after["revisionDate"] == before["revisionDate"] and after["deletedDate"] is None
    assert after["name"] == before["name"] and [a["id"] for a in after["attachments"]] == [aid]
    assert after["collectionIds"] == [cols["Servers"]]

    # Na de bevestiging heeft Pete wel toegang (via team Ops).
    [view] = (await olga.get(BASE)).json()
    from tests.bw_crypto import wrap_for

    pete_row = next(m for m in view["members"] if m["name"].lower() == "pete")
    r = await olga.post_json(
        f"{BASE}/{org['id']}/members/{pete_row['user_id']}/confirm",
        {"key": wrap_for(pete_row["public_key"], key)},
    )
    assert r.status_code == 204, r.text
    assert (await pete.get(f"/api/ciphers/{iid}", headers=pete_bw)).status_code == 200
