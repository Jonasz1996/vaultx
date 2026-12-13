"""Backlog 272: RSS-feeds als OPML importeren en exporteren (plugin links-rss)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import get_settings
from app.core.errors import InvalidOperationError
from app.services import link_feeds
from app.services.link_opml import parse_opml
from tests.test_link_feeds import FakeFeeds, _plugin, _rss

OPML = """<?xml version="1.0" encoding="UTF-8"?>
<opml version="2.0">
  <head><title>Mijn feeds uit Miniflux</title></head>
  <body>
    <outline text="Zonder map" type="rss" xmlUrl="https://los.example.com/feed.xml"/>
    <outline text="Tech" title="Tech">
      <outline type="rss" text="Blog" title="Homelab-blog" xmlUrl="https://blog.example.com/feed.xml"
               htmlUrl="https://blog.example.com/"/>
      <outline text="Diep">
        <outline type="rss" text="Diepe feed" xmlUrl="https://diep.example.com/atom"/>
      </outline>
    </outline>
    <outline text="Nieuws">
      <outline type="rss" text="Krant" XMLURL="https://news.example.org/rss"/>
      <outline type="rss" text="Raar" xmlUrl="javascript:alert(1)"/>
      <outline type="rss" text="Dubbel" xmlUrl="https://news.example.org/rss"/>
    </outline>
  </body>
</opml>"""


def test_parse_opml_with_folders():
    feeds = parse_opml(OPML)
    assert [(f.name, f.url, f.folders) for f in feeds] == [
        ("Zonder map", "https://los.example.com/feed.xml", []),
        ("Homelab-blog", "https://blog.example.com/feed.xml", ["Tech"]),
        ("Diepe feed", "https://diep.example.com/atom", ["Tech", "Diep"]),
        ("Krant", "https://news.example.org/rss", ["Nieuws"]),
        ("Raar", "javascript:alert(1)", ["Nieuws"]),
        ("Dubbel", "https://news.example.org/rss", ["Nieuws"]),
    ]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("geen xml", "geen geldig OPML-bestand"),
        ("<rss version='2.0'/>", "geen <opml>"),
        ("<opml version='2.0'><head/></opml>", "geen <body>"),
        (
            '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><opml><body/></opml>',
            "eigen XML-entiteiten",
        ),
        ("<opml><body>" + "<outline/>" * 2001 + "</body></opml>", "meer dan 2000"),
    ],
)
def test_parse_opml_refuses_garbage_and_bombs(text, error):
    with pytest.raises(InvalidOperationError, match=error):
        parse_opml(text)


async def test_import_into_a_collection_with_folders_then_export(app, make_client, admin):
    fake = FakeFeeds()
    app.state.feed_fetcher = fake
    c = await make_client()
    await c.login("jonas")
    rss = (await c.post_json("/api/v1/links/collections", {"name": "RSS", "color": "#22c55e"})).json()
    # Een bestaande subcollectie met dezelfde naam (andere hoofdletters) wordt hergebruikt.
    tech = (await c.post_json("/api/v1/links/collections", {"name": "tech", "parent_id": rss["id"]})).json()

    body = {"opml": OPML, "collection_id": rss["id"]}
    assert (await c.post_json("/api/v1/links/feeds/opml", body)).status_code == 404  # plugin uit
    await _plugin(admin, True)
    r = await c.post_json("/api/v1/links/feeds/opml", body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["added"] == 4 and d["collections_created"] == 2  # Tech/Diep en Nieuws
    assert d["skipped"] == [
        {"name": "Raar", "reason": "geen http(s)-adres"},
        {"name": "Dubbel", "reason": "volg je al in Nieuws"},
    ]
    assert fake.calls == []  # niet meteen ophalen

    cols = {x["name"]: x for x in (await c.get("/api/v1/links/collections")).json()}
    assert cols["Nieuws"]["parent_id"] == rss["id"] and cols["Nieuws"]["color"] == "#22c55e"
    assert cols["Diep"]["parent_id"] == tech["id"]
    feeds = {f["url"]: f for f in (await c.get("/api/v1/links/feeds")).json()}
    assert feeds["https://los.example.com/feed.xml"]["collection_id"] == rss["id"]
    assert feeds["https://blog.example.com/feed.xml"]["collection_id"] == tech["id"]
    assert feeds["https://blog.example.com/feed.xml"]["name"] == "Homelab-blog"
    assert all(f["last_checked_at"] is None and f["next_check_at"] is None for f in feeds.values())

    # Nog eens: alles al gevolgd.
    again = (await c.post_json("/api/v1/links/feeds/opml", body)).json()
    assert again["added"] == 0 and again["collections_created"] == 0 and len(again["skipped"]) == 6

    # De volgende ronde haalt ze op: de eerste keer enkel de 5 nieuwste, zoals bij Volgen.
    url = "https://blog.example.com/feed.xml"
    fake.bodies[url] = _rss(*[(f"https://blog.example.com/{n}", f"Bericht {n}") for n in range(8, 0, -1)])
    settings = get_settings()
    now = datetime.now(UTC)
    assert await link_feeds.poll_round(settings, fetcher=fake, now=now) == 5
    blog = next(f for f in (await c.get("/api/v1/links/feeds")).json() if f["url"] == url)
    assert blog["last_added"] == 5 and blog["last_error"] is None
    fake.bodies[url] = _rss(*[(f"https://blog.example.com/{n}", f"Bericht {n}") for n in range(10, 0, -1)])
    assert await link_feeds.poll_round(settings, fetcher=fake, now=now + timedelta(hours=1)) == 2

    # Exporteren: per collectie (met haar pad) een map.
    r = await c.get("/api/v1/links/feeds/opml")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/x-opml")
    assert 'filename="vaultx-feeds.opml"' in r.headers["content-disposition"]
    root = ET.fromstring(r.text)  # noqa: S314 - eigen uitvoer
    folders = {o.get("text"): o for o in root.find("body")}
    assert set(folders) == {"RSS", "RSS / Nieuws", "RSS / tech", "RSS / tech / Diep"}
    assert [(o.get("type"), o.get("xmlUrl")) for o in folders["RSS / tech"]] == [
        ("rss", "https://blog.example.com/feed.xml")
    ]
    # En terug in te lezen, ook zonder mappen: dan komt alles in één collectie.
    other = (await c.post_json("/api/v1/links/collections", {"name": "Alles"})).json()
    r = await c.post_json(
        "/api/v1/links/feeds/opml", {"opml": r.text, "collection_id": other["id"], "folders": False}
    )
    assert r.json()["added"] == 4 and r.json()["collections_created"] == 0
    feeds = (await c.get("/api/v1/links/feeds")).json()
    assert sum(1 for f in feeds if f["collection_id"] == other["id"]) == 4

    # Iemands anders collectie: niet gevonden. Auditlog: enkel aantallen, geen adressen.
    piet = await make_client()
    await piet.login("piet")
    r = await piet.post_json("/api/v1/links/feeds/opml", {"opml": OPML, "collection_id": rss["id"]})
    assert r.status_code == 404
    rows = (await admin.get("/api/v1/audit", params={"action": "links.feed.import"})).json()["items"]
    assert rows[-1]["details"] == {"collectie": "RSS", "feeds": 4, "overgeslagen": 2, "collecties_nieuw": 2}
    assert "example" not in str([x["details"] for x in rows])
    rows = (await admin.get("/api/v1/audit", params={"action": "links.feed.export"})).json()["items"]
    assert rows[0]["details"] == {"feeds": 4}


async def test_import_respects_the_maximum(app, make_client, admin, monkeypatch):
    app.state.feed_fetcher = FakeFeeds()
    monkeypatch.setattr(link_feeds, "MAX_FEEDS_PER_USER", 2)
    monkeypatch.setattr("app.services.link_opml.MAX_FEEDS_PER_USER", 2)
    await _plugin(admin, True)
    c = await make_client()
    await c.login("jonas")
    col = (await c.post_json("/api/v1/links/collections", {"name": "RSS"})).json()
    d = (await c.post_json("/api/v1/links/feeds/opml", {"opml": OPML, "collection_id": col["id"]})).json()
    assert d["added"] == 2
    # Geen lege collecties voor feeds die niet passen: enkel Tech (voor Homelab-blog).
    assert d["collections_created"] == 1
    assert [s["reason"] for s in d["skipped"]] == [
        "meer dan 2 feeds",
        "meer dan 2 feeds",
        "geen http(s)-adres",
        "meer dan 2 feeds",
    ]
    r = await c.post_json(
        "/api/v1/links/feeds/opml", {"opml": "<opml><body/></opml>", "collection_id": col["id"]}
    )
    assert r.status_code == 422 and "geen feeds" in r.json()["detail"]
