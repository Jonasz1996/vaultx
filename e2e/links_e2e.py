"""Links (fase 10) in een echte browser (Chromium via Playwright).

Importeert een Linkwarden-export via de webinterface en een nagebootste Linkwarden-database
met gearchiveerde bestanden via `python -m app.cli import-linkwarden`, en controleert daarna
in de browser: collectieboom, zoeken (ook in de gearchiveerde tekst), tags, vastpinnen, een
link toevoegen en bewerken, de leesbare versie (gesaneerd) en de screenshot, RSS-feeds en een
leesbare kopie die VaultX zelf bewaart (backlog 205), zonder CSP-fouten.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/links_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import psycopg
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, png, step, wait_http  # noqa: E402

from tests.test_links import LINKWARDEN_EXPORT, LW_SCHEMA  # noqa: E402

READABLE = {
    "title": "Portainer",
    "byline": "Portainer-team",
    "content": (
        "<h2>Containers beheren</h2><p>Portainer is een webinterface voor Docker.</p>"
        '<p onclick="alert(1)">Klik</p><script>window.hacked = true</script>'
        '<img src="https://tracker.example/pixel.gif">'
    ),
    "textContent": "Containers beheren. Portainer is een webinterface voor Docker.",
}

# RSS-feeds (backlog 193): een blog met een feed, op 127.0.0.1 (de e2e-gebruiker is beheerder: LAN mag).
FEED = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Homelab-nieuws</title>
<item><title>Proxmox 9 uit</title><link>https://nieuws.example/proxmox-9</link>
  <description>Clusters met &lt;b&gt;ceph&lt;/b&gt; zonder gedoe</description></item>
<item><title>Restic 0.18</title><link>https://nieuws.example/restic</link><description>Back-ups</description></item>
<item><title>OPNsense 26.1</title><link>https://nieuws.example/opnsense</link><description>Firewall</description></item>
</channel></rss>"""
BLOG = """<!doctype html><html><head><title>Blog</title>
<link rel="alternate" type="application/rss+xml" href="/feed.xml"></head><body>Blog</body></html>"""


# Leesbare kopie (backlog 205): een artikel met navigatie, een script en een afbeelding van buitenaf.
ARTICLE = """<!doctype html><html lang="nl"><head><title>Restic in het homelab | Blog</title>
<meta property="og:image" content="/kaart.png">
<script>window.hacked = true</script></head><body>
<nav><a href="/">Home</a> <a href="/over">Over ons</a></nav>
<article><h1>Restic in het homelab</h1>
<p>Restic maakt versleutelde back-ups naar een NAS, met deduplicatie, zodat elke nacht een back-up
weinig ruimte kost. Dit artikel legt uit hoe je het opzet, met een snapshotbeleid en controles.</p>
<img src="https://tracker.example/pixel.gif" alt="">
<h2>Opzetten</h2><p>Eerst <code>restic init</code>, daarna een cronjob die elke nacht om drie uur draait,
met <a href="/docs/restic">de documentatie</a> erbij.</p></article>
<footer>Copyright Blog</footer></body></html>"""


class _Blog(BaseHTTPRequestHandler):
    requested: list[str] = []

    def do_GET(self) -> None:  # noqa: N802
        _Blog.requested.append(self.path)
        if self.path == "/weg.html":  # backlog 215: een pagina die niet meer bestaat
            self.send_error(404)
            return
        if self.path == "/kaart.png":  # backlog 252: de afbeelding van het artikel (og:image)
            data = png(600, 314, (22, 163, 74))
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        body, kind = (FEED, "application/rss+xml") if self.path == "/feed.xml" else (BLOG, "text/html")
        if self.path == "/artikel.html":
            body = ARTICLE
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:
        pass


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    def shot(page: Page, name: str, locator=None) -> None:
        if shots:
            (locator or page).screenshot(path=str(shots / f"{name}.png"))

    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

    from tests.fake_oidc import FakeOIDCProvider

    fake = FakeOIDCProvider()
    fake.start()
    api_port, ui_port = free_port(), free_port()
    ui = f"http://127.0.0.1:{ui_port}"
    api = f"http://127.0.0.1:{api_port}"
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "e2e-secret-key-e2e-secret-key-0123456789",
        "VAULTX_PUBLIC_URL": ui,
        "VAULTX_OIDC_ISSUER": fake.issuer,
        "VAULTX_OIDC_AUTO_CREATE": "true",
        "VAULTX_OIDC_NEW_ACCOUNTS": "true",
        "VAULTX_OIDC_CLIENT_ID": fake.client_id,
        "VAULTX_OIDC_CLIENT_SECRET": fake.client_secret,
        "VAULTX_OIDC_ADMIN_GROUPS": "vaultx-admins",
        "VAULTX_COOKIE_SECURE": "false",
        "VAULTX_NPM_SYNC_INTERVAL_MINUTES": "0",
        "VAULTX_VAULT_ICONS": "false",
        "VAULTX_LOG_LEVEL": "WARNING",
    }
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=BACKEND, env=env, check=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)

    # Nagebootste Linkwarden-database in een eigen schema, met de bestanden in een map.
    plain = DB.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(plain, autocommit=True) as conn:
        conn.execute(LW_SCHEMA)
    files = Path(tempfile.mkdtemp(prefix="linkwarden-"))
    (files / "archives/2").mkdir(parents=True)
    (files / "archives/2/1.jpeg").write_bytes(png(640, 360, (36, 99, 235)))  # inhoud telt, niet de extensie
    (files / "archives/2/1.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (files / "archives/2/1_readability.json").write_text(json.dumps(READABLE))
    page_html = "<html><body><script>alert(1)</script><h1>Portainer</h1></body></html>"
    (files / "archives/2/1.html").write_text(page_html)

    backend = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(api_port), "--log-level", "warning"],
        cwd=BACKEND,
        env=env,
    )
    vite = subprocess.Popen(
        [
            str(FRONTEND / "node_modules" / ".bin" / "vite"),
            "preview",
            "--host",
            "127.0.0.1",
            "--port",
            str(ui_port),
            "--strictPort",
        ],
        cwd=FRONTEND,
        env={**os.environ, "VAULTX_BACKEND_URL": api},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_http(f"{api}/health", "backend")
        wait_http(ui, "webinterface")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            errors: list[str] = []
            ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="nl-BE")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))

            def on_console(m) -> None:
                if "Content Security Policy" not in m.text:
                    return
                # Backlog 81: nieuwere Chromium (158+) meldt dit al bij het *parsen* van een
                # on*-attribuut in een inert document (DOMParser, <template>, createHTMLDocument),
                # ook zonder DOMPurify; er draait niets (CSP blokkeert, DOMPurify haalt het weg).
                # Enkel tijdens de leesbare versie, en daar controleren we dat er niets uitvoert.
                if phase["readable"] and m.text.startswith("Executing inline event handler violates"):
                    ignored.append(m.text)
                    return
                errors.append(m.text)

            phase = {"readable": False}
            ignored: list[str] = []
            page.on("console", on_console)
            answers: list[str] = []  # antwoorden voor prompt(), anders gewoon OK
            page.on("dialog", lambda d: d.accept(answers.pop(0)) if answers else d.accept())

            step("Inloggen en de lege pagina Links openen")
            fake.next_claims = {
                "sub": "jonas",
                "email": "jonas@example.com",
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins"],
            }
            page.goto(f"{ui}/auth/login?next=/links")
            expect(page.get_by_role("heading", name="Alle links")).to_be_visible()
            expect(page.get_by_text("Nog geen links")).to_be_visible()

            step("Linkwarden-database importeren met de CLI (met archieven)")
            r = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "app.cli",
                    "import-linkwarden",
                    "--dsn",
                    plain + "?options=-csearch_path%3Dlw_test",
                    "--from",
                    "jonas",
                    "--to",
                    "jonas",
                    "--files",
                    str(files),
                ],
                cwd=BACKEND,
                env=env,
                capture_output=True,
                text=True,
            )
            print(r.stdout, r.stderr)
            assert r.returncode == 0 and "2 links aangemaakt" in r.stdout and "4 archieven" in r.stdout

            step("Linkwarden-export importeren via de webinterface")
            page.get_by_role("button", name="Importeren").click()
            dialog = page.locator("dialog[open]")
            export = files / "linkwarden-export.json"
            export.write_text(json.dumps(LINKWARDEN_EXPORT))
            dialog.locator("input[type=file]").set_input_files(str(export))
            dialog.get_by_role("button", name="Importeren").click()
            expect(dialog.locator(".good-box")).to_contain_text("1 collectie en 2 links aangemaakt")
            shot(page, "01-import", dialog)
            dialog.get_by_role("button", name="Sluiten").click()

            step("Collectieboom en filters")
            side = page.locator(".notes-side")
            # "Homelab" bestond al door de database-import en wordt hergebruikt.
            expect(side.locator(".link-col")).to_have_count(3)
            expect(side.locator(".link-col.depth-1", has_text="Docker")).to_be_visible()
            expect(side.locator(".link-col.depth-1", has_text="Backups")).to_be_visible()
            expect(page.locator(".link-row")).to_have_count(4)
            shot(page, "02-alle-links")

            side.locator(".link-col", has_text="Docker").click()
            expect(page.get_by_role("heading", name="Docker")).to_be_visible()
            expect(page.locator(".link-row")).to_have_count(1)
            row = page.locator(".link-row", has_text="Portainer")
            expect(row.locator(".chip-archive")).to_have_count(4)

            step("Zoeken in de gearchiveerde tekst en filteren op tag")
            side.get_by_text("Alle links").click()
            side.get_by_placeholder("Zoeken in links").fill("container browser")
            expect(page.locator(".link-row")).to_have_count(1)
            expect(page.locator(".link-row")).to_contain_text("Portainer")
            # Backlog 206: het stukje tekst van de pagina, met de gezochte woorden aangeduid.
            snippet = page.locator(".link-row .link-snippet")
            expect(snippet).to_contain_text("Container beheer in de browser")
            expect(snippet.locator("mark")).to_have_text(["Container", "browser"])
            a11y_check(page, "Links > zoeken in de tekst")
            shot(page, "02b-zoeken-in-tekst")
            side.get_by_placeholder("Zoeken in links").fill("contain")  # het begin van een woord volstaat
            expect(snippet.locator("mark")).to_have_text(["Container"])
            side.get_by_placeholder("Zoeken in links").fill("")
            side.get_by_role("button", name="#virtualisatie").click()
            expect(page.locator(".link-row")).to_have_count(2)
            page.get_by_role("button", name="wissen").click()
            side.get_by_text("Vastgepind").click()
            expect(page.locator(".link-row")).to_have_count(2)  # Portainer (database) en Restic (export)

            step("Leesbare versie: gesaneerd, zonder scripts of externe afbeeldingen")
            side.get_by_text("Alle links").click()
            row = page.locator(".link-row", has_text="Portainer")
            phase["readable"] = True
            seen: list[str] = []
            page.on("dialog", lambda d: seen.append(d.message))
            row.get_by_role("button", name="Leesbaar").click()
            reader = page.locator("dialog[open] .link-readable")
            expect(reader.get_by_role("heading", name="Containers beheren")).to_be_visible()
            assert reader.locator("script, [onclick]").count() == 0
            reader.get_by_text("Klik").click()  # de weggehaalde onclick mag niets doen
            page.wait_for_timeout(300)
            assert page.evaluate("window.hacked") is None and not seen, seen
            phase["readable"] = False
            shot(page, "03-leesbaar", page.locator("dialog[open]"))
            page.locator("dialog[open]").get_by_role("button", name="Sluiten").click()

            step("Screenshot uit het Linkwarden-archief")
            row.get_by_role("button", name="Screenshot").click()
            img = page.locator("dialog[open] img.link-shot")
            expect(img).to_be_visible()
            expect(img).to_have_js_property("naturalWidth", 640)
            page.locator("dialog[open]").get_by_role("button", name="Sluiten").click()

            step("Gearchiveerde pagina wordt in een sandbox geserveerd")
            href = row.get_by_role("link", name="Pagina").get_attribute("href")
            cookies = {c["name"]: c["value"] for c in ctx.cookies()}
            r2 = httpx.get(f"{ui}{href}", cookies=cookies)
            assert r2.status_code == 200 and r2.headers["content-security-policy"].startswith("sandbox;")

            step("Link toevoegen in een nieuwe subcollectie, met tags")
            page.get_by_role("button", name="Collectie", exact=True).click()
            dialog = page.locator("dialog[open]")
            dialog.get_by_label("Naam").fill("Monitoring")
            dialog.get_by_label("In collectie").select_option(label="Homelab")
            dialog.get_by_role("button", name="Aanmaken").click()
            expect(side.locator(".link-col.depth-1", has_text="Monitoring")).to_be_visible()
            side.locator(".link-col", has_text="Monitoring").click()
            page.get_by_role("button", name="Link toevoegen").click()
            dialog = page.locator("dialog[open]")
            dialog.get_by_label("URL").fill("grafana.com/docs")
            dialog.get_by_label("Titel").fill("Grafana documentatie")
            dialog.get_by_label("Tags").fill("monitoring, docs")
            shot(page, "04-link-toevoegen", dialog)
            dialog.get_by_role("button", name="Toevoegen").click()
            row = page.locator(".link-row", has_text="Grafana documentatie")
            expect(row).to_be_visible()
            expect(row.get_by_role("link", name="Grafana documentatie")).to_have_attribute(
                "href", "https://grafana.com/docs"
            )
            expect(row.get_by_role("button", name="#monitoring")).to_be_visible()

            step("Vastpinnen en bewerken")
            row.get_by_role("button", name="Vastpinnen").click()
            expect(row.get_by_role("button", name="Losmaken")).to_be_visible()
            row.get_by_role("button", name="Bewerken").click()
            dialog = page.locator("dialog[open]")
            dialog.get_by_label("Beschrijving").fill("Dashboards en alerts")
            dialog.get_by_role("button", name="Bewaren").click()
            expect(row).to_contain_text("Dashboards en alerts")
            side.get_by_text("Alle links").click()
            expect(page.locator(".link-row")).to_have_count(5)
            shot(page, "05-overzicht")

            step("Tags beheren: hernoemen voegt samen")
            side.get_by_role("button", name="beheren").click()
            dialog = page.locator("dialog[open]")
            answers.append("backup")
            dialog.locator("li", has_text="#docs").get_by_role("button", name="Hernoemen").click()
            expect(dialog.locator("li", has_text="#backup")).to_contain_text("2 links")
            dialog.get_by_role("button", name="Sluiten").click()

            step("Ctrl+O: link openen op titel, adres of tag, recent bovenaan (backlog 170)")
            # Het nieuwe tabblad gaat niet echt naar buiten.
            ctx.route(re.compile(r"^https://grafana\.com/"), lambda r: r.fulfill(status=200, body="docs", content_type="text/html"))
            side.get_by_placeholder("Zoeken in links").click()
            page.keyboard.press("Control+o")  # ook vanuit het zoekveld
            box = page.get_by_role("combobox", name="Link zoeken op titel, adres of tag")
            expect(box).to_be_focused()
            options = page.get_by_role("listbox", name="Links", exact=True).get_by_role("option")
            expect(options).to_have_count(5)
            box.fill("#backup")  # enkel tags (docs werd hierboven backup)
            expect(options).to_have_count(2)
            box.fill("grafana.com")  # adres
            expect(options).to_have_count(1)
            expect(options.first).to_contain_text("Grafana documentatie")
            expect(options.first).to_contain_text("grafana.com · Monitoring · #backup #monitoring")
            shot(page, "06-snelkiezer", page.locator("dialog[open]"))
            with ctx.expect_page() as opened:
                page.keyboard.press("Enter")
            tab = opened.value
            tab.wait_for_load_state()
            assert tab.url == "https://grafana.com/docs", tab.url
            tab.close()
            expect(box).to_be_hidden()
            page.keyboard.press("Control+o")
            expect(options.first).to_contain_text("Grafana documentatie")  # recent bovenaan
            expect(options.first).to_contain_text("recent geopend")
            page.keyboard.press("Escape")
            expect(box).to_be_hidden()
            assert "Grafana" not in page.evaluate("localStorage.getItem('vaultx.links.recent')")  # enkel id's

            step("RSS-feeds (plugin links-rss): een site volgen, de feed gevonden, links met #rss")
            blog = ThreadingHTTPServer(("127.0.0.1", 0), _Blog)
            threading.Thread(target=blog.serve_forever, daemon=True).start()
            csrf = {"X-VaultX-CSRF": "1"}
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-rss": True}})
            assert r.ok, r.text()
            r = page.request.post(f"{ui}/api/v1/links/collections", headers=csrf, data={"name": "Nieuws"})
            assert r.ok, r.text()
            page.reload()
            side.get_by_role("button", name="RSS-feeds").click()
            feeds = page.locator("dialog[open]")
            blog_url = f"http://127.0.0.1:{blog.server_address[1]}/"
            feeds.get_by_label("Adres van de feed of de site").fill(blog_url)
            feeds.get_by_label("Collectie").select_option(label="Nieuws")
            feeds.get_by_role("button", name="Volgen").click()
            followed = "Je volgt nu Homelab-nieuws: 3 nieuwe links in Nieuws."
            expect(feeds.get_by_role("status")).to_have_text(followed)
            listed = feeds.get_by_role("list", name="Gevolgde feeds").get_by_role("listitem")
            expect(listed).to_have_count(1)
            expect(listed).to_contain_text("3 nieuwe links, 3 in totaal")
            expect(listed).to_contain_text("/feed.xml")  # het adres van de feed, niet van de site
            a11y_check(page, "Links > RSS-feeds")
            feeds.get_by_role("button", name="Nu ophalen (Homelab-nieuws)").click()
            expect(feeds.get_by_text("Deze feed is net opgehaald")).to_be_visible()
            shot(page, "07-rss-feeds", feeds)
            feeds.get_by_role("button", name="Sluiten").click()
            side.locator(".link-col", has_text="Nieuws").click()
            expect(page.locator(".link-row")).to_have_count(3)
            expect(page.locator(".link-row").first).to_contain_text("Proxmox 9 uit")  # nieuwste bovenaan
            side.get_by_placeholder("Zoeken in links").fill("ceph")  # tekst uit de feed
            expect(page.locator(".link-row")).to_have_count(1)
            side.get_by_placeholder("Zoeken in links").fill("")
            side.get_by_role("button", name="RSS-feeds").click()
            feeds.get_by_role("button", name="Niet meer volgen (Homelab-nieuws)").click()
            expect(feeds.get_by_text("Je volgt nog geen feeds.")).to_be_visible()
            feeds.get_by_role("button", name="Sluiten").click()
            expect(page.locator(".link-row")).to_have_count(3)  # de links blijven

            step("RSS-feeds als OPML (backlog 272): importeren met een map als subcollectie, exporteren")
            opml_file = Path(tempfile.mkdtemp()) / "feeds.opml"
            opml_file.write_text(
                '<?xml version="1.0" encoding="UTF-8"?><opml version="2.0"><head><title>Lezer</title></head>'
                f'<body><outline text="Tech"><outline type="rss" text="Homelab-nieuws" xmlUrl="{blog_url}feed.xml"/>'
                '<outline type="rss" text="Raar" xmlUrl="ftp://192.0.2.1/feed"/></outline></body></opml>'
            )
            side.get_by_role("button", name="RSS-feeds").click()
            feeds.get_by_label("OPML-bestand").set_input_files(str(opml_file))
            feeds.get_by_label("Importeren in").select_option(label="Nieuws")
            feeds.get_by_role("button", name="Importeren", exact=True).click()
            imported = feeds.get_by_role("status").filter(has_text="gevolgd in")
            expect(imported).to_contain_text("1 feed gevolgd in Nieuws (1 nieuwe collectie).")
            expect(feeds.get_by_role("list", name="Overgeslagen feeds")).to_have_text("Raar: geen http(s)-adres")
            listed = feeds.get_by_role("list", name="Gevolgde feeds").get_by_role("listitem")
            expect(listed).to_have_count(1)
            expect(listed).to_contain_text("Nog niet opgehaald: dat gebeurt binnen 5 minuten.")
            expect(listed).to_contain_text("Tech")
            a11y_check(page, "Links > RSS-feeds (OPML)")
            shot(page, "07b-rss-opml", feeds)
            expect(feeds.get_by_role("link", name="Mijn feeds exporteren (OPML)")).to_have_attribute(
                "href", "/api/v1/links/feeds/opml"
            )
            r = page.request.get(f"{ui}/api/v1/links/feeds/opml")
            assert r.ok and r.headers["content-type"].startswith("text/x-opml"), r.headers
            assert f'xmlUrl="{blog_url}feed.xml"' in r.text() and 'text="Nieuws / Tech"' in r.text(), r.text()
            feeds.get_by_role("button", name="Niet meer volgen (Homelab-nieuws)").click()
            expect(feeds.get_by_text("Je volgt nog geen feeds.")).to_be_visible()
            feeds.get_by_role("button", name="Sluiten").click()
            cols = page.request.get(f"{ui}/api/v1/links/collections").json()
            tech = next(c for c in cols if c["name"] == "Tech")
            r = page.request.delete(f"{ui}/api/v1/links/collections/{tech['id']}", headers=csrf)
            assert r.ok, r.text()

            step("Leesbare kopie (plugin links-archief): bewaren, lezen, zoeken en verwijderen")
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-archief": True}})
            assert r.ok, r.text()
            article = f"http://127.0.0.1:{blog.server_address[1]}/artikel.html"
            r = page.request.post(f"{ui}/api/v1/links", headers=csrf, data={"url": article})
            assert r.ok, r.text()
            page.reload()
            side.get_by_text("Alle links").click()
            row = page.locator(".link-row", has_text="127.0.0.1")
            row.get_by_role("button", name="Kopie bewaren").click()
            # De titel van de pagina wordt de naam van de link, en de kopie staat erbij.
            row = page.locator(".link-row", has_text="Restic in het homelab")
            expect(row.get_by_role("button", name="Leesbaar")).to_be_visible()
            shot(page, "08-kopie-bewaard", row)
            phase["readable"] = True
            row.get_by_role("button", name="Leesbaar").click()
            reader = page.locator("dialog[open]")
            expect(reader.get_by_role("heading", name="Opzetten")).to_be_visible()
            expect(reader.get_by_text("Bewaard op")).to_be_visible()
            assert reader.locator(".link-readable script, .link-readable img, .link-readable nav").count() == 0
            assert "Copyright" not in reader.locator(".link-readable").inner_text()
            assert page.evaluate("window.hacked") is None
            phase["readable"] = False
            a11y_check(page, "Links > leesbare kopie")
            shot(page, "09-kopie-lezen", reader)
            reader.get_by_role("button", name="Sluiten").click()
            side.get_by_placeholder("Zoeken in links").fill("deduplicatie")  # tekst uit de kopie
            expect(page.locator(".link-row")).to_have_count(1)
            expect(page.locator(".link-row .link-snippet mark")).to_have_text("deduplicatie")
            side.get_by_placeholder("Zoeken in links").fill("")

            side.get_by_role("button", name="Leesbare kopieën").click()
            settings = page.locator("dialog[open]")
            settings.get_by_label("Links die ik zelf toevoeg").check()
            expect(settings.get_by_role("status")).to_have_text("Bewaard.")
            a11y_check(page, "Links > Leesbare kopieën")
            shot(page, "10-kopie-instellingen", settings)
            settings.get_by_role("button", name="Sluiten").click()

            step("Markeringen (backlog 240, plugin links-markeringen): selecteren, kleur, notitie, zoeken")
            row.get_by_role("button", name="Leesbaar").click()
            expect(reader.get_by_role("heading", name="Markeringen", exact=True)).to_be_visible()
            expect(reader.get_by_text("Selecteer tekst in de kopie")).to_be_visible()
            # Dubbelklikken op een woord, zoals een mens: de browser selecteert het.
            box = page.evaluate(
                """() => {
                    const root = document.querySelector("dialog[open] .link-readable > div:last-child");
                    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
                    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
                        const i = n.data.indexOf("deduplicatie");
                        if (i < 0) continue;
                        const r = document.createRange();
                        r.setStart(n, i + 2);
                        r.setEnd(n, i + 4);
                        const rect = r.getBoundingClientRect();
                        return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
                    }
                    return null;
                }"""
            )
            assert box, "deduplicatie staat niet in de kopie"
            page.mouse.dblclick(box["x"], box["y"])
            bar = reader.get_by_role("group", name="Markeren")
            expect(bar).to_contain_text("“deduplicatie”")
            bar.get_by_label("Notitie bij de markering (niet verplicht)").fill("Scheelt ruimte")
            bar.get_by_role("button", name="Groen").click()
            status = reader.locator(".vx-hl-status")
            expect(status).to_have_text("Gemarkeerd in het groen.")
            expect(bar).to_be_hidden()
            expect(reader.locator("mark.vx-hl-groen")).to_have_text(["deduplicatie"])
            expect(reader.get_by_role("heading", name="Markeringen (1)")).to_be_visible()
            expect(reader.locator(".vx-hl-note")).to_have_text(["Scheelt ruimte"])

            # Over twee blokken heen (het eind van een alinea en de kop erna): een <mark> per stuk.
            page.evaluate(
                """([from, until]) => {
                    const root = document.querySelector("dialog[open] .link-readable > div:last-child");
                    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
                    const nodes = [];
                    for (let n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n);
                    const all = nodes.map((n) => n.data).join("");
                    const start = all.indexOf(from);
                    const end = all.indexOf(until, start) + until.length;
                    const at = (pos) => {
                        let seen = 0;
                        for (const n of nodes) {
                            if (pos <= seen + n.data.length) return [n, pos - seen];
                            seen += n.data.length;
                        }
                    };
                    const r = document.createRange();
                    r.setStart(...at(start));
                    r.setEnd(...at(end));
                    document.getSelection().removeAllRanges();
                    document.getSelection().addRange(r);
                }""",
                ["snapshotbeleid", "Opzetten"],
            )
            expect(bar).to_contain_text("snapshotbeleid en controles.")
            a11y_check(page, "Links > markeren")
            shot(page, "10b-markeren", reader)
            bar.get_by_role("button", name="Blauw").click()
            expect(status).to_have_text("Gemarkeerd in het blauw.")
            expect(reader.locator("mark.vx-hl-blauw")).to_have_text(["snapshotbeleid en controles.", "Opzetten"])
            expect(reader.get_by_role("heading", name="Markeringen (2)")).to_be_visible()

            # Een markering aanklikken in de kopie: bewerken, met de focus in de notitie.
            reader.locator("mark.vx-hl-groen").click()
            note = reader.get_by_label("Notitie", exact=True)
            expect(note).to_be_focused()
            a11y_check(page, "Links > markering bewerken")
            reader.get_by_role("radio", name="Roze").check()
            note.fill("Scheelt veel ruimte")
            reader.get_by_role("button", name="Bewaren", exact=True).click()
            expect(status).to_have_text("Markering bewaard.")
            expect(reader.locator("mark.vx-hl-roze")).to_have_text(["deduplicatie"])
            expect(reader.get_by_role("button", name="Bewerken: deduplicatie")).to_be_focused()
            reader.get_by_role("button", name="Sluiten").click()
            expect(row.get_by_role("button", name="Leesbaar · 2 markeringen")).to_be_visible()

            # Links > Markeringen: alle markeringen, zoeken in tekst en notitie, filteren op kleur.
            side.get_by_role("button", name="Markeringen").click()
            expect(page.get_by_role("heading", level=1, name="Markeringen")).to_be_visible()
            found = page.get_by_role("list", name="Markeringen")
            expect(found.get_by_role("listitem")).to_have_count(2)
            side.get_by_placeholder("Zoeken in markeringen").fill("veel ruimte")  # in de notitie
            expect(found.get_by_role("listitem")).to_have_count(1)
            expect(found).to_contain_text("deduplicatie")
            side.get_by_placeholder("Zoeken in markeringen").fill("")
            page.get_by_label("Kleur", exact=True).select_option("blauw")
            expect(found.get_by_role("listitem")).to_have_count(1)
            expect(found).to_contain_text("Opzetten")
            a11y_check(page, "Links > Markeringen")
            shot(page, "10c-markeringen")
            # Openen: de kopie gaat open op die markering.
            found.get_by_role("button", name="Restic in het homelab").click()
            expect(reader.locator("mark.vx-hl-blauw").first).to_be_focused()
            reader.get_by_role("button", name=re.compile(r"^Weghalen: snapshotbeleid")).click()
            expect(status).to_have_text("Markering weggehaald.")
            expect(reader.get_by_role("heading", name="Markeringen (1)")).to_be_focused()
            expect(reader.locator("mark.vx-hl-blauw")).to_have_count(0)
            reader.get_by_role("button", name="Ongedaan maken").click()
            expect(status).to_have_text("Markering teruggezet.")
            expect(reader.locator("mark.vx-hl-blauw")).to_have_count(2)
            reader.get_by_role("button", name="Sluiten").click()
            page.get_by_label("Kleur", exact=True).select_option("")
            side.get_by_text("Alle links").click()

            # Backlog 244: de zoekbalk van Links vindt de link ook via (de notitie van) een markering, en
            # een klik op de markering opent de kopie daar.
            side.get_by_placeholder("Zoeken in links").fill("ruimte")
            hit = page.locator(".link-row .link-hl-match")
            expect(hit).to_have_text("Notitie bij een markering: Scheelt veel ruimte")
            expect(hit.locator("mark.vx-hl-roze")).to_have_text("ruimte")
            a11y_check(page, "Links > zoeken vindt een markering")
            shot(page, "10d-zoeken-markering")
            hit.get_by_role("button", name="Scheelt veel ruimte").click()
            expect(reader.locator("mark.vx-hl-roze").first).to_be_focused()
            reader.get_by_role("button", name="Sluiten").click()
            side.get_by_placeholder("Zoeken in links").fill("")

            row.get_by_role("button", name="Leesbaar").click()
            reader.get_by_role("button", name="Kopie verwijderen").click()  # bevestigen gebeurt vanzelf
            expect(reader).to_be_hidden()
            expect(row.get_by_role("button", name="Kopie bewaren")).to_be_visible()
            # De tekst van de pagina is weg, de markering vindt de link nog; zonder kopie niets om te openen.
            side.get_by_placeholder("Zoeken in links").fill("deduplicatie")
            expect(page.locator(".link-row")).to_have_count(1)
            expect(hit).to_have_text("Markering: deduplicatie")
            expect(hit.get_by_role("button")).to_have_count(0)
            side.get_by_placeholder("Zoeken in links").fill("")
            # De markeringen blijven, ook zonder kopie: in de lijst, met de link zelf.
            side.get_by_role("button", name="Markeringen").click()
            expect(page.get_by_text("geen leesbare kopie meer")).to_have_count(2)
            expect(found.get_by_role("link", name="Restic in het homelab")).to_have_count(2)
            side.get_by_text("Alle links").click()

            step("Selecteren (backlog 210): drie links tegelijk taggen, vastpinnen, verplaatsen en verwijderen")
            side.locator(".link-col", has_text="Nieuws").click()
            rows = page.locator(".link-row")
            expect(rows).to_have_count(3)
            page.get_by_role("button", name="Selecteren").click()
            bar = page.get_by_role("region", name="Bulkacties")
            picks = rows.locator(".link-pick")
            picks.nth(0).check()
            picks.nth(2).click(modifiers=["Shift"])  # Shift-klik: de hele reeks
            expect(bar.get_by_role("status")).to_have_text("3 geselecteerd")
            bar.get_by_label("Tags voor de selectie").fill("gelezen, #lezen")
            bar.get_by_role("button", name="Tag toevoegen").press("Enter")  # met het toetsenbord
            expect(bar.get_by_role("status")).to_have_text("Tag toegevoegd bij 3 links.")
            # De selectie is leeg en elke knop uit: de focus staat op "Alles selecteren", niet op <body>
            # (backlog 230).
            expect(bar.get_by_label("Alles selecteren")).to_be_focused()
            expect(rows.get_by_role("button", name="#gelezen")).to_have_count(3)
            picks.nth(0).check()
            expect(bar.get_by_role("status")).to_have_text("1 geselecteerd")
            bar.get_by_role("button", name="Vastpinnen").click()
            expect(bar.get_by_role("status")).to_have_text("1 link vastgepind.")
            bar.get_by_label("Alles selecteren").check()
            bar.get_by_role("button", name="Vastpinnen").click()
            expect(bar.get_by_role("status")).to_have_text("2 links vastgepind.")  # de eerste stond al vast
            bar.get_by_label("Alles selecteren").check()
            bar.get_by_label("Tags voor de selectie").fill("lezen")
            bar.get_by_role("button", name="Tag weghalen").click()
            expect(bar.get_by_role("status")).to_have_text("Tag weggehaald bij 3 links.")
            expect(rows.get_by_role("button", name="#lezen")).to_have_count(0)
            bar.get_by_label("Alles selecteren").check()
            bar.get_by_label("Naar collectie").select_option(label="Homelab")
            a11y_check(page, "Links > selecteren")
            shot(page, "11-selecteren")
            bar.get_by_role("button", name="Verplaatsen").click()
            expect(bar.get_by_role("status")).to_have_text("3 links verplaatst.")
            expect(page.get_by_text("Geen links gevonden.")).to_be_visible()  # Nieuws is leeg
            side.get_by_text("Alle links").click()
            side.locator(".chip", has_text="#gelezen").click()
            expect(rows).to_have_count(3)
            expect(rows.get_by_role("button", name="Homelab")).to_have_count(3)
            bar.get_by_label("Alles selecteren").check()
            delete = bar.get_by_role("button", name="Verwijderen")
            delete.click()
            bar.get_by_role("button", name="Zeker? 3 links verwijderen").click()
            expect(bar.get_by_role("status")).to_have_text("3 links verwijderd.")
            expect(page.get_by_text("Geen links gevonden.")).to_be_visible()
            page.get_by_role("button", name="Selecteren").click()
            expect(bar).to_be_hidden()

            step("Kapotte links (plugin links-controle): nakijken, de lijst Kapot en een nieuw adres")
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-controle": True}})
            assert r.ok, r.text()
            gone = f"http://127.0.0.1:{blog.server_address[1]}/weg.html"
            r = page.request.post(f"{ui}/api/v1/links", headers=csrf, data={"url": gone, "name": "Verdwenen pagina"})
            assert r.ok, r.text()
            gone_id = r.json()["id"]
            # De wekelijkse ronde draait op de achtergrond; hier meteen (een beheerder mag het LAN).
            r = page.request.post(f"{ui}/api/v1/links/controle/{gone_id}", headers=csrf, data={})
            assert r.ok and r.json()["check_status"] == "kapot", r.text()
            page.reload()
            # De ronde op de achtergrond kan intussen ook andere links nakijken (*.example bestaat niet):
            # enkel naar deze link kijken, niet naar de aantallen.
            broken = side.get_by_role("button", name="Kapot")
            expect(broken.locator(".count")).to_have_text(re.compile(r"^[1-9]\d*$"))
            broken.click()
            expect(page.get_by_role("heading", name="Kapot", exact=True)).to_be_visible()
            expect(page.get_by_text(re.compile(r"\d+ van \d+ links nagekeken"))).to_be_visible()
            row = rows.filter(has_text="Verdwenen pagina")
            expect(row.locator(".chip-warn")).to_contain_text("Kapot: HTTP 404, sinds")
            a11y_check(page, "Links > Kapot")
            shot(page, "12-kapot")
            recheck = row.get_by_role("button", name="Opnieuw nakijken")
            recheck.press("Enter")  # net nagekeken: even wachten
            expect(row.get_by_role("alert")).to_contain_text("net nagekeken")
            expect(recheck).to_be_focused()  # tijdens het verzoek uit, daarna terug (backlog 230)
            # Een nieuw adres: niet meer kapot, de volgende ronde kijkt het na.
            r = page.request.patch(f"{ui}/api/v1/links/{gone_id}", headers=csrf, data={"url": article})
            assert r.ok and r.json()["check_status"] is None, r.text()
            page.reload()
            expect(page.get_by_role("heading", name="Kapot", exact=True)).to_be_visible()
            expect(page.locator(".links-main").locator(".empty, .link-list")).to_have_count(1)  # geladen
            expect(rows.filter(has_text="Verdwenen pagina")).to_have_count(0)
            blog.shutdown()

            step("Een collectie delen (plugin links-delen): geheime link, pagina zonder login, intrekken")
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-delen": True}})
            assert r.ok, r.text()
            r = page.request.post(f"{ui}/api/v1/links/collections", headers=csrf, data={"name": "Leeslijst"})
            assert r.ok, r.text()
            shared_id = r.json()["id"]
            r = page.request.post(
                f"{ui}/api/v1/links/collections", headers=csrf, data={"name": "Later", "parent_id": shared_id}
            )
            assert r.ok, r.text()
            later_id = r.json()["id"]
            for body in (
                {
                    "url": "https://restic.example.org/docs",
                    "name": "Restic-handleiding",
                    "description": "Back-ups met deduplicatie",
                    "tags": ["backup"],
                    "collection_id": shared_id,
                },
                {"url": "https://later.example.org/", "name": "Om later te lezen", "collection_id": later_id},
            ):
                r = page.request.post(f"{ui}/api/v1/links", headers=csrf, data=body)
                assert r.ok, r.text()
            page.reload()
            side.locator(".link-col", has_text="Leeslijst").click()
            expect(page.get_by_role("heading", name="Leeslijst")).to_be_visible()
            page.get_by_role("button", name="Delen", exact=True).click()
            dialog = page.locator("dialog[open]")
            expect(dialog.get_by_role("heading", name="Collecties delen")).to_be_visible()
            expect(dialog.locator("select").first).to_have_value(shared_id)  # de open collectie
            dialog.get_by_label("Ook de subcollecties").check()
            dialog.get_by_label("Voor wie?").fill("Voor An")
            dialog.get_by_label("Geldig").select_option(label="7 dagen")
            dialog.get_by_role("button", name="Geheime link maken").press("Enter")
            secret = dialog.get_by_label("Geheime link")
            expect(secret).to_have_value(re.compile(rf"^{re.escape(ui)}/gedeeld#[A-Za-z0-9_-]{{43}}$"))
            # Meteen in het veld en geselecteerd: Ctrl+C kopieert de link (backlog 230).
            expect(secret).to_be_focused()
            assert secret.evaluate("el => el.selectionStart === 0 && el.selectionEnd === el.value.length")
            shared_url = secret.input_value()
            expect(dialog.get_by_text("Deze link zie je maar één keer")).to_be_visible()
            shares = dialog.get_by_role("list", name="Deellinks")
            expect(shares).to_contain_text("Leeslijst (met subcollecties)")
            expect(shares).to_contain_text("Voor An")
            expect(shares).to_contain_text("nog niet geopend")
            a11y_check(page, "Links > Collecties delen")
            shot(page, "13-delen", dialog)
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()

            # Iemand zonder account (een eigen context: geen cookies van VaultX).
            anon = browser.new_context(viewport={"width": 1000, "height": 800}, locale="nl-BE")
            pub = anon.new_page()
            pub.on("pageerror", lambda e: errors.append(f"gedeeld: {e}"))
            pub.goto(shared_url)
            expect(pub.get_by_role("heading", level=1, name="Leeslijst")).to_be_visible()
            expect(pub.get_by_text("2 links · gedeeld via VaultX")).to_be_visible()
            restic = pub.get_by_role("link", name="Restic-handleiding")
            expect(restic).to_have_attribute("href", "https://restic.example.org/docs")
            expect(restic).to_have_attribute("rel", "noopener noreferrer")
            expect(pub.get_by_text("Back-ups met deduplicatie")).to_be_visible()
            expect(pub.get_by_text("#backup")).to_be_visible()
            expect(pub.get_by_role("heading", level=2, name="Later")).to_be_visible()
            expect(pub.get_by_role("link", name="Om later te lezen")).to_be_visible()
            expect(pub.get_by_text("Voor An")).to_have_count(0)  # het label is enkel voor de eigenaar
            assert "noindex" in (pub.locator('meta[name="robots"]').get_attribute("content") or "")
            pub.get_by_label("Zoeken in deze collectie").fill("dedup")
            expect(pub.locator(".link-row")).to_have_count(1)
            expect(pub.get_by_text("1 link gevonden")).to_be_visible()
            a11y_check(pub, "Gedeelde collectie")
            shot(pub, "14-gedeeld")
            token = shared_url.split("#", 1)[1]
            r = pub.request.post(f"{ui}/api/v1/gedeeld", data={"token": token})
            assert r.ok and "noindex" in r.headers["x-robots-tag"], r.headers

            # De eigenaar ziet hoe vaak hij geopend werd en trekt hem in (de bevestiging zegt OK).
            side.get_by_role("button", name="Gedeelde links").click()
            shares = page.locator("dialog[open]").get_by_role("list", name="Deellinks")
            expect(shares).to_contain_text("2 keer geopend")
            shares.get_by_role("button", name="Intrekken: Leeslijst (Voor An)").press("Enter")
            expect(page.locator("dialog[open]").get_by_text("ingetrokken: wie hem heeft, ziet niets meer")).to_be_visible()
            expect(page.locator("dialog[open]").get_by_text("Je deelt nog geen collecties.")).to_be_visible()
            # De rij is weg: de focus staat op de kop van de dialoog, niet op <body> (backlog 230).
            sharing = page.get_by_role("dialog", name="Collecties delen")
            expect(sharing.get_by_role("heading", name="Collecties delen")).to_be_focused()
            page.keyboard.press("Escape")
            pub.reload()
            expect(pub.get_by_role("alert")).to_contain_text("Deze link bestaat niet (meer)")
            pub.goto(f"{ui}/gedeeld")
            expect(pub.get_by_role("alert")).to_contain_text("Deze link is onvolledig")
            anon.close()

            step("Dubbels (backlog 248, plugin links-dubbels): dezelfde pagina drie keer, samenvoegen")
            for url, tag in (
                ("https://www.example.com/dubbel/?utm_source=nieuwsbrief", "eerste"),
                ("http://example.com/dubbel", "tweede"),
                ("https://example.com/dubbel#reacties", "derde"),
            ):
                r = page.request.post(
                    f"{ui}/api/v1/links", headers=csrf, data={"url": url, "name": "Dubbel artikel", "tags": [tag]}
                )
                assert r.ok, r.text()
            side.get_by_role("button", name="Dubbels").click()
            expect(page.get_by_role("heading", name="Dubbels")).to_be_visible()
            group = page.get_by_role("region", name="Dubbels van example.com/dubbel")
            radios = group.get_by_role("radio")
            expect(radios).to_have_count(3)
            expect(radios.nth(0)).to_be_checked()  # het voorstel: de oudste
            radios.nth(1).check()  # houd die met http://
            a11y_check(page, "Links > Dubbels")
            shot(page, "15-dubbels", group)
            group.get_by_role("button", name="Samenvoegen").click()
            group.get_by_role("button", name="Zeker? 2 links gaan weg").press("Enter")
            status = page.locator(".link-dupes > [role=status]")
            expect(status).to_have_text("Samengevoegd: 2 links weg, 2 tags erbij.")
            expect(status).to_be_focused()  # de groep is weg: de focus staat op de melding, niet op <body>
            expect(group).to_be_hidden()
            side.get_by_text("Alle links").click()
            row = page.locator(".link-row", has_text="Dubbel artikel")
            expect(row).to_have_count(1)
            expect(row.get_by_role("link", name="Dubbel artikel")).to_have_attribute("href", "http://example.com/dubbel")
            for tag in ("#eerste", "#tweede", "#derde"):
                expect(row.get_by_role("button", name=tag)).to_be_visible()

            step("Installeren als app en Delen > VaultX (backlog 249, plugin app-installeren)")
            expect(page.locator('link[rel="manifest"]')).to_have_attribute("href", "/manifest.webmanifest")
            expect(page.locator('link[rel="apple-touch-icon"]')).to_have_attribute("href", "/app-180.png")
            r = page.request.get(f"{ui}/manifest.webmanifest")
            assert r.ok, r.status
            manifest = r.json()
            assert manifest["share_target"]["action"] == "/links/delen", manifest
            for icon in manifest["icons"]:
                r = page.request.get(f"{ui}{icon['src']}")
                assert r.ok and r.headers["content-type"] == "image/png", (icon, r.status, r.headers)
            # Chromium zelf: het manifest zonder fouten en VaultX te installeren (geen service worker nodig).
            cdp = ctx.new_cdp_session(page)
            parsed = cdp.send("Page.getAppManifest")
            assert parsed["url"].endswith("/manifest.webmanifest") and not parsed["errors"], parsed
            install = cdp.send("Page.getInstallabilityErrors")["installabilityErrors"]
            print("   installeerbaar:", install or "ja")
            assert not [e for e in install if e["errorId"] != "in-incognito"], install
            cdp.detach()
            # Android deelt het adres in text, met tekst errond; de titel van de pagina in title.
            page.goto(
                f"{ui}/links/delen?title=Gedeeld+vanaf+gsm&text=Bekijk+dit%3A+https%3A%2F%2Fdocs.example.com%2Fgedeeld."
            )
            dialog = page.get_by_role("dialog", name="Link toevoegen")
            expect(dialog).to_be_visible()
            expect(page).to_have_url(f"{ui}/links")
            expect(dialog.get_by_label("URL")).to_have_value("https://docs.example.com/gedeeld")
            expect(dialog.get_by_label("Titel")).to_have_value("Gedeeld vanaf gsm")
            expect(dialog.get_by_label("Beschrijving")).to_have_value("Bekijk dit")
            expect(dialog.get_by_label("URL")).not_to_be_focused()  # geen toetsenbord dat alles bedekt
            a11y_check(page, "Links > Delen > Link toevoegen")
            shot(page, "16-delen", dialog)
            dialog.get_by_role("button", name="Toevoegen").click()
            expect(dialog).to_be_hidden()
            row = page.locator(".link-row", has_text="Gedeeld vanaf gsm")
            expect(row).to_have_count(1)
            expect(row.get_by_role("link", name="Gedeeld vanaf gsm")).to_have_attribute(
                "href", "https://docs.example.com/gedeeld"
            )
            page.reload()
            expect(page.get_by_role("heading", name="Alle links")).to_be_visible()
            expect(page.locator(".link-row", has_text="Gedeeld vanaf gsm")).to_have_count(1)
            expect(page.get_by_role("dialog", name="Link toevoegen")).to_be_hidden()  # herladen opent niets
            # Iets zonder adres gedeeld, op het scherm van een gsm: het venster zegt het, het adres blijft leeg.
            page.set_viewport_size({"width": 412, "height": 915})
            page.goto(f"{ui}/links/delen?text=Boodschappenlijst")
            dialog = page.get_by_role("dialog", name="Link toevoegen")
            expect(dialog.get_by_text("Geen webadres gevonden in wat je deelde.")).to_be_visible()
            expect(dialog.get_by_label("URL")).to_have_value("")
            expect(dialog.get_by_label("Titel")).to_have_value("Boodschappenlijst")
            expect(dialog.get_by_role("button", name="Toevoegen")).to_be_in_viewport()
            shot(page, "16b-delen-gsm")
            dialog.get_by_role("button", name="Sluiten").click()
            expect(dialog).to_be_hidden()
            page.set_viewport_size({"width": 1400, "height": 900})
            # Daarna is Link toevoegen weer leeg.
            side.get_by_role("button", name="Link toevoegen").click()
            dialog = page.get_by_role("dialog", name="Link toevoegen")
            expect(dialog.get_by_label("Titel")).to_have_value("")
            expect(dialog.get_by_text("Geen webadres gevonden in wat je deelde.")).to_have_count(0)
            dialog.get_by_role("button", name="Sluiten").click()
            # Plugin uit: de browser ziet geen manifest meer.
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"app-installeren": False}})
            assert r.ok, r.text()
            page.reload()
            expect(page.get_by_role("heading", name="Alle links")).to_be_visible()
            expect(page.locator('link[rel="manifest"]')).to_have_count(0)
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"app-installeren": None}})
            assert r.ok, r.text()

            step("Kaartweergave (backlog 252, plugin links-kaarten): voorbeeldafbeeldingen")
            # De afbeelding van het artikel (og:image) kwam mee met de leesbare kopie; Portainer heeft enkel
            # een screenshot uit de Linkwarden-import.
            assert "/kaart.png" in _Blog.requested, _Blog.requested
            layout = page.get_by_role("group", name="Weergave")
            expect(layout.get_by_role("button", name="Lijst")).to_have_attribute("aria-pressed", "true")
            expect(page.locator(".link-list.link-cards")).to_have_count(0)
            layout.get_by_role("button", name="Kaarten").click()
            expect(layout.get_by_role("button", name="Kaarten")).to_have_attribute("aria-pressed", "true")
            expect(page.locator(".link-list.link-cards")).to_be_visible()
            article_card = page.locator(".link-row", has_text="127.0.0.1").filter(has_text="Restic in het homelab")
            portainer_card = page.locator(".link-row", has_text="Portainer").first
            for card, kind in ((article_card, "preview"), (portainer_card, "screenshot")):
                thumb = card.locator("img.link-thumb")
                expect(thumb).to_have_attribute("src", re.compile(rf"/archives/{kind}"))
                thumb.scroll_into_view_if_needed()
                page.wait_for_function("img => img.complete && img.naturalWidth > 0", arg=thumb.element_handle())
            # Zonder afbeelding: het pictogram van de site op een vlak.
            shared_card = page.locator(".link-row", has_text="Gedeeld vanaf gsm")
            expect(shared_card.locator(".link-thumb-empty")).to_have_count(1)
            expect(shared_card.get_by_role("button", name="Bewerken")).to_be_visible()  # dezelfde acties
            a11y_check(page, "Links > Kaarten")
            page.evaluate("window.scrollTo(0, 0)")
            shot(page, "17-kaarten")
            page.reload()  # de keuze blijft in deze browser
            expect(page.locator(".link-list.link-cards")).to_be_visible()
            layout.get_by_role("button", name="Lijst").click()
            expect(page.locator(".link-list.link-cards")).to_have_count(0)
            expect(page.locator(".link-row .link-icon").first).to_be_attached()
            # Plugin uit: enkel de lijst, zonder keuze.
            layout.get_by_role("button", name="Kaarten").click()
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-kaarten": False}})
            assert r.ok, r.text()
            page.reload()
            expect(page.get_by_role("heading", name="Alle links")).to_be_visible()
            expect(page.locator(".link-row").first).to_be_visible()
            expect(layout).to_have_count(0)
            expect(page.locator(".link-list.link-cards")).to_have_count(0)
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-kaarten": None}})
            assert r.ok, r.text()

            step("Bestanden (backlog 253, plugin links-bestanden): een pdf in stukken opladen, een afbeelding slepen")
            page.reload()
            expect(page.get_by_role("heading", name="Alle links")).to_be_visible()
            layout = page.get_by_role("group", name="Weergave")
            layout.get_by_role("button", name="Lijst").click()  # de vorige stap liet Kaarten staan
            uploads: list[str] = []
            page.on(
                "request",
                lambda r: uploads.append(f"{r.method} {r.url}") if "/links/bestanden/" in r.url else None,
            )
            page.get_by_role("button", name="Link toevoegen").click()
            dialog = page.get_by_role("dialog", name="Link toevoegen")
            kind = dialog.get_by_role("group", name="Wat wil je bewaren?")
            expect(kind.get_by_role("button", name="Adres")).to_have_attribute("aria-pressed", "true")
            kind.get_by_role("button", name="Bestand").click()
            expect(kind.get_by_role("button", name="Bestand")).to_have_attribute("aria-pressed", "true")
            pdf = b"%PDF-1.7\n" + os.urandom(1_700_000) + b"\n%%EOF\n"  # drie stukken van hoogstens 768 KB
            dialog.get_by_label("Bestand (pdf of afbeelding, tot 100 MB)").set_input_files(
                files=[{"name": "Factuur 2025.pdf", "mimeType": "application/pdf", "buffer": pdf}]
            )
            expect(dialog.get_by_label("Titel")).to_have_value("Factuur 2025")
            dialog.get_by_label("Tags (komma's ertussen)").fill("papieren")
            a11y_check(page, "Link toevoegen > Bestand")
            shot(page, "18-bestand-opladen", dialog)
            dialog.get_by_role("button", name="Opladen").click()
            expect(dialog).to_have_count(0)
            puts = [u for u in uploads if u.startswith("PUT ")]
            assert [u.rsplit("/", 1)[1] for u in puts] == ["0", "1", "2"], uploads
            factuur = page.locator(".link-row", has_text="Factuur 2025")
            expect(factuur).to_contain_text("PDF · 1.6 MB")
            expect(factuur).to_contain_text("#papieren")
            expect(factuur.locator(".link-file")).to_have_text("📄")
            href = factuur.get_by_role("link", name="Factuur 2025").get_attribute("href")
            assert href and re.search(r"/api/v1/links/[0-9a-f-]+/archives/pdf", href), href
            r = page.request.get(f"{ui}{href}")
            assert r.ok and r.headers["content-type"] == "application/pdf" and r.body() == pdf
            with page.expect_download() as download:
                factuur.get_by_role("link", name="Downloaden").click()
            assert download.value.suggested_filename == "Factuur 2025.pdf", download.value.suggested_filename
            # Bewerken: het adres is niet verplicht voor een bestand.
            factuur.get_by_role("button", name="Bewerken").click()
            edit = page.get_by_role("dialog", name="Link bewerken")
            address = edit.get_by_label("Adres (optioneel; leeg = enkel het bestand)")
            expect(address).to_have_value("")
            expect(edit.get_by_role("group", name="Wat wil je bewaren?")).to_have_count(0)
            edit.get_by_label("Beschrijving").fill("Van de garage")
            edit.get_by_role("button", name="Bewaren").click()
            expect(edit).to_have_count(0)
            expect(factuur).to_contain_text("Van de garage")

            # Een afbeelding op Links slepen opent Link toevoegen > Bestand met dat bestand.
            photo = png(320, 200, (234, 88, 12))
            dropped = page.evaluate_handle(
                """bytes => {
                    const dt = new DataTransfer();
                    dt.items.add(new File([new Uint8Array(bytes)], "Vakantie.png", { type: "image/png" }));
                    return dt;
                }""",
                list(photo),
            )
            page.dispatch_event(".links-app", "dragover", {"dataTransfer": dropped})
            page.dispatch_event(".links-app", "drop", {"dataTransfer": dropped})
            expect(dialog).to_be_visible()
            expect(kind.get_by_role("button", name="Bestand")).to_have_attribute("aria-pressed", "true")
            expect(dialog.get_by_label("Titel")).to_have_value("Vakantie")
            expect(dialog).to_contain_text("Vakantie.png")
            dialog.get_by_role("button", name="Opladen").click()
            expect(dialog).to_have_count(0)
            vakantie = page.locator(".link-row", has_text="Vakantie")
            expect(vakantie).to_contain_text("PNG")
            expect(vakantie.locator(".link-file")).to_have_text("🖼️")
            # Als kaart: de afbeelding zelf; een pdf krijgt een pictogram.
            layout.get_by_role("button", name="Kaarten").click()
            thumb = vakantie.locator("img.link-thumb")
            expect(thumb).to_have_attribute("src", re.compile(r"/archives/screenshot"))
            thumb.scroll_into_view_if_needed()
            page.wait_for_function("img => img.complete && img.naturalWidth === 320", arg=thumb.element_handle())
            expect(factuur.locator(".link-thumb-file")).to_have_count(1)
            a11y_check(page, "Links > bestanden als kaart")
            page.evaluate("window.scrollTo(0, 0)")
            shot(page, "19-bestanden-als-kaart")
            layout.get_by_role("button", name="Lijst").click()
            # Plugin uit: geen keuze meer in Link toevoegen; bewaarde bestanden blijven.
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-bestanden": False}})
            assert r.ok, r.text()
            page.reload()
            page.get_by_role("button", name="Link toevoegen").click()
            expect(dialog.get_by_label("URL")).to_be_visible()
            expect(dialog.get_by_role("group", name="Wat wil je bewaren?")).to_have_count(0)
            dialog.get_by_role("button", name="Sluiten").click()
            expect(factuur).to_be_visible()
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-bestanden": None}})
            assert r.ok, r.text()

            step("Leeslijst (backlog 258, plugin links-leeslijst): Later lezen, tot het einde lezen, Gelezen")
            page.reload()
            side.get_by_text("Alle links").click()
            portainer = page.locator(".link-row", has_text="Portainer")  # met de leesbare kopie uit Linkwarden
            grafana = page.locator(".link-row", has_text="Grafana documentatie")
            # Op de titel: de Linkwarden-import heeft ook een collectie Leeslijst.
            reading_list = side.get_by_title("Wat je op Later lezen zette en nog niet las")
            portainer.get_by_role("button", name="Later lezen").click()
            expect(portainer.get_by_role("button", name="Later lezen")).to_have_attribute("aria-pressed", "true")
            grafana.get_by_role("button", name="Later lezen").click()
            expect(reading_list.locator(".count")).to_have_text("2")
            reading_list.click()
            expect(page.get_by_role("heading", name="Leeslijst", level=1)).to_be_visible()
            expect(page.locator(".link-row")).to_have_count(2)
            expect(page.locator(".link-row").first).to_contain_text("Grafana documentatie")  # het laatst erop gezet
            a11y_check(page, "Links > Leeslijst")
            shot(page, "20-leeslijst")
            # De leesbare kopie tot het einde lezen: vanzelf gelezen. Een lange kopie bij Grafana (rechtstreeks in
            # de database, zoals uit een Linkwarden-import): het einde staat niet meteen in beeld, en openen is nog
            # geen lezen.
            long_copy = json.dumps(
                {"title": "Grafana", "content": "<h2>Dashboards</h2>" + "<p>Een paneel per meting.</p>" * 60}
            ).encode()
            found_links = page.request.get(f"{ui}/api/v1/links", params={"q": "Grafana documentatie"}).json()
            with psycopg.connect(plain, autocommit=True) as conn:
                conn.execute(
                    "INSERT INTO link_archives (id, link_id, kind, media_type, size, data, created_at) "
                    "VALUES (%s, %s, 'readable', 'application/json', %s, %s, now())",
                    (str(uuid.uuid4()), found_links["items"][0]["id"], len(long_copy), long_copy),
                )
            page.reload()
            grafana.get_by_role("button", name="Leesbaar").click()
            reader = page.locator("dialog[open]")
            expect(reader.get_by_role("heading", name="Dashboards")).to_be_visible()
            expect(reader.get_by_text("Op je leeslijst.")).to_be_visible()
            page.wait_for_timeout(300)
            expect(reader.get_by_text("Op je leeslijst.")).to_be_visible()  # nog niet tot het einde gelezen
            reader.locator(".link-readable-end").scroll_into_view_if_needed()
            expect(reader.get_by_text("Gelezen: je las tot het einde.")).to_be_visible()
            reader.get_by_role("button", name="Sluiten").click()
            expect(page.locator(".link-row")).to_have_count(1)
            expect(reading_list.locator(".count")).to_have_text("1")
            # Gelezen: wat je al las; Ongelezen zet het terug op de leeslijst.
            tabs = page.get_by_role("group", name="Te lezen of gelezen")
            tabs.get_by_role("button", name="Gelezen", exact=True).click()
            expect(page.get_by_role("heading", name="Gelezen", level=1)).to_be_visible()
            expect(page.locator(".link-row")).to_have_count(1)
            read_button = grafana.get_by_role("button", name="Gelezen", exact=True)
            expect(read_button).to_have_attribute("aria-pressed", "true")
            read_button.click()
            expect(page.locator(".link-row")).to_have_count(0)
            expect(page.get_by_text("Nog niets gelezen.")).to_be_visible()
            expect(reading_list.locator(".count")).to_have_text("2")
            # Selecteren > Gelezen: de hele leeslijst in één keer.
            tabs.get_by_role("button", name="Te lezen").click()
            expect(page.locator(".link-row")).to_have_count(2)
            page.get_by_role("button", name="Selecteren").click()
            bulk = page.get_by_role("region", name="Bulkacties")
            bulk.get_by_role("checkbox", name="Alles selecteren").check()
            bulk.get_by_role("button", name="Gelezen", exact=True).click()
            expect(bulk.get_by_role("status")).to_have_text("2 links gelezen.")
            expect(page.get_by_text("Niets meer te lezen.")).to_be_visible()
            expect(reading_list.locator(".count")).to_have_text("")
            page.get_by_role("button", name="Selecteren").click()
            # Plugin uit: geen leeslijst en geen knoppen; aan: alles is er nog.
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-leeslijst": False}})
            assert r.ok, r.text()
            page.reload()
            side.get_by_text("Alle links").click()
            expect(portainer).to_be_visible()
            expect(reading_list).to_have_count(0)
            expect(page.get_by_role("button", name="Later lezen")).to_have_count(0)
            r = page.request.put(f"{ui}/api/v1/plugins", headers=csrf, data={"changes": {"links-leeslijst": None}})
            assert r.ok, r.text()
            page.reload()
            side.get_by_text("Alle links").click()
            expect(portainer.get_by_role("button", name="Gelezen", exact=True)).to_have_attribute("aria-pressed", "true")

            step("Samenwerken (backlog 260, plugin links-samenwerken): een collectie delen met Bob, Bewerken")
            r = page.request.post(f"{ui}/api/v1/organizations", headers=csrf, data={"slug": "acme", "name": "Acme"})
            assert r.status == 201, r.text()
            # Jonas en Bob zitten (via hun groepen in Authentik) in dezelfde organisatie.
            fake.next_claims = {
                "sub": "jonas",
                "email": "jonas@example.com",
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins", "vaultx:acme"],
            }
            page.goto(f"{ui}/auth/login?next=/links")
            expect(page.get_by_role("heading", name="Alle links")).to_be_visible()
            bob_ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="nl-BE")
            bob = bob_ctx.new_page()
            bob.on("pageerror", lambda e: errors.append(f"bob: {e}"))
            fake.next_claims = {
                "sub": "bob",
                "email": "bob@example.com",
                "email_verified": True,
                "preferred_username": "bob",
                "name": "Bob",
                "groups": ["vaultx:acme"],
            }
            bob.goto(f"{ui}/auth/login?next=/links")
            expect(bob.get_by_role("heading", name="Alle links")).to_be_visible()
            expect(bob.locator(".notes-side").get_by_text("Gedeeld met mij")).to_have_count(0)

            r = page.request.post(f"{ui}/api/v1/links/collections", headers=csrf, data={"name": "Samen"})
            assert r.status == 201, r.text()
            samen = r.json()["id"]
            r = page.request.post(
                f"{ui}/api/v1/links",
                headers=csrf,
                data={"url": "https://wiki.example.com/", "name": "Teamwiki", "collection_id": samen, "pinned": True},
            )
            assert r.status == 201, r.text()
            page.reload()
            side.get_by_title("Samen", exact=True).click()
            expect(page.get_by_role("heading", name="Samen", level=1)).to_be_visible()
            page.get_by_role("button", name="Delen met mensen").click()
            dialog = page.get_by_role("dialog", name="Samen delen met mensen")
            expect(dialog.get_by_text("Nog met niemand gedeeld.")).to_be_visible()
            dialog.get_by_label("Zoek een gebruiker of team").fill("bo")
            dialog.get_by_label("Rol", exact=True).select_option("edit")
            dialog.get_by_role("button", name="Delen met Bob").click()
            expect(dialog.get_by_role("status")).to_have_text("Gedeeld met Bob: bewerken.")
            expect(dialog.get_by_label("Rol van Bob")).to_have_value("edit")
            a11y_check(page, "Links > Delen met mensen")
            shot(page, "21-delen-met-mensen", dialog)
            page.keyboard.press("Escape")
            expect(page.get_by_role("button", name="Delen met mensen (1)")).to_be_visible()

            # Bob ziet de collectie onder Gedeeld met mij, zonder wat van Jonas alleen is (vastgepind).
            bob.reload()
            bob_side = bob.locator(".notes-side")
            expect(bob_side.get_by_text("Gedeeld met mij")).to_be_visible()
            bob_side.get_by_title("Van Jonas").click()
            expect(bob.get_by_role("heading", name="Samen", level=1)).to_be_visible()
            expect(bob.get_by_text("Gedeeld door Jonas · je kan bewerken")).to_be_visible()
            wiki = bob.locator(".link-row", has_text="Teamwiki")
            expect(wiki).to_be_visible()
            expect(wiki.get_by_role("button", name="Vastpinnen")).to_have_count(0)
            bob.locator(".links-main").get_by_role("button", name="Link toevoegen").click()
            form = bob.get_by_role("dialog", name="Link toevoegen")
            expect(form.get_by_text("De link is van Jonas, net als de collectie.")).to_be_visible()
            form.get_by_label("URL").fill("docs.example.com/runbook")
            form.get_by_label("Titel").fill("Runbook")
            form.get_by_role("button", name="Toevoegen").click()
            expect(form).to_be_hidden()
            runbook = bob.locator(".link-row", has_text="Runbook")
            expect(runbook.get_by_role("link", name="Runbook")).to_have_attribute("href", "https://docs.example.com/runbook")
            expect(bob.get_by_text("2 links", exact=True)).to_be_visible()
            a11y_check(bob, "Links > Gedeeld met mij")
            shot(bob, "22-gedeeld-met-mij")
            # Wat Bob toevoegt, is van Jonas: het staat in zijn eigen collectie.
            r = page.request.get(f"{ui}/api/v1/links", params={"collection_id": samen})
            assert sorted(x["name"] for x in r.json()["items"]) == ["Runbook", "Teamwiki"], r.text()
            # Verwijderen vraagt eerst een bevestiging op de knop zelf.
            runbook.get_by_role("button", name="Verwijderen").click()
            runbook.get_by_role("button", name="Ja, verwijderen").click()
            expect(runbook).to_have_count(0)
            r = page.request.post(
                f"{ui}/api/v1/links/shared/{samen}/links", headers=csrf, data={"url": "https://x.example.com/"}
            )
            assert r.status == 404, r.text()  # je eigen collectie is niet "met jou gedeeld"

            # Bob verlaat de collectie: weg uit Gedeeld met mij, terug naar Alle links.
            bob.get_by_role("button", name="Collectie verlaten").click()
            bob.get_by_role("button", name="Ja, verlaten").click()
            expect(bob.get_by_role("heading", name="Alle links", level=1)).to_be_visible()
            expect(bob_side.get_by_text("Gedeeld met mij")).to_have_count(0)
            page.reload()
            expect(page.get_by_role("button", name="Delen met mensen", exact=True)).to_be_visible()
            bob_ctx.close()

            step("Importeren uit Pocket (backlog 280): twee CSV-delen tegelijk, ongelezen op de leeslijst")
            page.goto(f"{ui}/links")
            page.get_by_role("button", name="Importeren", exact=True).click()
            dialog = page.locator("dialog[open]")
            dialog.get_by_role("radio", name="Pocket (.csv)").check()
            expect(dialog).to_contain_text("kies alle CSV-bestanden tegelijk")
            head = "title,url,time_added,cursor,tags,status\n"
            part0 = files / "part_000000.csv"
            part0.write_text(head + "Pocket een,https://pocket.example.com/een,1700000000,a,lezen|later,unread\n")
            part1 = files / "part_000001.csv"
            part1.write_text(head + "Pocket twee,https://pocket.example.com/twee,1700000100,b,,archive\n")
            dialog.get_by_label("Bestanden (je mag er meer kiezen)").set_input_files([str(part0), str(part1)])
            dialog.get_by_role("button", name="Importeren", exact=True).click()
            expect(dialog.locator(".good-box")).to_contain_text("1 collectie en 2 links aangemaakt")
            a11y_check(page, "Links > Importeren (Pocket)")
            shot(page, "23-import-pocket", dialog)
            dialog.get_by_role("button", name="Sluiten").click()
            expect(page.locator(".notes-side .link-col", has_text="Pocket")).to_be_visible()
            r = page.request.get(f"{ui}/api/v1/links", params={"reading": "later"})
            later = {x["url"]: x for x in r.json()["items"]}
            assert "https://pocket.example.com/een" in later, r.text()
            assert sorted(later["https://pocket.example.com/een"]["tags"]) == ["later", "lezen"]
            r = page.request.get(f"{ui}/api/v1/links", params={"reading": "read"})
            assert "https://pocket.example.com/twee" in [x["url"] for x in r.json()["items"]], r.text()

            assert not errors, errors
            browser.close()
        print("OK: links in de browser werken")
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(10)
        vite.wait(10)
        with psycopg.connect(plain, autocommit=True) as conn:
            conn.execute("DROP SCHEMA IF EXISTS lw_test CASCADE")


if __name__ == "__main__":
    main()
