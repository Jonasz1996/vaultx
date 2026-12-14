"""Backlog 36: bestanden via Send (aankondigen, uploaden, openen met token, downloaden)."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

from app.core.db import get_sessionmaker
from app.models import VaultSend
from tests.test_vault_orgs import _person
from tests.test_vault_sends import ENC, _body, _token


def _enc_file(n: int = 64) -> bytes:
    return bytes([2]) + os.urandom(16) + os.urandom(32) + os.urandom(n)


def _file_body(size: int, **extra):
    return _body(type=1, text=None, file={"fileName": ENC}, fileLength=size, **extra)


async def _upload(client, bw, url: str, data: bytes):
    path = url.split("://", 1)[-1].split("/", 1)[1]
    return await client.post(f"/{path}", files={"data": ("x", data, "application/octet-stream")}, headers=bw)


async def _download_url(client, access_id: str, file_id: str):
    tok = await _token(client, access_id)
    assert tok.status_code == 200, tok.text
    auth = {"Authorization": f"Bearer {tok.json()['access_token']}"}
    opened = await client.post("/api/sends/access", headers=auth)
    assert opened.status_code == 200, opened.text
    r = await client.post(f"/api/sends/access/file/{file_id}", headers=auth)
    return opened.json(), r


async def test_file_send_lifecycle(make_client):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    data = _enc_file()
    r = await jonas.post("/api/sends/file/v2", json=_file_body(len(data), maxAccessCount=1), headers=bw)
    assert r.status_code == 200, r.text
    up = r.json()
    send = up["sendResponse"]
    assert up["fileUploadType"] == 0 and up["object"] == "send-fileUpload"
    assert send["type"] == 1 and send["text"] is None
    file_id = send["file"]["id"]
    assert send["file"]["fileName"] == ENC and send["file"]["size"] == str(len(data))

    # Nog niet geüpload: niemand kan hem openen.
    anon = await make_client()
    assert (await _token(anon, send["accessId"])).json()["send_access_error_type"] == "send_id_invalid"
    # Upload-URL opnieuw opvragen werkt zolang hij er niet is.
    renewed = await jonas.get(f"/api/sends/{send['id']}/file/{file_id}", headers=bw)
    assert renewed.status_code == 200 and renewed.json()["url"] == up["url"]

    # Verkeerde grootte of geen versleuteld bestand: geweigerd.
    assert (await _upload(jonas, bw, up["url"], _enc_file(80))).status_code == 400
    assert (await _upload(jonas, bw, up["url"], b"klare tekst" * 10)).status_code == 400
    r = await _upload(jonas, bw, up["url"], data)
    assert r.status_code == 200, r.text
    assert (await _upload(jonas, bw, up["url"], data)).status_code == 400  # al geüpload

    # Openen telt nog niet; de download-URL vragen wel.
    opened, r = await _download_url(anon, send["accessId"], file_id)
    assert opened["file"]["id"] == file_id and opened["text"] is None
    assert r.status_code == 200, r.text
    dl = r.json()
    assert dl["object"] == "send-fileDownload" and dl["id"] == file_id
    path = dl["url"].split("://", 1)[-1].split("/", 1)[1]
    got = await anon.get(f"/{path}")
    assert got.status_code == 200 and got.content == data
    assert got.headers["cache-control"] == "private, no-store, no-transform"
    assert (await jonas.get(f"/api/sends/{send['id']}", headers=bw)).json()["accessCount"] == 1
    # Maximum (1) bereikt: geen nieuw token meer, en een vervalste download-token werkt niet.
    assert (await _token(anon, send["accessId"])).json()["send_access_error_type"] == "send_id_invalid"
    bad = path.rsplit("token=", 1)[0] + "token=9999999999.abc"
    assert (await anon.get(f"/{bad}")).status_code == 404

    # In de sync met het bestand; verwijderen haalt ook de inhoud weg.
    sync = (await jonas.get("/api/sync", headers=bw)).json()
    assert sync["sends"][0]["file"]["id"] == file_id
    assert (await jonas.delete(f"/api/sends/{send['id']}", headers=bw)).status_code == 200
    async with get_sessionmaker()() as db:
        assert await db.get(VaultSend, send["id"]) is None


async def test_file_send_limits(make_client):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    # Tekst-route weigert een bestand; te groot of zonder naam: geweigerd.
    r = await jonas.post("/api/sends", json=_file_body(100), headers=bw)
    assert r.status_code == 400 and "file/v2" in r.json()["message"]
    r = await jonas.post("/api/sends/file/v2", json=_file_body(500 * 1024 * 1024), headers=bw)
    assert r.status_code == 400 and "MB" in r.json()["message"]
    r = await jonas.post(
        "/api/sends/file/v2",
        json=_body(type=1, text=None, file={"fileName": "klaar.txt"}, fileLength=10),
        headers=bw,
    )
    assert r.status_code == 400

    # Aangekondigd maar nooit geüpload: na een uur opgeruimd.
    r = await jonas.post("/api/sends/file/v2", json=_file_body(64 + 49), headers=bw)
    sid = r.json()["sendResponse"]["id"]
    async with get_sessionmaker()() as db:
        row = await db.get(VaultSend, sid)
        row.created_at = datetime.now(UTC) - timedelta(hours=2)
        await db.commit()
    assert (await jonas.get("/api/sends", headers=bw)).json()["data"] == []


async def test_file_send_with_password_legacy_path(make_client):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    data = _enc_file()
    up = (
        await jonas.post("/api/sends/file/v2", json=_file_body(len(data), password="proof"), headers=bw)
    ).json()
    send = up["sendResponse"]
    await _upload(jonas, bw, up["url"], data)
    anon = await make_client()
    file_id = send["file"]["id"]
    r = await anon.post(f"/api/sends/{send['accessId']}/access/file/{file_id}", json={"password": "fout"})
    assert r.status_code == 400
    r = await anon.post(f"/api/sends/{send['accessId']}/access/file/{file_id}", json={"password": "proof"})
    assert r.status_code == 200, r.text
    assert f"/api/sends/{send['id']}/{file_id}/download?token=" in r.json()["url"]
