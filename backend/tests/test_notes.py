"""Fase 7: notities (ontgrendelen in de browser, versleutelde opslag, revisies, versies)."""

from __future__ import annotations

import base64
import json
from datetime import timedelta

from app.core.config import get_settings
from app.services import notes as notes_service
from tests.bw_crypto import unwrap_user_key
from tests.test_vault import bearer, enroll


def note(account, title: str, body: str, folder: str = "") -> dict:
    blob = {"v": 1, "title": title, "folder": folder, "body": body, "pinned": False}
    return {"content": account.enc(json.dumps(blob))}


def read(account, n: dict) -> dict:
    return json.loads(account.dec(n["content"]))


async def test_unlock_returns_user_key_after_password_check(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    r = await c.post_json("/api/v1/me/vault/unlock", {"master_password_hash": "x"})
    assert r.status_code == 404  # nog geen kluis

    account = await enroll(c, "jonas")
    st = (await c.get("/api/v1/me/vault")).json()
    assert st["kdf_salt"] == "jonas@example.com" and st["note_count"] == 0

    r = await c.post_json("/api/v1/me/vault/unlock", {"master_password_hash": account.password_hash})
    assert r.status_code == 200, r.text
    assert unwrap_user_key(account.mkey, r.json()["user_key"]) == account.user_key

    r = await c.post_json("/api/v1/me/vault/unlock", {"master_password_hash": "d3Jvbmc="})
    assert r.status_code == 422
    # Zonder CSRF-header geweigerd
    r = await c.post("/api/v1/me/vault/unlock", json={"master_password_hash": account.password_hash})
    assert r.status_code == 403

    entries = (await admin.get("/api/v1/audit", params={"action": "vault.unlock"})).json()["items"]
    assert sorted(e["outcome"] for e in entries) == ["failure", "success"]


async def test_unlock_shares_lockout_with_app_logins(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    for _ in range(10):
        r = await c.post_json("/api/v1/me/vault/unlock", {"master_password_hash": "d3Jvbmc="})
        assert r.status_code == 422
    # Vergrendeld: ook het juiste wachtwoord helpt even niet, ook niet vanuit een app.
    r = await c.post_json("/api/v1/me/vault/unlock", {"master_password_hash": account.password_hash})
    assert r.status_code == 403
    r = await c.post(
        "/identity/connect/token",
        data={
            "grant_type": "password",
            "username": account.email,
            "password": account.password_hash,
            "scope": "api offline_access",
            "client_id": "cli",
            "deviceType": "25",
            "deviceIdentifier": "dev-1",
            "deviceName": "linux",
        },
    )
    assert r.status_code == 400


async def test_notes_crud_trash_and_isolation(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")

    r = await c.post_json("/api/v1/me/notes", note(account, "Grafana runbook", "Zie [[Back-ups]] #ops"))
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["revision"] == 1 and created["deleted_at"] is None
    assert read(account, created)["title"] == "Grafana runbook"

    # Geen klare tekst toegelaten
    r = await c.post_json("/api/v1/me/notes", {"content": "gewoon tekst"})
    assert r.status_code == 422

    r = await c.put(
        f"/api/v1/me/notes/{created['id']}",
        json={**note(account, "Grafana runbook", "nieuw"), "base_revision": 1},
        headers=c.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    assert r.json()["revision"] == 2

    # Andere gebruiker ziet en raakt niets
    other = await make_client()
    await enroll(other, "eve")
    assert (await other.get("/api/v1/me/notes")).json() == []
    r = await other.put(
        f"/api/v1/me/notes/{created['id']}",
        json={"content": account.enc("x"), "base_revision": 2},
        headers=other.mutating_headers(),
    )
    assert r.status_code == 404
    assert (await other.post_json(f"/api/v1/me/notes/{created['id']}/trash", {})).status_code == 404

    r = await c.post_json(f"/api/v1/me/notes/{created['id']}/trash", {})
    assert r.status_code == 200 and r.json()["deleted_at"] is not None
    st = (await c.get("/api/v1/me/vault")).json()
    assert st["note_count"] == 0
    r = await c.post_json(f"/api/v1/me/notes/{created['id']}/restore", {})
    assert r.status_code == 200 and r.json()["deleted_at"] is None
    assert (await c.get("/api/v1/me/vault")).json()["note_count"] == 1

    assert (await c.delete_(f"/api/v1/me/notes/{created['id']}")).status_code == 204
    assert (await c.get("/api/v1/me/notes")).json() == []

    actions = {
        e["action"]
        for e in (await admin.get("/api/v1/audit", params={"action": "vault.note"})).json()["items"]
    }
    assert actions == {"vault.note.create", "vault.note.trash", "vault.note.restore", "vault.note.delete"}


async def test_stale_revision_is_refused_with_current_version(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    n = (await c.post_json("/api/v1/me/notes", note(account, "Wifi", "eerste"))).json()
    url = f"/api/v1/me/notes/{n['id']}"
    r = await c.put(
        url, json={**note(account, "Wifi", "tab A"), "base_revision": 1}, headers=c.mutating_headers()
    )
    assert r.status_code == 200
    r = await c.put(
        url, json={**note(account, "Wifi", "tab B"), "base_revision": 1}, headers=c.mutating_headers()
    )
    assert r.status_code == 409
    current = r.json()["current"]
    assert current["revision"] == 2 and read(account, current)["body"] == "tab A"


async def test_version_history_is_kept_and_pruned(make_client, monkeypatch):
    monkeypatch.setattr(notes_service, "VERSION_INTERVAL", timedelta(0))
    monkeypatch.setattr(notes_service, "MAX_VERSIONS", 3)
    c = await make_client()
    account = await enroll(c, "jonas")
    n = (await c.post_json("/api/v1/me/notes", note(account, "Log", "v1"))).json()
    url = f"/api/v1/me/notes/{n['id']}"
    for i in range(2, 7):
        r = await c.put(
            url, json={**note(account, "Log", f"v{i}"), "base_revision": i - 1}, headers=c.mutating_headers()
        )
        assert r.status_code == 200, r.text
    versions = (await c.get(f"{url}/versions")).json()
    assert [v["revision"] for v in versions] == [5, 4, 3]
    assert [read(account, v)["body"] for v in versions] == ["v5", "v4", "v3"]


async def test_versions_only_every_interval(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    n = (await c.post_json("/api/v1/me/notes", note(account, "Log", "v1"))).json()
    url = f"/api/v1/me/notes/{n['id']}"
    for i in range(2, 5):
        await c.put(
            url, json={**note(account, "Log", f"v{i}"), "base_revision": i - 1}, headers=c.mutating_headers()
        )
    # Autosave tijdens het typen: enkel de eerste wijziging bewaart de oude versie.
    assert [v["revision"] for v in (await c.get(f"{url}/versions")).json()] == [1]


async def test_import_and_reset_removes_notes(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    r = await c.post_json(
        "/api/v1/me/notes/import",
        {"notes": [note(account, f"Notitie {i}", "tekst", folder="Obsidian/Map") for i in range(5)]},
    )
    assert r.status_code == 201, r.text
    assert len(r.json()) == 5
    assert (await c.get("/api/v1/me/vault")).json()["note_count"] == 5

    # Bitwarden-clients merken niets van notities
    h = await bearer(c, account)
    assert (await c.get("/api/sync", headers=h)).json()["ciphers"] == []

    assert (await c.post_json("/api/v1/me/vault/reset", {})).status_code == 204
    account = await enroll(c, "jonas")
    assert (await c.get("/api/v1/me/notes")).json() == []


def enc_file(account, data: bytes) -> bytes:
    """EncArrayBuffer zoals de browser hem maakt: type 2 + IV + MAC + ciphertext."""
    s = account.enc_bytes(data)
    iv, ct, mac = (base64.b64decode(x) for x in s[2:].split("|"))
    return bytes([2]) + iv + mac + ct


async def upload(c, account, name: str, blob: bytes):
    headers = {**c.mutating_headers(), "Content-Type": "application/octet-stream"}
    headers["X-VaultX-File-Name"] = account.enc(name)
    return await c.post("/api/v1/me/notes/files", content=blob, headers=headers)


async def test_files_upload_download_quota_and_isolation(make_client, admin, monkeypatch):
    c = await make_client()
    account = await enroll(c, "jonas")
    picture = b"\x89PNG" + bytes(range(256)) * 40
    blob = enc_file(account, picture)

    r = await upload(c, account, "schema.png", blob)
    assert r.status_code == 201, r.text
    f = r.json()
    assert account.dec(f["name"]) == "schema.png" and f["size"] == len(blob)

    listing = (await c.get("/api/v1/me/notes/files")).json()
    assert [x["id"] for x in listing["files"]] == [f["id"]]
    assert listing["used_bytes"] == len(blob) and listing["max_file_bytes"] == 25 * 1024 * 1024

    r = await c.get(f"/api/v1/me/notes/files/{f['id']}")
    assert r.status_code == 200 and r.content == blob
    assert "immutable" in r.headers["cache-control"]

    # Onversleutelde inhoud of naam wordt geweigerd
    assert (await upload(c, account, "x.png", picture)).status_code == 422
    headers = {**c.mutating_headers(), "X-VaultX-File-Name": "klare-naam.png"}
    assert (await c.post("/api/v1/me/notes/files", content=blob, headers=headers)).status_code == 422
    # Zonder CSRF-header geweigerd
    r = await c.post("/api/v1/me/notes/files", content=blob, headers={"X-VaultX-File-Name": account.enc("x")})
    assert r.status_code == 403

    # Te groot en quotum vol
    settings = get_settings()
    monkeypatch.setattr(settings, "vault_note_file_max_mb", 1)
    big = enc_file(account, b"x" * (1024 * 1024 + 100))
    assert (await upload(c, account, "groot.bin", big)).status_code == 413
    monkeypatch.setattr(settings, "vault_note_storage_mb", 1)
    almost = enc_file(account, b"y" * (1024 * 1024 - 1000))
    r = await upload(c, account, "vol.bin", almost)
    assert r.status_code == 422 and "vol" in r.json()["detail"]

    # Andere gebruiker ziet en raakt niets
    other = await make_client()
    await enroll(other, "eve")
    assert (await other.get("/api/v1/me/notes/files")).json()["files"] == []
    assert (await other.get(f"/api/v1/me/notes/files/{f['id']}")).status_code == 404
    assert (await other.delete_(f"/api/v1/me/notes/files/{f['id']}")).status_code == 404

    assert (await c.delete_(f"/api/v1/me/notes/files/{f['id']}")).status_code == 204
    assert (await c.get(f"/api/v1/me/notes/files/{f['id']}")).status_code == 404

    actions = sorted(
        e["action"]
        for e in (await admin.get("/api/v1/audit", params={"action": "vault.note.file"})).json()["items"]
    )
    assert actions == ["vault.note.file.delete", "vault.note.file.upload"]


async def test_files_removed_with_vault(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    assert (await upload(c, account, "a.txt", enc_file(account, b"hallo"))).status_code == 201
    assert (await c.post_json("/api/v1/me/vault/reset", {})).status_code == 204
    await enroll(c, "jonas")
    assert (await c.get("/api/v1/me/notes/files")).json()["files"] == []


async def test_client_chosen_note_id(make_client):
    # De browser kiest het id en versleutelt het mee, zodat de server notities niet kan omwisselen.
    import uuid

    a = await make_client()
    acc = await enroll(a, "jonas")
    nid = str(uuid.uuid4())
    r = await a.post_json("/api/v1/me/notes", {**note(acc, "Eén", "x"), "id": nid})
    assert r.status_code == 201, r.text
    assert r.json()["id"] == nid
    r = await a.post_json("/api/v1/me/notes", {**note(acc, "Twee", "y"), "id": nid})
    assert r.status_code == 409
    # Ook een ander account kan dat id niet hergebruiken.
    b = await make_client()
    acc_b = await enroll(b, "bob")
    r = await b.post_json("/api/v1/me/notes", {**note(acc_b, "Bob", "z"), "id": nid})
    assert r.status_code == 409
    other = str(uuid.uuid4())
    r = await a.post_json("/api/v1/me/notes/import", {"notes": [{**note(acc, "Imp", "i"), "id": other}]})
    assert r.status_code in (200, 201), r.text
    assert [n["id"] for n in r.json()] == [other]
    assert len((await a.get("/api/v1/me/notes")).json()) == 2


async def test_vault_token_reads_and_writes_own_notes(make_client):
    """VaultX Sync (Obsidian) logt in zoals een Bitwarden-client en gebruikt de notitie-API met dat token."""
    web = await make_client()
    account = await enroll(web, "obs")
    r = await web.post_json("/api/v1/me/notes", note(account, "Uit de web", "hallo"))
    assert r.status_code == 201, r.text

    app = await make_client()  # geen cookies: enkel het token
    headers = await bearer(app, account, "obsidian-1")
    r = await app.get("/api/v1/me/notes", headers=headers)
    assert r.status_code == 200, r.text
    assert [read(account, n)["title"] for n in r.json()] == ["Uit de web"]

    # Schrijven met een token vraagt geen CSRF-header (geen cookie).
    r = await app.post("/api/v1/me/notes", json=note(account, "Uit Obsidian", "x", "Map"), headers=headers)
    assert r.status_code == 201, r.text
    nid, rev = r.json()["id"], r.json()["revision"]
    r = await app.put(
        f"/api/v1/me/notes/{nid}",
        json={**note(account, "Uit Obsidian", "y", "Map"), "base_revision": rev},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    blob = enc_file(account, b"png-bytes")
    r = await app.post(
        "/api/v1/me/notes/files",
        content=blob,
        headers={**headers, "X-VaultX-File-Name": account.enc("Map/plaatje.png")},
    )
    assert r.status_code == 201, r.text

    # Een ander account ziet niets; een vals token valt terug op 401.
    other = await make_client()
    other_account = await enroll(other, "ander")
    other_headers = await bearer(other, other_account, "obsidian-2")
    assert (await other.get("/api/v1/me/notes", headers=other_headers)).json() == []
    assert (await app.get("/api/v1/me/notes", headers={"Authorization": "Bearer nep"})).status_code == 401


async def test_obsidian_plugin_off_refuses_vault_tokens(admin, make_client):
    """Plugin 'obsidian-sync' uit: de notitie-API aanvaardt geen kluistokens meer (wel de webinterface)."""
    web = await make_client()
    account = await enroll(web, "obs-uit")
    app = await make_client()
    headers = await bearer(app, account, "obsidian-uit")
    assert (await app.get("/api/v1/me/notes", headers=headers)).status_code == 200
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"obsidian-sync": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert (await app.get("/api/v1/me/notes", headers=headers)).status_code == 401
    assert (await web.get("/api/v1/me/notes")).status_code == 200


async def test_sync_devices_show_vaultx_sync_version(admin, make_client):
    """Backlog 76: VaultX Sync meldt zijn versie; Notities > Obsidian toont per toestel welke versie."""
    web = await make_client()
    account = await enroll(web, "obs-versie")
    app = await make_client()
    headers = await bearer(app, account, "obsidian-laptop")
    # Zonder header (of met rommel) wordt niets bewaard.
    assert (await app.get("/api/v1/me/notes", headers=headers)).status_code == 200
    bad = {**headers, "X-VaultX-Sync-Version": "<script>"}
    assert (await app.get("/api/v1/me/notes", headers=bad)).status_code == 200
    assert (await web.get("/api/v1/me/notes/sync-devices")).json() == []

    v1 = {**headers, "X-VaultX-Sync-Version": "0.1.0"}
    assert (await app.get("/api/v1/me/notes", headers=v1)).status_code == 200
    r = await web.get("/api/v1/me/notes/sync-devices")
    assert r.status_code == 200, r.text
    assert [(d["name"], d["client_version"]) for d in r.json()] == [("linux", "0.1.0")]
    # Nieuwere versie overschrijft; het token zelf mag de lijst ook lezen.
    v2 = {**headers, "X-VaultX-Sync-Version": "0.2.0"}
    r = await app.get("/api/v1/me/notes/sync-devices", headers=v2)
    assert [d["client_version"] for d in r.json()] == ["0.2.0"]

    # Een Bitwarden-app met een versie (Bitwarden-Client-Version) is geen VaultX Sync-toestel.
    r = await app.post(
        "/identity/connect/token",
        data={
            "grant_type": "password",
            "username": account.email,
            "password": account.password_hash,
            "scope": "api offline_access",
            "client_id": "browser",
            "deviceType": "8",
            "deviceIdentifier": "edge-x",
            "deviceName": "edge",
        },
        headers={"Bitwarden-Client-Version": "2026.11.0", "Bitwarden-Client-Name": "vaultx-sync"},
    )
    assert r.status_code == 200, r.text
    r = await web.get("/api/v1/me/notes/sync-devices")
    assert [d["client_version"] for d in r.json()] == ["0.2.0"]

    # Een ander account ziet dit toestel niet.
    other = await make_client()
    await enroll(other, "obs-ander")
    assert (await other.get("/api/v1/me/notes/sync-devices")).json() == []

    # Plugin uit: 404.
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"obsidian-sync": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert (await web.get("/api/v1/me/notes/sync-devices")).status_code == 404


async def test_vaultx_sync_rate_limit_per_device(admin, make_client, monkeypatch):
    """Backlog 102: een toestel met te veel aanvragen krijgt 429 met Retry-After; de webinterface
    niet, een ander toestel niet, en Notities > Obsidian toont wanneer het gebeurde."""
    from app.core.config import get_settings
    from app.core.db import get_sessionmaker as get_sessionmaker_
    from app.services.sync_limit import DeviceLimiter

    lim = DeviceLimiter()
    assert lim.check("a", 2, now=0) is None and lim.check("a", 2, now=1) is None
    assert lim.check("a", 2, now=2) == 58 and lim.check("b", 2, now=2) is None
    assert lim.check("a", 2, now=60.5) is None  # eerste hit valt uit het venster
    assert lim.check("a", 0, now=61) is None  # 0 = geen limiet
    assert lim.should_audit("a", now=0) and not lim.should_audit("a", now=100)
    assert lim.should_audit("a", now=700)

    monkeypatch.setattr(get_settings(), "notes_sync_rate_per_minute", 3)
    web = await make_client()
    account = await enroll(web, "obs-limiet")
    app = await make_client()
    headers = {**await bearer(app, account, "obsidian-laptop"), "X-VaultX-Sync-Version": "0.2.0"}
    for _ in range(3):
        assert (await app.get("/api/v1/me/notes", headers=headers)).status_code == 200
    r = await app.get("/api/v1/me/notes", headers=headers)
    assert r.status_code == 429, r.text
    assert int(r.headers["retry-after"]) >= 1 and r.json()["retry_after"] >= 1
    assert "sync-interval" in r.json()["detail"]
    assert (await app.get("/api/v1/me/notes", headers=headers)).status_code == 429

    # De webinterface en een tweede toestel hebben er geen last van.
    for _ in range(5):
        assert (await web.get("/api/v1/me/notes")).status_code == 200
    other = await make_client()
    h2 = await bearer(other, account, "obsidian-gsm")
    assert (await other.get("/api/v1/me/notes", headers=h2)).status_code == 200

    devices = (await web.get("/api/v1/me/notes/sync-devices")).json()
    assert len(devices) == 1 and devices[0]["throttled_at"]
    assert devices[0]["rate_per_minute"] == 3

    # Backlog 110: doctor (plugins) meldt het toestel, enkel als info.
    from app.services import doctor

    async with get_sessionmaker_()() as db:
        found = await doctor._plugins(db, get_settings())
    hit = [f for f in found if "VaultX Sync: 1 toestel" in f.message]
    assert hit and hit[0].level == doctor.INFO
    # Eén auditregel, ook na twee keer 429.
    from sqlalchemy import func, select

    from app.core.db import get_sessionmaker
    from app.models import AuditLog

    async with get_sessionmaker()() as db:
        n = await db.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == "notes.sync_throttled")
        )
    assert n == 1
