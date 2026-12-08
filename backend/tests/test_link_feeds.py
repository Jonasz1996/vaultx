"""Backlog 193: RSS- en Atom-feeds volgen in Links (plugin links-rss, standaard uit)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.core.config import get_settings
from app.services import icons, link_feeds
from app.services.link_feeds import FeedError, feed_links, parse_feed, plain_text

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>Homelab &amp; co</title><link>https://blog.example.com/</link>
<item><title>Oud bericht</title><link>/2026/oud</link>
  <pubDate>Mon, 30 Nov 2026 08:00:00 +0000</pubDate><description>Oud</description></item>
<item><title>Nieuw: &lt;b&gt;Proxmox&lt;/b&gt; 9</title><link>https://blog.example.com/2026/proxmox</link>
  <pubDate>Tue, 08 Dec 2026 10:00:00 +0100</pubDate>
  <description>&lt;p&gt;Korte &lt;em&gt;samenvatting&lt;/em&gt;&lt;/p&gt;
    &lt;script&gt;alert(1)&lt;/script&gt;</description>
  <content:encoded><![CDATA[<h2>Proxmox 9</h2>
    <p>De volledige tekst over clusters.</p>]]></content:encoded></item>
<item><title>Zonder link</title><guid isPermaLink="false">abc-123</guid></item>
<item><title>Via guid</title><guid>https://blog.example.com/2026/guid</guid>
  <pubDate>Sun, 06 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>Gevaarlijk</title><link>javascript:alert(1)</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://news.example.org/feed/">
<title type="text">Nieuws &lt;van&gt; hier</title>
<entry><title type="html">&lt;i&gt;Eerste&lt;/i&gt;</title>
  <link rel="self" href="https://news.example.org/feed/1.atom"/>
  <link rel="alternate" href="../artikels/1"/>
  <updated>2026-12-07T12:00:00Z</updated>
  <summary type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml"><p>Samen <b>vatting</b></p></div></summary>
</entry>
<entry><title>Tweede</title><link href="https://news.example.org/artikels/2"/>
  <published>2026-12-08T07:30:00+01:00</published><content type="html">&lt;p&gt;Inhoud&lt;/p&gt;</content>
</entry>
</feed>"""

RDF = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel rdf:about="https://old.example.net/"><title>Oud formaat</title></channel>
<item rdf:about="https://old.example.net/a"><title>A</title><link>https://old.example.net/a</link>
  <dc:date>2026-12-01T10:00:00Z</dc:date></item>
</rdf:RDF>"""

BOMB = """<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>
<rss version="2.0"><channel><title>&lol2;</title></channel></rss>"""

PAGE = """<!doctype html><html><head><title>Blog</title>
<link rel="alternate" type="application/rss+xml" title="Feed" href="/feed.xml">
<link rel="stylesheet" href="/x.css"></head><body><p>Hallo</p></body></html>"""


def test_rss_atom_and_rdf_are_read_newest_first():
    feed = parse_feed(RSS.encode(), "https://blog.example.com/feed.xml")
    assert feed.title == "Homelab & co"
    assert [i.url for i in feed.items] == [
        "https://blog.example.com/2026/proxmox",
        "https://blog.example.com/2026/guid",
        "https://blog.example.com/2026/oud",
    ]
    first = feed.items[0]
    assert first.title == "Nieuw: Proxmox 9"
    assert first.summary == "Korte samenvatting"  # zonder tags of script
    assert first.text == "Proxmox 9\nDe volledige tekst over clusters."
    assert first.published == datetime(2026, 12, 8, 9, 0, tzinfo=UTC)

    atom = parse_feed(ATOM.encode(), "https://news.example.org/feed/")
    assert atom.title == "Nieuws <van> hier"
    assert [(i.url, i.title) for i in atom.items] == [
        ("https://news.example.org/artikels/2", "Tweede"),
        ("https://news.example.org/artikels/1", "Eerste"),
    ]
    assert atom.items[1].summary == "Samen vatting" and atom.items[0].text == "Inhoud"

    rdf = parse_feed(RDF.encode(), "https://old.example.net/rss")
    assert rdf.title == "Oud formaat" and [i.url for i in rdf.items] == ["https://old.example.net/a"]


def test_bombs_pages_and_garbage_are_clear_errors():
    with pytest.raises(FeedError, match="entiteiten"):
        parse_feed(BOMB.encode(), "https://x.example/")
    with pytest.raises(FeedError, match="webpagina"):
        parse_feed(PAGE.encode(), "https://blog.example.com/")
    with pytest.raises(FeedError, match="geen geldige XML"):
        parse_feed(b"\x00\x01 niets", "https://x.example/")
    with pytest.raises(FeedError, match="geen RSS- of Atom-feed"):
        parse_feed(b"<svg xmlns='http://www.w3.org/2000/svg'/>", "https://x.example/")
    assert feed_links(PAGE.encode(), "https://blog.example.com/x/") == ["https://blog.example.com/feed.xml"]
    assert plain_text("<p>a<br>b</p><style>p{}</style><script>x()</script>c &amp; d") == "a\nb\nc & d"


def _rss(*items: tuple[str, str]) -> bytes:
    body = "".join(f"<item><title>{t}</title><link>{u}</link></item>" for u, t in items)
    return f'<rss version="2.0"><channel><title>Testfeed</title>{body}</channel></rss>'.encode()


class FakeFeeds:
    """Nep-fetcher: per adres de inhoud of een fout, en wat er gevraagd werd (met allow_private)."""

    def __init__(self) -> None:
        self.bodies: dict[str, bytes | FeedError] = {}
        self.calls: list[tuple[str, bool]] = []

    async def __call__(self, url: str, allow_private) -> tuple[bytes, str]:
        self.calls.append((url, allow_private("192.168.1.20")))
        body = self.bodies.get(url, FeedError("de server antwoordde HTTP 404"))
        if isinstance(body, FeedError):
            raise body
        return body, url


async def _plugin(admin, on: bool) -> None:
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"links-rss": on}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text


async def test_follow_feed_adds_newest_then_only_new(app, make_client, admin):
    fake = FakeFeeds()
    app.state.feed_fetcher = fake
    c = await make_client()
    await c.login("jonas")
    col = (await c.post_json("/api/v1/links/collections", {"name": "Blogs"})).json()
    url = "https://blog.example.com/feed.xml"
    fake.bodies[url] = _rss(*[(f"https://blog.example.com/{n}", f"Bericht {n}") for n in range(8, 0, -1)])

    # Standaard uit: de routes bestaan niet.
    assert (await c.get("/api/v1/links/feeds")).status_code == 404
    await _plugin(admin, True)

    r = await c.post_json(
        "/api/v1/links/feeds", {"url": "ftp://blog.example.com/f", "collection_id": col["id"]}
    )
    assert r.status_code == 422
    r = await c.post_json("/api/v1/links/feeds", {"url": url, "collection_id": col["id"]})
    assert r.status_code == 201, r.text
    created = r.json()
    feed = created["feed"]
    assert created["added"] == 5 and feed["name"] == "Testfeed" and feed["last_error"] is None
    assert fake.calls[-1] == (url, False)  # geen beheerder: geen LAN
    links = (await c.get("/api/v1/links", params={"collection_id": col["id"]})).json()["items"]
    assert [i["name"] for i in links] == [f"Bericht {n}" for n in range(8, 3, -1)]  # nieuwste bovenaan
    assert all(i["tags"] == ["rss"] and i["source"] == "rss" for i in links)

    r = await c.post_json("/api/v1/links/feeds", {"url": url, "collection_id": col["id"]})
    assert r.status_code == 409 and "Blogs" in r.json()["detail"]
    r = await c.post_json(f"/api/v1/links/feeds/{feed['id']}/refresh", {})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0

    # Een uur later: twee nieuwe items; een verwijderde link en een bestaand adres komen niet terug.
    deleted = links[0]
    assert (await c.delete_(f"/api/v1/links/{deleted['id']}")).status_code == 204
    await c.post_json("/api/v1/links", {"url": "https://blog.example.com/10", "name": "Zelf bewaard"})
    fake.bodies[url] = _rss(
        *[(f"https://blog.example.com/{n}", f"Bericht {n}") for n in (11, 10, 9, 8, 7)],
    )
    settings = get_settings()
    later = datetime.now(UTC) + timedelta(hours=1)
    assert await link_feeds.poll_round(settings, fetcher=fake, now=later) == 2  # 11 en 9
    assert await link_feeds.poll_round(settings, fetcher=fake, now=later) == 0  # niet opnieuw aan de beurt
    names = [i["name"] for i in (await c.get("/api/v1/links", params={"tag": "rss"})).json()["items"]]
    assert "Bericht 11" in names and "Bericht 9" in names and "Bericht 8" not in names
    assert "Bericht 10" not in names  # bestond al als link

    feeds = (await c.get("/api/v1/links/feeds")).json()
    assert feeds[0]["last_added"] == 2 and feeds[0]["added_total"] == 7

    # Een fout: de reden bij de feed, en langer wachten (2 uur na één fout).
    fake.bodies[url] = FeedError("de server antwoordde HTTP 500")
    much_later = later + timedelta(hours=1)
    assert await link_feeds.poll_round(settings, fetcher=fake, now=much_later) == 0
    feed = (await c.get("/api/v1/links/feeds")).json()[0]
    assert feed["last_error"] == "de server antwoordde HTTP 500" and feed["fail_count"] == 1
    assert datetime.fromisoformat(feed["next_check_at"]) == much_later + timedelta(hours=2)
    assert await link_feeds.poll_round(settings, fetcher=fake, now=much_later + timedelta(hours=1)) == 0
    assert (await c.get("/api/v1/links/feeds")).json()[0]["fail_count"] == 1  # nog niet aan de beurt

    # Plugin uit: de achtergrond doet niets.
    await _plugin(admin, False)
    assert await link_feeds.poll_round(settings, fetcher=fake, now=much_later + timedelta(days=1)) == 0
    await _plugin(admin, True)

    # Iemand anders ziet de feed niet; niet meer volgen laat de links staan.
    other = await make_client()
    await other.login("piet")
    assert (await other.get("/api/v1/links/feeds")).json() == []
    assert (await other.delete_(f"/api/v1/links/feeds/{feed['id']}")).status_code == 404
    assert (await c.delete_(f"/api/v1/links/feeds/{feed['id']}")).status_code == 204
    assert (await c.get("/api/v1/links", params={"tag": "rss"})).json()["total"] == 6

    for action in ("links.feed.create", "links.feed.delete"):
        items = (await admin.get("/api/v1/audit", params={"action": action})).json()["items"]
        assert items and items[0]["details"]["host"] == "blog.example.com", (action, items)
        assert "feed.xml" not in str(items[0]["details"])  # nooit het volledige adres


async def test_site_address_finds_its_feed_and_admin_may_use_the_lan(app, make_client, admin):
    fake = FakeFeeds()
    app.state.feed_fetcher = fake
    await _plugin(admin, True)
    col = (await admin.post_json("/api/v1/links/collections", {"name": "Lab"})).json()
    fake.bodies["https://lab.example.com/"] = PAGE.encode()
    fake.bodies["https://lab.example.com/feed.xml"] = _rss(("https://lab.example.com/a", "A"))
    r = await admin.post_json(
        "/api/v1/links/feeds",
        {"url": "https://lab.example.com/", "collection_id": col["id"], "name": " Lab "},
    )
    assert r.status_code == 201, r.text
    assert r.json()["feed"]["url"] == "https://lab.example.com/feed.xml" and r.json()["feed"]["name"] == "Lab"
    assert fake.calls[-1] == ("https://lab.example.com/feed.xml", True)  # beheerder: ook het LAN

    r = await admin.post_json(
        "/api/v1/links/feeds", {"url": "https://lab.example.com/nope", "collection_id": col["id"]}
    )
    assert (
        r.status_code == 400
        and r.json()["detail"] == "Kon de feed niet ophalen: de server antwoordde HTTP 404"
    )

    # De collectie weg: de feed ook.
    assert (await admin.delete_(f"/api/v1/links/collections/{col['id']}")).status_code == 204
    assert (await admin.get("/api/v1/links/feeds")).json() == []


class _FeedSite(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = _rss(("https://lan.example/a", "A")) if self.path == "/feed" else b"x" * (3 * 1024 * 1024)
        self.send_response(200)
        self.send_header("Content-Type", "application/rss+xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def lan_site(monkeypatch):
    """Een feed op 127.0.0.1; elke naam wordt naar dat adres opgelost (zoals in test_icons)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FeedSite)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site_port = server.server_address[1]

    async def fake_resolve(host: str, port: int) -> list[str]:
        return ["127.0.0.1"]

    monkeypatch.setattr(icons, "resolve", fake_resolve)
    orig = icons._PinnedBackend.connect_tcp

    async def connect(self, host, port, **kw):
        return await orig(self, host, site_port if port == 80 else 1, **kw)

    monkeypatch.setattr(icons._PinnedBackend, "connect_tcp", connect)
    yield
    server.shutdown()


async def test_fetch_uses_the_protected_fetch(lan_site):
    with pytest.raises(FeedError, match="enkel publieke adressen"):
        await link_feeds.fetch_feed("http://feeds.example.com/feed", lambda host: False)
    body, final = await link_feeds.fetch_feed("http://feeds.example.com/feed", lambda host: True)
    assert parse_feed(body, final).items[0].url == "https://lan.example/a"
    with pytest.raises(FeedError, match="groter dan 2 MB"):
        await link_feeds.fetch_feed("http://feeds.example.com/groot", lambda host: True)
    with pytest.raises(FeedError, match="http- of https"):
        await link_feeds.fetch_feed("file:///etc/passwd", lambda host: True)
