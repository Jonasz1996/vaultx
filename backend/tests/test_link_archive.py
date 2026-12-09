"""Backlog 205: leesbare kopie bewaren in Links (plugin links-archief, standaard uit)."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import LinkArchiveJob
from app.services import icons, link_archive, link_feeds, readable
from app.services.link_archive import ArchiveError, FetchedPage
from app.services.readable import ReadableError
from tests.test_link_feeds import FakeFeeds, _rss

ARTICLE = """<!doctype html><html lang="nl"><head><meta charset="utf-8">
<title>Proxmox 9 in het homelab | Mijn Blog</title>
<meta property="og:site_name" content="Mijn Blog">
<meta name="author" content="Jonas">
<meta name="description" content="Hoe ik mijn cluster bijwerkte.">
<style>body { color: red }</style><script>var x = "<p>niet dit</p>";</script>
</head><body>
<header class="site-header"><nav><a href="/">Home</a> <a href="/over">Over</a></nav></header>
<div id="wrapper">
 <div class="sidebar"><h3>Populair</h3><ul><li><a href="/a">A</a></li><li><a href="/b">B</a></li></ul></div>
 <article class="post">
  <h1>Proxmox 9 in het homelab</h1>
  <p>Vorige week heb ik mijn cluster van drie nodes bijgewerkt naar Proxmox 9. Dat ging vlot, maar er
  waren een paar dingen om op te letten, zoals de nieuwe kernel, de repository's en Ceph.</p>
  <img src="https://tracker.example/pixel.gif" alt="pixel">
  <h2 id="voorbereiding"><a class="hash-link" href="#voorbereiding">¶</a>Voorbereiding</h2>
  <p>Eerst een back-up van elke VM met <code>vzdump</code>, daarna <a href="/docs/upgrade" onclick="evil()"
  style="color:red">de handleiding</a> gelezen. <a href="javascript:alert(1)">Klik</a> niet hier.</p>
  <ul><li>Back-ups controleren</li><li>Repository's aanpassen</li></ul>
  <pre><code>apt update
apt   dist-upgrade</code></pre>
  <table><tr><th>Node</th><th>Versie</th></tr><tr><td colspan="2">pve1 9.0</td></tr></table>
  <div class="share-buttons"><a href="https://social.example/share">Delen</a></div>
  <p>Daarna alle nodes een voor een herstarten, en klaar. Het geheel duurde ongeveer een uur, met koffie.</p>
  <form><input name="q"><button>Zoeken</button></form>
 </article>
 <div class="comments"><h3>Reacties</h3><p>Leuk artikel, bedankt voor het delen van deze ervaring!</p></div>
</div>
<footer>© 2026 <a href="/privacy">Privacy</a></footer>
<p style="display:none">Verborgen tekst die niemand ziet.</p>
</body></html>"""


def test_article_is_found_and_cleaned():
    r = readable.extract(
        ARTICLE.encode(), "text/html; charset=utf-8", "https://blog.example.com/2026/proxmox"
    )
    assert r.title == "Proxmox 9 in het homelab" and r.site_name == "Mijn Blog" and r.lang == "nl"
    assert r.byline == "Jonas" and r.excerpt == "Hoe ik mijn cluster bijwerkte."
    html = r.content
    # Het artikel, met h1 als h2 (de titel staat al boven de kopie) en absolute links.
    assert html.startswith("<h2>Proxmox 9 in het homelab</h2><p>Vorige week")
    assert '<a href="https://blog.example.com/docs/upgrade">de handleiding</a>' in html
    assert "<h2>Voorbereiding</h2>" in html  # zonder het ankertje
    assert "<ul><li>Back-ups controleren</li><li>Repository's aanpassen</li></ul>" in html
    assert "<pre><code>apt update\napt   dist-upgrade</code></pre>" in html  # witruimte blijft in code
    assert '<td colspan="2">pve1 9.0</td>' in html and "<th>Node</th>" in html
    # Weg: navigatie, zijbalk, reacties, voettekst, deelknoppen, formulier, verborgen tekst, ...
    for gone in ("Home", "Populair", "Reacties", "Privacy", "Delen", "Zoeken", "Verborgen", "niet dit"):
        assert gone not in html, gone
    # ... en alles wat code kan uitvoeren of naar buiten lekt.
    for gone in ("<script", "<style", "onclick", "style=", "<img", "tracker.example", "javascript:", "<form"):
        assert gone not in html.lower(), gone
    assert "Klik niet hier." in html  # de tekst van een gevaarlijke link blijft
    assert r.text.splitlines()[:2] == [
        "Proxmox 9 in het homelab",
        "Vorige week heb ik mijn cluster van drie nodes bijgewerkt naar Proxmox 9. Dat ging vlot, maar er "
        "waren een paar dingen om op te letten, zoals de nieuwe kernel, de repository's en Ceph.",
    ]
    assert "Reacties" not in r.text and not r.truncated


def test_escaping_and_hostile_markup():
    page = (
        "<html><body><article><p>Tekst met &lt;script&gt;alert(1)&lt;/script&gt; als gewone tekst, en genoeg "
        "woorden om als alinea te tellen in deze test.</p>"
        "<p><a href='https://x.example/\" onmouseover=\"alert(1)'>citaat</a> en "
        '<a href="java&#x09;script:alert(1)">tab</a> en <a href="data:text/html,<b>x</b>">data</a> '
        '<a href=" mailto:jonas@example.com ">mail</a> en een '
        '<abbr title="Proxmox &quot;VE&quot;">PVE</abbr>.'
        "</p></article></body></html>"
    )
    html = readable.extract(page.encode(), "text/html", "https://x.example/a").content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<script" not in html
    assert '<a href="https://x.example/&quot; onmouseover=&quot;alert(1)">citaat</a>' in html
    assert "javascript" not in html and "data:" not in html
    assert " tab en data " in html
    assert '<a href="mailto:jonas@example.com">mail</a>' in html
    assert '<abbr title="Proxmox &quot;VE&quot;">PVE</abbr>' in html


def test_charsets_titles_and_other_types():
    latin = (
        '<html><head><meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-1">'
        "<title>Caf\xe9 \u2013 recepten - Kookboek</title></head><body>"
        "<p>Een caf\xe9 met cr\xe8me br\xfbl\xe9e "
        "en nog veel meer tekst, zodat het lang genoeg is voor een alinea.</p></body></html>"
    ).encode("cp1252")
    r = readable.extract(latin, "text/html", "https://x.example/")
    assert (
        "café met crème brûlée" in r.text and r.title == "Café – recepten"
    )  # windows-1252, zonder de sitenaam
    # Charset uit de header wint; UTF-8 afgekapt midden in een teken blijft UTF-8.
    body = ("<p>" + "Één zin met een accent, en nog een paar woorden erbij. " * 3 + "é").encode()
    assert "Één zin" in readable.extract(body[:-1], "text/html; charset=utf-8", "https://x.example/").text
    assert "Één zin" in readable.extract(body[:-1], "text/html", "https://x.example/").text
    titled = (
        "<title>Zo installeer je VaultX op Debian | Mijn Blog</title><p>"
        + "Genoeg tekst om te bewaren, met wat woorden en komma's, en nog meer. " * 2
        + "</p>"
    )
    assert (
        readable.extract(titled.encode(), "", "https://x.example/").title
        == "Zo installeer je VaultX op Debian"
    )

    plain = readable.extract(
        b"Regel een van een tekstbestand.\n  ingesprongen <b>\n", "text/plain", "https://x/r.txt"
    )
    assert plain.content == "<pre>Regel een van een tekstbestand.\n  ingesprongen &lt;b&gt;\n</pre>"
    assert plain.title == "r.txt"
    with pytest.raises(ReadableError, match="geen webpagina maar application/pdf"):
        readable.extract(b"%PDF-1.4", "application/pdf", "https://x.example/a.pdf")
    spa = b"<html><head><script src=/app.js></script></head><body><div id=root></div></body></html>"
    with pytest.raises(ReadableError, match="JavaScript"):
        readable.extract(spa, "text/html", "https://app.example/")


def test_lists_of_articles_and_pathological_pages_stay_bounded():
    teasers = "".join(
        f'<article class="teaser"><h2><a href="/p{i}">Bericht {i}</a></h2><p>Samenvatting van bericht {i}, '
        "met genoeg tekst om als alinea te tellen, en nog wat.</p></article>"
        for i in range(8)
    )
    r = readable.extract(f"<main>{teasers}</main>".encode(), "text/html", "https://x.example/")
    assert '<h2><a href="https://x.example/p0">Bericht 0</a></h2>' in r.content and "Bericht 7" in r.text

    deep = "<div>" * 5000 + "<p>" + "Diep genest, maar de tekst blijft staan. " * 3 + "</p>" + "</div>" * 5000
    assert "Diep genest" in readable.extract(deep.encode(), "text/html", "https://x.example/").text

    para = "<p>" + "Een zin met woorden, komma's en meer. " * 30 + "</p>"
    big = ("<div id=content>" + para * 4000 + "</div>").encode()[: link_archive.MAX_PAGE_BYTES]
    r = readable.extract(big, "text/html", "https://x.example/")
    assert len(r.content) <= readable.MAX_CONTENT + 2000 and len(r.text) <= readable.MAX_TEXT


# --- de API ------------------------------------------------------------------------------------------


class FakePages:
    """Nep-fetcher: per adres een pagina (of een fout), en wat er gevraagd werd (met allow_private)."""

    def __init__(self) -> None:
        self.pages: dict[str, FetchedPage | ArchiveError] = {}
        self.calls: list[tuple[str, bool]] = []

    def page(self, url: str, html: str, *, final: str | None = None, kind: str = "text/html") -> None:
        self.pages[url] = FetchedPage(html.encode(), final or url, kind, False)

    async def __call__(self, url: str, allow_private) -> FetchedPage:
        self.calls.append((url, allow_private("192.168.1.20")))
        page = self.pages.get(url, ArchiveError("de server antwoordde HTTP 404"))
        if isinstance(page, ArchiveError):
            raise page
        return page


async def _plugins(admin, **states: bool) -> None:
    r = await admin.request(
        "PUT",
        "/api/v1/plugins",
        json={"changes": {k.replace("_", "-"): v for k, v in states.items()}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200, r.text


async def _auto(client, auto: str):
    return await client.request(
        "PUT", "/api/v1/links/archief/instellingen", json={"auto": auto}, headers=client.mutating_headers()
    )


async def _jobs() -> list[LinkArchiveJob]:
    async with get_sessionmaker()() as db:
        return list(await db.scalars(select(LinkArchiveJob)))


async def test_save_show_search_and_delete_a_copy(app, make_client, admin):
    fake = FakePages()
    app.state.page_fetcher = fake
    url = "https://blog.example.com/2026/proxmox"
    fake.page(url, ARTICLE)
    c = await make_client()
    await c.login("jonas")
    link = (await c.post_json("/api/v1/links", {"url": url})).json()
    assert link["name"] == "" and link["archive_status"] is None

    # Standaard uit: de routes bestaan niet.
    assert (await c.post_json(f"/api/v1/links/archief/{link['id']}", {})).status_code == 404
    await _plugins(admin, links_archief=True)

    r = await c.post_json(f"/api/v1/links/archief/{link['id']}", {})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["name"] == "Proxmox 9 in het homelab"  # de titel van de pagina, want de link had er geen
    assert [a["kind"] for a in saved["archives"]] == ["readable"]
    assert fake.calls == [(url, False)]  # geen beheerder: geen LAN

    copy = (await c.get(f"/api/v1/links/{link['id']}/archives/readable")).json()
    assert copy["savedBy"] == "vaultx" and copy["url"] == url and copy["byline"] == "Jonas"
    assert copy["content"].startswith("<h2>Proxmox 9") and "Vorige week" in copy["textContent"]
    assert copy["siteName"] == "Mijn Blog" and copy["truncated"] is False

    # Het zoekveld vindt woorden uit de kopie; de naam van de link blijft zoals je hem zette.
    found = (await c.get("/api/v1/links", params={"q": "koffie"})).json()
    assert [i["id"] for i in found["items"]] == [link["id"]]
    assert (await c.patch_json(f"/api/v1/links/{link['id']}", {"name": "Eigen naam"})).status_code == 200

    # Meteen nog eens: even wachten.
    r = await c.post_json(f"/api/v1/links/archief/{link['id']}", {})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0

    # Iemand anders kan niets met jouw link.
    other = await make_client()
    await other.login("piet")
    assert (await other.post_json(f"/api/v1/links/archief/{link['id']}", {})).status_code == 404
    assert (await other.delete_(f"/api/v1/links/archief/{link['id']}")).status_code == 404

    # Kopie verwijderen: ook de tekst om in te zoeken.
    assert (await c.delete_(f"/api/v1/links/archief/{link['id']}")).status_code == 204
    item = (await c.get(f"/api/v1/links/{link['id']}")).json()
    assert item["archives"] == [] and item["name"] == "Eigen naam"
    assert (await c.get("/api/v1/links", params={"q": "koffie"})).json()["total"] == 0
    assert (await c.delete_(f"/api/v1/links/archief/{link['id']}")).status_code == 404

    for action in ("links.archive.save", "links.archive.delete"):
        items = (await admin.get("/api/v1/audit", params={"action": action})).json()["items"]
        assert items and items[0]["details"]["host"] == "blog.example.com", (action, items)
        assert "proxmox" not in str(items[0]["details"])  # nooit het volledige adres


async def test_errors_are_clear_and_admins_may_use_the_lan(app, make_client, admin, monkeypatch):
    fake = FakePages()
    app.state.page_fetcher = fake
    await _plugins(admin, links_archief=True)
    c = await make_client()
    await c.login("jonas")

    async def save(client, url: str):
        link = (await client.post_json("/api/v1/links", {"url": url})).json()
        return await client.post_json(f"/api/v1/links/archief/{link['id']}", {})

    r = await save(c, "https://weg.example.com/")
    assert (
        r.status_code == 400
        and r.json()["detail"] == "Kon de pagina niet bewaren: de server antwoordde HTTP 404"
    )
    fake.page("https://site.example.com/rapport.pdf", "%PDF", kind="application/pdf")
    r = await save(c, "https://site.example.com/rapport.pdf")
    assert r.status_code == 400 and "geen webpagina maar application/pdf" in r.json()["detail"]
    r = await save(c, "ftp://files.example.com/x")
    assert r.status_code == 400 and "enkel http- of https-adressen" in r.json()["detail"]

    # Een eigen app (uit NPM of de catalogus) die naar Authentik doorstuurt: niet de aanmeldpagina bewaren.
    async def own(db) -> set[str]:
        return {"grafana.example.com"}

    monkeypatch.setattr(link_feeds, "own_hosts", own)
    fake.page("https://grafana.example.com/d/1", ARTICLE, final="https://auth.example.com/flow/login")
    r = await save(admin, "https://grafana.example.com/d/1")
    assert r.status_code == 400 and "aanmeldpagina" in r.json()["detail"]
    assert fake.calls[-1] == ("https://grafana.example.com/d/1", True)  # beheerder: LAN mag

    # Een gewone site die naar www doorstuurt, mag wel.
    fake.page("https://example.org/a", ARTICLE, final="https://www.example.org/a")
    assert (await save(c, "https://example.org/a")).status_code == 200


async def test_new_links_are_saved_in_the_background(app, make_client, admin):
    fake = FakePages()
    app.state.page_fetcher = fake
    feeds = FakeFeeds()
    app.state.feed_fetcher = feeds
    c = await make_client()
    await c.login("jonas")
    await _plugins(admin, links_archief=True, links_rss=True)
    assert (await c.get("/api/v1/links/archief/instellingen")).json() == {
        "auto": "uit",
        "wachtrij": 0,
        "mislukt": 0,
    }

    # Uit: een nieuwe link wacht niet.
    first = (await c.post_json("/api/v1/links", {"url": "https://a.example.com/1"})).json()
    assert first["archive_status"] is None and await _jobs() == []

    r = await _auto(c, "zelf")
    assert r.status_code == 200 and r.json()["auto"] == "zelf"
    assert (await _auto(c, "soms")).status_code == 422
    url = "https://blog.example.com/2026/proxmox"
    fake.page(url, ARTICLE)
    link = (await c.post_json("/api/v1/links", {"url": url, "name": "Proxmox"})).json()
    assert link["archive_status"] == "wachtrij"
    mail = (await c.post_json("/api/v1/links", {"url": "mailto:jonas@example.com"})).json()
    assert mail["archive_status"] is None  # enkel webadressen

    # Feeds: enkel bij "alles".
    col = (await c.post_json("/api/v1/links/collections", {"name": "Blogs"})).json()
    feed_url = "https://blog.example.com/feed.xml"
    feeds.bodies[feed_url] = _rss(("https://blog.example.com/rss-1", "Uit de feed"))
    r = await c.post_json("/api/v1/links/feeds", {"url": feed_url, "collection_id": col["id"]})
    assert r.status_code == 201, r.text
    assert len(await _jobs()) == 1
    await _auto(c, "alles")
    feeds.bodies[feed_url] = _rss(("https://blog.example.com/rss-2", "Nieuw uit de feed"))
    other_col = (await c.post_json("/api/v1/links/collections", {"name": "Meer"})).json()
    r = await c.post_json("/api/v1/links/feeds", {"url": feed_url, "collection_id": other_col["id"]})
    assert r.status_code == 201, r.text
    assert len(await _jobs()) == 2
    assert (await c.get("/api/v1/links/archief/instellingen")).json()["wachtrij"] == 2

    # De ronde: de eerste lukt; de link uit de feed geeft een 404 (later opnieuw, na 3 keer opgegeven).
    settings = get_settings()
    now = datetime.now(UTC)
    assert await link_archive.archive_round(settings, fetcher=fake, now=now) == 1
    item = (await c.get(f"/api/v1/links/{link['id']}")).json()
    assert item["archive_status"] is None and item["name"] == "Proxmox"  # eigen naam blijft
    assert [a["kind"] for a in item["archives"]] == ["readable"]
    rss = (await c.get("/api/v1/links", params={"q": "Nieuw uit de feed"})).json()["items"][0]
    assert rss["archive_status"] == "wachtrij" and rss["archive_error"] == "de server antwoordde HTTP 404"
    assert await link_archive.archive_round(settings, fetcher=fake, now=now) == 0  # nog niet aan de beurt
    for later in (now + timedelta(minutes=11), now + timedelta(hours=2)):
        assert await link_archive.archive_round(settings, fetcher=fake, now=later) == 0
    rss = (await c.get(f"/api/v1/links/{rss['id']}")).json()
    assert rss["archive_status"] == "mislukt" and rss["archive_error"] == "de server antwoordde HTTP 404"
    assert (await c.get("/api/v1/links/archief/instellingen")).json() == {
        "auto": "alles",
        "wachtrij": 0,
        "mislukt": 1,
    }

    # Opnieuw proberen: weer in de wachtrij, en nu lukt het.
    fake.page(rss["url"], ARTICLE)
    assert (await c.post_json("/api/v1/links/archief/opnieuw", {})).json() == {"aantal": 1}
    assert await link_archive.archive_round(settings, fetcher=fake, now=datetime.now(UTC)) == 1
    assert (await c.get(f"/api/v1/links/{rss['id']}")).json()["archive_status"] is None

    # Plugin uit: geen wachtrij voor nieuwe links en de achtergrond doet niets.
    await _plugins(admin, links_archief=False)
    off = (await c.post_json("/api/v1/links", {"url": "https://b.example.com/"})).json()
    assert off["archive_status"] is None and await _jobs() == []
    assert await link_archive.archive_round(settings, fetcher=fake, now=datetime.now(UTC)) == 0

    items = (await admin.get("/api/v1/audit", params={"action": "links.archive.settings"})).json()["items"]
    assert [i["details"]["automatisch"] for i in items[:2]] == ["alles", "zelf"]


class _Site(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = ARTICLE.encode() if self.path == "/artikel" else b"<p>" + b"x" * (3 * 1024 * 1024)
        self.send_response(200 if self.path != "/stuk" else 500)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def lan_site(monkeypatch):
    """Een site op 127.0.0.1; elke naam wordt naar dat adres opgelost (zoals in test_icons)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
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
    with pytest.raises(ArchiveError, match="enkel publieke adressen"):
        await link_archive.fetch_page("http://site.example.com/artikel", lambda host: False)
    page = await link_archive.fetch_page("http://site.example.com/artikel", lambda host: True)
    assert page.body == ARTICLE.encode() and page.content_type.startswith("text/html") and not page.truncated
    big = await link_archive.fetch_page("http://site.example.com/groot", lambda host: True)
    assert big.truncated and len(big.body) == link_archive.MAX_PAGE_BYTES
    with pytest.raises(ArchiveError, match="HTTP 500"):
        await link_archive.fetch_page("http://site.example.com/stuk", lambda host: True)
    with pytest.raises(ArchiveError, match="http- of https"):
        await link_archive.fetch_page("file:///etc/passwd", lambda host: True)
    doc = link_archive.document(readable.extract(big.body, big.content_type, big.url), big, datetime.now(UTC))
    assert doc["truncated"] is True and json.dumps(doc)
