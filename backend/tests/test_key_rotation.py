"""Backlog 202: de user key van een kluis vervangen (klaarzetten, vervangen, ongedaan maken)."""

from __future__ import annotations

import base64
import json
import os
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update

from app.core.db import get_sessionmaker
from app.models import (
    BrowserProfileVersion,
    VaultAccount,
    VaultAttachment,
    VaultCipherVersion,
    VaultEmergencyAccess,
    VaultKeyRotation,
    VaultKeyRotationRow,
    VaultSend,
)
from app.services.key_rotation import KINDS, purge
from tests.bw_crypto import decrypt, encrypt, unwrap_user_key, unwrap_with, wrap_for, wrap_user_key
from tests.test_notes import enc_file, note
from tests.test_vault import login_item, token
from tests.test_vault_emergency import _grant
from tests.test_vault_org_attachments import _attach
from tests.test_vault_orgs import _person
from tests.test_vault_sends import _body as send_body

ROT = "/api/v1/me/vault/key-rotation"
UP = "/api/v1/me/notes/key-rotation"
ENC2 = re.compile(r"^2\.[A-Za-z0-9+/]+=*\|[A-Za-z0-9+/]+=*\|[A-Za-z0-9+/]+=*$")


def reenc(old: bytes, new: bytes, value: str) -> str:
    return encrypt(decrypt(value, old[:32], old[32:]), new[:32], new[32:])


def reenc_tree(old: bytes, new: bytes, value):
    if isinstance(value, str) and ENC2.match(value):
        return reenc(old, new, value)
    if isinstance(value, dict):
        return {k: reenc_tree(old, new, v) for k, v in value.items()}
    if isinstance(value, list):
        return [reenc_tree(old, new, v) for v in value]
    return value


def open_file(key: bytes, blob: bytes) -> bytes:
    iv, mac, ct = blob[1:17], blob[17:49], blob[49:]
    s = "2." + "|".join(base64.b64encode(x).decode() for x in (iv, ct, mac))
    return decrypt(s, key[:32], key[32:])


def seal_file(key: bytes, data: bytes) -> bytes:
    iv, ct, mac = (base64.b64decode(x) for x in encrypt(data, key[:32], key[32:])[2:].split("|"))
    return bytes([2]) + iv + mac + ct


async def stage_all(c, rid: str, old: bytes, new: bytes) -> dict[str, int]:
    """Wat de webkluis doet: per soort de openstaande rijen opnieuw versleutelen en klaarzetten."""
    done: dict[str, int] = {}
    for k in KINDS:
        after = None
        while True:
            params = {"kind": k.name, "limit": 2, **({"after": after} if after else {})}
            r = await c.get(f"{ROT}/{rid}/rows", params=params)
            assert r.status_code == 200, r.text
            page = r.json()
            rows = []
            for row in page["rows"]:
                done[k.name] = done.get(k.name, 0) + 1
                if k.name == "note_file":
                    blob = (await c.get(f"/api/v1/me/notes/files/{row['id']}")).content
                    headers = {
                        **c.mutating_headers(),
                        "Content-Type": "application/octet-stream",
                        "X-VaultX-File-Name": reenc(old, new, row["name"]),
                    }
                    put = await c.put(
                        f"{UP}/{rid}/files/{row['id']}",
                        content=seal_file(new, open_file(old, blob)),
                        headers=headers,
                    )
                    assert put.status_code == 204, put.text
                    continue
                if k.name == "emergency":
                    values = {"key_encrypted": wrap_for(row["grantee_public_key"], new)}
                else:
                    values = {col: reenc_tree(old, new, row[col]) for col, _ in k.columns}
                rows.append({"id": row["id"], "stamp": row["stamp"], "values": values})
            if rows:
                put = await c.put(
                    f"{UP}/{rid}/rows", json={"kind": k.name, "rows": rows}, headers=c.mutating_headers()
                )
                assert put.status_code == 200, put.text
                assert put.json()["staged"] == len(rows)
            if not page["next"]:
                break
            after = page["next"]
    return done


def commit_body(account, new_key: bytes, private_key: str) -> dict:
    return {
        "current_master_password_hash": account.password_hash,
        "kdf": 0,
        "kdf_iterations": 600000,
        "master_password_hash": account.password_hash,
        "user_key": wrap_user_key(account.mkey, new_key),
        "private_key": private_key,
    }


async def _private_key(user_id) -> str:
    async with get_sessionmaker()() as db:
        return (await db.get(VaultAccount, user_id)).private_key


async def _user_id(c) -> str:
    return (await c.get("/api/v1/me")).json()["id"]


async def test_rotate_everything_and_undo(make_client):
    jonas, account, _, bw = await _person(make_client, "jonas", [])
    bob, bob_account, bob_payload, _ = await _person(make_client, "bob", [])
    old = account.user_key

    # Van alles wat de user key versleutelt minstens één.
    folder = (await jonas.post("/api/folders", json={"name": account.enc("Infra")}, headers=bw)).json()
    item = (
        await jonas.post(
            "/api/ciphers",
            json=login_item(account, "Grafana", "admin", "pw", folderId=folder["id"]),
            headers=bw,
        )
    ).json()
    edited = login_item(account, "Grafana", "admin", "pw-2", folderId=folder["id"])
    assert (await jonas.put(f"/api/ciphers/{item['id']}", json=edited, headers=bw)).status_code == 200
    _, aid = await _attach(jonas, bw, item["id"], old, "backup.tar", b"inhoud")
    send = (
        await jonas.post("/api/sends", json={**send_body(), "key": account.enc("s" * 16)}, headers=bw)
    ).json()
    await _grant(jonas, account, "bob@example.com")
    n = (await jonas.post_json("/api/v1/me/notes", note(account, "Wifi", "eerste"))).json()
    r = await jonas.put(
        f"/api/v1/me/notes/{n['id']}",
        json={**note(account, "Wifi", "tweede"), "base_revision": 1},
        headers=jonas.mutating_headers(),
    )
    assert r.status_code == 200
    headers = {**jonas.mutating_headers(), "Content-Type": "application/octet-stream"}
    up = await jonas.post(
        "/api/v1/me/notes/files",
        content=enc_file(account, b"png"),
        headers={**headers, "X-VaultX-File-Name": account.enc("schema.png")},
    )
    assert up.status_code == 201, up.text
    file_id = up.json()["id"]
    cfg_id = "3f0c5d5e-0f7e-4c1b-9b7a-2f9c1e1d0a11"
    blob = {"v": 1, "id": cfg_id, "kind": "file", "path": "a.conf", "lang": "", "body": "x"}
    r = await jonas.post_json("/api/v1/me/configs", {"id": cfg_id, "content": account.enc(json.dumps(blob))})
    assert r.status_code == 201, r.text
    blob["body"] = "y"
    r = await jonas.put(
        f"/api/v1/me/configs/{cfg_id}",
        json={"content": account.enc(json.dumps(blob)), "base_revision": 1},
        headers=jonas.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    r = await jonas.put(
        "/api/vaultx/profile/bladwijzers",
        json={"data": account.enc('{"bar": []}'), "base_revision": 0},
        headers=bw,
    )
    assert r.status_code == 200, r.text
    # Een andere gebruiker: die blijft buiten de rotatie.
    bob_note = (await bob.post_json("/api/v1/me/notes", note(bob_account, "Van Bob", "x"))).json()

    st = (await jonas.get(ROT)).json()
    assert st["key_generation"] == 1 and st["active"] is None and st["blockers"] == []

    wrong = await jonas.post_json(ROT, {"master_password_hash": base64.b64encode(b"x" * 32).decode()})
    assert wrong.status_code == 422 and "onjuist" in wrong.text
    r = await jonas.post_json(ROT, {"master_password_hash": account.password_hash})
    assert r.status_code == 201, r.text
    rot = r.json()
    rid = rot["id"]
    assert rot["status"] == "staging"
    assert rot["private_key"] == await _private_key(await _user_id(jonas))
    assert unwrap_user_key(account.mkey, rot["user_key"]) == old
    assert rot["counts"] == {
        "cipher": 1,
        "cipher_version": 1,
        "attachment": 1,
        "folder": 1,
        "send": 1,
        "emergency": 1,
        "note": 1,
        "note_version": 1,
        "note_file": 1,
        "config": 1,
        "config_version": 1,
        "profile": 1,
    }

    new = os.urandom(64)
    private_key = reenc(old, new, await _private_key(await _user_id(jonas)))

    # Nog niets klaargezet: niets vervangen, wel zeggen wat ontbreekt.
    r = await jonas.post_json(f"{ROT}/{rid}/commit", commit_body(account, new, private_key))
    assert r.status_code == 409 and r.json()["error"] == "key_rotation_incomplete"
    assert sum(r.json()["pending"].values()) == 12

    staged = await stage_all(jonas, rid, old, new)
    assert sum(staged.values()) == 12

    # Intussen wijzigt een ander tabblad de notitie: die opnieuw (binnen 10 minuten geen nieuwe versie).
    r = await jonas.put(
        f"/api/v1/me/notes/{n['id']}",
        json={**note(account, "Wifi", "derde"), "base_revision": 2},
        headers=jonas.mutating_headers(),
    )
    assert r.status_code == 200
    r = await jonas.post_json(f"{ROT}/{rid}/commit", commit_body(account, new, private_key))
    assert r.status_code == 409 and r.json()["pending"] == {"note": 1}, r.text
    assert await stage_all(jonas, rid, old, new) == {"note": 1}

    r = await jonas.post_json(f"{ROT}/{rid}/commit", commit_body(account, new, private_key))
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "done" and done["backup_until"] is not None
    assert done["counts"]["note_version"] == 1 and done["counts"]["cipher"] == 1

    # Alle apparaten afgemeld; opnieuw aanmelden geeft de nieuwe sleutel.
    assert (await jonas.get("/api/sync", headers=bw)).status_code == 401
    r = await token(jonas, account.email, account.password_hash, "dev-jonas")
    assert r.status_code == 200, r.text
    assert unwrap_user_key(account.mkey, r.json()["Key"]) == new
    bw = {"Authorization": f"Bearer {r.json()['access_token']}"}
    sync = (await jonas.get("/api/sync", headers=bw)).json()
    [c] = sync["ciphers"]
    assert decrypt(c["login"]["password"], new[:32], new[32:]) == b"pw-2"
    assert decrypt(c["attachments"][0]["fileName"], new[:32], new[32:]) == b"backup.tar"
    assert decrypt(sync["folders"][0]["name"], new[:32], new[32:]) == b"Infra"
    assert decrypt(sync["sends"][0]["key"], new[:32], new[32:]) == b"s" * 16
    assert decrypt(sync["profile"]["privateKey"], new[:32], new[32:])

    notes = (await jonas.get("/api/v1/me/notes")).json()
    assert json.loads(decrypt(notes[0]["content"], new[:32], new[32:]))["body"] == "derde"
    assert notes[0]["revision"] == 4  # 3 + de rotatie
    blob_now = (await jonas.get(f"/api/v1/me/notes/files/{file_id}")).content
    assert open_file(new, blob_now) == b"png"
    configs = (await jonas.get("/api/v1/me/configs")).json()
    assert json.loads(decrypt(configs[0]["content"], new[:32], new[32:]))["body"] == "y"
    async with get_sessionmaker()() as db:
        [version] = await db.scalars(select(VaultCipherVersion.data))
        assert decrypt(version["login"]["password"], new[:32], new[32:]) == b"pw"
        att = await db.get(VaultAttachment, aid)
        assert decrypt(att.key, new[:32], new[32:]) == b"k" * 64
        grant = await db.scalar(select(VaultEmergencyAccess))
        assert unwrap_with(bob_account, bob_payload["private_key"], grant.key_encrypted) == new
        profile = await db.scalar(select(BrowserProfileVersion))
        assert decrypt(profile.data, new[:32], new[32:]) == b'{"bar": []}'
        assert (await db.get(VaultSend, send["id"])).key == sync["sends"][0]["key"]
    # Bob merkt niets.
    assert (await bob.get("/api/v1/me/notes")).json()[0]["content"] == bob_note["content"]

    # Een tabblad dat nog de vorige sleutel heeft, slaat niets meer op.
    unlock = (
        await jonas.post_json("/api/v1/me/vault/unlock", {"master_password_hash": account.password_hash})
    ).json()
    assert unlock["key_generation"] == 2
    stale = {**jonas.mutating_headers(), "X-VaultX-Key-Generation": "1"}
    r = await jonas.post("/api/v1/me/notes", json=note(account, "Oud tabblad", "x"), headers=stale)
    assert r.status_code == 409 and r.json()["error"] == "key_rotated"
    r = await jonas.post(
        "/api/v1/me/configs", json={"id": cfg_id, "content": account.enc("x")}, headers=stale
    )
    assert r.status_code == 409
    st = (await jonas.get(ROT)).json()
    assert st["key_generation"] == 2 and st["last"]["id"] == rid and st["active"] is None

    # Ongedaan maken: alles weer met de oude sleutel, de apparaten opnieuw afgemeld.
    r = await jonas.post_json(f"{ROT}/{rid}/undo", {"master_password_hash": account.password_hash})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "undone" and r.json()["backup_until"] is None
    assert (await jonas.get("/api/sync", headers=bw)).status_code == 401
    r = await token(jonas, account.email, account.password_hash, "dev-jonas")
    assert unwrap_user_key(account.mkey, r.json()["Key"]) == old
    bw = {"Authorization": f"Bearer {r.json()['access_token']}"}
    sync = (await jonas.get("/api/sync", headers=bw)).json()
    assert account.dec(sync["ciphers"][0]["login"]["password"]) == "pw-2"
    notes = (await jonas.get("/api/v1/me/notes")).json()
    assert json.loads(account.dec(notes[0]["content"]))["body"] == "derde"
    assert open_file(old, (await jonas.get(f"/api/v1/me/notes/files/{file_id}")).content) == b"png"
    async with get_sessionmaker()() as db:
        grant = await db.scalar(select(VaultEmergencyAccess))
        assert unwrap_with(bob_account, bob_payload["private_key"], grant.key_encrypted) == old
        assert (await db.get(VaultAccount, await _user_id(jonas))).key_generation == 3
        assert await db.scalar(select(VaultKeyRotationRow.kind).limit(1)) is None

    await jonas.login("admin", groups=["vaultx-admins"])
    audit = (await jonas.get("/api/v1/audit", params={"action": "vault.key_rotation.commit"})).json()["items"]
    assert audit[0]["details"]["counts"]["note"] == 1 and audit[0]["details"]["devices_signed_out"] >= 1


async def _small_rotation(make_client, sub: str = "jonas"):
    c, account, _, bw = await _person(make_client, sub, [])
    await c.post_json("/api/v1/me/notes", note(account, "Wifi", "x"))
    old, new = account.user_key, os.urandom(64)
    rid = (await c.post_json(ROT, {"master_password_hash": account.password_hash})).json()["id"]
    await stage_all(c, rid, old, new)
    private_key = reenc(old, new, await _private_key(await _user_id(c)))
    r = await c.post_json(f"{ROT}/{rid}/commit", commit_body(account, new, private_key))
    assert r.status_code == 200, r.text
    return c, account, rid, new


async def test_undo_refused_after_a_change_and_backup_delete(make_client):
    c, account, rid, new = await _small_rotation(make_client)
    # Een nieuwe notitie (met de nieuwe sleutel): ongedaan maken zou ze onleesbaar maken.
    body = {"content": encrypt(b'{"v": 1}', new[:32], new[32:])}
    assert (await c.post_json("/api/v1/me/notes", body)).status_code == 201
    r = await c.post_json(f"{ROT}/{rid}/undo", {"master_password_hash": account.password_hash})
    assert r.status_code == 409 and "notities (1)" in r.text

    r = await c.delete_(f"{ROT}/{rid}")
    assert r.status_code == 200 and r.json()["result"] == "backup_deleted"
    async with get_sessionmaker()() as db:
        rot = await db.get(VaultKeyRotation, rid)
        assert rot.backup_until is None and rot.old is None
        assert await db.scalar(select(VaultKeyRotationRow.kind).limit(1)) is None
    r = await c.post_json(f"{ROT}/{rid}/undo", {"master_password_hash": account.password_hash})
    assert r.status_code == 409 and "geen back-up" in r.text
    assert (await c.delete_(f"{ROT}/{rid}")).json()["result"] == "nothing"


async def test_new_rotation_drops_the_previous_backup(make_client):
    c, account, rid, new = await _small_rotation(make_client)
    newer = os.urandom(64)
    rid2 = (await c.post_json(ROT, {"master_password_hash": account.password_hash})).json()["id"]
    await stage_all(c, rid2, new, newer)
    async with get_sessionmaker()() as db:
        private_key = reenc(new, newer, (await db.scalar(select(VaultAccount))).private_key)
    account.user_key = new
    r = await c.post_json(f"{ROT}/{rid2}/commit", commit_body(account, newer, private_key))
    assert r.status_code == 200, r.text
    async with get_sessionmaker()() as db:
        assert (await db.get(VaultKeyRotation, rid)).backup_until is None
        kinds = (await db.execute(select(VaultKeyRotationRow.rotation_id).distinct())).scalars().all()
        assert [str(x) for x in kinds] == [rid2]


async def test_cancel_purge_and_validation(make_client):
    c, account, _, bw = await _person(make_client, "jonas", [])
    other, other_account, _, _ = await _person(make_client, "eve", [])
    n = (await c.post_json("/api/v1/me/notes", note(account, "Wifi", "x"))).json()
    rid = (await c.post_json(ROT, {"master_password_hash": account.password_hash})).json()["id"]

    def put(client, body):
        return client.put(f"{UP}/{rid}/rows", json=body, headers=client.mutating_headers())

    good = {"id": n["id"], "stamp": "1", "values": {"content": account.enc("x")}}
    assert (
        await put(c, {"kind": "note", "rows": [{**good, "values": {"content": "klare tekst"}}]})
    ).status_code == 422
    assert (await put(c, {"kind": "note", "rows": [{**good, "values": {"body": "x"}}]})).status_code == 422
    assert (await put(c, {"kind": "note", "rows": [good, good]})).status_code == 422
    assert (await put(c, {"kind": "note", "rows": [{**good, "id": "geen-uuid"}]})).status_code == 422
    assert (await put(c, {"kind": "note_file", "rows": [good]})).status_code == 422
    assert (await put(c, {"kind": "kluis", "rows": [good]})).status_code == 422
    r = await c.put(f"{UP}/{rid}/rows", json={"kind": "note", "rows": [good]})
    assert r.status_code == 403  # zonder CSRF-header
    # Een ander ziet en raakt deze rotatie niet.
    assert (await put(other, {"kind": "note", "rows": [good]})).status_code == 404
    assert (await other.get(f"{ROT}/{rid}/rows", params={"kind": "note"})).status_code == 404
    assert (await put(c, {"kind": "note", "rows": [good]})).json() == {"staged": 1}

    # Afbreken: weg, met wat klaarstond.
    assert (await c.delete_(f"{ROT}/{rid}")).json()["result"] == "cancelled"
    assert (await c.get(f"{ROT}/{rid}/rows", params={"kind": "note"})).status_code == 404

    # Verlopen klaarzetten en verlopen back-ups ruimt purge op.
    rid = (await c.post_json(ROT, {"master_password_hash": account.password_hash})).json()["id"]
    assert (await put(c, {"kind": "note", "rows": [good]})).status_code == 200
    async with get_sessionmaker()() as db:
        await db.execute(
            update(VaultKeyRotation)
            .where(VaultKeyRotation.id == rid)
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        await db.commit()
    assert (await put(c, {"kind": "note", "rows": [good]})).status_code == 409
    async with get_sessionmaker()() as db:
        assert (await purge(db))["staging"] == 1
        assert await db.get(VaultKeyRotation, rid) is None

    c2, account2, rid2, _ = await _small_rotation(make_client, "carl")
    async with get_sessionmaker()() as db:
        await db.execute(
            update(VaultKeyRotation)
            .where(VaultKeyRotation.id == rid2)
            .values(backup_until=datetime.now(UTC) - timedelta(minutes=1))
        )
        await db.commit()
        result = await purge(db)
        assert result["backups"] == 1 and result["rows"] >= 1
        assert (await db.get(VaultKeyRotation, rid2)).old is None


async def test_blockers(make_client):
    c, account, _, bw = await _person(make_client, "jonas", [])
    item = (await c.post("/api/ciphers", json=login_item(account, "NAS", "root", "pw"), headers=bw)).json()
    _, aid = await _attach(c, bw, item["id"], account.user_key, "oud.bin", b"x")
    async with get_sessionmaker()() as db:
        await db.execute(text("UPDATE vault_attachments SET key = NULL WHERE id = :id"), {"id": aid})
        await db.commit()
    st = (await c.get(ROT)).json()
    assert st["blockers"] and "oude formaat" in st["blockers"][0]
    r = await c.post_json(ROT, {"master_password_hash": account.password_hash})
    assert r.status_code == 422 and "oude formaat" in r.text


async def test_plugin_off(make_client, admin):
    c, account, _, _ = await _person(make_client, "jonas", [])
    r = await admin.put(
        "/api/v1/plugins", json={"changes": {"sleutelrotatie": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert (await c.get(ROT)).status_code == 404
    assert (
        await c.put(f"{UP}/{os.urandom(16).hex()}/rows", json={}, headers=c.mutating_headers())
    ).status_code == 404
