"""Backlog 253: een pdf of afbeelding bewaren als link zonder adres (plugin links-bestanden)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import psycopg
from sqlalchemy import func, select

from app.cli import import_linkwarden
from app.core.db import get_sessionmaker
from app.models import LinkUploadPart, User
from app.schemas.links import FILE_PART_BYTES
from app.services import link_files
from tests.test_link_archive import _plugins
from tests.test_link_shares import _open, _share, _token
from tests.test_links import _args, linkwarden_db  # noqa: F401 - fixture

BASE = "/api/v1/links/bestanden"
PDF = b"%PDF-1.7\n" + bytes(range(256)) * (2 * FILE_PART_BYTES // 256) + b"\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
GIF = b"GIF89a" + b"\x01" * 32


def _parts(data: bytes, size: int = FILE_PART_BYTES) -> list[bytes]:
    return [data[i : i + size] for i in range(0, len(data), size)]


async def _put(c, upload: str, idx: int, chunk: bytes):
    return await c.put(
        f"{BASE}/{upload}/{idx}",
        content=chunk,
        headers={**c.mutating_headers(), "Content-Type": "application/octet-stream"},
    )


async def _upload(c, data: bytes, *, order: list[int] | None = None, **meta):
    upload = str(uuid.uuid4())
    parts = _parts(data)
    for i in order or range(len(parts)):
        r = await _put(c, upload, i, parts[i])
        assert r.status_code == 204, r.text
    return await c.post_json(f"{BASE}/{upload}", {"parts": len(parts), "size": len(data), **meta})


async def _pending() -> int:
    async with get_sessionmaker()() as db:
        return await db.scalar(select(func.count()).select_from(LinkUploadPart)) or 0


async def _jonas(make_client):
    c = await make_client()
    await c.login("jonas")
    return c


async def test_a_pdf_in_parts_becomes_a_link_without_address(make_client, admin):
    c = await _jonas(make_client)
    col = (await c.post_json("/api/v1/links/collections", {"name": "Papieren"})).json()
    # In een andere volgorde: VaultX zet de stukken samen op hun nummer.
    r = await _upload(
        c,
        PDF,
        order=[2, 0, 1],
        file_name="C:\\Users\\jonas\\Factuur 2025 – é.pdf",
        description="Van de garage",
        collection_id=col["id"],
        tags=["#papieren", "auto"],
        pinned=True,
    )
    assert r.status_code == 201, r.text
    link = r.json()
    assert link["url"] == "" and link["name"] == "Factuur 2025 – é" and link["pinned"]
    assert link["collection_id"] == col["id"] and link["tags"] == ["papieren", "auto"]
    assert [(a["kind"], a["media_type"], a["size"]) for a in link["archives"]] == [
        ("pdf", "application/pdf", len(PDF))
    ]
    assert await _pending() == 0

    url = f"/api/v1/links/{link['id']}/archives/pdf"
    r = await c.get(url)
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith('inline; filename="Factuur 2025 _ _.pdf"')
    r = await c.get(url, params={"download": "true"})
    assert r.headers["content-disposition"] == (
        "attachment; filename=\"Factuur 2025 _ _.pdf\"; filename*=UTF-8''"
        + quote("Factuur 2025 – é.pdf", safe="")
    )

    # Zoeken op titel, de snelkiezer opent het bestand, en een titel of adres erbij kan altijd.
    found = (await c.get("/api/v1/links", params={"q": "garage"})).json()["items"]
    assert [i["id"] for i in found] == [link["id"]]
    quick = {i["id"]: i for i in (await c.get("/api/v1/links/quick")).json()["items"]}
    assert quick[link["id"]]["file"] == "pdf" and quick[link["id"]]["url"] == ""
    r = await c.patch_json(f"/api/v1/links/{link['id']}", {"name": "Factuur", "description": ""})
    assert r.status_code == 200 and r.json()["url"] == "" and r.json()["archives"][0]["kind"] == "pdf"
    r = await c.patch_json(f"/api/v1/links/{link['id']}", {"url": ""})
    assert r.status_code == 422  # een adres weghalen kan niet, een adres zetten wel
    r = await c.patch_json(f"/api/v1/links/{link['id']}", {"url": "https://garage.example/factuur"})
    assert r.status_code == 200 and r.json()["archives"][0]["kind"] == "pdf"

    rows = (await admin.get("/api/v1/audit", params={"action": "links.link.create"})).json()["items"]
    assert rows[0]["details"] == {"bestand": "pdf", "grootte": len(PDF)}
    assert "Factuur" not in json.dumps(rows[0])  # de naam van een bestand blijft uit de auditlog

    other = await make_client()
    await other.login("piet")
    assert (await other.get(url)).status_code == 404


async def test_an_image_is_kept_as_screenshot(make_client):
    c = await _jonas(make_client)
    r = await _upload(c, PNG, file_name="foto.png", name="  ")
    assert r.status_code == 201, r.text
    link = r.json()
    assert link["name"] == "foto" and [(a["kind"], a["media_type"]) for a in link["archives"]] == [
        ("screenshot", "image/png")
    ]
    r = await _upload(c, GIF, file_name="", name="Grappig")
    gif = r.json()
    assert gif["name"] == "Grappig" and gif["archives"][0]["media_type"] == "image/gif"
    r = await c.get(f"/api/v1/links/{gif['id']}/archives/screenshot", params={"download": "true"})
    assert r.headers["content-type"] == "image/gif" and r.content == GIF
    assert r.headers["content-disposition"].startswith('attachment; filename="Grappig.gif"')
    r = await _upload(c, PNG)
    assert r.json()["name"] == "Bestand"


async def test_only_a_pdf_or_an_image(make_client):
    c = await _jonas(make_client)
    for data in (b"<html><script>alert(1)</script>%PDX</html>", b"<svg xmlns='http://www.w3.org/2000/svg'/>"):
        r = await _upload(c, data, file_name="echt.pdf")
        assert r.status_code == 422 and "Enkel een pdf of een afbeelding" in r.json()["detail"]
    assert await _pending() == 0
    assert (await c.get("/api/v1/links")).json()["total"] == 0


async def test_an_incomplete_upload_is_refused_and_cleared(make_client):
    c = await _jonas(make_client)
    upload = str(uuid.uuid4())
    parts = _parts(PDF)
    for i in (0, 2):
        assert (await _put(c, upload, i, parts[i])).status_code == 204
    r = await c.post_json(f"{BASE}/{upload}", {"parts": 3, "size": len(PDF)})
    assert r.status_code == 422 and "niet volledig" in r.json()["detail"]
    assert await _pending() == 0

    # Een verkeerde grootte telt ook als onvolledig; een stuk opnieuw sturen vervangt het.
    upload = str(uuid.uuid4())
    assert (await _put(c, upload, 0, b"%PDF-1.4 eerst")).status_code == 204
    assert (await _put(c, upload, 0, b"%PDF-1.4 tweede")).status_code == 204
    r = await c.post_json(f"{BASE}/{upload}", {"parts": 1, "size": len(b"%PDF-1.4 eerst")})
    assert r.status_code == 422
    upload = str(uuid.uuid4())
    assert (await _put(c, upload, 0, b"%PDF-1.4 eerst")).status_code == 204
    assert (await _put(c, upload, 0, b"%PDF-1.4 tweede")).status_code == 204
    r = await c.post_json(f"{BASE}/{upload}", {"parts": 1, "size": len(b"%PDF-1.4 tweede")})
    assert r.status_code == 201, r.text
    link = r.json()
    assert (await c.get(f"/api/v1/links/{link['id']}/archives/pdf")).content == b"%PDF-1.4 tweede"


async def test_limits_per_part_and_per_file(make_client, monkeypatch):
    c = await _jonas(make_client)
    upload = str(uuid.uuid4())
    r = await _put(c, upload, 0, b"x" * (FILE_PART_BYTES + 1))
    assert r.status_code == 413 and "768 KB" in r.json()["detail"]
    assert (await _put(c, upload, 0, b"")).status_code == 422
    assert (await _put(c, upload, 100_000, b"x")).status_code == 422
    assert (await _put(c, "geen-uuid", 0, b"x")).status_code == 422

    monkeypatch.setattr(link_files, "FILE_MAX_BYTES", 30)
    monkeypatch.setattr(link_files, "MAX_PENDING_BYTES", 45)
    assert (await _put(c, upload, 0, b"%PDF-" + b"x" * 15)).status_code == 204
    r = await _put(c, upload, 1, b"y" * 11)
    assert r.status_code == 413 and "hoogstens" in r.json()["detail"]
    assert (await _put(c, upload, 1, b"y" * 10)).status_code == 204  # samen precies 30
    second = str(uuid.uuid4())
    assert (await _put(c, second, 0, b"%PDF-" + b"z" * 10)).status_code == 204
    r = await _put(c, second, 1, b"z")
    assert r.status_code == 413 and "onafgewerkte uploads" in r.json()["detail"]
    assert (await c.delete_(f"{BASE}/{upload}")).status_code == 204
    assert (await _put(c, second, 1, b"z")).status_code == 204
    assert await _pending() == 2


async def test_parts_belong_to_one_user_and_old_ones_disappear(make_client):
    c = await _jonas(make_client)
    upload = str(uuid.uuid4())
    assert (await _put(c, upload, 0, PNG)).status_code == 204
    piet = await make_client()
    await piet.login("piet")
    r = await piet.post_json(f"{BASE}/{upload}", {"parts": 1, "size": len(PNG)})
    assert r.status_code == 422  # piet ziet de stukken van jonas niet
    assert await _pending() == 1
    r = await c.post_json(f"{BASE}/{upload}", {"parts": 1, "size": len(PNG)})
    assert r.status_code == 201, r.text

    # Stukken van een afgebroken upload verdwijnen bij het volgende stuk, na een halve dag.
    async with get_sessionmaker()() as db:
        jonas = await db.scalar(select(User).where(User.email == "jonas@example.com"))
        db.add(
            LinkUploadPart(
                user_id=jonas.id,
                upload_id=uuid.uuid4(),
                idx=0,
                size=3,
                data=b"old",
                created_at=datetime.now(UTC) - link_files.STALE_AFTER - timedelta(minutes=1),
            )
        )
        await db.commit()
    assert await _pending() == 1
    assert (await _put(piet, str(uuid.uuid4()), 0, PNG)).status_code == 204
    assert await _pending() == 1  # enkel het nieuwe stuk van piet


async def test_plugin_off_means_no_new_files(make_client, admin):
    await _plugins(admin, links_bestanden=False)
    c = await _jonas(make_client)
    assert (await _put(c, str(uuid.uuid4()), 0, PNG)).status_code == 404


async def test_files_are_never_checked_doubled_shared_or_exported_as_file(make_client, admin):
    await _plugins(admin, links_delen=True)
    c = await _jonas(make_client)
    col = (await c.post_json("/api/v1/links/collections", {"name": "Gedeeld"})).json()
    first = (await _upload(c, PNG, name="Zelfde", collection_id=col["id"])).json()
    second = (await _upload(c, PNG, name="Zelfde", collection_id=col["id"])).json()
    r = await c.post_json("/api/v1/links", {"url": "https://example.com/a", "collection_id": col["id"]})
    assert r.status_code == 201

    # Dubbels: twee bestanden met dezelfde naam zijn geen dubbels, samenvoegen weigert.
    assert (await c.get("/api/v1/links/duplicates")).json()["groups"] == []
    r = await c.post_json("/api/v1/links/duplicates/merge", {"keep": first["id"], "remove": [second["id"]]})
    assert r.status_code == 422

    # Delen: de geheime link toont enkel de gewone link.
    share = await _share(c, col["id"])
    anon = await make_client()
    shared = (await _open(anon, _token(share["url"]))).json()
    assert [x["url"] for x in shared["links"]] == ["https://example.com/a"] and shared["total"] == 1

    # Exporteren: met een leeg adres; weer importeren slaat ze over (het bestand zit er niet in).
    export = json.loads((await c.get("/api/v1/links/export")).content)
    assert sorted(x["url"] for x in export["links"]) == ["", "", "https://example.com/a"]
    piet = await make_client()
    await piet.login("piet")
    r = await piet.post_json("/api/v1/links/import", {"format": "linkwarden", "data": json.dumps(export)})
    res = r.json()
    assert res["links_created"] == 1 and res["skipped"] == 2
    assert sum("is een bestand" in w for w in res["warnings"]) == 2

    # De bulkverwijdering zet "(bestand)" in plaats van een host in de auditlog.
    r = await c.post_json("/api/v1/links/bulk", {"ids": [first["id"]], "action": "delete"})
    assert r.status_code == 200, r.text
    rows = (await admin.get("/api/v1/audit", params={"action": "links.bulk"})).json()["items"]
    assert rows[0]["details"]["hosts"] == ["(bestand)"]


LW_FILES = """
INSERT INTO "Link" (id, name, type, "collectionId", url, image, pdf, preview, readable, monolith, "createdAt")
VALUES
    (4, 'Factuur.pdf', 'pdf', 1, NULL, NULL, 'archives/1/4.pdf', 'unavailable', 'unavailable', NULL,
     '2024-03-04 05:06:07.123'),
    (5, 'Vakantie', 'image', 1, '', 'archives/1/5.png', NULL, 'archives/preview/1/5.jpeg', NULL, NULL,
     '2024-03-05 00:00:00'),
    (6, 'Weg', 'pdf', 2, NULL, NULL, 'archives/2/6.pdf', NULL, NULL, NULL, '2024-03-06 00:00:00');
"""


async def test_linkwarden_database_brings_uploaded_files(
    make_client,
    admin,
    linkwarden_db,  # noqa: F811
    tmp_path: Path,
    capsys,
):
    with psycopg.connect(linkwarden_db, autocommit=True) as conn:
        conn.execute(LW_FILES)
    (tmp_path / "archives/1").mkdir(parents=True)
    (tmp_path / "archives/preview/1").mkdir(parents=True)
    (tmp_path / "archives/1/4.pdf").write_bytes(b"%PDF-1.5 factuur")
    (tmp_path / "archives/1/5.png").write_bytes(PNG)
    (tmp_path / "archives/preview/1/5.jpeg").write_bytes(b"\xff\xd8\xff klein")
    # archives/2/6.pdf ontbreekt bewust
    c = await _jonas(make_client)

    # Met de plugin uit komen ze niet mee, met een uitleg.
    await _plugins(admin, links_bestanden=False)
    args = _args(dsn=linkwarden_db, source_user="jonas", to="jonas", files=str(tmp_path))
    assert await import_linkwarden(args) == 0
    out = capsys.readouterr().out
    assert "3 opgeladen bestanden niet geïmporteerd" in out
    assert (await c.get("/api/v1/links")).json()["total"] == 2

    await _plugins(admin, links_bestanden=True)
    assert await import_linkwarden(args) == 0
    out = capsys.readouterr().out
    assert "'Weg' is een opgeladen bestand, maar het bestand zelf ontbreekt" in out
    links = {i["name"]: i for i in (await c.get("/api/v1/links")).json()["items"]}
    assert set(links) == {"Portainer", "Kapot", "Factuur.pdf", "Vakantie"}
    factuur, foto = links["Factuur.pdf"], links["Vakantie"]
    assert factuur["url"] == "" and [a["kind"] for a in factuur["archives"]] == ["pdf"]
    assert factuur["created_at"].startswith("2024-03-04T05:06:07.123")
    assert foto["url"] == "" and sorted(a["kind"] for a in foto["archives"]) == ["preview", "screenshot"]
    r = await c.get(f"/api/v1/links/{factuur['id']}/archives/pdf")
    assert r.content == b"%PDF-1.5 factuur"

    # Nog eens: niets dubbel.
    assert await import_linkwarden(args) == 0
    assert "0 links aangemaakt" in capsys.readouterr().out
    assert (await c.get("/api/v1/links")).json()["total"] == 4
