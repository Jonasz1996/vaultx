"""Configs-kluis (backlog 122): versleutelde configs met mappen, versies en prullenbak."""

from __future__ import annotations

import json
import uuid

from app.services import configs as configs_service
from tests.test_plugins import _put as put_plugins
from tests.test_vault import enroll

BASE = "/api/v1/me/configs"


def doc(account, path: str, body: str = "", *, file_id: str | None = None, kind: str = "file") -> dict:
    """Zoals de webinterface het stuurt: id, pad, soort, taal en inhoud versleuteld in één blob."""
    fid = file_id or str(uuid.uuid4())
    blob = {"v": 1, "id": fid, "kind": kind, "path": path, "lang": "", "body": body}
    return {"id": fid, "content": account.enc(json.dumps(blob))}


def read(account, f: dict) -> dict:
    return json.loads(account.dec(f["content"]))


async def test_configs_crud_trash_and_isolation(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")

    r = await c.post_json(BASE, doc(account, "nginx/vaultx.conf", "server { listen 80; }"))
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["revision"] == 1 and created["deleted_at"] is None
    assert read(account, created)["path"] == "nginx/vaultx.conf"
    folder = (await c.post_json(BASE, doc(account, "scripts", kind="folder"))).json()
    assert read(account, folder)["kind"] == "folder"

    # Geen klare tekst en geen bestand zonder eigen id; hetzelfde id twee keer = 409.
    assert (await c.post_json(BASE, {"id": str(uuid.uuid4()), "content": "server {}"})).status_code == 422
    assert (await c.post_json(BASE, {"content": account.enc("x")})).status_code == 422
    again = {"id": created["id"], "content": account.enc("x")}
    assert (await c.post_json(BASE, again)).status_code == 409

    # Een andere gebruiker ziet en raakt niets.
    other = await make_client()
    await enroll(other, "eve")
    assert (await other.get(BASE)).json() == []
    r = await other.put(
        f"{BASE}/{created['id']}",
        json={"content": account.enc("x"), "base_revision": 1},
        headers=other.mutating_headers(),
    )
    assert r.status_code == 404
    assert (await other.post_json(f"{BASE}/{created['id']}/trash", {})).status_code == 404
    assert (await other.get(f"{BASE}/{created['id']}/versions")).status_code == 404

    r = await c.post_json(f"{BASE}/{created['id']}/trash", {})
    assert r.status_code == 200 and r.json()["deleted_at"] is not None and r.json()["revision"] == 2
    r = await c.post_json(f"{BASE}/{created['id']}/restore", {})
    assert r.status_code == 200 and r.json()["deleted_at"] is None
    assert (await c.delete_(f"{BASE}/{folder['id']}")).status_code == 204
    assert [f["id"] for f in (await c.get(BASE)).json()] == [created["id"]]

    actions = {
        e["action"]
        for e in (await admin.get("/api/v1/audit", params={"action": "vault.config"})).json()["items"]
    }
    assert actions == {
        "vault.config.create",
        "vault.config.trash",
        "vault.config.restore",
        "vault.config.delete",
    }


async def test_export_and_import_reports_land_in_the_audit_as_counts_only(make_client, admin):
    """Backlog 130: de browser meldt een export of import; de auditlog krijgt enkel aantallen."""
    c = await make_client()
    await enroll(c, "jonas")
    report = f"{BASE}/report"
    assert (await c.post_json(report, {"event": "export", "files": 8, "whole": True})).status_code == 204
    assert (await c.post_json(report, {"event": "export", "files": 2})).status_code == 204
    r = await c.post_json(report, {"event": "import", "files": 1, "updated": 1, "unchanged": 1, "skipped": 2})
    assert r.status_code == 204, r.text
    # Een pad dat toch meekomt, wordt genegeerd (nooit bewaard).
    r = await c.post_json(report, {"event": "export", "files": 1, "path": "nginx/vaultx.conf"})
    assert r.status_code == 204

    for bad in (
        {"event": "wissen", "files": 1},
        {"event": "export", "files": -1},
        {"event": "export", "files": 10**9},
        {"event": "import", "files": 1, "skipped": -3},
        {"event": "export"},
    ):
        assert (await c.post_json(report, bad)).status_code == 422, bad

    # Wie geen kluis heeft, kan niets melden.
    other = await make_client()
    await other.login("eve")
    assert (await other.post_json(report, {"event": "export", "files": 1})).status_code == 404

    items = (await admin.get("/api/v1/audit", params={"action": "vault.config"})).json()["items"]
    exports = [e["details"] for e in items if e["action"] == "vault.config.export"]
    assert sorted(exports, key=lambda d: d["count"]) == [
        {"count": 1, "scope": "map"},
        {"count": 2, "scope": "map"},
        {"count": 8, "scope": "alles"},
    ]
    imports = [e["details"] for e in items if e["action"] == "vault.config.import.done"]
    assert imports == [{"created": 1, "updated": 1, "unchanged": 1, "skipped": 2}]
    assert all(e["actor_label"] for e in items)
    assert "nginx" not in json.dumps(items)


async def test_every_save_keeps_a_version_and_stale_saves_are_refused(make_client, monkeypatch):
    monkeypatch.setattr(configs_service, "MAX_VERSIONS", 3)
    c = await make_client()
    account = await enroll(c, "jonas")
    f = (await c.post_json(BASE, doc(account, "docker-compose.yml", "v1"))).json()
    url = f"{BASE}/{f['id']}"
    for i in range(2, 7):
        body = {**doc(account, "docker-compose.yml", f"v{i}", file_id=f["id"]), "base_revision": i - 1}
        r = await c.put(url, json=body, headers=c.mutating_headers())
        assert r.status_code == 200, r.text
        assert r.json()["revision"] == i
    # Elke bewaring telt (geen interval zoals bij notities), maar enkel de laatste 3 blijven.
    versions = (await c.get(f"{url}/versions")).json()
    assert [v["revision"] for v in versions] == [5, 4, 3]
    assert [read(account, v)["body"] for v in versions] == ["v5", "v4", "v3"]

    # Ongewijzigd bewaren maakt geen versie en geen nieuwe revisie.
    same = (await c.get(BASE)).json()[0]
    r = await c.put(url, json={"content": same["content"], "base_revision": 6}, headers=c.mutating_headers())
    assert r.status_code == 200 and r.json()["revision"] == 6

    # Een ander tabblad met een oude revisie overschrijft niets.
    body = {**doc(account, "docker-compose.yml", "oud tabblad", file_id=f["id"]), "base_revision": 4}
    r = await c.put(url, json=body, headers=c.mutating_headers())
    assert r.status_code == 409
    assert r.json()["current"]["revision"] == 6 and read(account, r.json()["current"])["body"] == "v6"


async def test_import_usage_size_limit_and_vault_reset(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    files = [doc(account, f"scripts/backup-{i}.sh", "#!/bin/sh\necho ok\n") for i in range(5)]
    r = await c.post_json(f"{BASE}/import", {"files": files})
    assert r.status_code == 201, r.text
    assert len(r.json()) == 5
    usage = (await c.get(f"{BASE}/usage")).json()
    assert usage["files"] == 5 and usage["content_chars"] > 0
    assert usage["max_content_chars"] == 1_000_000 and usage["max_versions"] == 50

    # Hetzelfde id in één import: niets bewaard.
    dup = doc(account, "x.txt")
    assert (await c.post_json(f"{BASE}/import", {"files": [dup, dup]})).status_code == 409
    assert len((await c.get(BASE)).json()) == 5
    # Te groot voor één aanvraag (nginx laat standaard 1 MiB door).
    big = {"id": str(uuid.uuid4()), "content": "2." + "A" * 1_000_000}
    assert (await c.post_json(BASE, big)).status_code == 422

    assert (await c.post_json("/api/v1/me/vault/reset", {})).status_code == 204
    await enroll(c, "jonas")
    assert (await c.get(BASE)).json() == []


async def test_plugin_off_gives_404(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")
    assert (await c.post_json(BASE, doc(account, "a.txt", "x"))).status_code == 201
    assert (await put_plugins(admin, {"configs-kluis": False})).status_code == 200
    try:
        assert (await c.get(BASE)).status_code == 404
        assert (await c.post_json(BASE, doc(account, "b.txt", "x"))).status_code == 404
    finally:
        assert (await put_plugins(admin, {"configs-kluis": None})).status_code == 200
    assert len((await c.get(BASE)).json()) == 1
