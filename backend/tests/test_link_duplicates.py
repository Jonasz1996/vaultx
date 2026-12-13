"""Backlog 248: dubbele links vinden en samenvoegen (plugin links-dubbels)."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import Link, LinkArchive
from app.services.link_duplicates import duplicate_key
from tests.test_link_archive import _plugins

BASE = "/api/v1/links/duplicates"


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("https://www.Example.com/artikel/?utm_source=nieuwsbrief", "http://example.com/artikel"),
        ("https://example.com/a?b=2&a=1&fbclid=x&utm_medium=mail", "https://example.com/a?a=1&b=2"),
        ("https://example.com/a?q=a+b", "https://example.com/a?q=a%20b"),
        ("https://example.com:443/a#reacties", "https://example.com/a"),
        ("https://example.com/", "https://example.com"),
        ("https://example.com/a?pk_campaign=x&mtm_source=y&gclid=z", "https://example.com/a"),
        ("obsidian://open?vault=Kluis/", "obsidian://open?vault=Kluis"),
    ],
)
def test_same_page(a, b):
    assert duplicate_key(a) == duplicate_key(b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("https://example.com/Docs", "https://example.com/docs"),  # een pad kan hoofdlettergevoelig zijn
        ("https://example.com:8443/a", "https://example.com/a"),
        ("https://app.example.com/#/a", "https://app.example.com/#/b"),  # pagina's van een web-app
        ("https://example.com/a?id=1", "https://example.com/a?id=2"),
        ("https://example.com/a?ref=x", "https://example.com/a"),  # ref is niet altijd een volgcode
        ("https://shop.example.com/a", "https://example.com/a"),
    ],
)
def test_different_pages(a, b):
    assert duplicate_key(a) != duplicate_key(b)


async def _link(c, url: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links", {"url": url, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _archive(link_id: str, kind: str, *, content: str = "", text: str | None = None) -> None:
    data = json.dumps({"title": "Kopie", "content": f"<p>{content or kind}</p>"}).encode()
    async with get_sessionmaker()() as db:
        db.add(
            LinkArchive(link_id=link_id, kind=kind, media_type="application/json", data=data, size=len(data))
        )
        if text is not None:
            link = await db.get(Link, link_id)
            assert link is not None
            link.text_content = text
        await db.commit()


async def _text(link_id: str) -> str | None:
    async with get_sessionmaker()() as db:
        return await db.scalar(select(Link.text_content).where(Link.id == link_id))


async def _copy(link_id: str) -> bytes | None:
    async with get_sessionmaker()() as db:
        return await db.scalar(
            select(LinkArchive.data).where(LinkArchive.link_id == link_id, LinkArchive.kind == "readable")
        )


async def test_find_and_merge_a_group(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    col = (await c.post_json("/api/v1/links/collections", {"name": "Lezen"})).json()
    keep = await _link(
        c, "https://www.example.com/artikel/?utm_source=nieuwsbrief", tags=["a"], collection_id=col["id"]
    )
    plain = await _link(c, "http://example.com/artikel", tags=["b"], description="Over Proxmox", pinned=True)
    newest = await _link(c, "https://example.com/artikel#reacties", name="Artikel", tags=["a", "c"])
    other = await _link(c, "https://example.com/ander-artikel")
    pair = [await _link(c, "https://example.org/x"), await _link(c, "https://example.org/x/")]
    await _archive(keep["id"], "screenshot")
    await _archive(newest["id"], "readable", content="kopie van de nieuwste", text="De tekst van de pagina")
    await _archive(plain["id"], "readable", content="kopie van een oudere")  # de nieuwste gaat voor
    for link, text in ((plain, "Proxmox"), (newest, "Proxmox"), (newest, "Ceph")):
        r = await c.post_json(f"/api/v1/links/markeringen/link/{link['id']}", {"text": text, "start": 5})
        assert r.status_code == 201, r.text

    found = (await c.get(BASE)).json()
    assert (found["total_groups"], found["total_links"], found["truncated"]) == (2, 5, False)
    big, small = found["groups"]
    assert big["key"] == "example.com/artikel"
    # Voorstel: vastgepind gaat voor, dan een link in een collectie, dan de oudste.
    assert [link["id"] for link in big["links"]] == [plain["id"], keep["id"], newest["id"]]
    assert big["keep"] == plain["id"] and small["keep"] == pair[0]["id"]
    assert other["id"] not in {link["id"] for g in found["groups"] for link in g["links"]}

    # Je kiest zelf welke blijft: de link in de collectie.
    r = await c.post_json(f"{BASE}/merge", {"keep": keep["id"], "remove": [plain["id"], newest["id"]]})
    assert r.status_code == 200, r.text
    done = r.json()
    assert (done["groups"], done["removed"], done["tags_added"]) == (1, 2, 2)
    assert (done["highlights_moved"], done["archives_moved"]) == (2, 1)  # Proxmox één keer, Ceph; readable
    kept = done["kept"]
    assert kept["id"] == keep["id"] and kept["collection_id"] == col["id"]
    assert kept["url"] == keep["url"]  # het adres van de link die blijft
    assert sorted(kept["tags"]) == ["a", "b", "c"]
    assert kept["name"] == "Artikel" and kept["description"] == "Over Proxmox" and kept["pinned"]
    assert sorted(a["kind"] for a in kept["archives"]) == ["readable", "screenshot"]
    assert kept["highlight_count"] == 2
    assert await _text(keep["id"]) == "De tekst van de pagina"
    assert b"kopie van de nieuwste" in (await _copy(keep["id"]) or b"")
    for gone in (plain, newest):
        assert (await c.get(f"/api/v1/links/{gone['id']}")).status_code == 404
    assert [g["key"] for g in (await c.get(BASE)).json()["groups"]] == ["example.org/x"]

    audit = (await admin.get("/api/v1/audit", params={"action": "links.merge"})).json()["items"][0]
    assert audit["details"]["hosts"] == ["www.example.com"] and audit["details"]["removed"] == 2
    assert "artikel" not in json.dumps(audit["details"])  # enkel de host, niet het adres


async def test_refusals_change_nothing(make_client):
    c = await make_client()
    await c.login("jonas")
    a = await _link(c, "https://example.com/a")
    b = await _link(c, "https://example.com/a/")
    elsewhere = await _link(c, "https://example.com/b")
    r = await c.post_json(f"{BASE}/merge", {"keep": a["id"], "remove": [elsewhere["id"]]})
    assert r.status_code == 422 and "niet op hetzelfde adres" in r.text
    r = await c.post_json(f"{BASE}/merge", {"keep": a["id"], "remove": [a["id"]]})
    assert r.status_code == 422
    # Een link van iemand anders: niet gevonden, ook de eigen dubbel blijft.
    eve = await make_client()
    await eve.login("eve")
    theirs = await _link(eve, "https://example.com/a")
    r = await c.post_json(f"{BASE}/merge", {"keep": a["id"], "remove": [b["id"], theirs["id"]]})
    assert r.status_code == 404
    assert (await c.get(f"/api/v1/links/{b['id']}")).status_code == 200
    assert (await eve.get(BASE)).json()["groups"] == []  # elk ziet enkel zijn eigen links


async def test_too_many_tags_together(make_client):
    c = await make_client()
    await c.login("jonas")
    a = await _link(c, "https://example.com/a", tags=[f"t{i}" for i in range(30)])
    b = await _link(c, "https://example.com/a/", tags=[f"u{i}" for i in range(30)])
    r = await c.post_json(f"{BASE}/merge", {"keep": a["id"], "remove": [b["id"]]})
    assert r.status_code == 422 and "50 tags" in r.text
    assert (await c.get(f"/api/v1/links/{b['id']}")).status_code == 200


async def test_merge_all_and_plugin_off(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    for i in range(3):
        await _link(c, f"https://example.com/{i}", tags=["eerste"])
        await _link(c, f"https://www.example.com/{i}/?utm_campaign=x", tags=["tweede"])
    await _link(c, "https://example.com/alleen")
    r = await c.post_json(f"{BASE}/merge-all", {})
    assert r.status_code == 200, r.text
    assert {k: r.json()[k] for k in ("groups", "removed", "tags_added", "remaining")} == {
        "groups": 3,
        "removed": 3,
        "tags_added": 3,
        "remaining": 0,
    }
    links = (await c.get("/api/v1/links")).json()["items"]
    assert len(links) == 4
    # De oudste bleef (die zonder volgcodes), met beide tags.
    assert sorted(link["url"] for link in links if link["tags"]) == [
        f"https://example.com/{i}" for i in range(3)
    ]
    assert all(sorted(link["tags"]) == ["eerste", "tweede"] for link in links if link["tags"])
    assert (await c.get(BASE)).json()["groups"] == []
    assert (await c.post_json(f"{BASE}/merge-all", {})).json()["groups"] == 0

    await _plugins(admin, links_dubbels=False)
    assert (await c.get(BASE)).status_code == 404
    assert (await c.post_json(f"{BASE}/merge-all", {})).status_code == 404
    assert (await c.get("/api/v1/links")).status_code == 200
