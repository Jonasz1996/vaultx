"""Backlog 258: een leeslijst in Links, zoals Pocket en Wallabag (plugin links-leeslijst)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from app.core.db import get_sessionmaker
from app.models import Link
from app.services import link_reading
from tests.test_link_archive import _plugins


async def _link(c, url: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links", {"url": url, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _reading(c, link_id: str, **body) -> dict:
    r = await c.request("PUT", f"/api/v1/links/{link_id}/reading", json=body, headers=c.mutating_headers())
    assert r.status_code == 200, r.text
    return r.json()


async def _ids(c, reading: str, **params) -> list[str]:
    r = await c.get("/api/v1/links", params={"reading": reading, **params})
    assert r.status_code == 200, r.text
    return [link["id"] for link in r.json()["items"]]


async def _summary(c) -> dict:
    r = await c.get("/api/v1/links/reading")
    assert r.status_code == 200, r.text
    return r.json()


async def test_later_read_and_back(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    first = await _link(c, "https://example.com/eerste", read_later=True)  # Link toevoegen > Later lezen
    assert first["read_later_at"] and first["read_at"] is None
    second = await _link(c, "https://example.com/tweede")
    assert second["read_later_at"] is None
    third = await _link(c, "https://example.com/derde")
    assert await _summary(c) == {"later": 1, "read": 0}

    await asyncio.sleep(0.01)
    on = await _reading(c, third["id"], later=True)
    assert on["read_later_at"] and on["read_at"] is None
    # Nieuwste eerst = het laatst op de leeslijst gezet, niet het laatst aangemaakt.
    await _reading(c, first["id"], later=True)  # stond er al op: houdt zijn plaats
    assert await _ids(c, "later") == [third["id"], first["id"]]
    assert await _ids(c, "later", sort="oldest") == [first["id"], third["id"]]
    assert await _ids(c, "later", q="eerste") == [first["id"]]
    assert await _summary(c) == {"later": 2, "read": 0}

    # Gelezen: van de leeslijst, naar Gelezen; een link die niet op de lijst stond, mag ook.
    read = await _reading(c, first["id"], read=True)
    assert read["read_at"] and read["read_later_at"] == first["read_later_at"]
    await asyncio.sleep(0.01)
    await _reading(c, second["id"], read=True)
    assert await _ids(c, "later") == [third["id"]]
    assert await _ids(c, "read") == [second["id"], first["id"]]  # het laatst gelezen eerst
    assert await _summary(c) == {"later": 1, "read": 2}
    again = await _reading(c, first["id"], read=True)  # al gelezen: het eerste tijdstip blijft
    assert again["read_at"] == read["read_at"]

    # Ongelezen: stond hij op de leeslijst, dan staat hij er weer op.
    back = await _reading(c, first["id"], read=False)
    assert back["read_at"] is None and back["read_later_at"] == first["read_later_at"]
    assert set(await _ids(c, "later")) == {first["id"], third["id"]}
    # Een gelezen link opnieuw op Later lezen: weer ongelezen, bovenaan.
    await asyncio.sleep(0.01)
    later = await _reading(c, second["id"], later=True)
    assert later["read_at"] is None and later["read_later_at"] > read["read_at"]
    assert (await _ids(c, "later"))[0] == second["id"]
    # Van de leeslijst halen zonder te lezen.
    off = await _reading(c, third["id"], later=False)
    assert off["read_later_at"] is None and off["read_at"] is None
    assert await _summary(c) == {"later": 2, "read": 0}

    # Alle links toont gewoon alles, met de leesstand erbij.
    every = (await c.get("/api/v1/links")).json()["items"]
    assert {link["id"]: bool(link["read_later_at"]) for link in every} == {
        first["id"]: True,
        second["id"]: True,
        third["id"]: False,
    }
    # Niets in de auditlog: een leesstand is geen bewerking.
    actions = {e["action"] for e in (await admin.get("/api/v1/audit", params={"limit": 200})).json()["items"]}
    assert not {a for a in actions if a.startswith("links.") and a != "links.link.create"}


async def test_refusals(make_client):
    c = await make_client()
    await c.login("jonas")
    mine = await _link(c, "https://example.com/mijn")
    r = await c.request("PUT", f"/api/v1/links/{mine['id']}/reading", json={}, headers=c.mutating_headers())
    assert r.status_code == 422 and "later of read" in r.text
    r = await c.get("/api/v1/links", params={"reading": "ooit"})
    assert r.status_code == 422
    other = await make_client()
    await other.login("bob")
    r = await other.request(
        "PUT", f"/api/v1/links/{mine['id']}/reading", json={"later": True}, headers=other.mutating_headers()
    )
    assert r.status_code == 404
    assert await _summary(other) == {"later": 0, "read": 0}
    assert (await c.get(f"/api/v1/links/{mine['id']}")).json()["read_later_at"] is None


async def test_bulk_later_and_read(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    links = [await _link(c, f"https://example.com/{n}") for n in range(3)]
    ids = [link["id"] for link in links]

    async def bulk(action: str, chosen: list[str]) -> int:
        r = await c.post_json("/api/v1/links/bulk", {"ids": chosen, "action": action})
        assert r.status_code == 200, r.text
        return r.json()["changed"]

    assert await bulk("later", ids) == 3
    assert await bulk("later", ids) == 0  # stonden er al op
    assert await bulk("read", ids[:2]) == 2
    assert await _summary(c) == {"later": 1, "read": 2}
    assert await bulk("later", ids) == 2  # de gelezen weer op de leeslijst
    assert await _summary(c) == {"later": 3, "read": 0}
    audit = (await admin.get("/api/v1/audit", params={"action": "links.bulk"})).json()["items"]
    assert [(e["details"]["actie"], e["details"]["gewijzigd"]) for e in audit][:2] == [
        ("later", 2),
        ("read", 2),
    ]


async def test_plugin_off_hides_and_keeps(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://example.com/artikel", read_later=True)
    await _plugins(admin, links_leeslijst=False)
    assert (await c.get("/api/v1/links/reading")).status_code == 404
    r = await c.request(
        "PUT", f"/api/v1/links/{link['id']}/reading", json={"read": True}, headers=c.mutating_headers()
    )
    assert r.status_code == 404 and "staat uit" in r.text
    assert await _ids(c, "later") == []
    shown = (await c.get(f"/api/v1/links/{link['id']}")).json()
    assert shown["read_later_at"] is None and shown["read_at"] is None
    new = await _link(c, "https://example.com/nieuw", read_later=True)  # genegeerd
    r = await c.post_json("/api/v1/links/bulk", {"ids": [link["id"]], "action": "read"})
    assert r.status_code == 422 and "leeslijst staat uit" in r.text
    export = (await c.get("/api/v1/links/export")).json()
    assert not any("read_later_at" in item or "read_at" in item for item in export["links"])

    await _plugins(admin, links_leeslijst=True)  # alles is er nog
    assert await _ids(c, "later") == [link["id"]]
    assert (await c.get(f"/api/v1/links/{new['id']}")).json()["read_later_at"] is None


async def test_export_and_import_keep_the_reading_state(make_client):
    c = await make_client()
    await c.login("jonas")
    later = await _link(c, "https://example.com/later", read_later=True)
    read = await _link(c, "https://example.com/gelezen")
    await _reading(c, read["id"], read=True)
    await _link(c, "https://example.com/niets")
    r = await c.get("/api/v1/links/export")
    assert r.status_code == 200, r.text
    exported = r.text
    by_url = {item["url"]: item for item in r.json()["links"]}
    assert set(by_url["https://example.com/later"]) >= {"read_later_at"}
    assert "read_at" not in by_url["https://example.com/later"]
    assert "read_at" in by_url["https://example.com/gelezen"]
    assert not {"read_later_at", "read_at"} & set(by_url["https://example.com/niets"])

    other = await make_client()
    await other.login("bob")
    r = await other.post_json("/api/v1/links/import", {"format": "linkwarden", "data": exported})
    assert r.status_code == 200, r.text
    assert await _summary(other) == {"later": 1, "read": 1}
    [mine] = (await other.get("/api/v1/links", params={"reading": "later"})).json()["items"]
    assert mine["url"] == later["url"] and mine["read_later_at"] == later["read_later_at"]
    # Opnieuw importeren in een account met al een leesstand: die van hier blijft.
    await _reading(other, mine["id"], read=True)
    r = await other.post_json("/api/v1/links/import", {"format": "linkwarden", "data": exported})
    assert r.status_code == 200, r.text
    assert await _summary(other) == {"later": 0, "read": 2}


def test_merged_state_latest_action_wins():
    t = datetime(2026, 12, 13, 12, tzinfo=UTC)

    def link(later: int | None = None, read: int | None = None) -> Link:
        return Link(
            read_later_at=None if later is None else t + timedelta(hours=later),
            read_at=None if read is None else t + timedelta(hours=read),
        )

    assert link_reading.merged([link(), link()]) == (None, None)
    assert link_reading.merged([link(later=1), link()]) == (t + timedelta(hours=1), None)
    # Een kopie gelezen: de pagina is gelezen.
    assert link_reading.merged([link(later=1), link(later=0, read=2)]) == (
        t + timedelta(hours=1),
        t + timedelta(hours=2),
    )
    # Na het lezen opnieuw op de leeslijst gezet (een andere kopie): weer ongelezen.
    assert link_reading.merged([link(later=0, read=1), link(later=3)]) == (t + timedelta(hours=3), None)
    assert link_reading.merged([link(read=4)]) == (None, t + timedelta(hours=4))


async def test_merging_duplicates_keeps_the_reading_state(make_client):
    c = await make_client()
    await c.login("jonas")
    keep = await _link(c, "https://example.com/artikel")
    other = await _link(c, "https://www.example.com/artikel/", read_later=True)
    r = await c.post_json("/api/v1/links/duplicates/merge", {"keep": keep["id"], "remove": [other["id"]]})
    assert r.status_code == 200, r.text
    kept = r.json()["kept"]
    assert kept["read_later_at"] == other["read_later_at"] and kept["read_at"] is None
    async with get_sessionmaker()() as db:
        row = await db.get(Link, keep["id"])
        assert row is not None and link_reading.on_list(row)
