"""Gedeelde kluizen in de webkluis (Chromium via Playwright).

Jonas (beheerder van organisatie Acme) zet de gedeelde kluis aan in de browser, bevestigt Bob,
maakt een collectie "Servers" voor team Ops en bewaart er een item in. Bob is een "Bitwarden-client"
(Python, onafhankelijke crypto uit backend/tests): hij opent de organisatiesleutel met zijn private
key, leest het item en maakt er zelf een bij, dat Jonas daarna in de webkluis ziet. Tot slot deelt
Jonas een persoonlijk item met de gedeelde kluis.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/shared_vault_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from playwright.sync_api import BrowserContext, Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

from tests.bw_crypto import decrypt, encrypt, fingerprint_phrase, new_enrollment, unwrap_with  # noqa: E402

PASSWORD = "gedeelde-kluis-master-password"
CSRF = {"X-VaultX-CSRF": "1"}
ATTACHMENT = b"WIFI:T:WPA;S:thuis;P:geheim;;\n" * 40


def login(fake, page: Page, ui: str, sub: str, groups: list[str]) -> None:
    fake.next_claims = {
        "sub": sub,
        "email": f"{sub}@example.com",
        "email_verified": True,
        "preferred_username": sub,
        "name": sub.capitalize(),
        "groups": groups,
    }
    page.goto(f"{ui}/auth/login?next=/vault")
    expect(page.get_by_role("heading", name="Mijn kluis")).to_be_visible(timeout=30_000)


class Bob:
    """Een Bitwarden-client voor Bob: kluis activeren, sync, organisatie-items lezen en maken."""

    def __init__(self, api: str, ctx: BrowserContext, ui: str, who: str = "bob") -> None:
        self.api = api
        self.account, self.payload = new_enrollment(f"{who}@example.com", PASSWORD)
        r = ctx.request.post(f"{ui}/api/v1/me/vault", data=self.payload, headers=CSRF)
        assert r.status == 201, r.text()
        r = httpx.post(
            f"{api}/identity/connect/token",
            data={
                "grant_type": "password",
                "username": f"{who}@example.com",
                "password": self.account.password_hash,
                "client_id": "cli",
                "deviceType": "25",
                "deviceIdentifier": f"e2e-{who}",
                "deviceName": "e2e",
            },
        )
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def sync(self) -> dict:
        r = httpx.get(f"{self.api}/api/sync", headers=self.headers)
        assert r.status_code == 200, r.text
        return r.json()

    def phrase(self) -> str:
        """Wat de Bitwarden-app van dit lid toont als vingerafdrukzin: eigen id en eigen publieke sleutel."""
        return fingerprint_phrase(self.sync()["profile"]["id"], self.payload["public_key"])

    def org_key(self, sync: dict) -> bytes:
        [org] = sync["profile"]["organizations"]
        return unwrap_with(self.account, self.payload["private_key"], org["key"])

    @staticmethod
    def dec(value: str, key: bytes) -> str:
        return decrypt(value, key[:32], key[32:]).decode()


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
            page.on(
                "console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None
            )
            page.on("dialog", lambda d: d.accept())

            step("Organisatie Acme met team Ops")
            login(fake, page, ui, "jonas", ["vaultx-admins"])
            org = {"slug": "acme", "name": "Acme"}
            r = ctx.request.post(f"{ui}/api/v1/organizations", data=org, headers=CSRF)
            assert r.status == 201, r.text()
            org_id = r.json()["id"]
            r = ctx.request.post(
                f"{ui}/api/v1/organizations/{org_id}/teams", data={"slug": "ops", "name": "Ops"}, headers=CSRF
            )
            assert r.status == 201, r.text()
            login(fake, page, ui, "jonas", ["vaultx-admins", "vaultx:acme:admin"])

            step("Bob logt in (team Ops) en activeert zijn kluis met een Bitwarden-client")
            bob_ctx = browser.new_context()
            login(fake, bob_ctx.new_page(), ui, "bob", ["vaultx:acme/ops"])
            bob = Bob(api, bob_ctx, ui)
            assert bob.sync()["profile"]["organizations"] == []

            step("Jonas activeert en ontgrendelt zijn webkluis")
            page.get_by_label("Master password", exact=True).fill(PASSWORD)
            page.get_by_label("Herhaal master password").fill(PASSWORD)
            page.get_by_label("Ik begrijp").check()
            page.get_by_role("button", name="Kluis activeren").click()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.get_by_role("button", name="+ Nieuw")).to_be_visible(timeout=30_000)

            step("Gedeelde kluis aanzetten, Bob bevestigen na zijn vingerafdrukzin (backlog 187)")
            page.get_by_role("button", name="beheren").click()
            dialog = page.locator("dialog[open]")
            dialog.get_by_role("button", name="Gedeelde kluis aanzetten").click()
            expect(dialog.get_by_text("Algemeen", exact=True)).to_be_visible(timeout=30_000)
            dialog.get_by_role("button", name="Bob bevestigen").click()
            confirm = page.locator("dialog[open]").last
            expect(confirm.get_by_role("heading", name="Bob bevestigen")).to_be_visible()
            # Dezelfde vijf woorden als in Bobs eigen Bitwarden-app (eigen id, eigen sleutel).
            expect(confirm.locator(".wv-phrase")).to_have_text(bob.phrase(), timeout=30_000)
            shot(page, "01a-vingerafdrukzin", confirm)
            a11y_check(page, "gedeelde kluis: lid bevestigen met vingerafdrukzin")
            confirm.get_by_role("button", name="Komt overeen, bevestigen").click()
            expect(dialog.get_by_text(re.compile("leden zijn bevestigd"))).to_be_visible(timeout=30_000)

            step("Collectie Servers voor team Ops")
            dialog.get_by_role("button", name="+ collectie").click()
            editor = page.locator("dialog[open]").last
            editor.get_by_label("Naam").fill("Servers")
            editor.get_by_label("Toegang voor Ops").select_option("edit")
            a11y_check(page, "gedeelde kluis: collectie bewerken")
            editor.get_by_role("button", name="Bewaren").click()
            expect(dialog.get_by_text("Servers", exact=True)).to_be_visible(timeout=30_000)
            expect(dialog.get_by_text("team Ops: bewerken")).to_be_visible()
            shot(page, "01-gedeelde-kluis-beheren", dialog)
            a11y_check(page, "gedeelde kluis: beheren")
            dialog.get_by_role("button", name="Sluiten").first.click()
            nav = page.locator(".wv-nav", has_text="Gedeelde kluizen")
            expect(nav.get_by_text("Servers")).to_be_visible(timeout=30_000)

            step("Jonas bewaart een item in Servers")
            page.get_by_role("button", name="+ Nieuw").click()
            page.get_by_role("menuitem", name="Login").click()
            page.get_by_label("Naam", exact=True).fill("Proxmox")
            page.get_by_label("Bewaren in").select_option(label="Gedeeld: Acme")
            page.get_by_label("Algemeen").uncheck()
            page.get_by_label("Servers").check()
            page.get_by_label("Gebruikersnaam", exact=True).fill("root@pam")
            page.get_by_label("Wachtwoord", exact=True).fill("pve-geheim")
            page.get_by_role("button", name="Opslaan").click()
            detail = page.locator(".wv-detail")
            expect(detail.get_by_text("gedeeld in")).to_be_visible(timeout=30_000)

            step("Bob (Bitwarden-client) ziet Servers en het item, en voegt er zelf een toe")
            sync = bob.sync()
            key = bob.org_key(sync)
            assert [bob.dec(c["name"], key) for c in sync["collections"]] == ["Servers"]
            [item] = [c for c in sync["ciphers"] if c["organizationId"] == org_id]
            assert bob.dec(item["name"], key) == "Proxmox" and item["edit"] is True
            assert bob.dec(item["login"]["password"], key) == "pve-geheim"
            servers = sync["collections"][0]["id"]

            def e(text: str) -> str:
                return encrypt(text.encode(), key[:32], key[32:])

            body = {
                "cipher": {
                    "type": 1,
                    "organizationId": org_id,
                    "name": e("OPNsense"),
                    "login": {"username": e("admin"), "password": e("fw-geheim")},
                },
                "collectionIds": [servers],
            }
            r = httpx.post(f"{api}/api/ciphers/create", headers=bob.headers, json=body)
            assert r.status_code == 200, r.text

            step("Jonas ziet Bobs item in de webkluis")
            page.get_by_role("button", name="Synchroniseren").click()
            nav.locator("button", has_text="Servers").click()
            expect(page.locator(".wv-items button", has_text="OPNsense")).to_be_visible(timeout=30_000)
            page.locator(".wv-items button", has_text="OPNsense").click()
            detail.get_by_role("button", name="Tonen").first.click()
            expect(detail.get_by_text("fw-geheim")).to_be_visible()
            shot(page, "02-item-van-bob")

            step("Jonas archiveert OPNsense enkel voor zichzelf: Bob ziet het gewoon (backlog 168)")
            items = page.locator(".wv-items")
            detail.get_by_role("button", name="Archiveren").click()
            expect(items.locator("button", has_text="OPNsense")).to_be_hidden(timeout=30_000)
            [opn] = [c for c in bob.sync()["ciphers"] if c["organizationId"] and bob.dec(c["name"], key) == "OPNsense"]
            assert opn["archivedDate"] is None, opn
            page.locator(".wv-nav button", has_text="Archief").click()
            items.locator("button", has_text="OPNsense").click()
            expect(detail.get_by_text("gearchiveerd")).to_be_visible(timeout=30_000)
            detail.get_by_role("button", name="Uit het archief halen").click()
            nav.locator("button", has_text="Servers").click()
            expect(items.locator("button", has_text="OPNsense")).to_be_visible(timeout=30_000)

            step("Een persoonlijk item delen met de gedeelde kluis")
            page.locator(".wv-nav button", has_text="Alle items").click()
            page.get_by_role("button", name="+ Nieuw").click()
            page.get_by_role("menuitem", name="Login").click()
            page.get_by_label("Naam", exact=True).fill("Wifi")
            page.get_by_label("Wachtwoord", exact=True).fill("wifi-geheim")
            page.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("button", name="Delen…")).to_be_visible(timeout=30_000)
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / "wifi-qr.txt"
                src.write_bytes(ATTACHMENT)
                detail.get_by_label("Bijlage toevoegen").set_input_files(str(src))
                expect(detail.get_by_text("wifi-qr.txt")).to_be_visible(timeout=30_000)
            detail.get_by_role("button", name="Delen…").click()
            share = page.locator("dialog[open]")
            share.get_by_label("Servers").check()
            share.get_by_role("button", name="Delen", exact=True).click()
            expect(detail.get_by_text("gedeeld in")).to_be_visible(timeout=30_000)
            names = {bob.dec(c["name"], key) for c in bob.sync()["ciphers"] if c["organizationId"] == org_id}
            assert names == {"Proxmox", "OPNsense", "Wifi"}, names
            # De bijlage ging mee: Bob opent naam, sleutel en inhoud met de organisatiesleutel.
            [wifi] = [c for c in bob.sync()["ciphers"] if c["organizationId"] and bob.dec(c["name"], key) == "Wifi"]
            [att] = wifi["attachments"]
            assert bob.dec(att["fileName"], key) == "wifi-qr.txt"
            att_key = decrypt(att["key"], key[:32], key[32:])
            blob = httpx.get(att["url"]).content
            assert ATTACHMENT[:20] not in blob
            iv, mac, ct = blob[1:17], blob[17:49], blob[49:]
            enc = "2." + "|".join(base64.b64encode(x).decode() for x in (iv, ct, mac))
            assert decrypt(enc, att_key[:32], att_key[32:]) == ATTACHMENT
            # In de webkluis: downloaden werkt ook na het delen.
            with page.expect_download() as dl:
                detail.get_by_role("button", name="Downloaden").click()
            assert Path(dl.value.path()).read_bytes() == ATTACHMENT

            step("Carl komt erbij: de webkluis meldt het, Jonas vergelijkt de vingerafdrukzin en bevestigt")
            carl_ctx = browser.new_context()
            login(fake, carl_ctx.new_page(), ui, "carl", ["vaultx:acme/ops"])
            carl = Bob(api, carl_ctx, ui, "carl")
            page.get_by_role("button", name="Synchroniseren").click()
            banner = page.locator(".wv-pending")
            expect(banner).to_contain_text("1 lid wacht op toegang tot Acme: Carl", timeout=30_000)
            shot(page, "03-lid-wacht", banner)
            banner.get_by_role("button", name="Bevestigen…").click()
            confirm = page.locator("dialog[open]")
            expect(confirm.locator(".wv-phrase")).to_have_text(carl.phrase(), timeout=30_000)
            confirm.get_by_role("button", name="Komt overeen, bevestigen").click()
            expect(confirm).to_be_hidden(timeout=30_000)
            expect(banner).to_be_hidden(timeout=30_000)
            sync = carl.sync()
            assert carl.org_key(sync) == key
            assert [carl.dec(c["name"], key) for c in sync["collections"]] == ["Servers"]

            step("Activiteit: wie deed wat, met de namen ontsleuteld in de browser")
            page.get_by_role("button", name="beheren").click()
            dialog = page.locator("dialog[open]")
            dialog.get_by_role("button", name="tonen").click()
            activity = dialog.locator(".wv-activity")
            expect(activity).to_contain_text("maakte OPNsense", timeout=30_000)
            expect(activity).to_contain_text("deelde Wifi")
            expect(activity).to_contain_text("bevestigde Carl")
            expect(activity).to_contain_text("maakte collectie Servers")
            shot(page, "04-activiteit", dialog)
            a11y_check(page, "gedeelde kluis: activiteit")

            assert not errors, errors
            browser.close()
        step("OK: gedeelde kluis beheerd in de browser en gelezen door een Bitwarden-client")
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(timeout=10)
        vite.wait(timeout=10)


if __name__ == "__main__":
    main()
