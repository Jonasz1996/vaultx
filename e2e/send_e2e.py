"""Send openen in Chromium, zonder account (backlog 23, 36 en 119).

Een Bitwarden-client (hier Python met dezelfde crypto) maakt drie tekst-Sends: gewoon, met
wachtwoord en verborgen tekst, en eentje die maar één keer open mag. Een bezoeker zonder sessie
opent de links zoals de apps ze maken (``/#/send/<id>/<sleutel>``) met de productie-CSP. De test
controleert de ontsleutelde tekst, het wachtwoord (fout en juist), het maximum aantal keer openen
(eerst een klik), en dat de sleutel enkel in het #-deel van de URL blijft. Daarna in de webkluis:
een Send en een bestand maken, en een kluisitem delen via een eenmalige link (velden met een
kopieerknop, daarna gewist, zichtbaar in het overzicht van links).

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/send_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402
from shared_vault_e2e import PASSWORD, Bob, login  # noqa: E402

from tests.bw_crypto import encrypt  # noqa: E402


def make_send(owner: Bob, api: str, text: str, name: str, **extra) -> tuple[str, str]:
    """Maakt een Send zoals de Bitwarden-clients; geeft (accessId, link-sleutel)."""
    seed = os.urandom(16)
    key = HKDF(algorithm=hashes.SHA256(), length=64, salt=b"bitwarden-send", info=b"send").derive(seed)
    password = extra.pop("password", None)
    body = {
        "type": 0,
        "name": encrypt(name.encode(), key[:32], key[32:]),
        "notes": None,
        # De sleutel versleuteld met de user key, zoals de clients.
        "key": encrypt(seed, owner.account.user_key[:32], owner.account.user_key[32:]),
        "text": {"text": encrypt(text.encode(), key[:32], key[32:]), "hidden": extra.pop("hidden", False)},
        "deletionDate": (datetime.now(UTC) + timedelta(days=3)).isoformat(),
        "expirationDate": None,
        "maxAccessCount": extra.pop("max_access", None),
        "password": (
            base64.b64encode(hashlib.pbkdf2_hmac("sha256", password.encode(), seed, 100_000, 32)).decode()
            if password
            else None
        ),
        "disabled": False,
        "hideEmail": False,
    }
    r = httpx.post(f"{api}/api/sends", json=body, headers=owner.headers)
    assert r.status_code == 200, r.text
    return r.json()["accessId"], base64.urlsafe_b64encode(seed).decode().rstrip("=")


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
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
    try:
        wait_http(f"{api}/health", "backend")
        wait_http(ui, "webinterface")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            owner_ctx = browser.new_context(locale="nl-BE")
            owner_page = owner_ctx.new_page()
            step("Jonas activeert zijn kluis en maakt drie Sends met een Bitwarden-client")
            login(fake, owner_page, ui, "jonas", [])
            jonas = Bob(api, owner_ctx, ui, "jonas")
            plain = make_send(jonas, api, "wifi gasten: zomer-2026\ntweede regel", "Wifi")
            locked = make_send(jonas, api, "pin kluis: 4321", "Pincode", password="geheim", hidden=True)
            once = make_send(jonas, api, "eenmalig", "Eenmalig", max_access=1)

            errors: list[str] = []
            ctx = browser.new_context(
                viewport={"width": 420, "height": 800},
                locale="nl-BE",
                permissions=["clipboard-read", "clipboard-write"],
            )
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

            def open_link(link: tuple[str, str]) -> None:
                page.goto(f"{ui}/#/send/{link[0]}/{link[1]}")
                expect(page).to_have_url(f"{ui}/send#/send/{link[0]}/{link[1]}")

            def shot(p: Page, name: str) -> None:
                if shots:
                    p.screenshot(path=str(shots / f"{name}.png"), full_page=True)

            step("Bezoeker zonder account opent de gewone Send")
            open_link(plain)
            box = page.get_by_label("Inhoud van de Send")
            try:
                expect(box).to_be_visible(timeout=15_000)
            except AssertionError:
                raise SystemExit(f"Send niet geopend: {page.inner_text('body')!r} {errors}") from None
            expect(box).to_have_value("wifi gasten: zomer-2026\ntweede regel", timeout=15_000)
            expect(page.get_by_role("heading", name="Wifi")).to_be_visible()
            expect(page.get_by_text("Gedeeld door jonas@example.com")).to_be_visible()
            shot(page, "01-send-geopend")

            step("Send met wachtwoord: eerst fout, dan juist; verborgen tekst pas na Tonen")
            open_link(locked)
            pw_field = page.get_by_label("Wachtwoord van de Send")
            expect(pw_field).to_be_visible(timeout=15_000)
            pw_field.fill("fout")
            page.get_by_role("button", name="Openen").click()
            expect(page.get_by_role("alert")).to_contain_text("Fout wachtwoord", timeout=15_000)
            shot(page, "02-fout-wachtwoord")
            pw_field.fill("geheim")
            page.get_by_role("button", name="Openen").click()
            # "label: waarde" wordt een veld met een eigen kopieerknop.
            field = page.get_by_label("pin kluis", exact=True)
            expect(field).to_be_visible(timeout=15_000)
            assert "4321" not in field.input_value(), "verborgen tekst meteen zichtbaar"
            page.get_by_role("button", name="Tonen").click()
            expect(field).to_have_value("4321")
            shot(page, "03-wachtwoord-juist")

            step("Send die maar één keer open mag: eerst een klik (geen linkvoorbeeld dat hem opgebruikt)")
            open_link(once)
            expect(page.get_by_text("Deze link werkt nog maar één keer")).to_be_visible(timeout=15_000)
            expect(page.get_by_label("Inhoud van de Send")).to_have_count(0)
            page.get_by_role("button", name="Openen").click()
            expect(page.get_by_label("Inhoud van de Send")).to_have_value("eenmalig", timeout=15_000)
            page.reload()
            expect(page.get_by_role("alert")).to_contain_text("bestaat niet meer", timeout=15_000)
            shot(page, "04-eenmalig-weg")

            step("Onvolledige link: duidelijke melding")
            page.goto(f"{ui}/#/send/{plain[0]}")
            expect(page.get_by_text("Deze link is onvolledig")).to_be_visible(timeout=15_000)

            sends = httpx.get(f"{api}/api/sends", headers=jonas.headers).json()["data"]
            counts = sorted(s["accessCount"] for s in sends)
            assert counts == [1, 1, 1], counts
            # Enkel de verwachte 400/404's van de mislukte pogingen; geen JavaScript- of CSP-fouten.
            unexpected = [e for e in errors if "status of 400" not in e and "status of 404" not in e]
            assert not unexpected, unexpected

            step("Bezoeker met een Engelse browser: de pagina volgt de taal van de browser")
            en_ctx = browser.new_context(viewport={"width": 420, "height": 800}, locale="en-US")
            en_page = en_ctx.new_page()
            en_page.goto(f"{ui}/#/send/{locked[0]}/{locked[1]}")
            en_field = en_page.get_by_label("Password of the Send")
            expect(en_field).to_be_visible(timeout=15_000)
            en_field.fill("fout")
            en_page.get_by_role("button", name="Open", exact=True).click()
            expect(en_page.get_by_role("alert")).to_contain_text("Wrong password", timeout=15_000)
            expect(en_page.locator("body")).not_to_contain_text("Wachtwoord")
            en_page.goto(f"{ui}/#/send/{plain[0]}")
            expect(en_page.get_by_text("This link is incomplete")).to_be_visible(timeout=15_000)
            en_ctx.close()

            step("Jonas maakt zelf een Send in de webkluis en kopieert de link")
            owner_page.goto(f"{ui}/vault")
            expect(owner_page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)
            owner_page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            owner_page.get_by_role("button", name="Ontgrendelen").click()
            owner_page.get_by_role("button", name="Sends…").click()
            dialog = owner_page.locator("dialog[open]")
            expect(dialog.get_by_text("Wifi", exact=True)).to_be_visible(timeout=30_000)
            dialog.get_by_label("Naam", exact=True).fill("Router admin")
            dialog.get_by_label("Tekst", exact=True).fill("router-pw-2026")
            dialog.get_by_label("Hoogstens zo vaak openen").fill("1")
            dialog.get_by_label("Wachtwoord (optioneel)").fill("kelder")
            dialog.get_by_role("button", name="Send maken").click()
            link = dialog.get_by_label("Link om te delen").input_value(timeout=30_000)
            assert link.startswith(f"{ui}/#/send/"), link
            expect(dialog.get_by_text("Router admin")).to_be_visible()
            shot(owner_page, "05-send-in-webkluis")
            a11y_check(owner_page, "Sends in de webkluis")

            page.goto(link)
            page.get_by_label("Wachtwoord van de Send").fill("kelder")
            page.get_by_role("button", name="Openen").click()
            expect(page.get_by_label("Inhoud van de Send")).to_have_value("router-pw-2026", timeout=15_000)

            owner_page.get_by_role("button", name="Sluiten").first.click()
            owner_page.get_by_role("button", name="Sends…").click()
            dialog = owner_page.locator("dialog[open]")
            row = dialog.locator("li", has_text="Router admin")
            expect(row.get_by_text("opgebruikt", exact=True)).to_be_visible(timeout=30_000)
            row.get_by_role("button", name="Router admin verwijderen").click()
            expect(dialog.get_by_text("Router admin")).to_have_count(0, timeout=30_000)

            step("Jonas deelt een bestand via de webkluis; de bezoeker downloadt het ontsleuteld")
            dialog.get_by_label("Naam", exact=True).fill("Offerte")
            dialog.get_by_label("Bestand delen").check()
            dialog.get_by_label("Bestand om te delen").set_input_files(
                files=[
                    {"name": "offerte.txt", "mimeType": "text/plain", "buffer": b"offerte 2026: 1234 euro"}
                ]
            )
            dialog.get_by_role("button", name="Send maken").click()
            file_link = dialog.get_by_label("Link om te delen").input_value(timeout=30_000)
            expect(dialog.get_by_text("offerte.txt")).to_be_visible(timeout=30_000)
            shot(owner_page, "06-bestand-send")
            page.goto("about:blank")  # nieuwe pagina, geen hash-wissel binnen dezelfde
            page.goto(file_link)
            expect(page.get_by_text("offerte.txt")).to_be_visible(timeout=15_000)
            with page.expect_download() as dl:
                page.get_by_role("button", name="Downloaden").click()
            download = dl.value
            assert download.suggested_filename == "offerte.txt", download.suggested_filename
            with open(download.path(), "rb") as fh:
                assert fh.read() == b"offerte 2026: 1234 euro"
            shot(page, "07-bestand-gedownload")
            a11y_check(page, "publieke Send-pagina")
            sends = httpx.get(f"{api}/api/sends", headers=jonas.headers).json()["data"]
            offerte = next(s for s in sends if s["type"] == 1)
            assert offerte["accessCount"] == 1, offerte

            step("Jonas deelt een kluisitem via een eenmalige link")
            owner_page.get_by_role("button", name="Sluiten").first.click()
            owner_page.get_by_role("button", name="+ Nieuw").click()
            owner_page.get_by_role("menuitem", name="Login").click()
            owner_page.get_by_label("Naam", exact=True).fill("Router")
            owner_page.get_by_label("Gebruikersnaam", exact=True).fill("admin")
            owner_page.get_by_label("Wachtwoord", exact=True).fill("router-pw: 2026")
            owner_page.get_by_label("Website 1", exact=True).fill("https://router.lan")
            owner_page.get_by_role("button", name="Opslaan").click()
            detail = owner_page.locator(".wv-detail")
            expect(detail.get_by_role("heading", name="Router")).to_be_visible(timeout=30_000)
            detail.get_by_role("button", name="Delen via link…").click()
            dialog = owner_page.locator("dialog[open]")
            expect(dialog.get_by_role("checkbox", name=re.compile("^Gebruikersnaam"))).to_be_checked()
            expect(dialog.get_by_role("checkbox", name=re.compile("^Wachtwoord"))).to_be_checked()
            assert "router-pw" not in dialog.inner_text(), "wachtwoord leesbaar in de keuzelijst"
            expect(dialog.get_by_role("checkbox", name=re.compile("^Eenmalig"))).to_be_checked()
            a11y_check(owner_page, "Delen via link")
            shot(owner_page, "08a-item-delen-keuze")
            dialog.get_by_role("button", name="Link maken").click()
            share_link = dialog.get_by_label("Link om te delen").input_value(timeout=30_000)
            assert share_link.startswith(f"{ui}/#/send/"), share_link
            expect(dialog.get_by_text("Hij werkt één keer")).to_be_visible()
            shot(owner_page, "08-item-delen")

            step("De bezoeker opent de link na een klik en kopieert het wachtwoord apart")
            page.goto("about:blank")
            page.goto(share_link)
            expect(page.get_by_text("Deze link werkt maar één keer")).to_be_visible(timeout=15_000)
            shot(page, "09-eenmalig-bevestigen")
            page.get_by_role("button", name="Openen").click()
            secret = page.get_by_label("Wachtwoord", exact=True)
            expect(secret).to_have_value(re.compile("^•+$"), timeout=15_000)  # pas na Tonen leesbaar
            expect(page.get_by_label("Gebruikersnaam", exact=True)).to_be_visible()
            page.get_by_role("button", name="Kopiëren: Wachtwoord").click()
            assert page.evaluate("navigator.clipboard.readText()") == "router-pw: 2026"
            page.get_by_role("button", name="Tonen").click()
            expect(secret).to_have_value("router-pw: 2026")
            expect(page.get_by_label("Website", exact=True)).to_have_value("https://router.lan")
            expect(page.get_by_text("Deze link was eenmalig")).to_be_visible()
            shot(page, "10-eenmalig-geopend")
            a11y_check(page, "gedeeld kluisitem")
            page.reload()
            expect(page.get_by_role("alert")).to_contain_text("bestaat niet meer", timeout=15_000)

            step("In het overzicht: niet meer open, inhoud gewist; op de server is de tekst weg")
            dialog.get_by_role("button", name="Klaar").click()
            owner_page.get_by_role("button", name="Sends…").click()
            dialog = owner_page.locator("dialog[open]")
            row = dialog.locator("li", has_text="Router")
            expect(row.get_by_text("geopend, inhoud gewist")).to_be_visible(timeout=30_000)
            expect(row.get_by_text("eenmalig", exact=True)).to_be_visible()
            expect(dialog.get_by_role("heading", name="Open links (3)")).to_be_visible()
            shot(owner_page, "11-overzicht-links")
            a11y_check(owner_page, "overzicht van links")
            sends = httpx.get(f"{api}/api/sends", headers=jonas.headers).json()["data"]
            router = next(
                s
                for s in sends
                if s["maxAccessCount"] == 1
                and s["type"] == 0
                and s["accessCount"] == 1
                and s["text"]["text"] is None
            )
            assert router["text"] == {"text": None, "hidden": True}, router
            step(
                "OK: Sends openen in de browser werkt, met wachtwoord, maximum, bestanden en eenmalige links"
            )
            browser.close()
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(timeout=10)
        vite.wait(timeout=10)


if __name__ == "__main__":
    main()
