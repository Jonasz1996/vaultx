"""Configs-kluis in Chromium (plugin configs-kluis, backlog 122).

1. Kluis activeren, *Configs-kluis* ontgrendelen (fout en juist master password), lege pagina.
2. Map en bestand maken, typen in de editor met syntax-kleuren (nginx), Tab/Enter springen in,
   Esc en dan Tab verlaat het tekstvak, Ctrl+S bewaart als nieuwe versie.
3. Versies: wijzigingen per versie, verschil met nu, twee willekeurige versies vergelijken, een oude
   versie terugzetten.
4. Zoeken in namen en inhoud, naar de regel springen (gemarkeerd); het pad komt nooit in de URL.
5. Nieuw bestand vanuit een template (via *+ Bestand* en via het ⋯-menu van het template, met
   invulveld {{ naam }} ingevuld), hernoemen, een map verplaatsen (met alles erin), slepen.
6. Zip importeren (binair, te groot en .git blijven buiten), opnieuw importeren toont het verschil
   per bestand en werkt bij met een versie; snelkiezer (Ctrl+O) met recent geopend eerst; alles
   exporteren als zip (scripts uitvoerbaar, lege map mee).
7. Conflict: een ander toestel bewaart intussen; verschil bekijken en toch bewaren.
8. Niet-bewaarde wijzigingen overleven vergrendelen (versleuteld in het tabblad).
9. Prullenbak: bestand en map, terugzetten, leegmaken.
10. PostgreSQL bevat geen klare tekst (geen paden, geen inhoud), de auditlog geen paden; export en
    import staan erin met enkel aantallen.
11. Plugin uit: menu weg, API 404.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/configs_kluis_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import httpx
import psycopg
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

from tests.bw_crypto import (  # noqa: E402
    decrypt,
    encrypt,
    master_key,
    master_password_hash,
    unwrap_user_key,
)

EMAIL = "jonas@example.com"
PASSWORD = "configs-kluis-master-password"
CSRF = {"X-VaultX-CSRF": "1"}

NGINX = """server {
    listen 443 ssl;
    server_name vaultx.example.org;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
    }
}"""

TEMPLATE = """server {
    listen 443 ssl;
    server_name {{ naam }}.example.org;
}"""


def user_key(api: str) -> bytes:
    """De user key zoals een Bitwarden-client hem krijgt (om als 'ander toestel' te bewaren)."""
    mkey = master_key(PASSWORD, EMAIL)
    r = httpx.post(
        f"{api}/identity/connect/token",
        data={
            "grant_type": "password",
            "username": EMAIL,
            "password": master_password_hash(mkey, PASSWORD),
            "client_id": "cli",
            "deviceType": "25",
            "deviceIdentifier": "e2e-configs-python",
            "deviceName": "e2e",
        },
    )
    assert r.status_code == 200, r.text
    return unwrap_user_key(mkey, r.json()["Key"])


def open_doc(content: str, key: bytes) -> dict:
    return json.loads(decrypt(content, key[:32], key[32:]))


def seal_doc(doc: dict, key: bytes) -> str:
    return encrypt(json.dumps(doc).encode(), key[:32], key[32:])


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def editor(page: Page, name: str):
    return page.get_by_label(f"Inhoud van {name}", exact=True)


def dialog(page: Page):
    return page.locator("dialog[open]")


def path_dialog(page: Page, title: str, value: str | None = None, button: str = "Aanmaken") -> None:
    d = dialog(page)
    expect(d.get_by_role("heading", name=title)).to_be_visible()
    if value is not None:
        d.locator("input[list='configs-folders']").fill(value)
    d.get_by_role("button", name=button, exact=True).click()
    expect(d).to_have_count(0)


def tree_item(page: Page, name: str):
    return page.locator(".configs-tree .tree-item", has_text=re.compile(f"^[▾▸]?{re.escape(name)}$"))


def main_menu(page: Page) -> None:
    page.get_by_role("button", name="Meer: importeren, exporteren, prullenbak").click()


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    def shot(page: Page, name: str) -> None:
        if shots:
            page.screenshot(path=str(shots / f"{name}.png"))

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
    work = Path(tempfile.mkdtemp(prefix="vaultx-configs-e2e-"))
    try:
        wait_http(f"{api}/health", "backend")
        wait_http(ui, "webinterface")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            errors: list[str] = []
            ctx = browser.new_context(
                viewport={"width": 1400, "height": 900}, locale="nl-BE", accept_downloads=True
            )
            ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=ui)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None
            )
            page.on("dialog", lambda d: d.accept())

            step("Inloggen, kluis activeren en de Configs-kluis ontgrendelen")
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
            page.get_by_label("Master password", exact=True).fill(PASSWORD)
            page.get_by_label("Herhaal master password").fill(PASSWORD)
            page.get_by_label("Ik begrijp").check()
            page.get_by_role("button", name="Kluis activeren").click()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)
            page.get_by_role("link", name="Configs-kluis").click()
            expect(page.get_by_role("heading", name="Configs-kluis")).to_be_visible()
            page.get_by_label(re.compile("Master password voor")).fill("fout wachtwoord")
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.locator(".error-box")).to_be_visible(timeout=30_000)
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.get_by_role("button", name="Eerste bestand maken")).to_be_visible(timeout=30_000)
            a11y_check(page, "Configs-kluis leeg")
            shot(page, "01-leeg")

            step("Map en bestand maken, typen met kleuren en inspringen, Ctrl+S")
            page.get_by_role("button", name="+ Map").click()
            path_dialog(page, "Nieuwe map", "nginx/sites")
            expect(page.locator("h1.configs-title")).to_have_text("sites")
            expect(page.locator(".configs-crumbs")).to_have_text("Alle configs/nginx")
            page.get_by_role("button", name="+ Bestand hier").click()
            expect(dialog(page).locator("input.mono")).to_have_value("nginx/sites/")
            page.keyboard.type("vaultx.conf")
            dialog(page).get_by_role("button", name="Aanmaken").click()
            box = editor(page, "vaultx.conf")
            expect(box).to_be_visible()
            expect(box).to_be_empty()
            box.fill("server {\n    listen 443 ssl;")
            box.press("Control+End")
            # Enter neemt de inspringing van de vorige regel over, Tab springt in (4 spaties, zoals
            # het bestand al doet).
            page.keyboard.press("Enter")
            page.keyboard.type("location / {")
            page.keyboard.press("Enter")
            page.keyboard.press("Tab")
            page.keyboard.type("proxy_pass http://127.0.0.1:8000;")
            value = box.input_value()
            assert (
                value
                == "server {\n    listen 443 ssl;\n    location / {\n        proxy_pass http://127.0.0.1:8000;"
            ), repr(value)
            box.fill(NGINX)
            expect(page.locator(".code-under [class^='hljs-']").first).to_be_visible()
            assert page.locator(".code-under [class^='hljs-']").count() > 5
            expect(page.locator(".configs-lang select")).to_contain_text("Automatisch (nginx)")
            expect(page.locator(".save-state")).to_have_text("Niet bewaard")
            a11y_check(page, "Configs-kluis editor")
            shot(page, "02-editor")
            box.press("Control+s")
            expect(page.locator(".toast")).to_have_text("Bewaard als versie 2")
            expect(page.locator(".save-state")).to_have_text("Bewaard")
            # Esc en dan Tab verlaat het tekstvak (geen toetsenbordval).
            box.focus()
            page.keyboard.press("Escape")
            page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement?.tagName") != "TEXTAREA"
            assert box.input_value() == NGINX
            page.get_by_role("button", name="Sluiten").click()
            view = page.get_by_role("region", name="Inhoud van vaultx.conf")
            expect(view.locator("[class^='hljs-']").first).to_be_visible()
            assert view.locator(".code-gutter").text_content() == "\n".join(str(i) for i in range(1, 10))
            expect(page.locator(".configs-meta")).to_contain_text("nginx · 9 regels")
            assert "nginx" not in page.url and "vaultx.conf" not in page.url, page.url

            step("Tweede versie, versies vergelijken en een oude terugzetten")
            page.get_by_role("button", name="Bewerken").click()
            editor(page, "vaultx.conf").fill(NGINX.replace("127.0.0.1:8000", "10.0.0.5:8080"))
            page.get_by_role("button", name="Bewaren").click()
            expect(page.locator(".toast")).to_have_text("Bewaard als versie 3")
            page.get_by_role("button", name="Sluiten").click()
            page.get_by_role("button", name="Versies").click()
            versions = dialog(page).locator(".history-list button")
            expect(versions).to_have_count(3)
            expect(versions.nth(0)).to_contain_text("Huidige versie")
            diff = dialog(page).get_by_role("region", name="Wijzigingen in versie 3")
            expect(diff.locator(".diff-del")).to_contain_text("proxy_pass http://127.0.0.1:8000;")
            expect(diff.locator(".diff-add")).to_contain_text("proxy_pass http://10.0.0.5:8080;")
            expect(dialog(page).locator(".diff-stats")).to_have_text("+1 −1 regels")
            versions.nth(1).click()
            expect(
                dialog(page).get_by_role("region", name="Wijzigingen in versie 2").locator(".diff-add")
            ).to_have_count(9)
            dialog(page).get_by_role("button", name="Verschil met nu").click()
            expect(
                dialog(page).get_by_role("region", name="Verschil tussen versie 2 en nu").locator(".diff-add")
            ).to_contain_text("10.0.0.5")
            # Vergelijk met… (backlog 151): de gekozen kant blijft staan als je een andere versie kiest,
            # en het verschil loopt altijd van oud naar nieuw.
            dialog(page).get_by_role("button", name="Vergelijk met…").click()
            dialog(page).get_by_label("Vergelijk versie 2 met").select_option(
                label="de huidige versie (versie 3)"
            )
            versions.nth(2).click()
            expect(dialog(page).get_by_label("Vergelijk versie 1 met")).to_have_value("3")
            expect(
                dialog(page).get_by_role("region", name="Verschil tussen versie 1 en nu").locator(".diff-add")
            ).to_have_count(9)
            versions.nth(0).click()
            dialog(page).get_by_label("Vergelijk versie 3 met").select_option("1")
            expect(
                dialog(page).get_by_text("Rood staat enkel in versie 1, groen enkel in de huidige versie.")
            ).to_be_visible()
            dialog(page).get_by_label("Vergelijk versie 3 met").select_option("2")
            pair = dialog(page).get_by_role("region", name="Verschil tussen versie 2 en nu")
            expect(pair.locator(".diff-del")).to_contain_text("proxy_pass http://127.0.0.1:8000;")
            expect(pair.locator(".diff-add")).to_contain_text("proxy_pass http://10.0.0.5:8080;")
            a11y_check(page, "Configs-kluis versies")
            shot(page, "03-versies")
            versions.nth(1).click()
            dialog(page).get_by_role("button", name="Deze versie terugzetten").click()
            expect(dialog(page)).to_have_count(0)
            expect(page.locator(".toast")).to_have_text("Versie 2 teruggezet als versie 4")
            expect(page.get_by_role("region", name="Inhoud van vaultx.conf")).to_contain_text(
                "127.0.0.1:8000"
            )

            step("Zoeken en naar de regel springen")
            page.get_by_label("Zoeken in alle configs").fill("proxy_set")
            hit = page.locator(".configs-results .result-line", has_text="proxy_set_header")
            expect(hit).to_have_count(1)
            expect(hit.locator("mark")).to_have_text("proxy_set")
            hit.click()
            expect(page).to_have_url(re.compile(r"regel=7"))
            expect(page.locator(".code-mark")).to_be_visible()
            a11y_check(page, "Configs-kluis zoeken")
            shot(page, "04-zoeken")
            page.get_by_label("Zoeken in alle configs").fill("")

            step("Template, kopie, hernoemen, map verplaatsen en slepen")
            page.get_by_role("button", name="+ Bestand", exact=True).click()
            path_dialog(page, "Nieuw bestand", "templates/nginx-site.conf")
            editor(page, "nginx-site.conf").fill(TEMPLATE)
            page.get_by_role("button", name="Bewaren").click()
            expect(page.locator(".toast")).to_have_text("Bewaard als versie 2")
            page.get_by_role("button", name="Sluiten").click()
            tree_item(page, "Alle configs").click()
            expect(page.locator("h1.configs-title")).to_have_text("Alle configs")
            page.get_by_role("button", name="+ Bestand", exact=True).click()
            d = dialog(page)
            d.get_by_label("Beginnen met").select_option(label="Template templates/nginx-site.conf")
            expect(d.get_by_label("naam", exact=True)).to_be_visible()
            d.get_by_role("button", name="Annuleren").click()
            expect(d).to_have_count(0)
            # Backlog 139: vanuit het template zelf, met het template al gekozen en een voorstel
            # voor het pad zonder de map templates.
            tree_item(page, "nginx-site.conf").click()
            page.get_by_role("button", name="Meer acties voor dit bestand").click()
            page.get_by_role("button", name="Nieuw bestand uit dit template…").click()
            d = dialog(page)
            expect(d.locator("input[list='configs-folders']")).to_have_value("nginx-site.conf")
            expect(d.get_by_label("Beginnen met").locator("option:checked")).to_have_text(
                "Template templates/nginx-site.conf"
            )
            # Backlog 129: {{ naam }} is een invulveld; het nieuwe bestand krijgt de waarde.
            expect(d.get_by_role("checkbox", name="Het invulveld invullen")).to_be_checked()
            d.get_by_label("naam", exact=True).fill("wiki")
            a11y_check(page, "Configs-kluis nieuw uit template")
            shot(page, "04b-invulvelden")
            path_dialog(page, "Nieuw bestand", "nginx/sites/wiki.conf")
            expect(editor(page, "wiki.conf")).to_have_value(TEMPLATE.replace("{{ naam }}", "wiki"))
            page.get_by_role("button", name="Sluiten").click()
            page.get_by_role("button", name="Meer acties voor dit bestand").click()
            page.get_by_role("button", name="Hernoemen of verplaatsen…").click()
            path_dialog(page, "Hernoemen of verplaatsen", "nginx/sites/wiki.example.conf", "Verplaatsen")
            expect(page.locator("h1.configs-title")).to_have_text("wiki.example.conf")
            page.get_by_role("button", name="Meer acties voor dit bestand").click()
            page.get_by_role("button", name="Kopie maken…").click()
            expect(dialog(page).locator("input.mono")).to_have_value("nginx/sites/wiki.example (2).conf")
            path_dialog(page, "Kopie maken", None, "Kopie maken")
            expect(page.locator("h1.configs-title")).to_have_text("wiki.example (2).conf")
            tree_item(page, "nginx").click()
            page.get_by_role("button", name="Hernoemen of verplaatsen…").click()
            path_dialog(page, "Map hernoemen of verplaatsen", "web/nginx", "Verplaatsen")
            expect(page.locator("h1.configs-title")).to_have_text("nginx")
            expect(page.locator(".configs-crumbs")).to_have_text("Alle configs/web")
            expect(tree_item(page, "vaultx.conf")).to_have_attribute("title", "web/nginx/sites/vaultx.conf")
            # Slepen naar een map (HTML5 drag-and-drop met een echte DataTransfer).
            dt = page.evaluate_handle("() => new DataTransfer()")
            tree_item(page, "wiki.example (2).conf").dispatch_event("dragstart", {"dataTransfer": dt})
            tree_item(page, "templates").dispatch_event("dragover", {"dataTransfer": dt})
            expect(tree_item(page, "templates")).to_have_class(re.compile(r"\bdrop\b"))
            tree_item(page, "templates").dispatch_event("drop", {"dataTransfer": dt})
            expect(tree_item(page, "wiki.example (2).conf")).to_have_attribute(
                "title", "templates/wiki.example (2).conf", timeout=10_000
            )

            step("Zip importeren (binair, te groot en .git blijven buiten) en opnieuw importeren")
            tree_item(page, "Alle configs").click()
            first = make_zip(
                {
                    "server/nginx.conf": b"worker_processes auto;\n",
                    "server/scripts/backup.sh": b"#!/bin/sh\npg_dump vaultx > /var/backups/vaultx.sql\n",
                    "server/.env": b"DB_PASSWORD=geheim-config-wachtwoord\n",
                    "server/logo.png": b"\x89PNG\r\n\x1a\n\x00\x00\x00",
                    "server/big.log": b"x" * (600 * 1024),
                    "server/.git/config": b"[core]\n",
                }
            )
            (work / "eerste.zip").write_bytes(first)
            main_menu(page)
            page.locator("label", has_text="Zip importeren…").locator("input[type=file]").set_input_files(
                str(work / "eerste.zip")
            )
            plan = dialog(page)
            expect(plan.locator(".configs-plan")).to_contain_text("3 nieuwe bestanden")
            expect(plan.locator(".configs-plan")).to_contain_text("1 uit .git")
            expect(plan.locator("summary")).to_have_text("2 niet geïmporteerd")
            plan.locator("summary").click()
            expect(plan.locator(".configs-skipped")).to_contain_text("server/logo.png: geen tekstbestand")
            expect(plan.locator(".configs-skipped")).to_contain_text("server/big.log: groter dan 512 KiB")
            a11y_check(page, "Configs-kluis importeren")
            shot(page, "05-importeren")
            plan.get_by_role("button", name="3 importeren").click()
            expect(page.locator(".toast")).to_have_text("3 nieuw, 0 bijgewerkt")
            expect(tree_item(page, "backup.sh")).to_have_attribute("title", "server/scripts/backup.sh")
            second = make_zip(
                {
                    "server/nginx.conf": b"worker_processes 4;\n",
                    "server/scripts/backup.sh": b"#!/bin/sh\npg_dump vaultx > /var/backups/vaultx.sql\n",
                    "server/cron/backup.timer": b"[Timer]\nOnCalendar=daily\n",
                }
            )
            (work / "tweede.zip").write_bytes(second)
            main_menu(page)
            page.locator("label", has_text="Zip importeren…").locator("input[type=file]").set_input_files(
                str(work / "tweede.zip")
            )
            plan = dialog(page)
            expect(plan.locator(".configs-plan")).to_contain_text("1 nieuw bestand")
            expect(plan.locator(".configs-plan")).to_contain_text(
                "1 bestaand bestand met een andere inhoud: wordt bijgewerkt"
            )
            expect(plan.locator(".configs-plan")).to_contain_text("1 ongewijzigd")
            # Backlog 140: per bestand het verschil, voor je op Importeren klikt.
            plan.get_by_text("Verschil per bestand bekijken").click()
            item = plan.locator(".configs-diff-list summary", has_text="server/nginx.conf")
            expect(item).to_contain_text("2 → 2 regels")
            item.click()
            diff = plan.get_by_role("region", name="Verschil in server/nginx.conf")
            expect(diff.locator(".diff-del")).to_contain_text("worker_processes auto;")
            expect(diff.locator(".diff-add")).to_contain_text("worker_processes 4;")
            a11y_check(page, "Configs-kluis verschil bij importeren")
            shot(page, "05b-importverschil")
            plan.get_by_role("button", name="2 importeren").click()
            expect(page.locator(".toast")).to_have_text("1 nieuw, 1 bijgewerkt")
            tree_item(page, "nginx.conf").click()
            expect(page.locator(".configs-meta")).to_contain_text("versie 2")
            expect(page.get_by_role("region", name="Inhoud van nginx.conf")).to_contain_text(
                "worker_processes 4;"
            )
            # Backlog 144: Ctrl+O, recent geopende bestanden eerst (het open bestand zelf niet).
            page.keyboard.press("Control+o")
            box = page.get_by_role("combobox", name="Bestand zoeken op naam of pad")
            expect(box).to_be_focused()
            listbox = page.get_by_role("listbox", name="Bestanden")
            options = listbox.get_by_role("option")
            expect(options.first).to_contain_text("wiki.example (2).conf")
            expect(options.first).to_contain_text("templates · recent geopend")
            expect(listbox).not_to_contain_text("nginx.conf")
            a11y_check(page, "Configs-kluis snelkiezer")
            shot(page, "05c-snelkiezer")
            box.fill("backup")
            expect(options).to_have_count(2)
            expect(options.first).to_contain_text("backup.sh")
            page.keyboard.press("Enter")
            expect(page.locator("h1.configs-title")).to_have_text("backup.sh")

            step("Twee bestanden vergelijken: Vergelijk met ander bestand… (backlog 161)")
            tree_item(page, "vaultx.conf").click()
            page.get_by_role("button", name="Meer acties voor dit bestand").click()
            page.get_by_role("button", name="Vergelijk met ander bestand…").click()
            box = page.get_by_role("combobox", name="Bestand zoeken op naam of pad")
            expect(box).to_be_focused()
            listbox = page.get_by_role("listbox", name="Bestanden")
            box.fill("vaultx")
            expect(page.get_by_text("Geen bestand gevonden.")).to_be_visible()  # nooit met zichzelf
            box.fill("wiki.example.conf")
            expect(listbox.get_by_role("option").first).to_contain_text("wiki.example.conf")
            page.keyboard.press("Enter")
            d = dialog(page)
            expect(d).to_contain_text("vaultx.conf en wiki.example.conf vergelijken")
            first, second = "web/nginx/sites/vaultx.conf", "web/nginx/sites/wiki.example.conf"
            diff = d.get_by_role("region", name=f"Verschil tussen {first} en {second}")
            expect(diff.locator(".diff-add")).to_contain_text(["server_name wiki.example.org;"])
            expect(diff.locator(".diff-del").first).to_contain_text("server_name vaultx.example.org;")
            a11y_check(page, "Configs-kluis twee bestanden vergelijken")
            shot(page, "05d-twee-bestanden")
            d.get_by_role("button", name="Omwisselen").click()
            expect(d.get_by_role("region", name=f"Verschil tussen {second} en {first}")).to_be_visible()
            d.get_by_role("button", name="wiki.example.conf openen").click()
            expect(page.locator("h1.configs-title")).to_have_text("wiki.example.conf")

            step("Alles exporteren als zip")
            main_menu(page)
            with page.expect_download() as dl:
                page.get_by_role("button", name="Alles exporteren (zip)").click()
            exported = zipfile.ZipFile(dl.value.path())
            names = sorted(exported.namelist())
            assert names == [
                "server/.env",
                "server/cron/backup.timer",
                "server/nginx.conf",
                "server/scripts/backup.sh",
                "templates/nginx-site.conf",
                "templates/wiki.example (2).conf",
                "web/nginx/sites/vaultx.conf",
                "web/nginx/sites/wiki.example.conf",
            ], names
            assert exported.read("web/nginx/sites/vaultx.conf").decode() == NGINX
            mode = exported.getinfo("server/scripts/backup.sh").external_attr >> 16
            assert stat.S_IMODE(mode) == 0o755 and stat.S_ISREG(mode), oct(mode)
            assert stat.S_IMODE(exported.getinfo("server/.env").external_attr >> 16) == 0o644

            step("Conflict: een ander toestel bewaart intussen")
            key = user_key(api)
            tree_item(page, "vaultx.conf").click()
            page.get_by_role("button", name="Bewerken").click()
            editor(page, "vaultx.conf").fill(NGINX.replace("listen 443 ssl;", "listen 8443 ssl;"))
            listed = page.request.get(f"{ui}/api/v1/me/configs").json()
            target = next(
                f for f in listed if open_doc(f["content"], key)["path"] == "web/nginx/sites/vaultx.conf"
            )
            other = open_doc(target["content"], key)
            other["body"] = NGINX.replace(
                "server_name vaultx.example.org;", "server_name vaultx.example.net;"
            )
            r = page.request.put(
                f"{ui}/api/v1/me/configs/{target['id']}",
                data={"content": seal_doc(other, key), "base_revision": target["revision"]},
                headers=CSRF,
            )
            assert r.status == 200, r.text()
            theirs = target["revision"] + 1
            page.get_by_role("button", name="Bewaren").click()
            banner = page.locator(".configs-conflict")
            expect(banner).to_contain_text(f"Dit bestand werd intussen elders bewaard (versie {theirs},")
            banner.get_by_role("button", name="Verschil bekijken").click()
            conflict = dialog(page).get_by_role(
                "region", name="Verschil tussen de server en jouw wijzigingen"
            )
            expect(conflict.locator(".diff-del", has_text="server_name vaultx.example.net;")).to_have_count(1)
            expect(conflict.locator(".diff-add", has_text="listen 8443 ssl;")).to_have_count(1)
            expect(conflict.locator(".diff-add", has_text="server_name vaultx.example.org;")).to_have_count(1)
            a11y_check(page, "Configs-kluis conflict")
            shot(page, "06-conflict")
            dialog(page).get_by_role("button", name="Sluiten").click()
            banner.get_by_role("button", name="Toch mijn versie bewaren").click()
            expect(page.locator(".toast")).to_have_text(f"Bewaard als versie {theirs + 1}")
            expect(banner).to_have_count(0)
            history = page.request.get(f"{ui}/api/v1/me/configs/{target['id']}/versions").json()
            assert [v["revision"] for v in history][:2] == [theirs, theirs - 1], history
            assert "vaultx.example.net" in open_doc(history[0]["content"], key)["body"]

            step("Niet-bewaarde wijzigingen overleven vergrendelen")
            editor(page, "vaultx.conf").fill(NGINX + "\n# nog niet bewaard")
            page.wait_for_timeout(1000)
            page.get_by_role("button", name="Vergrendelen").click()
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            recovered = page.locator(".configs-recovered")
            expect(recovered).to_contain_text(
                "Niet-bewaarde wijzigingen aan web/nginx/sites/vaultx.conf", timeout=30_000
            )
            recovered.get_by_role("button", name="Verder bewerken").click()
            expect(editor(page, "vaultx.conf")).to_have_value(NGINX + "\n# nog niet bewaard")
            page.get_by_role("button", name="Annuleren").click()
            expect(page.get_by_role("button", name="Bewerken")).to_be_visible()
            assert page.evaluate("sessionStorage.getItem('vaultx.configs.concept')") is None
            stored = page.evaluate("Object.values(sessionStorage).join(' ')")
            assert "nog niet bewaard" not in stored

            step("Prullenbak: bestand en map, terugzetten en leegmaken")
            tree_item(page, "nginx.conf").click()
            page.get_by_role("button", name="Meer acties voor dit bestand").click()
            page.get_by_role("button", name="Naar de prullenbak").click()
            expect(page.locator(".toast")).to_have_text("nginx.conf staat in de prullenbak")
            tree_item(page, "templates").click()
            page.get_by_role("button", name="Map naar de prullenbak").click()
            expect(page.locator(".toast")).to_have_text("Map templates staat in de prullenbak")
            main_menu(page)
            page.get_by_role("button", name="Prullenbak (3)").click()
            rows = page.locator(".trash tbody tr")
            expect(rows).to_have_count(3)
            a11y_check(page, "Configs-kluis prullenbak")
            shot(page, "07-prullenbak")
            rows.filter(has_text="server/nginx.conf").get_by_role("button", name="Terugzetten").click()
            expect(rows).to_have_count(2)
            page.get_by_role("button", name="Prullenbak leegmaken").click()
            expect(page.locator(".trash")).to_contain_text("De prullenbak is leeg.")
            expect(tree_item(page, "nginx.conf")).to_have_count(1)
            expect(tree_item(page, "templates")).to_have_count(0)

            step("De server ziet geen paden en geen inhoud")
            dsn = DB.replace("postgresql+psycopg://", "postgresql://")
            with psycopg.connect(dsn) as conn:
                rows_db = conn.execute(
                    "SELECT content FROM vault_config_files"
                    " UNION ALL SELECT content FROM vault_config_versions"
                ).fetchall()
                audit = conn.execute(
                    "SELECT action, details::text FROM audit_logs WHERE action LIKE 'vault.config.%'"
                ).fetchall()
            assert len(rows_db) >= 10, len(rows_db)
            for (content,) in rows_db:
                assert re.match(r"^2\.[A-Za-z0-9+/=]+\|", content), content[:40]
                for plain in (
                    "nginx",
                    "vaultx.conf",
                    "proxy_pass",
                    "geheim-config-wachtwoord",
                    "backup",
                    "server",
                ):
                    assert plain not in content, f"klare tekst '{plain}' in de database"
            actions = {a for a, _ in audit}
            assert {
                "vault.config.create",
                "vault.config.import",
                "vault.config.import.done",
                "vault.config.export",
                "vault.config.trash",
                "vault.config.restore",
                "vault.config.delete",
            } <= actions, actions
            for _, details in audit:
                assert "nginx" not in details and "server/" not in details, details
            # Backlog 130: export en import met enkel aantallen.
            reported = [(a, json.loads(d)) for a, d in audit]
            assert ("vault.config.export", {"count": 8, "scope": "alles"}) in reported, reported
            done = {"created": 1, "updated": 1, "unchanged": 1, "skipped": 0}
            assert ("vault.config.import.done", done) in reported, reported
            print(f"    {len(rows_db)} versleutelde blobs, {len(audit)} auditregels zonder paden")

            step("Plugin uit: menu weg en API 404, daarna weer aan")
            r = ctx.request.put(
                f"{ui}/api/v1/plugins", data={"changes": {"configs-kluis": False}}, headers=CSRF
            )
            assert r.status == 200, r.text()
            assert ctx.request.get(f"{ui}/api/v1/me/configs").status == 404
            page.goto(f"{ui}/vault")
            expect(page.get_by_role("heading", name="Mijn kluis")).to_be_visible()
            expect(page.get_by_role("link", name="Notities")).to_be_visible()
            expect(page.get_by_role("link", name="Configs-kluis")).to_have_count(0)
            r = ctx.request.put(
                f"{ui}/api/v1/plugins", data={"changes": {"configs-kluis": None}}, headers=CSRF
            )
            assert r.status == 200, r.text()
            assert ctx.request.get(f"{ui}/api/v1/me/configs").status == 200

            assert not errors, errors
            browser.close()
        print("OK: Configs-kluis end-to-end")
    finally:
        backend.terminate()
        vite.terminate()
        fake.stop()
        backend.wait(timeout=10)
        vite.wait(timeout=10)


if __name__ == "__main__":
    main()
