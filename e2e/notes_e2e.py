"""Fase 7: notities end-to-end in een echte browser (Chromium via Playwright).

Start een nep-Authentik (OIDC), de VaultX-backend en de gebouwde webinterface
(`vite preview`, met de backend erachter zoals nginx dat doet) en doorloopt:
kluis activeren, ontgrendelen (fout en juist wachtwoord), voorbeeldnotities,
wikilinks, een catalogus-link, taken afvinken en het takenoverzicht, [[-suggesties, hernoemen met
links bijwerken, zoeken op tag, snelkiezer, grafiek, import, bijlagen, versiegeschiedenis,
prullenbak en vergrendelen. Daarna controleert het in PostgreSQL dat er nergens
klare tekst van de notities staat.

    cd frontend && npm ci && npm run build && cd ..
    pip install playwright && playwright install chromium
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/notes_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zlib
from datetime import date, timedelta
from pathlib import Path

import httpx
import psycopg
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
sys.path.insert(0, str(BACKEND))

from a11y import check as a11y_check
from tests.fake_oidc import FakeOIDCProvider  # noqa: E402

DB = os.environ.get("VAULTX_DATABASE_URL", "postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e")
PASSWORD = "correct horse battery staple notes"
EMAIL = "jonas@example.com"
CSRF = {"X-VaultX-CSRF": "1"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def step(msg: str) -> None:
    print(f"==> {msg}", flush=True)


def wait_http(url: str, what: str) -> None:
    for _ in range(150):
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    raise SystemExit(f"{what} start niet ({url})")


def png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """Kleine, echte PNG (effen kleur) zonder extra bibliotheken."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    ihdr = width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes([8, 2, 0, 0, 0])
    body = chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body


def saved(page: Page) -> None:
    expect(page.locator(".save-state")).to_have_text("Bewaard", timeout=10_000)


def body_of(page: Page, title: str) -> str:
    """Leest een notitie terug zoals de browser haar ontsleutelt (via de editor)."""
    open_note(page, title)
    page.get_by_role("button", name="Naast elkaar").click()
    return page.locator("textarea.editor").input_value()


def shape(kind: str, x: float, y: float, w: float, h: float, **extra) -> dict:
    """Een element zoals Excalidraw het bewaart (enkel de velden die VaultX gebruikt)."""
    base = {"type": kind, "x": x, "y": y, "width": w, "height": h, "angle": 0, "strokeColor": "#1e1e1e"}
    return {**base, "backgroundColor": "transparent", "fillStyle": "solid", "strokeWidth": 2, **extra}


def excalidraw_md() -> str:
    """Een X.excalidraw.md zoals Obsidian Excalidraw ze schrijft (hier zonder compressie)."""
    elements = [
        shape("text", 0, -40, 160, 25, text="Thuisnetwerk", fontSize=20, fontFamily=5),
        shape("rectangle", 0, 0, 160, 80, backgroundColor="#a5d8ff", fillStyle="hachure", roundness={"type": 3}),
        shape("text", 40, 28, 80, 25, text="Router", fontSize=20, fontFamily=5, textAlign="center"),
        shape("arrow", 160, 40, 140, 0, points=[[0, 0], [140, 0]], endArrowhead="arrow"),
        shape("ellipse", 300, 0, 160, 80, backgroundColor="#b2f2bb"),
        shape("text", 340, 28, 80, 25, text="VaultX", fontSize=20, fontFamily=5, textAlign="center"),
    ]
    scene = {"type": "excalidraw", "version": 2, "elements": elements, "appState": {"viewBackgroundColor": "#ffffff"}}
    return (
        "---\nexcalidraw-plugin: parsed\ntags: [excalidraw]\n---\n"
        "==⚠  Switch to EXCALIDRAW VIEW in the MORE OPTIONS menu of this document. ⚠==\n\n"
        "Uitleg bij het netwerk.\n\n# Excalidraw Data\n\n## Text Elements\nThuisnetwerk ^a1\n\nRouter ^a2\n\n"
        "VaultX ^a3\n\n%%\n## Drawing\n```json\n" + json.dumps(scene, indent=2) + "\n```\n%%"
    )


NL_DAYS = "maandag dinsdag woensdag donderdag vrijdag zaterdag zondag".split()
NL_MONTHS = "januari februari maart april mei juni juli augustus september oktober november december".split()


def nl_day(d: date) -> str:
    """Een dag voluit zoals de kalender bij de dagnotitie hem noemt (backlog 239)."""
    return f"{NL_DAYS[d.weekday()]} {d.day} {NL_MONTHS[d.month - 1]} {d.year}"


def open_note(page: Page, title: str) -> None:
    page.keyboard.press("Control+o")
    page.get_by_placeholder("Typ een titel").fill(title)
    page.keyboard.press("Enter")
    expect(page.locator(".note-title")).to_have_value(title)


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    def shot(page: Page, name: str) -> None:
        if shots:
            page.screenshot(path=str(shots / f"{name}.png"))

    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

    fake = FakeOIDCProvider()
    fake.start()
    api_port, ui_port = free_port(), free_port()
    ui = f"http://127.0.0.1:{ui_port}"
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
        "VAULTX_LOG_LEVEL": "WARNING",
        # De test leest de Nederlandse teksten (sinds 0.9 is Engels de standaardtaal).
        "VAULTX_DEFAULT_LOCALE": "nl",
    }
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=BACKEND, env=env, check=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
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
        env={**os.environ, "VAULTX_BACKEND_URL": f"http://127.0.0.1:{api_port}"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    importdir = Path(tempfile.mkdtemp(prefix="notes-import-"))
    (importdir / "Wifi thuis.md").write_text(
        "# Wifi thuis\n\nSSID: thuis\nWachtwoord: ||geheim-wifi||\n#thuis\n"
    )
    (importdir / "Boodschappen.md").write_text("- [ ] melk\n- [x] brood\n")
    (importdir / "foto.png").write_bytes(png(40, 20, (200, 40, 40)))
    (importdir / "netwerkschema.png").write_bytes(png(320, 120, (40, 120, 200)))
    (importdir / "wachtwoorden-router.txt").write_text("admin / geheim-router\n")
    drawings = Path(tempfile.mkdtemp(prefix="notes-excalidraw-"))
    (drawings / "Schets.excalidraw.md").write_text(excalidraw_md())
    (drawings / "Oud.excalidraw").write_text(
        json.dumps({"type": "excalidraw", "elements": [shape("ellipse", 0, 0, 120, 60)], "appState": {}})
    )
    (drawings / "Oud.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60">'
        '<rect width="120" height="60" fill="#ffd43b"/></svg>'
    )
    try:
        wait_http(f"http://127.0.0.1:{api_port}/health", "backend")
        wait_http(ui, "webinterface")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="nl-BE")
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            # De preview draait met de CSP van productie; een geweigerde bron is een fout. Uitzondering:
            # Mermaid zet bij het tekenen inline stijlen op een tijdelijk element (geweigerd, zonder
            # gevolg: het diagram zelf wordt een afbeelding met eigen stijlen).
            page.on(
                "console",
                lambda m: errors.append(f"{m.text} @ {m.location}")
                if "Content Security Policy" in m.text and "inline style" not in m.text
                else None,
            )
            def accept_all(d) -> None:
                d.accept()

            page.on("dialog", accept_all)

            step("Inloggen via (nep-)Authentik als beheerder")
            fake.next_claims = {
                "sub": "jonas",
                "email": EMAIL,
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins"],
            }
            page.goto(f"{ui}/auth/login?next=/vault")
            expect(page.get_by_role("heading", name="Mijn kluis")).to_be_visible()

            org = page.request.post(
                f"{ui}/api/v1/organizations", data={"slug": "thuis", "name": "Thuis"}, headers=CSRF
            )
            assert org.ok, org.text()
            app = page.request.post(
                f"{ui}/api/v1/organizations/{org.json()['id']}/applications",
                data={"name": "Grafana", "url": "https://grafana.thuis.lan", "app_type": "grafana"},
                headers=CSRF,
            )
            assert app.ok, app.text()
            # Notities publiceren staat standaard uit (backlog 263): aan, en de pagina opnieuw laden zodat
            # de webinterface het weet (de kluis is nog niet actief, dus niets gaat verloren).
            r = page.request.put(
                f"{ui}/api/v1/plugins", data={"changes": {"notities-publiceren": True}}, headers=CSRF
            )
            assert r.ok, r.text()
            page.reload()
            expect(page.get_by_role("heading", name="Mijn kluis")).to_be_visible()

            step("Kluis activeren in de browser")
            pw_inputs = page.locator("input[type=password]")
            pw_inputs.nth(0).fill(PASSWORD)
            pw_inputs.nth(1).fill(PASSWORD)
            page.get_by_label("Ik begrijp dat niemand").check()
            page.get_by_role("button", name="Kluis activeren").click()
            tabs = page.get_by_role("link", name="Apps, apparaten en beveiliging")
            expect(tabs).to_be_visible(timeout=30_000)

            step("Notities: fout wachtwoord geweigerd, juist wachtwoord ontgrendelt")
            page.get_by_role("link", name="Notities").click()
            expect(page.get_by_role("heading", name="Notities")).to_be_visible()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible()
            page.locator("input[type=password]").fill("verkeerd wachtwoord")
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.get_by_text("Master password is onjuist")).to_be_visible(timeout=30_000)
            shot(page, "01-ontgrendelen")
            page.locator("input[type=password]").fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.get_by_text("Nog geen notities")).to_be_visible(timeout=30_000)

            step("Voorbeeldnotities: links, catalogus-app, callout, taken, geheim")
            page.get_by_role("button", name="Voorbeeldnotities maken").click()
            md = page.locator(".preview .md")
            expect(md.get_by_role("heading", name="Welkom in je notities")).to_be_visible()
            expect(md.locator("a.wikilink[data-note]").first).to_have_text("Runbook Grafana")
            expect(md.locator("a.app-link")).to_have_text("Grafana")
            expect(md.locator(".callout-info .callout-title")).to_have_text("Callouts")
            expect(md.locator("a.tag").first).to_have_text("#vaultx")
            expect(page.locator(".props")).to_contain_text("handleiding")
            secret = md.locator(".secret")
            expect(secret).not_to_have_class("secret revealed")
            secret.click()
            expect(secret).to_have_class("secret revealed")
            shot(page, "02-lezen")
            md.locator("input[data-task]").nth(1).check()
            saved(page)

            step("Wikilink volgen en backlinks zien")
            md.locator("a.wikilink[data-note]").first.click()
            expect(page.locator(".note-title")).to_have_value("Runbook Grafana")
            expect(page.locator(".backlinks").first).to_contain_text("Welkom")
            page.get_by_role("button", name="Naast elkaar").click()
            shot(page, "03-naast-elkaar-backlinks")

            step("Nieuwe notitie met [[-suggesties en een geneste tag")
            page.get_by_role("button", name="+ Nieuw").click()
            title = page.locator(".note-title")
            expect(title).to_be_focused()
            title.fill("Proxmox herstel")
            title.press("Enter")
            editor = page.locator("textarea.editor")
            editor.click()
            editor.press_sequentially("Zie [[runb")
            expect(page.locator(".suggest")).to_contain_text("Runbook Grafana")
            shot(page, "04-suggesties")
            page.keyboard.press("Enter")
            editor.press_sequentially(" en [[app:Graf")
            expect(page.locator(".suggest")).to_contain_text("app uit de catalogus")
            page.keyboard.press("Enter")
            editor.press_sequentially(" #infra/proxmox\n- [ ] back-up testen")
            page.keyboard.press("Enter")
            editor.press_sequentially("restore proberen")
            saved(page)
            value = editor.input_value()
            assert "Zie [[Runbook Grafana]] en [[app:Grafana]] #infra/proxmox" in value, value
            assert "- [ ] back-up testen\n- [ ] restore proberen" in value, value

            step("Hernoemen: links in andere notities gaan mee")
            open_note(page, "Runbook Grafana")
            page.locator(".note-title").fill("Grafana runbook")
            page.locator(".note-title").press("Enter")
            expect(page.locator(".toast")).to_contain_text("Links in 2 notities bijgewerkt")
            saved(page)
            welkom = body_of(page, "Welkom")
            assert (
                "[[Grafana runbook#Herstarten]]" in welkom and "[[Grafana runbook|het runbook]]" in welkom
            ), welkom
            assert "- [x] Je Obsidian-kluis importeren" in welkom, welkom
            assert "[[Grafana runbook]]" in body_of(page, "Proxmox herstel")

            step("Zoeken op tag en grafiek")
            page.locator(".notes-search").fill("#infra")
            results = page.locator(".results .result-title")
            expect(results).to_have_count(3)  # ook Welkom noemt #infra/proxmox
            page.locator(".notes-search").fill("")
            page.get_by_role("button", name="Grafiek", exact=True).click()
            expect(page.locator(".graph-page .graph-node")).to_have_count(3)
            page.get_by_label("Tags").check()
            shot(page, "05-grafiek")
            page.get_by_role("button", name="Grafiek", exact=True).click()

            step("Taken zoals Obsidian Tasks: overzicht, toevoegen, herhalen bij afvinken")
            today = date.today()
            page.get_by_role("button", name="Taken", exact=True).click()
            tasks = page.locator(".tasks-page")
            expect(tasks.locator(".tasks-nodate")).to_contain_text("back-up testen")
            tasks.get_by_label("Nieuwe taak").fill("Certificaten nakijken")
            tasks.get_by_label("Deadline").fill(today.isoformat())
            tasks.get_by_label("Herhalen").select_option("every week")
            tasks.get_by_role("button", name="Toevoegen").click()
            expect(tasks.locator(".tasks-today")).to_contain_text("Certificaten nakijken")
            tasks.locator(".tasks-today").get_by_label("Certificaten nakijken").click()
            nxt = (today + timedelta(days=7)).isoformat()
            expect(tasks.locator(".tasks-week")).to_contain_text(nxt)
            expect(tasks.locator(".tasks-done")).to_contain_text("Certificaten nakijken")
            shot(page, "05b-taken")
            inbox = body_of(page, "Taken")
            assert f"- [ ] Certificaten nakijken 🔁 every week 📅 {nxt}" in inbox, inbox
            assert f"- [x] Certificaten nakijken 🔁 every week 📅 {today.isoformat()} ✅ {today.isoformat()}" in inbox, inbox

            step("Importeren: 2 Markdown-bestanden en een afbeelding als bijlage")
            page.locator("button[aria-label=Meer]").click()
            page.locator("input[accept='.md,.markdown,.txt,.canvas']").set_input_files(
                [
                    str(importdir / "Wifi thuis.md"),
                    str(importdir / "Boodschappen.md"),
                    str(importdir / "foto.png"),
                ]
            )
            expect(page.locator(".modal-card")).to_contain_text("2 notities en 1 bijlage worden")
            page.locator(".modal-card").get_by_role("button", name="Importeren").click()
            expect(page.locator(".toast")).to_contain_text("2 notities en 1 bijlage geïmporteerd")
            expect(page.locator(".tree .tree-item")).to_have_count(7)  # map Runbooks + 6 notities (ook Taken)

            step("Bijlagen: afbeelding en bestand opladen, tonen en downloaden")
            open_note(page, "Proxmox herstel")
            page.get_by_role("button", name="Naast elkaar").click()
            editor = page.locator("textarea.editor")
            # In één keer invullen: tikken laat de [[-suggesties openklappen, en op een trage runner
            # pikt de Enter aan het eind dan een suggestie op in plaats van "|80" te laten staan.
            editor.fill(editor.input_value() + "\n\nOud: ![[foto.png|80]]\n")
            expect(page.locator(".preview img.note-img").first).to_have_attribute("width", "80")
            editor.press("Control+End")
            page.locator(".md-toolbar-file input[type=file]").set_input_files(
                [str(importdir / "netwerkschema.png"), str(importdir / "wachtwoorden-router.txt")]
            )
            saved(page)
            value = editor.input_value()
            assert "![[netwerkschema.png]]\n![[wachtwoorden-router.txt]]" in value, value
            imgs = page.locator(".preview img.note-img")
            expect(imgs).to_have_count(2, timeout=15_000)
            for i in range(2):
                expect(imgs.nth(i)).to_have_attribute("src", re.compile(r"^data:image/png;base64,"))
            # Het voorbeeld rendert tijdens het typen mee: wachten tot "|80" volledig verwerkt is.
            expect(imgs.first).to_have_attribute("width", "80")
            expect(imgs.nth(1)).to_have_js_property("naturalWidth", 320)
            with page.expect_download() as dl:
                page.locator(".preview .file-link", has_text="wachtwoorden-router.txt").click()
            assert Path(dl.value.path()).read_text() == "admin / geheim-router\n"
            page.locator(".side-tabs").get_by_role("button", name="Bijlagen").click()
            expect(page.locator(".attachments .attachment")).to_have_count(3)
            shot(page, "07-bijlagen")
            page.locator(".side-tabs").get_by_role("button", name="Bestanden").click()

            step("Opmaak: Mermaid, wiskunde, voetnoten en code-kleuren")
            editor.fill(
                editor.input_value()
                + "\n\nEnergie: $E = mc^2$ en kost $5 of $10.[^bron]\n\n"
                + "$$\n\\sum_{i=1}^{n} i = \\frac{n(n+1)}{2}\n$$\n\n"
                + "```mermaid\ngraph LR\n  NPM --> Authentik --> VaultX\n```\n\n"
                + "```bash\nsudo systemctl restart vaultx\n```\n\n"
                + "[^bron]: Einstein, 1905.\n"
            )
            saved(page)
            preview = page.locator(".preview .md")
            expect(preview.locator(".diagram img")).to_have_count(1, timeout=20_000)
            assert preview.locator(".diagram img").get_attribute("src").startswith("data:image/svg+xml;base64,")
            expect(preview.locator(".diagram img")).to_have_js_property("complete", True)
            assert preview.locator(".diagram img").evaluate("i => i.naturalWidth") > 50
            expect(preview.locator("math")).to_have_count(2)
            expect(preview).to_contain_text("kost $5 of $10")
            expect(preview.locator(".footnotes li")).to_have_count(1)
            expect(preview.locator(".code-block .hljs-built_in, .code-block .hljs-keyword").first).to_be_visible()
            preview.locator(".code-block").last.hover()
            shot(page, "08-opmaak")

            step("Dataview-tabel, Obsidian Base en toegankelijkheid (axe) van de notitieweergave")
            editor.fill(
                editor.input_value()
                + '\n\n```dataview\nTABLE file.folder AS "Map"\nSORT file.name\nLIMIT 3\n```\n'
                + "\n```dataview\nTASK WHERE !completed and !due\nSORT text\n```\n"
                + "\n```base\nformulas:\n  map: if(file.folder == \"/\", \"hoofdmap\", file.folder)\n"
                + "views:\n  - type: table\n    name: Eerste twee\n    limit: 2\n    order: [file.name, formula.map]\n"
                + "  - type: cards\n    name: Kaarten\n```\n"
            )
            saved(page)
            expect(preview.locator(".dataview:not(.base-view) table tbody tr")).to_have_count(3, timeout=10_000)
            # De Bases-engine laadt apart, pas als een notitie een base toont (backlog 173).
            base = preview.locator(".base-view")
            expect(base.locator("table tbody tr")).to_have_count(2, timeout=10_000)
            expect(base.locator("thead th")).to_have_text(["Naam", "map"])
            expect(base).to_contain_text(re.compile(r"Weergave Eerste twee · 2 van \d+ resultaten · ook: Kaarten"))
            expect(base.locator("tbody a.wikilink").first).to_be_visible()
            dv_task = preview.locator(".dataview .dv-task-note li")
            # Gegroepeerd per notitie, in de volgorde van SORT text.
            expect(dv_task).to_have_text(["back-up testen", "restore proberen", "melk"])
            a11y_check(page, "notities (opmaak + dataview)")

            step("Dataview TASK: afvinken in de weergave raakt de juiste regel in de juiste notitie")
            # Eerst een regel erbij die nog niet bewaard is: het vinkje volgt het concept.
            editor.fill("Eerst nog dit.\n" + editor.input_value())
            dv_task.filter(has_text="restore proberen").locator("input[type=checkbox]").click()
            expect(dv_task).to_have_text(["back-up testen", "melk"])
            saved(page)
            value = editor.input_value()
            assert value.startswith("Eerst nog dit.\n"), value
            assert f"- [ ] back-up testen\n- [x] restore proberen ✅ {today.isoformat()}\n" in value, value
            dv_task.filter(has_text="melk").locator("input[type=checkbox]").click()
            expect(dv_task).to_have_text(["back-up testen"])
            shot(page, "08b-dataview-taken")
            boodschappen = body_of(page, "Boodschappen")
            assert f"- [x] melk ✅ {today.isoformat()}\n- [x] brood" in boodschappen, boodschappen

            step("Versiegeschiedenis: wijzigingen, verschil met nu en volledige tekst (backlog 158)")
            open_note(page, "Proxmox herstel")
            page.get_by_role("button", name="Geschiedenis").click()
            history = page.get_by_role("dialog")
            entries = history.get_by_role("list", name="Versies").locator("li")
            try:
                expect(entries).to_have_count(2)  # de huidige versie en één bewaarde
            except AssertionError:
                shot(page, "fout-geschiedenis")
                print("dialoog:", page.locator("dialog[open]").all_inner_texts())
                print(
                    "versies:",
                    page.request.get(f"{ui}/api/v1/me/notes").json()
                    and [
                        (
                            n["id"],
                            n["revision"],
                            len(page.request.get(f"{ui}/api/v1/me/notes/{n['id']}/versions").json()),
                        )
                        for n in page.request.get(f"{ui}/api/v1/me/notes").json()
                    ],
                )
                raise
            expect(entries.first).to_contain_text("Huidige versie")
            # Standaard: wat er in de huidige versie veranderde ten opzichte van de bewaarde.
            shown = history.get_by_role("button", name="Wijzigingen in deze versie")
            expect(shown).to_have_attribute("aria-pressed", "true")
            changes = history.get_by_role("region", name=re.compile(r"^Wijzigingen in versie \d+$"))
            expect(changes.locator(".diff-add").first).to_be_visible()
            shot(page, "06-geschiedenis")
            entries.nth(1).get_by_role("button").click()
            history.get_by_role("button", name="Verschil met nu").click()
            now = history.get_by_role("region", name=re.compile(r"^Verschil tussen versie \d+ en nu$"))
            expect(now).to_contain_text("restore proberen")
            expect(now.locator(".diff-add").first).to_be_visible()
            expect(history.get_by_role("button", name="Deze versie terugzetten")).to_be_enabled()
            a11y_check(page, "notities (versiegeschiedenis)")
            shot(page, "06-geschiedenis-verschil")
            history.get_by_role("button", name="Volledige tekst").click()
            expect(history).to_contain_text("Deze versie was leeg.")  # de eerste versie, nog zonder tekst
            entries.first.get_by_role("button").click()
            expect(history.locator(".md")).to_contain_text("restore proberen")
            page.keyboard.press("Escape")

            step("Snelkiezer (Ctrl+O): recent geopend eerst, met toetsenbord en schermlezer")
            # Backlog 142 (#250): zonder zoekterm staan de recent geopende notities bovenaan, de open
            # notitie zelf niet. Combobox + listbox: de focus blijft in het tekstvak.
            page.keyboard.press("Control+o")
            box = page.get_by_role("combobox", name="Notitie zoeken of een nieuwe maken")
            expect(box).to_be_focused()
            options = page.get_by_role("listbox", name="Notities").get_by_role("option")
            expect(options.first).to_contain_text("Boodschappen")
            expect(options.first).to_contain_text("recent geopend")
            expect(options.first).to_have_attribute("aria-selected", "true")
            expect(page.get_by_role("listbox")).not_to_contain_text("Proxmox herstel")
            page.keyboard.press("ArrowDown")
            expect(options.nth(1)).to_have_attribute("aria-selected", "true")
            expect(box).to_have_attribute("aria-activedescendant", options.nth(1).get_attribute("id") or "?")
            a11y_check(page, "notities (snelkiezer)")
            shot(page, "06a-snelkiezer")
            box.fill("Nieuw idee voor later")
            expect(options.last).to_have_text("Nieuwe notitie Nieuw idee voor later")
            box.fill("")
            page.keyboard.press("Enter")
            expect(page.locator(".note-title")).to_have_value("Boodschappen")

            step("Commandopalet (Ctrl+P), zoeken en vervangen, selectie naar nieuwe notitie, willekeurige notitie")
            page.keyboard.press("Control+p")
            box = page.get_by_role("combobox", name="Zoek een commando")
            expect(box).to_be_focused()
            box.fill("nieuwe notitie")
            page.keyboard.press("Enter")
            title = page.locator(".note-title")
            expect(title).to_be_focused()
            title.fill("Paletproef")
            title.press("Enter")
            page.get_by_role("button", name="Naast elkaar").click()
            editor = page.locator("textarea.editor")
            editor.fill("pve1 en pve2 draaien Proxmox.\n\n## Herstelplan\nStappen voor herstel van pve1.\n")
            saved(page)
            page.keyboard.press("Control+p")
            box.fill("vervang")
            options = page.get_by_role("listbox", name="Commando's").get_by_role("option")
            expect(options.first).to_contain_text("Zoeken en vervangen in deze notitie")
            expect(options.first).to_contain_text("Ctrl+H")
            a11y_check(page, "notities (commandopalet)")
            shot(page, "06a2-commandopalet")
            page.keyboard.press("Enter")
            find = page.get_by_role("search", name="Zoeken in de notitie")
            needle = find.get_by_role("searchbox", name="Zoeken")
            expect(needle).to_be_focused()
            needle.fill("pve(\\d)")
            expect(find).to_contain_text("Niets gevonden")
            find.get_by_role("button", name="Reguliere uitdrukking").click()
            expect(find).to_contain_text("van 3")
            expect(page.locator(".editor-marks mark")).to_have_count(3)
            find.get_by_role("textbox", name="Vervangen door").fill("node-$1")
            a11y_check(page, "notities (zoeken en vervangen)")
            shot(page, "06a3-zoeken-vervangen")
            find.get_by_role("button", name="Alles vervangen").click()
            expect(find).to_contain_text("3 keer vervangen.")
            find.get_by_role("button", name="Ongedaan maken").click()
            expect(editor).to_have_value("pve1 en pve2 draaien Proxmox.\n\n## Herstelplan\nStappen voor herstel van pve1.\n")
            find.get_by_role("button", name="Alles vervangen").click()
            expect(find).to_contain_text("3 keer vervangen.")
            page.keyboard.press("Escape")
            expect(find).to_have_count(0)
            expect(editor).to_have_value("node-1 en node-2 draaien Proxmox.\n\n## Herstelplan\nStappen voor herstel van node-1.\n")
            # Selectie naar nieuwe notitie (Note composer): de kop en de tekst eronder worden een notitie.
            editor.evaluate("el => { const s = el.value.indexOf('## Herstelplan'); el.focus(); el.setSelectionRange(s, el.value.length); }")
            page.keyboard.press("Control+p")
            box.fill("selectie naar")
            asked: list[str] = []
            # De vraag om de titel: het voorstel (de kop) zo laten.
            page.remove_listener("dialog", accept_all)
            page.once("dialog", lambda d: (asked.append(d.default_value), d.accept(d.default_value)))
            page.keyboard.press("Enter")
            expect(editor).to_have_value("node-1 en node-2 draaien Proxmox.\n\n[[Herstelplan]]")
            assert asked == ["Herstelplan"], asked
            page.on("dialog", accept_all)
            expect(page.locator(".toast")).to_contain_text("Herstelplan gemaakt")
            saved(page)
            assert body_of(page, "Herstelplan") == "## Herstelplan\nStappen voor herstel van node-1.\n"
            # Willekeurige notitie: nooit de open notitie.
            page.keyboard.press("Control+p")
            box.fill("willekeurige")
            page.keyboard.press("Enter")
            expect(page.locator(".note-title")).not_to_have_value("Herstelplan")
            expect(page.locator(".note-title")).not_to_have_value("")
            # Recent gebruikt staat bovenaan, zonder zoekterm.
            page.keyboard.press("Control+p")
            expect(options.first).to_contain_text("Willekeurige notitie openen")
            expect(options.first).to_contain_text("recent gebruikt")
            page.keyboard.press("Escape")

            step("Obsidian: VaultX Sync downloaden uit VaultX zelf")
            page.locator("button[aria-label=Meer]").click()
            page.get_by_role("button", name="Obsidian (VaultX Sync)…").click()
            dialog = page.get_by_role("dialog")
            expect(dialog.get_by_text("versie 0.")).to_be_visible()
            expect(dialog.get_by_role("heading", name="Je toestellen")).to_be_visible()
            expect(dialog).to_contain_text(ui)
            with page.expect_download() as dl:
                dialog.get_by_role("link", name="main.js", exact=True).click()
            assert dl.value.suggested_filename == "main.js"
            assert "module.exports" in Path(dl.value.path()).read_text()
            # Client-apps 14/12, punt 3: de sha256 van elke download staat erbij en klopt.
            main_sha = hashlib.sha256(Path(dl.value.path()).read_bytes()).hexdigest()
            expect(dialog.get_by_role("list", name="SHA-256 van de downloads").first).to_contain_text(main_sha)
            manifest = page.request.get(f"{ui}/obsidian/vaultx-sync/manifest.json").json()
            assert manifest["id"] == "vaultx-sync", manifest
            # Zonder plugin: het commando vaultx-notes voor een gewone map (backlog 115).
            expect(dialog).to_contain_text(f"node vaultx-notes.mjs sync ~/Notities --server {ui}")
            with page.expect_download() as dl:
                dialog.get_by_role("link", name="vaultx-notes.mjs", exact=True).click()
            cli = Path(dl.value.path())
            assert cli.read_text().startswith("#!/usr/bin/env node"), cli.read_text()[:80]
            version = subprocess.run(["node", str(cli), "--version"], capture_output=True, text=True, check=True)
            assert version.stdout.strip() == manifest["version"], version
            expect(dialog).to_contain_text(hashlib.sha256(cli.read_bytes()).hexdigest())
            # Met --server ook de update-check: deze VaultX heeft dezelfde versie.
            # In het Nederlands: vaultx-notes volgt LANG (LC_ALL eerst), zoals gettext.
            nl_env = {**os.environ, "LC_ALL": "nl_BE.UTF-8"}
            checked = subprocess.run(
                ["node", str(cli), "--version", "--server", ui], capture_output=True, text=True, check=True, env=nl_env
            )
            assert checked.stdout.splitlines() == [manifest["version"], f"Dit is de nieuwste versie op {ui}."], checked
            a11y_check(page, "notities (Obsidian-dialoog)")
            shot(page, "06b-obsidian")
            page.keyboard.press("Escape")

            step("Dagnotitie zoals Daily notes in Obsidian: map, formaat, sjabloon, toetsenbord (backlog 229)")
            page.get_by_role("button", name="+ Nieuw").click()
            # Pas typen als de nieuwe notitie open staat (anders krijgt de vorige de titel).
            expect(page.locator(".note-title")).to_have_value("Naamloos")
            expect(page.locator(".note-title")).to_be_focused()
            page.locator(".note-title").fill("Dag")
            page.locator(".note-title").press("Enter")
            page.locator("textarea.editor").fill("# {{title}}\n\nGisteren was {{yesterday}}, dag {{date:DDDD}}.")
            saved(page)
            more = page.locator("button[aria-label=Meer]")
            more.focus()
            page.keyboard.press("Enter")
            item = page.get_by_role("button", name="Dagnotitie instellen…")
            item.focus()
            page.keyboard.press("Enter")
            dialog = page.get_by_role("dialog", name="Dagnotitie instellen")  # de titel is haar naam (backlog 230)
            # Zonder .obsidian/daily-notes.json: wat VaultX altijd deed.
            expect(dialog.get_by_label("Map voor nieuwe dagnotities")).to_have_value("Dagboek")
            dialog.get_by_label("Map voor nieuwe dagnotities").fill("Journaal")
            dialog.get_by_label("Formaat van de naam").fill("YYYY/MM/YYYY-MM-DD")
            today = date.today()
            expect(dialog).to_contain_text(f"Journaal/{today:%Y/%m/%Y-%m-%d}")
            dialog.get_by_label("Sjabloon").fill("Dag")
            a11y_check(page, "notities (dagnotitie instellen)")
            shot(page, "06c-dagnotitie")
            dialog.get_by_role("button", name="Opslaan").click()
            expect(dialog).to_be_hidden()
            expect(more).to_be_focused()
            expect(page.locator(".toast")).to_contain_text("Dagnotitie ingesteld")
            page.get_by_role("button", name="Vandaag").click()
            expect(page.locator(".note-title")).to_have_value(f"{today:%Y-%m-%d}")
            expect(page.locator(".note-folder")).to_have_value(f"Journaal/{today:%Y/%m}")
            yesterday = today - timedelta(days=1)
            day_of_year = today.timetuple().tm_yday
            daily_body = f"# {today:%Y-%m-%d}\n\nGisteren was {yesterday:%Y/%m/%Y-%m-%d}, dag {day_of_year:03d}."
            # De notitie staat open: rechtstreeks lezen (de snelkiezer zoekt ook in de tekst, en de taken in
            # Boodschappen dragen de datum van vandaag).
            page.get_by_role("button", name="Naast elkaar").click()
            daily_text = page.locator("textarea.editor").input_value()
            assert daily_text == daily_body, daily_text
            # Opnieuw Vandaag: dezelfde notitie, geen tweede. De instellingen komen terug uit het versleutelde
            # bestand (een nieuwe bijlage, opnieuw gelezen).
            open_note(page, "Dag")
            page.get_by_role("button", name="Vandaag").click()
            expect(page.locator(".note-title")).to_have_value(f"{today:%Y-%m-%d}")
            page.keyboard.press("Control+o")
            page.get_by_role("combobox", name="Notitie zoeken of een nieuwe maken").fill(f"{today:%Y-%m-%d}")
            found = page.get_by_role("listbox", name="Notities").get_by_role("option")
            # Eén notitie met die naam, plus de regel "Nieuwe notitie ..." (die er altijd bij staat).
            expect(found.filter(has_text=f"Journaal/{today:%Y/%m}")).to_have_count(1)
            page.keyboard.press("Escape")
            more.click()
            page.get_by_role("button", name="Dagnotitie instellen…").click()
            expect(dialog.get_by_label("Formaat van de naam")).to_have_value("YYYY/MM/YYYY-MM-DD")
            expect(dialog.get_by_label("Sjabloon")).to_have_value("Dag")
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()

            step("Kalender bij de dagnotitie zoals Calendar in Obsidian: stip, vragen, sjabloon, toetsenbord (backlog 239)")
            toggle = page.get_by_role("button", name="Kalender", exact=True)
            expect(toggle).to_have_attribute("aria-expanded", "false")
            toggle.click()
            expect(toggle).to_have_attribute("aria-expanded", "true")
            cal = page.get_by_role("region", name="Kalender met dagnotities")
            expect(cal.get_by_role("grid", name=f"{NL_MONTHS[today.month - 1]} {today.year}")).to_be_visible()
            # Vandaag heeft een dagnotitie (hierboven gemaakt) en die staat open.
            today_cell = cal.get_by_role("button", name=f"{nl_day(today)}, dagnotitie, nu open")
            expect(today_cell).to_have_attribute("aria-current", "date")
            expect(today_cell.locator(".daily-cal-dot")).to_have_count(1)
            expect(cal.locator(".daily-cal-dot")).to_have_count(1)
            a11y_check(page, "notities (kalender)")
            shot(page, "06d-kalender")
            # Een andere dag in dezelfde maand (dan blijft de mappenboom van de test gelijk): met de pijltjes.
            other, arrow = (today - timedelta(days=1), "ArrowLeft") if today.day > 1 else (today + timedelta(days=1), "ArrowRight")
            today_cell.focus()
            page.keyboard.press(arrow)
            other_cell = cal.get_by_role("button", name=f"{nl_day(other)}, nog geen dagnotitie")
            expect(other_cell).to_be_focused()
            expect(other_cell).to_have_attribute("tabindex", "0")
            expect(today_cell).to_have_attribute("tabindex", "-1")
            # Nog geen notitie: eerst vragen (zoals Calendar), Escape laat alles zoals het was.
            page.keyboard.press("Enter")
            ask = cal.get_by_role("group", name=f"Nog geen dagnotitie voor {nl_day(other)}. Maken?")
            expect(ask.get_by_role("button", name="Maken")).to_be_focused()
            a11y_check(page, "notities (kalender, dag maken?)")
            page.keyboard.press("Escape")
            expect(ask).to_be_hidden()
            expect(other_cell).to_be_focused()
            expect(page.locator(".note-title")).to_have_value(f"{today:%Y-%m-%d}")
            page.keyboard.press("Enter")
            page.keyboard.press("Enter")  # Maken
            expect(page.locator(".note-title")).to_have_value(f"{other:%Y-%m-%d}")
            expect(page.locator(".note-folder")).to_have_value(f"Journaal/{other:%Y/%m}")
            # Hetzelfde sjabloon als Vandaag, met de datum van de gekozen dag.
            other_body = (
                f"# {other:%Y-%m-%d}\n\nGisteren was {other - timedelta(days=1):%Y/%m/%Y-%m-%d}, "
                f"dag {other.timetuple().tm_yday:03d}."
            )
            expect(page.locator("textarea.editor")).to_have_value(other_body)
            other_open = cal.get_by_role("button", name=f"{nl_day(other)}, dagnotitie, nu open")
            expect(other_open).to_be_focused()
            expect(cal.locator(".daily-cal-dot")).to_have_count(2)
            # Een dag met een notitie opent meteen, ook met de muis.
            cal.get_by_role("button", name=f"{nl_day(today)}, dagnotitie").click()
            expect(page.locator(".note-title")).to_have_value(f"{today:%Y-%m-%d}")
            # PageUp: een maand terug, dan terug naar deze maand.
            cal.get_by_role("button", name=f"{nl_day(today)}, dagnotitie, nu open").focus()
            page.keyboard.press("PageUp")
            back = cal.get_by_role("button", name="Terug naar deze maand")
            expect(back).to_be_visible()
            expect(cal.get_by_role("grid", name=f"{NL_MONTHS[today.month - 1]} {today.year}")).to_have_count(0)
            back.click()
            expect(back).to_be_hidden()
            expect(cal.locator(".daily-cal-dot")).to_have_count(2)
            assert page.evaluate("localStorage.getItem('vaultx.notes.calendar')") == "1"
            toggle.click()
            expect(cal).to_be_hidden()
            expect(toggle).to_have_attribute("aria-expanded", "false")

            step("Prullenbak: verwijderen en terugzetten")
            open_note(page, "Boodschappen")
            page.get_by_role("button", name="Verwijderen").click()
            expect(page.locator(".toast")).to_contain_text("prullenbak")
            page.locator("button[aria-label=Meer]").click()
            page.get_by_role("button", name="Prullenbak (1)").click()
            expect(page.locator(".trash tbody tr")).to_have_count(1)
            page.locator(".trash").get_by_role("button", name="Terugzetten").click()
            expect(page.get_by_text("De prullenbak is leeg.")).to_be_visible()

            step("Canvas: kaarten maken, verbinden en verslepen")
            page.locator("button[aria-label=Meer]").click()
            page.get_by_role("button", name="Nieuw canvas").click()
            title = page.locator(".note-title")
            expect(title).to_be_focused()
            title.fill("Infra-overzicht")
            title.press("Enter")
            board = page.locator(".canvas-board")
            box = board.bounding_box()
            board.dblclick(position={"x": 120, "y": 120})
            page.locator(".canvas-text-editor").fill("**Back-ups** #infra/backup")
            page.locator(".canvas-text-editor").press("Escape")
            text_card = page.locator(".canvas-node.canvas-text")
            expect(text_card).to_contain_text("Back-ups")
            page.get_by_role("button", name="+ Notitie").click()
            page.locator(".canvas-picker input").fill("Grafana")
            page.keyboard.press("Enter")
            file_card = page.locator(".canvas-node.canvas-file")
            expect(file_card.locator(".canvas-file-title")).to_have_text("Grafana runbook")
            # Verbinden: van het bolletje rechts van de tekstkaart naar de notitiekaart
            text_card.hover()
            h = text_card.locator(".canvas-handle-right").bounding_box()
            f = file_card.bounding_box()
            page.mouse.move(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2)
            page.mouse.down()
            page.mouse.move(f["x"] + 40, f["y"] + 60, steps=8)
            page.mouse.up()
            expect(page.locator(".canvas-edge")).to_have_count(1)
            # Verslepen
            t = text_card.bounding_box()
            page.mouse.move(t["x"] + t["width"] / 2, t["y"] + t["height"] / 2)
            page.mouse.down()
            page.mouse.move(t["x"] + t["width"] / 2 - 40, t["y"] + t["height"] / 2 - 90, steps=6)
            page.mouse.up()
            t2 = text_card.bounding_box()
            assert t2["y"] < t["y"] - 50, (t, t2)
            # Dubbelklik op een kaart bewerkt ze (en maakt geen nieuwe kaart)
            text_card.dblclick()
            expect(page.locator(".canvas-text-editor")).to_be_visible()
            page.locator(".canvas-text-editor").press("Escape")
            expect(page.locator(".canvas-node")).to_have_count(2)
            saved(page)
            assert box["width"] > 300
            shot(page, "09-canvas")
            # Het canvas telt mee als backlink van de notitie op de kaart
            open_note(page, "Grafana runbook")
            expect(page.locator(".backlinks")).to_contain_text("Infra-overzicht")

            step("Kanban-bord zoals Obsidian: toevoegen, verslepen, toetsenbord en archief (backlog 191)")
            page.locator("button[aria-label=Meer]").click()
            page.get_by_role("button", name="Nieuw Kanban-bord").click()
            title = page.locator(".note-title")
            expect(title).to_be_focused()
            title.fill("Sprintbord")
            title.press("Enter")
            # Het bord laadt apart (import()), pas als een notitie een bord is.
            lanes = page.locator(".kanban-lane")
            expect(lanes.locator("h2")).to_have_text(["Te doen", "Bezig", "Klaar"], timeout=10_000)
            page.get_by_role("button", name="+ Kaart toevoegen aan Te doen").click()
            new_card = page.get_by_role("textbox", name="Nieuwe kaart in Te doen")
            new_card.fill("Back-up testen")
            new_card.press("Enter")
            new_card.fill("Certificaat vernieuwen, zie [[Grafana runbook]]")
            new_card.press("Enter")
            new_card.press("Escape")
            todo = lanes.nth(0).locator(".kanban-card")
            expect(todo).to_have_count(2)
            # Verslepen naar Klaar, een kolom met **Complete**: de kaart wordt afgevinkt.
            c = todo.first.bounding_box()
            d = lanes.nth(2).locator(".kanban-cards").bounding_box()
            page.mouse.move(c["x"] + c["width"] / 2, c["y"] + c["height"] / 2)
            page.mouse.down()
            page.mouse.move(d["x"] + d["width"] / 2, d["y"] + 8, steps=12)
            expect(page.locator(".kanban-ghost")).to_be_visible()
            page.mouse.up()
            done_cards = lanes.nth(2).locator(".kanban-card")
            expect(done_cards).to_have_count(1)
            expect(done_cards.first).to_contain_text("Back-up testen")
            expect(done_cards.first.locator("input.kanban-check")).to_be_checked()
            # Toetsenbord: Alt+pijl rechts verplaatst, de focus volgt de kaart, spatie vinkt af.
            todo.first.focus()
            page.keyboard.press("Alt+ArrowRight")
            busy = lanes.nth(1).locator(".kanban-card")
            expect(busy).to_have_count(1)
            expect(busy.first).to_be_focused()
            expect(page.locator(".kanban [aria-live]")).to_contain_text("staat nu in Bezig, plaats 1 van 1")
            page.keyboard.press(" ")
            expect(busy.first.locator("input.kanban-check")).to_be_checked()
            saved(page)
            shot(page, "10-kanban")
            a11y_check(page, "notities (kanban-bord)")
            # Dezelfde Markdown als de Kanban-plugin van Obsidian schrijft.
            page.get_by_role("button", name="Naast elkaar").click()
            value = page.locator("textarea.editor").input_value()
            head = "---\n\nkanban-plugin: board\n\n---\n\n## Te doen\n\n\n\n## Bezig\n\n"
            assert value.startswith(head), value
            busy_md = "## Bezig\n\n- [x] Certificaat vernieuwen, zie [[Grafana runbook]]\n\n\n## Klaar"
            assert busy_md in value, value
            assert "## Klaar\n\n**Complete**\n- [x] Back-up testen\n" in value, value
            # Archiveren via het menu van de kaart.
            page.get_by_role("button", name="Bord", exact=True).click()
            page.get_by_role("button", name="Acties voor Back-up testen").click()
            page.get_by_role("button", name="Archiveren").click()
            expect(page.locator(".kanban-archive summary")).to_have_text("Archief (1)")
            expect(done_cards).to_have_count(0)
            saved(page)
            # Een link op een kaart opent de notitie.
            busy.first.locator("a.wikilink").click()
            expect(page.locator(".note-title")).to_have_value("Grafana runbook")
            value = body_of(page, "Sprintbord")
            assert "\n***\n\n## Archive\n\n- [x] Back-up testen" in value, value
            # Kolommen beheren zoals de plugin: toevoegen, verplaatsen, hernoemen, verwijderen.
            page.get_by_role("button", name="Bord", exact=True).click()
            page.get_by_role("button", name="+ Kolom toevoegen").click()
            page.get_by_role("textbox", name="Naam van de kolom").fill("Wachten")
            page.get_by_role("spinbutton", name=re.compile("^Hoogstens zoveel kaarten")).fill("2")
            page.keyboard.press("Enter")
            expect(lanes.locator("h2")).to_have_text(["Te doen", "Bezig", "Klaar", "Wachten"])
            page.get_by_role("button", name="Acties voor kolom Wachten").click()
            page.get_by_role("button", name="Naar links").click()
            expect(lanes.locator("h2")).to_have_text(["Te doen", "Bezig", "Wachten", "Klaar"])
            expect(page.locator(".kanban [aria-live]")).to_contain_text("Wachten staat nu op plaats 3 van 4")
            page.get_by_role("button", name="Acties voor kolom Te doen").click()
            page.get_by_role("button", name="Hernoemen en maximum").click()
            page.get_by_role("textbox", name="Naam van de kolom").fill("Backlog")
            page.keyboard.press("Enter")
            expect(lanes.locator("h2")).to_have_text(["Backlog", "Bezig", "Wachten", "Klaar"])
            a11y_check(page, "notities (kanban-kolommen)")
            shot(page, "10a-kanban-kolommen")
            # Backlog is leeg: verwijderen vraagt niets.
            page.get_by_role("button", name="Acties voor kolom Backlog").click()
            page.get_by_role("button", name="Kolom verwijderen").click()
            expect(lanes.locator("h2")).to_have_text(["Bezig", "Wachten", "Klaar"])
            saved(page)
            value = body_of(page, "Sprintbord")
            assert "## Bezig\n\n- [x] Certificaat vernieuwen" in value, value
            assert "\n\n## Wachten (2)\n\n\n\n## Klaar\n\n**Complete**\n" in value, value
            assert "Te doen" not in value and "Backlog" not in value, value
            assert "\n***\n\n## Archive\n\n- [x] Back-up testen" in value, value

            step("Excalidraw-tekeningen: eigen weergave, export uit Obsidian en ingesloten (backlog 196)")
            page.locator("button[aria-label=Meer]").click()
            page.locator("input[accept='.md,.markdown,.txt,.canvas']").set_input_files(
                [str(drawings / "Schets.excalidraw.md"), str(drawings / "Oud.excalidraw"), str(drawings / "Oud.svg")]
            )
            expect(page.locator(".modal-card")).to_contain_text("1 notitie en 2 bijlagen worden")
            page.locator(".modal-card").get_by_role("button", name="Importeren").click()
            expect(page.locator(".toast")).to_contain_text("1 notities en 2 bijlagen geïmporteerd")
            open_note(page, "Schets.excalidraw")
            page.get_by_role("button", name="Lezen").click()
            preview = page.locator(".preview .md")
            # De tekenmodule laadt apart (import()), pas als een notitie een tekening toont.
            drawing = preview.locator(".excalidraw img.excalidraw-img")
            expect(drawing).to_have_attribute("src", re.compile(r"^data:image/svg\+xml;base64,"), timeout=10_000)
            expect(drawing).to_have_attribute("alt", "Tekening Schets")
            expect(drawing).to_have_js_property("complete", True)
            assert drawing.evaluate("i => i.naturalWidth") > 400  # de browser leest de SVG
            expect(preview.locator(".excalidraw-texts summary")).to_have_text("Tekst in de tekening (3)")
            preview.locator(".excalidraw-texts summary").click()
            expect(preview.locator(".excalidraw-texts li")).to_have_text(["Thuisnetwerk", "Router", "VaultX"])
            expect(preview).to_contain_text("Uitleg bij het netwerk.")
            expect(preview).not_to_contain_text("Excalidraw Data")
            expect(preview).not_to_contain_text("Switch to EXCALIDRAW VIEW")
            expect(page.locator(".outline")).to_have_count(0)  # Inhoud zonder de koppen van de data
            shot(page, "11-excalidraw")
            a11y_check(page, "notities (Excalidraw-tekening)")
            # Ingesloten: de eigen weergave, en voor de oudere tekening de export Oud.svg uit Obsidian.
            page.get_by_role("button", name="+ Nieuw").click()
            title = page.locator(".note-title")
            expect(title).to_be_focused()
            title.fill("Tekeningen")
            title.press("Enter")
            page.get_by_role("button", name="Naast elkaar").click()
            page.locator("textarea.editor").fill("![[Schets.excalidraw|300]]\n\n![[Oud.excalidraw]]\n")
            saved(page)
            embeds = preview.locator(".embed.excalidraw")
            expect(embeds).to_have_count(2)
            expect(embeds.nth(0).locator("img.excalidraw-img")).to_have_attribute("width", "300")
            exported = embeds.nth(1).locator("img.note-img")
            expect(exported).to_have_attribute("src", re.compile(r"^data:image/svg\+xml;base64,"), timeout=15_000)
            expect(exported).to_have_attribute("alt", "Tekening Oud")
            expect(exported).to_have_js_property("naturalWidth", 120)
            expect(embeds.nth(1)).not_to_contain_text("Eenvoudige weergave")
            embeds.nth(0).locator("a.wikilink").click()
            expect(page.locator(".note-title")).to_have_value("Schets.excalidraw")

            step("Eigenschappen bewerken zoals Properties in Obsidian (backlog 250, plugin eigenschappen)")
            page.get_by_role("button", name="+ Nieuw").click()
            title = page.locator(".note-title")
            expect(title).to_be_focused()
            title.fill("Server Pi")
            title.press("Enter")
            page.get_by_role("button", name="Naast elkaar").click()
            editor = page.locator("textarea.editor")
            tail = "# Raspberry Pi\n\nDraait Pi-hole.\n"
            editor.fill(
                "---\n# beheer\ntags:\n  - homelab\naangekocht: 2026-03-01\nactief: true\nlocatie: kelder\n---\n" + tail
            )
            saved(page)
            props = page.get_by_role("region", name="Eigenschappen")
            expect(props.locator("[data-prop]")).to_have_count(4)
            expect(props.locator("[data-prop=aangekocht] .prop-type")).to_have_text("Datum")
            props.get_by_label("Toevoegen aan tags").fill("#pi")
            props.get_by_label("Toevoegen aan tags").press("Enter")
            props.get_by_role("checkbox", name="actief").uncheck()
            props.get_by_role("textbox", name="locatie").fill("zolder")
            props.locator("[data-prop=aangekocht] input").fill("2026-04-02")
            # Een getal toevoegen: een leeg getal leest Obsidian als tekst, dus komt het in .obsidian/types.json.
            props.get_by_role("button", name="Eigenschap toevoegen").click()
            props.get_by_label("Naam van de eigenschap").fill("prijs")
            props.get_by_label("Type", exact=True).select_option("number")
            props.get_by_role("button", name="Toevoegen", exact=True).click()
            prijs = props.get_by_role("spinbutton", name="prijs")
            expect(prijs).to_be_focused()
            a11y_check(page, "notities (eigenschappen)")
            shot(page, "17-eigenschappen")
            props.get_by_role("button", name="locatie weghalen").click()
            expect(props.get_by_role("button", name="prijs weghalen")).to_be_focused()
            # Leeg blijft prijs een getal: het type staat nu in types.json (zonder: tekst).
            expect(props.locator("[data-prop=prijs] .prop-type")).to_have_text("Getal")
            prijs.fill("79.5")
            saved(page)
            # Enkel de regels van die eigenschappen veranderden; commentaar en tekst eronder blijven.
            assert editor.input_value() == (
                "---\n# beheer\ntags:\n  - homelab\n  - pi\naangekocht: 2026-04-02\nactief: false\nprijs: 79.5\n---\n"
                + tail
            ), editor.input_value()
            # In de tekst gewijzigd: de velden volgen.
            editor.fill(editor.input_value().replace("prijs: 79.5", "prijs: 80"))
            expect(prijs).to_have_value("80")
            saved(page)

            step("Bijlagen opruimen: wat geen notitie noemt aanvinken en verwijderen (backlog 257)")
            (importdir / "los.png").write_bytes(png(16, 16, (10, 160, 60)))
            (importdir / "handleiding.pdf").write_bytes(b"%PDF-1.4\n% VaultX-test\n%%EOF\n")
            page.locator("button[aria-label=Meer]").click()
            page.locator("input[accept='.md,.markdown,.txt,.canvas']").set_input_files(
                [str(importdir / "los.png"), str(importdir / "handleiding.pdf")]
            )
            expect(page.locator(".modal-card")).to_contain_text("0 notities en 2 bijlagen worden")
            page.locator(".modal-card").get_by_role("button", name="Importeren").click()
            expect(page.locator(".toast")).to_contain_text("0 notities en 2 bijlagen geïmporteerd")
            page.locator(".side-tabs").get_by_role("button", name="Bijlagen").click()
            expect(page.locator(".attachments .attachment")).to_have_count(7)
            page.get_by_role("button", name="Opruimen…").click()
            dialog = page.get_by_role("dialog", name="Niet gebruikte bijlagen")
            rows = dialog.locator(".cleanup-list li")
            # Niet erbij: wat een notitie gebruikt (foto.png, netwerkschema.png), de export Oud.svg van de
            # tekening Oud.excalidraw, en wat geen media, pdf of document is (wachtwoorden-router.txt).
            expect(rows).to_have_count(2)
            expect(rows.nth(0)).to_contain_text("handleiding.pdf")
            expect(rows.nth(1)).to_contain_text("los.png")
            pdf = dialog.get_by_role("checkbox", name=re.compile("handleiding.pdf"))
            img = dialog.get_by_role("checkbox", name=re.compile("los.png"))
            expect(img).to_be_checked()
            expect(pdf).not_to_be_checked()  # een pdf of document bewaar je soms los
            shot(page, "18-bijlagen-opruimen")
            a11y_check(page, "notities (bijlagen opruimen)")
            pdf.check()
            dialog.get_by_role("button", name="Verwijderen…").click()
            expect(dialog.get_by_role("alert")).to_contain_text("2 bijlagen (")
            dialog.get_by_role("button", name="Ja, 2 bijlagen verwijderen").click()
            expect(dialog.get_by_role("status")).to_contain_text("2 bijlagen verwijderd")
            dialog.locator(".row.end").get_by_role("button", name="Sluiten").click()
            expect(page.locator(".attachments .attachment")).to_have_count(5)
            page.get_by_role("button", name="Opruimen…").click()
            expect(dialog).to_contain_text("Elke bijlage wordt gebruikt")
            dialog.locator(".row.end").get_by_role("button", name="Sluiten").click()
            expect(dialog).to_be_hidden()
            page.locator(".side-tabs").get_by_role("button", name="Bestanden").click()

            step("Server ziet enkel versleutelde tekst")
            notes = page.request.get(f"{ui}/api/v1/me/notes").json()
            # 10 notities + het sjabloon "Dag", de dagnotitie van vandaag (backlog 229), die uit de kalender (239)
            # en Server Pi (250), Paletproef en Herstelplan (commandopalet)
            assert len(notes) == 16 and all(n["content"].startswith("2.") for n in notes), notes
            dsn = DB.replace("postgresql+psycopg://", "postgresql://")
            with psycopg.connect(dsn) as conn:
                rows = conn.execute(
                    "SELECT content FROM vault_notes UNION ALL SELECT content FROM vault_note_versions"
                ).fetchall()
            assert rows
            plains = (
                "Proxmox", "Grafana", "geheim-wifi", "Welkom", "infra", "Certificaten", "Sprintbord", "Thuisnetwerk",
                "Gisteren was", "Journaal", "Raspberry", "zolder",
            )
            for (content,) in rows:
                for plain in (*plains, "kanban", "excalidraw"):
                    assert plain not in content, f"klare tekst '{plain}' in de database"
            print(f"    {len(rows)} versleutelde blobs in de database, geen klare tekst")
            with psycopg.connect(dsn) as conn:
                files = conn.execute("SELECT name, data FROM vault_note_files").fetchall()
            # 5 bijlagen + .obsidian/daily-notes.json (backlog 229) + .obsidian/types.json (backlog 250)
            assert len(files) == 7, files
            for name, data in files:
                assert name.startswith("2.") and "png" not in name and "router" not in name, name
                assert data[0] == 2 and b"PNG" not in data[:64] and b"geheim-router" not in data
                assert b"Journaal" not in data and b"YYYY" not in data and b"prijs" not in data, name
            print(f"    {len(files)} bijlagen in de database, namen en inhoud versleuteld")

            step("Vergrendelen en opnieuw ontgrendelen")
            page.get_by_role("button", name="Vergrendelen").click()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible()
            page.locator("input[type=password]").fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            # + "Dag", de dagnotitie en haar mappen Journaal, jaar en maand (backlog 229) + de dag uit de kalender (239)
            # + "Server Pi" uit de stap met eigenschappen (250) + Paletproef en Herstelplan (commandopalet)
            expect(page.locator(".tree .tree-item")).to_have_count(20, timeout=30_000)
            open_note(page, "Infra-overzicht")
            expect(page.locator(".canvas-node")).to_have_count(2)
            expect(page.locator(".canvas-edge")).to_have_count(1)
            open_note(page, "Sprintbord")
            expect(page.locator(".kanban-lane h2")).to_have_count(3, timeout=10_000)
            expect(page.locator(".kanban-archive summary")).to_have_text("Archief (1)")
            open_note(page, "Tekeningen")
            expect(page.locator(".preview .embed.excalidraw img")).to_have_count(2, timeout=15_000)
            open_note(page, "Wifi thuis")
            page.get_by_role("button", name="Lezen").click()
            expect(page.locator(".preview .secret")).to_have_text("geheim-wifi")
            open_note(page, "Proxmox herstel")
            expect(page.locator(".preview img.note-img")).to_have_count(2, timeout=15_000)

            audit = page.request.get(f"{ui}/api/v1/audit", params={"action": "vault.", "limit": 100}).json()[
                "items"
            ]
            pairs = {(a["action"], a["outcome"]) for a in audit}
            assert ("vault.unlock", "failure") in pairs and ("vault.unlock", "success") in pairs, pairs
            assert ("vault.note.import", "success") in pairs and ("vault.note.trash", "success") in pairs, (
                pairs
            )
            assert ("vault.note.file.upload", "success") in pairs, pairs

            step("Publiceren via een geheime link (backlog 263): enkel de leesbare versie, zonder login")
            page.get_by_role("button", name="Lezen").click()
            page.get_by_role("button", name="Publiceren", exact=True).click()
            dialog = page.get_by_role("dialog", name="Publiceren")
            expect(dialog.get_by_text("1 bijlage komt niet mee, enkel haar naam.")).to_be_visible(timeout=20_000)
            expect(dialog.get_by_label("Titel van de pagina")).to_have_value("Proxmox herstel")
            dialog.get_by_label("Geldig").select_option("7")
            dialog.get_by_role("button", name="Publiceren", exact=True).click()
            link = dialog.get_by_label("Geheime link")
            expect(link).to_have_value(re.compile(rf"^{re.escape(ui)}/gepubliceerd#[A-Za-z0-9_-]{{43}}$"))
            proxmox_url = link.input_value()
            expect(dialog.get_by_text("Gepubliceerd op")).to_be_visible()
            shot(page, "18-publiceren")
            dialog.get_by_role("button", name="Sluiten").click()
            open_note(page, "Wifi thuis")
            page.get_by_role("button", name="Publiceren", exact=True).click()
            dialog = page.get_by_role("dialog", name="Publiceren")
            expect(dialog.get_by_text("1 ||geheim|| stuk komt niet op de pagina.")).to_be_visible(timeout=20_000)
            dialog.get_by_role("button", name="Publiceren", exact=True).click()
            wifi_url = dialog.get_by_label("Geheime link").input_value()
            dialog.get_by_role("button", name="Sluiten").click()
            with psycopg.connect(dsn) as conn:
                pages = [r[0] for r in conn.execute("SELECT html FROM vault_note_publications").fetchall()]
            assert len(pages) == 2 and not any("data-note" in h or "data-file" in h for h in pages), pages
            assert not any("geheim-wifi" in h for h in pages), "het geheim staat in de gepubliceerde versie"

            anon = browser.new_context(viewport={"width": 1100, "height": 900}, locale="nl-BE")
            pub = anon.new_page()
            pub.on("pageerror", lambda e: errors.append(f"gepubliceerd: {e}"))
            pub.on(
                "console",
                lambda m: errors.append(f"gepubliceerd: {m.text}") if "Content Security Policy" in m.text else None,
            )
            pub.goto(proxmox_url)
            expect(pub.get_by_role("heading", name="Proxmox herstel")).to_be_visible(timeout=15_000)
            md = pub.locator("article .md")
            expect(md.locator("img")).to_have_count(3)  # twee bijlagen en het Mermaid-diagram
            expect(md.locator("img").first).to_have_js_property("complete", True)
            assert md.locator("img").first.evaluate("i => i.naturalWidth") > 0
            expect(md.locator("math")).to_have_count(2)
            expect(md.locator("span.wikilink", has_text="Grafana runbook").first).to_be_visible()
            expect(md.locator("[data-note], [data-file], input, button, a.wikilink")).to_have_count(0)
            expect(md.locator("span.file-link", has_text="wachtwoorden-router.txt")).to_be_visible()
            md.locator(".footnote-ref a, sup a").first.click()
            assert pub.url == proxmox_url, pub.url  # een voetnoot vervangt het token in het adres niet
            a11y_check(pub, "gepubliceerde notitie")
            shot(pub, "19-gepubliceerd")
            pub.goto(wifi_url)
            expect(pub.get_by_role("heading", name="Wifi thuis")).to_be_visible(timeout=15_000)
            expect(pub.locator("article .md")).not_to_contain_text("geheim-wifi")
            expect(pub.locator("article .md .secret-omitted")).to_have_text("[verborgen]")

            page.get_by_role("button", name="Meer").click()
            page.get_by_role("button", name="Gepubliceerde notities…").click()
            listing = page.get_by_role("dialog", name="Gepubliceerde notities")
            expect(listing.locator("li")).to_have_count(2)
            expect(listing.locator("li", has_text="Proxmox herstel")).to_contain_text("één keer geopend")
            listing.get_by_role("button", name="Niet meer publiceren: Wifi thuis").click()
            expect(listing.locator("li")).to_have_count(1)
            listing.get_by_role("button", name="Sluiten").click()
            pub.goto(wifi_url)
            pub.reload()
            expect(pub.get_by_role("alert")).to_contain_text("bestaat niet (meer)")
            anon.close()

            step("Server wisselt de inhoud van twee notities om: de browser merkt het")
            with psycopg.connect(dsn) as conn:
                (a, ca), (b, cb) = conn.execute(
                    "SELECT id, content FROM vault_notes WHERE deleted_at IS NULL ORDER BY id LIMIT 2"
                ).fetchall()
                conn.execute("UPDATE vault_notes SET content = %s WHERE id = %s", (cb, a))
                conn.execute("UPDATE vault_notes SET content = %s WHERE id = %s", (ca, b))
            page.reload()
            page.locator("input[type=password]").fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            swapped = page.locator(".warn-box", has_text="2 notities konden niet ontsleuteld worden")
            expect(swapped).to_be_visible(timeout=30_000)
            assert not errors, errors
            browser.close()
        step("OK: notities werken end-to-end en de server ziet enkel versleutelde tekst")
    finally:
        for proc in (vite, backend):
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(importdir, ignore_errors=True)


if __name__ == "__main__":
    main()
