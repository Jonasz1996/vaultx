"""Backlog 119: eenmalige links (Send die één keer opent en daarna gewist is) en het overzicht."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import undefer

from app.core.db import get_sessionmaker
from app.models import VaultSend
from tests.test_vault_orgs import _person
from tests.test_vault_send_files import _download_url, _enc_file, _file_body, _upload
from tests.test_vault_sends import ENC, _body, _token


async def _row(send_id: str) -> VaultSend:
    async with get_sessionmaker()() as db:
        from sqlalchemy import select

        row = await db.scalar(
            select(VaultSend).options(undefer(VaultSend.file_data)).where(VaultSend.id == send_id)
        )
        assert row is not None
        return row


async def _status(client, bw) -> dict[str, dict]:
    r = await client.get("/api/vaultx/sends", headers=bw)
    assert r.status_code == 200, r.text
    return {s["id"]: s for s in r.json()["sends"]}


async def test_once_text_send_is_wiped_after_one_opening(make_client, ntfy_box):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    r = await jonas.post("/api/sends", json=_body(vaultxOnce=True, maxAccessCount=None), headers=bw)
    assert r.status_code == 200, r.text
    send = r.json()
    assert send["maxAccessCount"] == 1  # eenmalig is altijd hoogstens één keer
    # Het Bitwarden-antwoord blijft zoals de apps het kennen: geen extra velden.
    assert "vaultxOnce" not in send and "once" not in send
    status = (await _status(jonas, bw))[send["id"]]
    assert status["once"] is True and status["contentGone"] is False and status["lastAccessAt"] is None
    assert status["createdAt"]

    # Vooraf (telt nog niet): de pagina hoort dat de link eenmalig is en nog één keer werkt.
    anon = await make_client()
    tok = await _token(anon, send["accessId"])
    assert tok.status_code == 200, tok.text
    assert tok.json()["vaultx_once"] is True and tok.json()["vaultx_remaining"] == 1
    assert (await _token(anon, send["accessId"])).status_code == 200  # nog steeds: niets geteld

    opened = await anon.post(
        "/api/sends/access", headers={"Authorization": f"Bearer {tok.json()['access_token']}"}
    )
    assert opened.status_code == 200, opened.text
    assert opened.json()["text"]["text"] == ENC  # de ontvanger krijgt de inhoud nog

    row = await _row(send["id"])
    assert row.text is None and row.access_count == 1 and row.last_access_at is not None
    r = await _token(anon, send["accessId"])
    assert r.status_code == 400 and r.json()["send_access_error_type"] == "send_id_invalid"

    # De eigenaar ziet in de sync een lege tekst en in het overzicht wanneer hij geopend werd.
    sync = (await jonas.get("/api/sync", headers=bw)).json()
    assert sync["sends"][0]["text"] == {"text": None, "hidden": False}
    status = (await _status(jonas, bw))[send["id"]]
    assert status["contentGone"] is True and status["lastAccessAt"]
    # Wijzigen kan niet meer: er is niets meer om te delen.
    r = await jonas.put(f"/api/sends/{send['id']}", json=_body(maxAccessCount=1), headers=bw)
    assert r.status_code == 400 and "al geopend" in r.text

    # ntfy: één melding, zonder naam of inhoud; een tik opent de kluis.
    await ntfy_box.drain()
    [msg] = [m for m in ntfy_box.sent if m["title"] != "Nieuw toestel bij een kluis"]
    assert msg["title"] == "Eenmalige link geopend" and msg["click"].endswith("/vault")
    assert ENC not in msg["message"] and "jonas" not in msg["message"]


async def test_once_flag_follows_edits_from_bitwarden_apps(make_client, ntfy_box):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    send = (await jonas.post("/api/sends", json=_body(vaultxOnce=True), headers=bw)).json()
    # Een Bitwarden-app bewaart de Send zonder het VaultX-veld: hij blijft eenmalig.
    r = await jonas.put(f"/api/sends/{send['id']}", json=_body(maxAccessCount=1, hideEmail=True), headers=bw)
    assert r.status_code == 200, r.text
    assert (await _status(jonas, bw))[send["id"]]["once"] is True
    # Een ander maximum gekozen: gewoon een Send met een maximum, niet meer eenmalig.
    r = await jonas.put(f"/api/sends/{send['id']}", json=_body(maxAccessCount=3), headers=bw)
    assert r.status_code == 200 and r.json()["maxAccessCount"] == 3
    assert (await _status(jonas, bw))[send["id"]]["once"] is False

    # Gewone Sends: de pagina hoort hoe vaak de link nog werkt (onbeperkt = None), niets gewist.
    anon = await make_client()
    tok = (await _token(anon, send["accessId"])).json()
    assert tok["vaultx_once"] is False and tok["vaultx_remaining"] == 3
    await anon.post("/api/sends/access", headers={"Authorization": f"Bearer {tok['access_token']}"})
    assert (await _token(anon, send["accessId"])).json()["vaultx_remaining"] == 2
    assert (await _row(send["id"])).text == ENC
    free = (await jonas.post("/api/sends", json=_body(), headers=bw)).json()
    assert (await _token(anon, free["accessId"])).json()["vaultx_remaining"] is None
    await ntfy_box.drain()
    assert "Eenmalige link geopend" not in ntfy_box.titles()  # enkel eenmalige links melden

    # Het overzicht is per eigenaar.
    _, _, _, bob_bw = await _person(make_client, "bob", [])
    assert await _status(jonas, bob_bw) == {}


async def test_once_file_send_is_wiped_after_the_download(make_client, ntfy_box):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    data = _enc_file()
    up = (
        await jonas.post("/api/sends/file/v2", json=_file_body(len(data), vaultxOnce=True), headers=bw)
    ).json()
    send = up["sendResponse"]
    assert send["maxAccessCount"] == 1
    assert (await _upload(jonas, bw, up["url"], data)).status_code == 200

    anon = await make_client()
    _, r = await _download_url(anon, send["accessId"], send["file"]["id"])
    assert r.status_code == 200, r.text
    path = r.json()["url"].split("://", 1)[-1].split("/", 1)[1]
    assert (await _row(send["id"])).file_data == data  # nog niet gedownload: nog niet gewist
    got = await anon.get(f"/{path}")
    assert got.status_code == 200 and got.content == data
    row = await _row(send["id"])
    assert row.file_data is None and row.file_size == 0  # weg, en het quotum is weer vrij
    assert (await anon.get(f"/{path}")).status_code == 404  # dezelfde URL werkt niet nog eens
    assert (await _status(jonas, bw))[send["id"]]["contentGone"] is True

    # Download-URL gevraagd maar nooit gebruikt: bij de volgende opruimbeurt toch gewist.
    up = (
        await jonas.post("/api/sends/file/v2", json=_file_body(len(data), vaultxOnce=True), headers=bw)
    ).json()
    other = up["sendResponse"]
    assert (await _upload(jonas, bw, up["url"], data)).status_code == 200
    _, r = await _download_url(anon, other["accessId"], other["file"]["id"])
    assert r.status_code == 200
    await jonas.get("/api/sends", headers=bw)  # opruimen: te vroeg, de URL werkt nog
    assert (await _row(other["id"])).file_data == data
    async with get_sessionmaker()() as db:
        old = datetime.now(UTC) - timedelta(minutes=10)
        await db.execute(update(VaultSend).where(VaultSend.id == other["id"]).values(last_access_at=old))
        await db.commit()
    await jonas.get("/api/sends", headers=bw)
    assert (await _row(other["id"])).file_data is None
    await ntfy_box.drain()
    assert ntfy_box.titles().count("Eenmalige link geopend") == 2
