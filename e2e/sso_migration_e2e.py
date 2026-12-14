"""SSO-migratie in de browser (Chromium via Playwright).

Zet vier apps in de catalogus (Proxmox, OPNsense, Uptime Kuma, een eigen app) en controleert de
migratiepagina: huidige en aanbevolen methode, OPNsense als laatste, en het break-glass account.
De browser maakt het wachtwoord, bewaart het versleuteld in de kluis en registreert enkel het
kluisitem; een Python-Bitwarden-client controleert daarna dat het item in de kluis staat met dat
wachtwoord en met vx:invullen=nee. Zonder getest break-glass account blokkeert de dry-run.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/sso_migration_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402
from web_vault_e2e import EMAIL, PASSWORD, PyClient, fake_hibp  # noqa: E402

CSRF = {"X-VaultX-CSRF": "1"}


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
        # Gelekte wachtwoorden aan; de browser praat met fake_hibp, niet met internet.
        "VAULTX_HIBP_ENABLED": "true",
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
            errors: list[str] = []
            ctx = browser.new_context(viewport={"width": 1400, "height": 1000}, locale="nl-BE")
            ctx.route("**/api/v1/password-health/pwned/*", fake_hibp)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None
            )

            step("Inloggen, kluis activeren en ontgrendelen")
            fake.next_claims = {
                "sub": "jonas",
                "email": EMAIL,
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins"],
            }
            page.goto(f"{ui}/auth/login?next=/vault")
            page.get_by_label("Master password", exact=True).fill(PASSWORD)
            page.get_by_label("Herhaal master password").fill(PASSWORD)
            page.get_by_label("Ik begrijp").check()
            page.get_by_role("button", name="Kluis activeren").click()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.get_by_role("button", name="+ Nieuw")).to_be_visible(timeout=30_000)

            step("Apps in de catalogus zetten")
            r = page.request.post(
                f"{ui}/api/v1/organizations", data={"slug": "thuis", "name": "Thuis"}, headers=CSRF
            )
            assert r.ok, r.text()
            org = r.json()["id"]
            for name, url, app_type in (
                ("Proxmox", "https://pve.example.com", "proxmox"),
                ("OPNsense", "https://fw.example.com", "opnsense"),
                ("Uptime Kuma", "https://status.example.com", "uptime-kuma"),
                ("Pentest-dashboard", "https://pentest.example.com", None),
            ):
                body = {"name": name, "url": url, "app_type": app_type}
                r = page.request.post(
                    f"{ui}/api/v1/organizations/{org}/applications", data=body, headers=CSRF
                )
                assert r.ok, r.text()

            step("Migratiepagina: huidige en aanbevolen methode, OPNsense als laatste")
            # Via de navigatie, zodat de ontgrendelde kluis in dit tabblad blijft.
            page.get_by_role("link", name="SSO", exact=True).click()
            page.get_by_role("link", name="Migratie", exact=True).click()
            expect(page.get_by_role("heading", name="SSO-migratie")).to_be_visible()
            rows = page.locator("tbody tr")
            expect(rows).to_have_count(4)
            pve = rows.filter(has_text="Proxmox")
            expect(pve).to_contain_text("lokaal")
            expect(pve).to_contain_text("OIDC")
            expect(pve).to_contain_text("ontbreekt")
            expect(rows.filter(has_text="OPNsense")).to_contain_text("LDAP")
            expect(rows.filter(has_text="OPNsense")).to_contain_text("laatste")
            expect(rows.filter(has_text="Uptime Kuma")).to_contain_text("forward-auth")
            expect(rows.filter(has_text="Pentest-dashboard")).to_contain_text("forward-auth")
            shot(page, "01-overzicht")

            step("Proxmox: dry-run blokkeert zonder break-glass account")
            pve.get_by_role("button", name="Openen").click()
            dialog = page.locator("dialog[open]")
            expect(dialog.get_by_role("heading", name="SSO-migratie: Proxmox")).to_be_visible()
            expect(dialog.locator("textarea")).to_have_value("https://pve.example.com")
            expect(dialog.get_by_label("Gebruikersnaam in de app")).to_have_value("breakglass@pve")
            dialog.get_by_role("button", name="Dry-run").click()
            expect(dialog.locator(".check-block").first).to_be_visible()
            expect(dialog.get_by_role("button", name="Omzetten")).to_be_disabled()

            step("Break-glass account: wachtwoord in de kluis")
            dialog.get_by_role("button", name="Wachtwoord maken en in de kluis bewaren").click()
            secret = dialog.locator(".breakglass-password")
            expect(secret).to_be_visible(timeout=30_000)
            password = secret.inner_text().strip()
            assert len(password) == 28, password
            expect(dialog.get_by_text("nog niet")).to_be_visible()
            shot(page, "02-break-glass-in-kluis", dialog)

            client = PyClient(api)
            item, key = client.by_name("Break-glass: Proxmox")
            assert client.dec(item["login"]["username"], key) == "breakglass@pve"
            assert client.dec(item["login"]["password"], key) == password
            fields = {client.dec(f["name"], key): client.dec(f["value"], key) for f in item["fields"] or []}
            assert fields == {"vx:invullen": "nee"}, fields
            # De server kent enkel het id van het item, nooit het wachtwoord.
            r = page.request.get(f"{ui}/api/v1/sso-migration")
            assert password not in r.text()

            step("Getest bevestigen")
            dialog.get_by_role("button", name="Ik ben met dit account binnen in Proxmox").click()
            expect(dialog.get_by_role("button", name=re.compile("Ik ben met dit account"))).to_be_hidden()
            dialog.get_by_role("button", name="Dry-run").click()
            # Geen Authentik-API in deze test: de dry-run noemt dat, het break-glass account niet meer.
            expect(dialog.locator(".check-block")).to_contain_text("Authentik-API")
            expect(dialog.locator(".checks")).not_to_contain_text("break-glass")
            shot(page, "03-dry-run", dialog)
            dialog.get_by_role("button", name="Sluiten").click()
            expect(rows.filter(has_text="Proxmox")).to_contain_text("getest")

            step("SSO > Overzicht: een gelekt wachtwoord van de noodlogin valt op, ook met de kluis dicht")
            # Zoals na een controle in de webkluis die dit item gelekt vond: de server krijgt enkel het id.
            body = {"items": [item["id"]], "passwords": 1}
            r = page.request.put(f"{ui}/api/v1/password-health/leaks", data=body, headers=CSRF)
            assert r.ok, r.text()
            page.goto(f"{ui}/sso")
            proxmox = page.locator("tbody tr", has_text="Proxmox")
            expect(proxmox).to_contain_text("breakglass@pve", timeout=30_000)
            expect(proxmox.locator(".badge", has_text="gelekt")).to_be_visible()
            opnsense = page.locator("tbody tr", has_text="OPNsense")
            expect(opnsense.locator(".badge", has_text="gelekt")).to_have_count(0)
            shot(page, "04-overzicht-gelekt")

            step("SSO > Overzicht in het Engels: ook de inhoud van de pagina, niet enkel het menu (webcheck 13/12)")
            r = page.request.put(f"{ui}/api/v1/me/locale", data={"locale": "en"}, headers=CSRF)
            assert r.ok, r.text()
            page.goto(f"{ui}/sso")
            expect(page.get_by_role("columnheader", name="SSO method")).to_be_visible(timeout=30_000)
            expect(page.get_by_role("columnheader", name="Emergency login")).to_be_visible()
            proxmox = page.locator("tbody tr", has_text="Proxmox")
            expect(proxmox.locator(".badge", has_text="leaked")).to_be_visible()
            expect(proxmox.get_by_role("button", name="Set up Proxmox")).to_be_visible()
            expect(page.get_by_role("link", name="Overview", exact=True)).to_be_visible()
            for dutch in ("Overzicht", "SSO-methode", "Noodlogin", "Instellen", "gelekt", "lokale login"):
                expect(page.locator("main")).not_to_contain_text(dutch)
            shot(page, "05-overzicht-engels")
            r = page.request.put(f"{ui}/api/v1/me/locale", data={"locale": None}, headers=CSRF)
            assert r.ok, r.text()

            assert not errors, errors
            browser.close()
        print("OK: SSO-migratie in de browser")
    finally:
        backend.terminate()
        vite.terminate()
        fake.stop()


if __name__ == "__main__":
    main()
