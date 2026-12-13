"""Backlog 240: markeringen in de leesbare kopie van Links (plugin links-markeringen)."""

from __future__ import annotations

import json
from unittest.mock import ANY

import psycopg
from sqlalchemy import func, select

from app.cli import import_linkwarden
from app.core.db import get_sessionmaker
from app.models import LinkArchive, LinkHighlight
from app.services import link_highlights
from app.services.link_highlights import match_parts
from tests.conftest import TEST_DB
from tests.test_link_archive import _plugins
from tests.test_links import _args, linkwarden_db  # noqa: F401 - fixture

BASE = "/api/v1/links/markeringen"


async def _link(c, url: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links", {"url": url, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _mark(c, link_id: str, text: str, **extra) -> dict:
    r = await c.post_json(f"{BASE}/link/{link_id}", {"text": text, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _rows() -> int:
    async with get_sessionmaker()() as db:
        return await db.scalar(select(func.count()).select_from(LinkHighlight)) or 0


async def _readable_copy(link_id: str) -> None:
    data = json.dumps({"title": "Kopie", "content": "<p>Proxmox</p>"}).encode()
    async with get_sessionmaker()() as db:
        archive = LinkArchive(link_id=link_id, kind="readable", media_type="application/json", data=data)
        db.add(archive)
        archive.size = len(data)
        await db.commit()


async def _count_in_list(c, link_id: str) -> int:
    r = await c.get("/api/v1/links")
    assert r.status_code == 200, r.text
    return next(i["highlight_count"] for i in r.json()["items"] if i["id"] == link_id)


async def test_on_by_default_and_off_means_nothing(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://blog.example.org/proxmox")
    assert (await c.get(f"{BASE}/link/{link['id']}")).json() == []  # standaard aan (niets gaat naar buiten)
    await _plugins(admin, links_markeringen=False)
    r = await c.post_json(f"{BASE}/link/{link['id']}", {"text": "Proxmox"})
    assert r.status_code == 404
    assert (await c.get(BASE)).status_code == 404
    assert (await c.get(f"{BASE}/link/{link['id']}")).status_code == 404
    # De gewone links werken gewoon, zonder telling.
    assert await _count_in_list(c, link["id"]) == 0
    assert await _rows() == 0


async def test_mark_list_change_and_remove(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://blog.example.org/proxmox", name="Proxmox-cluster bouwen")
    later = await _mark(
        c, link["id"], "drie nodes", prefix="Je hebt minstens ", suffix=" nodig voor quorum", start=420
    )
    first = await _mark(c, link["id"], "Proxmox VE", start=12, color="groen", note="  Versie 9  ")
    assert first["color"] == "groen"
    assert first["note"] == "Versie 9"  # spaties rond de notitie weg
    assert later["color"] == "geel"  # de standaardkleur
    assert later["prefix"] == "Je hebt minstens " and later["suffix"] == " nodig voor quorum"

    r = await c.get(f"{BASE}/link/{link['id']}")
    assert r.status_code == 200, r.text
    assert [h["text"] for h in r.json()] == ["Proxmox VE", "drie nodes"]  # in de volgorde van de tekst
    assert await _count_in_list(c, link["id"]) == 2
    one = await c.get(f"/api/v1/links/{link['id']}")
    assert one.json()["highlight_count"] == 2

    r = await c.patch_json(f"{BASE}/{later['id']}", {"color": "roze", "note": "Belangrijk"})
    assert r.status_code == 200, r.text
    assert r.json()["color"] == "roze" and r.json()["note"] == "Belangrijk"
    assert r.json()["text"] == "drie nodes"
    # Alleen de notitie: de kleur blijft.
    r = await c.patch_json(f"{BASE}/{later['id']}", {"note": ""})
    assert r.json()["color"] == "roze" and r.json()["note"] == ""

    r = await c.delete_(f"{BASE}/{first['id']}")
    assert r.status_code == 204
    r = await c.get(f"{BASE}/link/{link['id']}")
    assert [h["id"] for h in r.json()] == [later["id"]]
    assert (await c.delete_(f"{BASE}/{first['id']}")).status_code == 404


async def test_only_your_own_links_and_highlights(make_client, admin):
    jonas = await make_client()
    await jonas.login("jonas")
    link = await _link(jonas, "https://blog.example.org/geheim")
    mark = await _mark(jonas, link["id"], "geheim stuk")

    eva = await make_client()
    await eva.login("eva")
    assert (await eva.get(f"{BASE}/link/{link['id']}")).status_code == 404
    r = await eva.post_json(f"{BASE}/link/{link['id']}", {"text": "ook van mij"})
    assert r.status_code == 404
    assert (await eva.patch_json(f"{BASE}/{mark['id']}", {"note": "x"})).status_code == 404
    assert (await eva.delete_(f"{BASE}/{mark['id']}")).status_code == 404
    r = await eva.get(BASE, params={"q": "geheim"})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert (await jonas.get(f"{BASE}/link/{link['id']}")).json()[0]["note"] == ""


async def test_search_words_color_and_pages(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    pve = await _link(c, "https://wiki.example.org/proxmox", name="Proxmox-handleiding")
    nas = await _link(c, "https://nas.example.org/zfs", name="ZFS op de NAS")
    await _readable_copy(pve["id"])
    await _mark(c, pve["id"], "Ceph heeft drie monitors nodig", color="blauw")
    await _mark(c, pve["id"], "Back-ups met PBS", note="nachtelijk om 03:15")
    await _mark(c, nas["id"], "Een scrub elke maand", color="blauw", note="Ceph niet nodig")

    async def search(**params) -> dict:
        r = await c.get(BASE, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    everything = await search()
    assert everything["total"] == 3
    # De nieuwste eerst, met de link erbij.
    assert [h["text"] for h in everything["items"]][0] == "Een scrub elke maand"
    assert everything["items"][0]["link_name"] == "ZFS op de NAS"
    assert everything["items"][0]["link_url"] == "https://nas.example.org/zfs"
    # Zonder leesbare kopie (meer) toont Links de markering enkel in de lijst.
    assert [h["link_has_copy"] for h in everything["items"]] == [False, True, True]

    # Een woord in de tekst of in de notitie, hoofdletters maken niet uit.
    assert {h["text"] for h in (await search(q="ceph"))["items"]} == {
        "Ceph heeft drie monitors nodig",
        "Een scrub elke maand",
    }
    # Elk woord moet ergens staan: "ceph" in de notitie, "zfs" in het adres van de link.
    assert [h["text"] for h in (await search(q="ceph zfs"))["items"]] == ["Een scrub elke maand"]
    # Een stuk van de titel van de link volstaat.
    assert (await search(q="handleid"))["total"] == 2
    assert (await search(q="03:15"))["items"][0]["note"] == "nachtelijk om 03:15"
    assert (await search(color="blauw"))["total"] == 2
    assert (await search(color="blauw", q="monitors"))["total"] == 1
    assert (await search(q="bestaat-niet"))["total"] == 0
    # % en _ zijn gewone tekens, geen jokers.
    assert (await search(q="%"))["total"] == 0

    page = await search(limit=2, offset=2)
    assert page["total"] == 3 and len(page["items"]) == 1 and page["limit"] == 2 and page["offset"] == 2
    assert (await c.get(BASE, params={"color": "paars"})).status_code == 422


async def test_limit_per_link(make_client, monkeypatch):
    monkeypatch.setattr(link_highlights, "MAX_PER_LINK", 2)
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://blog.example.org/lang")
    other = await _link(c, "https://blog.example.org/kort")
    await _mark(c, link["id"], "een")
    await _mark(c, link["id"], "twee")
    r = await c.post_json(f"{BASE}/link/{link['id']}", {"text": "drie"})
    assert r.status_code == 422
    assert "hoogstens 2" in r.text
    await _mark(c, other["id"], "drie")  # per link, niet in totaal


async def test_validation(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://blog.example.org/proxmox")
    url = f"{BASE}/link/{link['id']}"
    for body in (
        {"text": ""},
        {"text": "x" * 5001},
        {"text": "ok", "color": "paars"},
        {"text": "ok", "prefix": "x" * 65},
        {"text": "ok", "suffix": "x" * 65},
        {"text": "ok", "start": -1},
        {"text": "ok", "note": "x" * 5001},
    ):
        r = await c.post_json(url, body)
        assert r.status_code == 422, body
    mark = await _mark(c, link["id"], "ok")
    assert (await c.patch_json(f"{BASE}/{mark['id']}", {"color": "paars"})).status_code == 422
    nowhere = f"{BASE}/link/00000000-0000-0000-0000-000000000000"
    assert (await c.post_json(nowhere, {"text": "x"})).status_code == 404
    assert await _rows() == 1


async def test_deleting_the_link_removes_its_highlights(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    gone = await _link(c, "https://blog.example.org/weg")
    stays = await _link(c, "https://blog.example.org/blijft")
    await _mark(c, gone["id"], "weg")
    await _mark(c, stays["id"], "blijft")
    assert (await c.delete_(f"/api/v1/links/{gone['id']}")).status_code == 204
    assert await _rows() == 1
    assert (await c.get(BASE)).json()["items"][0]["text"] == "blijft"


async def test_plugin_off_keeps_what_you_marked(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://blog.example.org/proxmox")
    await _mark(c, link["id"], "bewaard")
    await _plugins(admin, links_markeringen=False)
    assert (await c.get(f"{BASE}/link/{link['id']}")).status_code == 404
    assert await _count_in_list(c, link["id"]) == 0  # uit = niet tonen
    assert await _rows() == 1  # maar wel bewaard
    await _plugins(admin, links_markeringen=True)
    assert [h["text"] for h in (await c.get(f"{BASE}/link/{link['id']}")).json()] == ["bewaard"]
    assert await _count_in_list(c, link["id"]) == 1


# Backlog 243: markeringen gaan mee in Exporteren en komen terug bij importeren, ook uit Linkwarden.


async def _import(c, data: dict) -> dict:
    r = await c.post_json("/api/v1/links/import", {"format": "linkwarden", "data": json.dumps(data)})
    assert r.status_code == 200, r.text
    return r.json()


async def _marks_of(c, url: str) -> list[dict]:
    link = next(i for i in (await c.get("/api/v1/links")).json()["items"] if i["url"] == url)
    r = await c.get(f"{BASE}/link/{link['id']}")
    assert r.status_code == 200, r.text
    return r.json()


async def test_export_and_import_keep_highlights(make_client):
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://blog.example.org/proxmox", name="Proxmox")
    plain = await _link(c, "https://blog.example.org/zonder")
    await _mark(
        c,
        link["id"],
        "drie nodes",
        prefix="minstens ",
        suffix=" nodig",
        start=40,
        color="blauw",
        note="quorum",
    )
    await _mark(c, link["id"], "Ceph", start=10)
    export = (await c.get("/api/v1/links/export")).json()
    by_url = {item["url"]: item for item in export["links"]}
    # In de volgorde van de tekst, met alles om ze terug te vinden.
    assert by_url[link["url"]]["highlights"] == [
        {
            "text": "Ceph",
            "prefix": "",
            "suffix": "",
            "start": 10,
            "color": "geel",
            "note": "",
            "created_at": ANY,
        },
        {
            "text": "drie nodes",
            "prefix": "minstens ",
            "suffix": " nodig",
            "start": 40,
            "color": "blauw",
            "note": "quorum",
            "created_at": ANY,
        },
    ]
    assert "highlights" not in by_url[plain["url"]]

    # Een ander account importeert de export: de markeringen staan er weer.
    eva = await make_client()
    await eva.login("eva")
    res = await _import(eva, export)
    assert res["links_created"] == 2 and res["highlights_added"] == 2
    marks = await _marks_of(eva, link["url"])
    assert [(h["text"], h["color"], h["note"], h["prefix"]) for h in marks] == [
        ("Ceph", "geel", "", ""),
        ("drie nodes", "blauw", "quorum", "minstens "),
    ]
    # Nog eens importeren verdubbelt niets.
    res = await _import(eva, export)
    assert (res["links_created"], res["links_updated"], res["highlights_added"]) == (0, 0, 0)
    assert len(await _marks_of(eva, link["url"])) == 2
    # Een markering erbij in het bestand: enkel die komt erbij, en de link telt als aangevuld.
    by_url[link["url"]]["highlights"].append({"text": "nieuw stuk", "start": 99})
    res = await _import(eva, export)
    assert (res["links_updated"], res["highlights_added"]) == (1, 1)


async def test_import_checks_highlights_and_respects_the_plugin(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    url = "https://a.example.org/artikel"
    data = {
        "format": "vaultx-links",
        "version": 1,
        "collections": [],
        "links": [
            {
                "url": url,
                "highlights": [
                    {"text": "goed", "color": "groen", "note": "  notitie  ", "start": 5},
                    {"text": "   "},  # geen tekst: weg
                    "geen object",
                    {"text": "rest", "color": "paars", "start": "veel", "prefix": "p" * 100, "suffix": 3},
                ],
            }
        ],
    }
    await _plugins(admin, links_markeringen=False)
    res = await _import(c, data)
    assert res["links_created"] == 1 and res["highlights_added"] == 0
    assert any("2 markeringen niet geïmporteerd" in w for w in res["warnings"])
    assert await _rows() == 0
    # Uit = ook niet in de export.
    assert "highlights" not in (await c.get("/api/v1/links/export")).json()["links"][0]

    await _plugins(admin, links_markeringen=True)
    res = await _import(c, data)
    assert res["highlights_added"] == 2 and not res["warnings"]
    marks = {h["text"]: h for h in await _marks_of(c, url)}
    assert marks["goed"]["color"] == "groen" and marks["goed"]["note"] == "notitie"
    # Onbekende kleur wordt geel, een rare plek 0, te lange context ingekort.
    assert (marks["rest"]["color"], marks["rest"]["start"], len(marks["rest"]["prefix"])) == ("geel", 0, 64)
    assert marks["rest"]["suffix"] == ""


HIGHLIGHT_TABLE = """
SET search_path = lw_test;
CREATE TABLE "Highlight" (
    id serial PRIMARY KEY, color text NOT NULL, comment text, "linkId" int NOT NULL, "userId" int NOT NULL,
    "startOffset" int NOT NULL, "endOffset" int NOT NULL, text text NOT NULL,
    "createdAt" timestamp(3) NOT NULL DEFAULT now(), "updatedAt" timestamp(3) NOT NULL DEFAULT now()
);
INSERT INTO "Highlight" (color, comment, "linkId", "userId", "startOffset", "endOffset", text) VALUES
    ('yellow', 'Belangrijk', 1, 1, 0, 8, 'Container beheer'),
    ('blue', NULL, 1, 1, 20, 27, 'browser'),
    ('green', 'van een ander', 1, 2, 0, 9, 'Container'),
    ('#ff0000', NULL, 2, 1, 0, 4, 'weg?');
"""


async def test_import_highlights_from_linkwarden_database(make_client, linkwarden_db, capsys):  # noqa: F811
    c = await make_client()
    await c.login("jonas")
    with psycopg.connect(TEST_DB.replace("postgresql+psycopg://", "postgresql://"), autocommit=True) as conn:
        conn.execute(HIGHLIGHT_TABLE)
    assert await import_linkwarden(_args(dsn=linkwarden_db, source_user="jonas", to="jonas")) == 0
    out = capsys.readouterr().out
    assert "2 links aangemaakt" in out and "3 markeringen" in out
    # Enkel die van jonas zelf, in de volgorde van de tekst, met de kleur van Linkwarden.
    marks = await _marks_of(c, "https://www.portainer.io/")
    assert [(h["text"], h["color"], h["note"], h["start"]) for h in marks] == [
        ("Container beheer", "geel", "Belangrijk", 0),
        ("browser", "blauw", "", 20),
    ]
    gone = await _marks_of(c, "https://gone.example/")
    assert [(h["text"], h["color"]) for h in gone] == [("weg?", "geel")]  # een kleurcode kent VaultX niet
    # Opnieuw: niets dubbel.
    assert await import_linkwarden(_args(dsn=linkwarden_db, source_user="jonas", to="jonas")) == 0
    assert "markeringen" not in capsys.readouterr().out
    assert await _rows() == 3


# Backlog 244: de zoekbalk van Links vindt een link ook via een markering.


async def _search(c, q: str) -> dict[str, dict]:
    r = await c.get("/api/v1/links", params={"q": q})
    assert r.status_code == 200, r.text
    return {i["url"]: i for i in r.json()["items"]}


async def test_search_finds_links_through_their_highlights(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    a = await _link(c, "https://a.example.org/ceph", name="Artikel over opslag")
    b = await _link(c, "https://b.example.org/andere", name="Iets anders")
    mark = await _mark(c, a["id"], "Je hebt minstens drie nodes nodig voor QUORUM.", color="groen", start=50)
    await _mark(c, b["id"], "Niets hiervan", note="Nakijken voor Ceph", start=5)

    found = await _search(c, "quorum")
    assert list(found) == [a["url"]]
    match = found[a["url"]]["highlight_match"]
    assert (match["id"], match["color"], match["in_note"]) == (mark["id"], "groen", False)
    assert [p for p in match["parts"] if p["hit"]] == [{"text": "QUORUM", "hit": True}]
    assert "".join(p["text"] for p in match["parts"]) == "Je hebt minstens drie nodes nodig voor QUORUM."

    # In de notitie: het stuk komt uit de notitie.
    found = await _search(c, "ceph")
    assert set(found) == {a["url"], b["url"]}  # a via het adres, b via de notitie
    assert found[a["url"]]["highlight_match"] is None
    note = found[b["url"]]["highlight_match"]
    assert note["in_note"] is True and [p["text"] for p in note["parts"] if p["hit"]] == ["Ceph"]

    # Elk woord moet ergens staan: de titel en een markering samen volstaan.
    assert list(await _search(c, "artikel quorum")) == [a["url"]]
    assert await _search(c, "quorum bestaatniet") == {}
    # Een stuk van een woord volstaat, zoals in de titel.
    assert list(await _search(c, "quor")) == [a["url"]]

    # Plugin uit: markeringen tellen niet mee en komen niet in het resultaat.
    await _plugins(admin, links_markeringen=False)
    assert await _search(c, "quorum") == {}
    assert all(i["highlight_match"] is None for i in (await _search(c, "ceph")).values())


async def test_search_never_uses_highlights_of_someone_else(make_client):
    jonas = await make_client()
    await jonas.login("jonas")
    await _link(jonas, "https://a.example.org/gedeeld", name="Zelfde adres")
    eva = await make_client()
    await eva.login("eva")
    hers = await _link(eva, "https://a.example.org/gedeeld", name="Zelfde adres")
    await _mark(eva, hers["id"], "geheim woord van eva")
    assert await _search(jonas, "geheim") == {}
    assert list(await _search(eva, "geheim")) == [hers["url"]]


def test_match_parts_marks_every_word_and_trims_long_text():
    assert match_parts("Minstens drie  nodes\nvoor quorum", ["DRIE", "quorum"]) == [
        ("Minstens ", False),
        ("drie", True),
        (" nodes voor ", False),
        ("quorum", True),
    ]
    # Overlappende treffers worden één stuk.
    assert match_parts("deduplicatie", ["dedup", "duplic"]) == [("deduplic", True), ("atie", False)]
    # Lang: het stuk rond de eerste treffer, met ... waar er iets wegvalt, niet midden in een woord.
    long = " ".join(["woord"] * 100) + " quorum " + " ".join(["eind"] * 100)
    parts = match_parts(long, ["quorum"], limit=120)
    text = "".join(t for t, _ in parts)
    assert text.startswith("… woord") and text.endswith("eind …") and len(text) <= 120 + 4
    assert ("quorum", True) in parts
    # Een teken dat in kleine letters twee tekens wordt, verschuift niets.
    assert match_parts("İstanbul en Ceph", ["ceph"]) == [("İstanbul en ", False), ("Ceph", True)]
    assert match_parts("geen treffer", ["x"]) == [("geen treffer", False)]
