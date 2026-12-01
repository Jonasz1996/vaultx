"""Bijlagen bij items van een gedeelde kluis: rechten per collectie, zichtbaar voor alle leden met
toegang, en een persoonlijk item met bijlagen delen (attachments2 zoals Bitwarden)."""

from __future__ import annotations

import base64
from urllib.parse import urlsplit

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import VaultAttachment
from tests.bw_crypto import encrypt
from tests.test_vault_org_ciphers import _item, _setup
from tests.test_vault_orgs import _enc, _person


def _blob(key: bytes, content: bytes) -> bytes:
    """EncArrayBuffer zoals de clients: 2 | iv | mac | ciphertext."""
    iv, ct, mac = (base64.b64decode(x) for x in encrypt(content, key[:32], key[32:])[2:].split("|"))
    return bytes([2]) + iv + mac + ct


async def _attach(client, headers, cipher_id: str, key: bytes, name: str, content: bytes):
    blob = _blob(key, content)
    body = {"fileName": _enc(key, name), "key": _enc(key, "k" * 64), "fileSize": len(blob)}
    r = await client.post(f"/api/ciphers/{cipher_id}/attachment/v2", json=body, headers=headers)
    if r.status_code != 200:
        return r, None
    aid = r.json()["attachmentId"]
    files = {"data": ("x", blob, "application/octet-stream")}
    up = await client.post(f"/api/ciphers/{cipher_id}/attachment/{aid}", files=files, headers=headers)
    assert up.status_code == 200, up.text
    return r, aid


async def test_attachments_follow_collection_rights(admin, make_client):
    org, key, cols, (olga, olga_bw), (bob, _, bob_bw) = await _setup(admin, make_client)
    body = {"cipher": _item(key, "pve", org["id"]), "collectionIds": [cols["Servers"]]}
    iid = (await bob.post("/api/ciphers/create", json=body, headers=bob_bw)).json()["id"]

    # Bob mag bewerken in Servers: bijlage toevoegen.
    r, aid = await _attach(bob, bob_bw, iid, key, "config.yml", b"inhoud van de config")
    assert r.status_code == 200, r.text
    assert r.json()["cipherResponse"]["organizationId"] == org["id"]

    # Olga (beheerder) ziet de bijlage in haar sync en kan ze downloaden.
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    [item] = [x for x in sync["ciphers"] if x["id"] == iid]
    [att] = item["attachments"]
    assert att["id"] == aid
    url = urlsplit(att["url"])
    got = await olga.get(f"{url.path}?{url.query}")
    assert got.status_code == 200 and len(got.content) == int(att["size"])
    info = await olga.get(f"/api/ciphers/{iid}/attachment/{aid}", headers=olga_bw)
    assert info.status_code == 200

    async with get_sessionmaker()() as db:
        row = await db.scalar(select(VaultAttachment).where(VaultAttachment.id == aid))
        assert row.user_id is None and str(row.organization_id) == org["id"]

    # Alleen lezen (enkel nog in Docs): bekijken wel, toevoegen of verwijderen niet.
    r = await olga.put(
        f"/api/ciphers/{iid}/collections_v2", json={"collectionIds": [cols["Docs"]]}, headers=olga_bw
    )
    assert r.status_code == 200
    assert (await bob.get(f"/api/ciphers/{iid}/attachment/{aid}", headers=bob_bw)).status_code == 200
    r, _ = await _attach(bob, bob_bw, iid, key, "nog.txt", b"x")
    assert r.status_code == 403
    assert (await bob.delete(f"/api/ciphers/{iid}/attachment/{aid}", headers=bob_bw)).status_code == 403

    # Een buitenstaander ziet niets.
    eve, _, _, eve_bw = await _person(make_client, "eve", [])
    assert (await eve.get(f"/api/ciphers/{iid}/attachment/{aid}", headers=eve_bw)).status_code == 404
    assert (await eve.delete(f"/api/ciphers/{iid}/attachment/{aid}", headers=eve_bw)).status_code == 404

    # De beheerder verwijdert ze.
    r = await olga.delete(f"/api/ciphers/{iid}/attachment/{aid}", headers=olga_bw)
    assert r.status_code == 200 and r.json()["cipher"]["attachments"] is None


async def test_share_item_with_attachments(admin, make_client):
    org, key, cols, (olga, olga_bw), (bob, bob_acc, bob_bw) = await _setup(admin, make_client)
    personal = {"type": 1, "name": bob_acc.enc("nas"), "login": {"username": bob_acc.enc("admin")}}
    r = await bob.post("/api/ciphers", json=personal, headers=bob_bw)
    pid = r.json()["id"]
    blob = _blob(bob_acc.user_key, b"backup")
    body = {"fileName": bob_acc.enc("backup.tar"), "key": bob_acc.enc("k" * 64), "fileSize": len(blob)}
    aid = (await bob.post(f"/api/ciphers/{pid}/attachment/v2", json=body, headers=bob_bw)).json()[
        "attachmentId"
    ]
    files = {"data": ("x", blob, "application/octet-stream")}
    assert (
        await bob.post(f"/api/ciphers/{pid}/attachment/{aid}", files=files, headers=bob_bw)
    ).status_code == 200
    rev = (await bob.get(f"/api/ciphers/{pid}", headers=bob_bw)).json()["revisionDate"]

    # Zonder nieuwe sleutels voor de bijlage: geweigerd (anders kan niemand ze openen).
    shared = _item(key, "nas", org["id"], lastKnownRevisionDate=rev)
    share = {"cipher": shared, "collectionIds": [cols["Servers"]]}
    r = await bob.put(f"/api/ciphers/{pid}/share", json=share, headers=bob_bw)
    assert r.status_code == 400 and "bijlagen" in r.json()["message"]

    shared["attachments2"] = {aid: {"fileName": _enc(key, "backup.tar"), "key": _enc(key, "n" * 64)}}
    r = await bob.put(f"/api/ciphers/{pid}/share", json=share, headers=bob_bw)
    assert r.status_code == 200, r.text
    [att] = r.json()["attachments"]
    assert att["id"] == aid and att["fileName"] == shared["attachments2"][aid]["fileName"]

    # Olga ziet het item met de bijlage, met de nieuwe naam en sleutel.
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    [item] = [x for x in sync["ciphers"] if x["id"] == pid]
    assert item["attachments"][0]["key"] == shared["attachments2"][aid]["key"]
    url = urlsplit(item["attachments"][0]["url"])
    assert (await olga.get(f"{url.path}?{url.query}")).content == blob
