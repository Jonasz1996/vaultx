"""Backlog 280: Links importeren uit de CSV-export van Raindrop.io en Pocket."""

from __future__ import annotations

import pytest

from app.core.errors import InvalidOperationError
from app.services.link_import import parse_links_csv
from tests.test_link_archive import _plugins

# Zoals Raindrop.io exporteert (Instellingen > Backups/Export > CSV), met een BOM ervoor.
RAINDROP = (
    "﻿id,title,note,excerpt,url,folder,tags,created,cover,highlights,favorite\r\n"
    '101,Iconen,,"Gratis iconen, ook SVG",https://example.com/iconen,Design/Icons,"svg, gratis",'
    "2024-03-05T09:12:52.316Z,https://example.com/cover.png,,true\r\n"
    '102,Kleuren,"Mijn notitie,\nover twee regels",Paletten,https://example.com/kleuren,Design,kleur,'
    '2024-03-06T10:00:00.000Z,,"Highlight: blauw is rustig",false\r\n'
    "103,https://example.org/los,,,https://example.org/los,Unsorted,,2024-03-07T10:00:00.000Z,,,false\r\n"
    "104,Weg,,,https://example.org/weg,Trash,,2024-03-08T10:00:00.000Z,,,false\r\n"
    "105,Zonder adres,,,,Design,,2024-03-09T10:00:00.000Z,,,false\r\n"
)

# Zoals Pocket exporteerde (zip met part_000000.csv); sommige exports hebben een kolom cursor.
POCKET = (
    "title,url,time_added,cursor,tags,status\n"
    "Lang artikel,https://example.com/lang,1700000000,abc,lezen|later,unread\n"
    "Al gelezen,https://example.com/gelezen,1700000100,def,,archive\n"
    "https://example.net/zonder-titel,https://example.net/zonder-titel,1700000200,ghi,nieuws,unread\n"
)


async def _import(c, fmt: str, data: str) -> dict:
    r = await c.post_json("/api/v1/links/import", {"format": fmt, "data": data})
    assert r.status_code == 200, r.text
    return r.json()


async def test_raindrop_export_keeps_folders_tags_notes_and_favorites(make_client):
    c = await make_client()
    await c.login("jonas")
    res = await _import(c, "raindrop", RAINDROP)
    assert (res["collections_created"], res["links_created"], res["skipped"]) == (3, 3, 2)
    assert "Overgeslagen: regel 7 heeft geen adres" in res["warnings"]
    assert "1 links uit de prullenbak van Raindrop.io overgeslagen" in res["warnings"]

    cols = {x["name"]: x for x in (await c.get("/api/v1/links/collections")).json()}
    root = cols["Raindrop.io"]
    assert cols["Design"]["parent_id"] == root["id"]
    assert cols["Icons"]["parent_id"] == cols["Design"]["id"]
    links = {i["url"]: i for i in (await c.get("/api/v1/links")).json()["items"]}
    icons = links["https://example.com/iconen"]
    assert icons["collection_id"] == cols["Icons"]["id"] and icons["name"] == "Iconen"
    assert sorted(icons["tags"]) == ["gratis", "svg"] and icons["pinned"] is True
    assert icons["description"] == "Gratis iconen, ook SVG"  # geen notitie: het uittreksel
    assert icons["created_at"].startswith("2024-03-05T09:12:52")
    colors = links["https://example.com/kleuren"]
    assert colors["pinned"] is False and colors["tags"] == ["kleur"]
    assert colors["description"] == (
        "Mijn notitie,\nover twee regels\n\nMarkeringen uit Raindrop.io:\nHighlight: blauw is rustig"
    )
    loose = links["https://example.org/los"]
    assert loose["collection_id"] == root["id"] and loose["name"] == ""  # Unsorted, titel = adres

    # Opnieuw importeren maakt niets dubbel.
    again = await _import(c, "raindrop", RAINDROP)
    assert (again["collections_created"], again["links_created"], again["links_updated"]) == (0, 0, 0)
    assert len((await c.get("/api/v1/links")).json()["items"]) == 3


async def test_pocket_export_fills_the_reading_list(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    res = await _import(c, "pocket", POCKET)
    assert (res["collections_created"], res["links_created"], res["warnings"]) == (1, 3, [])
    cols = {x["name"]: x for x in (await c.get("/api/v1/links/collections")).json()}
    links = {i["url"]: i for i in (await c.get("/api/v1/links")).json()["items"]}
    long = links["https://example.com/lang"]
    assert long["collection_id"] == cols["Pocket"]["id"] and sorted(long["tags"]) == ["later", "lezen"]
    assert long["created_at"].startswith("2023-11-14T22:13:20")
    assert long["read_later_at"] == long["created_at"] and long["read_at"] is None
    done = links["https://example.com/gelezen"]
    assert done["read_later_at"] and done["read_at"] == done["created_at"]
    assert links["https://example.net/zonder-titel"]["name"] == ""
    r = await c.get("/api/v1/links/reading")
    assert r.json() == {"later": 2, "read": 1}
    again = await _import(c, "pocket", POCKET)
    assert (again["links_created"], again["links_updated"]) == (0, 0)

    # Met de leeslijst uit komen de links mee, zonder leesstand, en zegt de import dat.
    await _plugins(admin, links_leeslijst=False)
    other = await make_client()
    await other.login("carol")
    res = await _import(other, "pocket", POCKET)
    assert res["links_created"] == 3
    assert any("3 links zonder hun leesstand" in w and "Leeslijst in Links" in w for w in res["warnings"])
    # Plugin weer aan en opnieuw importeren: de leesstand komt er alsnog bij.
    await _plugins(admin, links_leeslijst=True)
    res = await _import(other, "pocket", POCKET)
    assert (res["links_created"], res["links_updated"]) == (0, 3)
    assert (await other.get("/api/v1/links/reading")).json() == {"later": 2, "read": 1}


async def test_the_columns_decide_and_bad_files_are_clear(make_client):
    c = await make_client()
    await c.login("jonas")
    res = await _import(c, "raindrop", POCKET)
    assert res["warnings"][0] == "Dit is een export van Pocket, niet van Raindrop.io; zo is het gelezen"
    assert res["links_created"] == 3

    for data, message in (
        ("title,adres\nx,https://example.com\n", "Geen kolom 'url' gevonden"),
        ("url,title\n\n", "Geen links gevonden"),
        ("\n", "Het bestand is leeg"),
    ):
        r = await c.post_json("/api/v1/links/import", {"format": "pocket", "data": data})
        assert r.status_code == 422, r.text
        assert message in r.json()["detail"]


def test_raindrop_import_format_and_row_limit(monkeypatch):
    """Ook het CSV-formaat dat Raindrop.io zelf importeert (Unix-tijd, / voor submappen) werkt."""
    raw = 'folder,url,title,note,tags,created\na/b/c,https://example.com,Titel,,"t1, t2",1629980125\n'
    data = parse_links_csv(raw, "raindrop")
    assert [c.name for c in data.collections] == ["Raindrop.io", "a", "b", "c"]
    [link] = data.links
    assert link.collection == "root/a/b/c" and link.tags == ["t1", "t2"]
    assert link.created_at is not None and link.created_at.year == 2021

    from app.services import link_import

    monkeypatch.setattr(link_import, "MAX_CSV_ROWS", 2)
    rows = "".join(f"https://example.com/{i}\n" for i in range(3))
    with pytest.raises(InvalidOperationError, match="hoogstens 2 links"):
        parse_links_csv("url\n" + rows, "raindrop")
