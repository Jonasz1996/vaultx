"""Webkluis: items bekijken en bewerken in de browser (Chromium via Playwright).

Een "Bitwarden-client" (Python, onafhankelijke crypto uit backend/tests) zet een item klaar
met een eigen itemsleutel, zoals de nieuwste clients dat doen. De browser ontgrendelt de
kluis, toont het item met een live TOTP-code, wijzigt het wachtwoord, maakt een nieuw item
met een map, eigen veld en bijlage, en zet het in en uit de prullenbak. Daarna controleert
de Python-client dat alles correct versleuteld bij de server staat. Tot slot staat
tweestapsverificatie aan en vraagt de webkluis bij ontgrendelen om de code.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/web_vault_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import httpx
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

from app.services import totp  # noqa: E402
from tests.bw_crypto import decrypt, encrypt, master_key, master_password_hash, unwrap_user_key  # noqa: E402
from tests.bw_crypto import argon2_master_key, new_enrollment, stretch  # noqa: E402

EMAIL = "jonas@example.com"
PASSWORD = "webkluis-master-password"
TOTP_SECRET = "JBSWY3DPEHPK3PXP"
ATTACHMENT = b"Dit is een geheim bijlagebestand.\n" * 50
# Nep-Have I Been Pwned (backlog 117): wachtwoord -> aantal keer gelekt. De browser vraagt enkel de
# eerste 5 tekens van de SHA-1; dit antwoordt zoals de echte range-API.
LEAKED: dict[str, int] = {"eerste-wachtwoord": 42, "nas-geheim-123": 3}


# Een passkey zoals de Bitwarden-apps hem bewaren (elk veld een EncString met de itemsleutel).
PASSKEY = {
    "credentialId": "6f3c1e2a-9b4d-4c1e-8f00-1234567890ab",
    "keyType": "public-key",
    "keyAlgorithm": "ECDSA",
    "keyCurve": "P-256",
    "keyValue": "MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgZmFrZS1rZXktZm9yLWUyZQ",
    "rpId": "grafana.example.com",
    "rpName": "Grafana",
    "userHandle": "YWRtaW4taGFuZGxl",
    "userName": "admin@grafana",
    "userDisplayName": "Admin",
    "counter": "0",
    "discoverable": "true",
}


def fake_hibp(route) -> None:
    prefix = route.request.url.rsplit("/", 1)[-1].upper()
    lines = ["0000000000000000000000000000000000A:1"]
    for pw, n in LEAKED.items():
        digest = hashlib.sha1(pw.encode(), usedforsecurity=False).hexdigest().upper()
        if digest.startswith(prefix):
            lines.append(f"{digest[5:]}:{n}")
    route.fulfill(status=200, content_type="text/plain", body="\r\n".join(lines))


def decrypt_blob(blob: bytes, key: bytes) -> bytes:
    """Een bijlage zoals de server ze bewaart (EncArrayBuffer: 2 | iv | mac | ct) ontsleutelen."""
    iv, mac, ct = (base64.b64encode(x).decode() for x in (blob[1:17], blob[17:49], blob[49:]))
    return decrypt(f"2.{iv}|{ct}|{mac}", key[:32], key[32:])


class PyClient:
    """Minimale Bitwarden-client: inloggen, sync, items aanmaken en ontsleutelen."""

    def __init__(self, api: str) -> None:
        self.api = api
        mkey = master_key(PASSWORD, EMAIL)
        r = httpx.post(
            f"{api}/identity/connect/token",
            data={
                "grant_type": "password",
                "username": EMAIL,
                "password": master_password_hash(mkey, PASSWORD),
                "client_id": "cli",
                "deviceType": "25",
                "deviceIdentifier": "e2e-python",
                "deviceName": "e2e",
            },
        )
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        self.user_key = unwrap_user_key(mkey, r.json()["Key"])

    def sync(self) -> dict:
        r = httpx.get(f"{self.api}/api/sync", headers=self.headers)
        assert r.status_code == 200, r.text
        return r.json()

    def key_for(self, cipher: dict) -> bytes:
        if cipher.get("key"):
            return decrypt(cipher["key"], self.user_key[:32], self.user_key[32:])
        return self.user_key

    def dec(self, value: str | None, key: bytes) -> str | None:
        return decrypt(value, key[:32], key[32:]).decode() if value else None

    def create_login_with_item_key(self) -> None:
        item_key = os.urandom(64)
        uk = self.user_key

        def e(text: str) -> str:
            return encrypt(text.encode(), item_key[:32], item_key[32:])

        body = {
            "type": 1,
            "key": encrypt(item_key, uk[:32], uk[32:]),
            "name": e("Grafana"),
            "notes": e("Dashboard van het homelab"),
            "favorite": True,
            "login": {
                "username": e("admin"),
                "password": e("eerste-wachtwoord"),
                "totp": e(f"otpauth://totp/Grafana:admin?secret={TOTP_SECRET}&issuer=Grafana"),
                "uris": [{"uri": e("https://grafana.example.com"), "match": None}],
                "fido2Credentials": [
                    {**{k: e(v) for k, v in PASSKEY.items()}, "creationDate": "2026-12-01T10:00:00.000Z"}
                ],
            },
        }
        r = httpx.post(f"{self.api}/api/ciphers", headers=self.headers, json=body)
        assert r.status_code == 200, r.text

    def by_name(self, name: str) -> tuple[dict, bytes]:
        for c in self.sync()["ciphers"]:
            key = self.key_for(c)
            if self.dec(c["name"], key) == name:
                return c, key
        raise AssertionError(f"item {name} niet gevonden")

    def create_plain_login(self, name: str, uri: str | None) -> str:
        uk = self.user_key

        def e(text: str) -> str:
            return encrypt(text.encode(), uk[:32], uk[32:])

        login = {"username": e("admin"), "password": e("router-geheim"), "uris": []}
        if uri:
            login["uris"] = [{"uri": e(uri), "match": None}]
        r = httpx.post(f"{self.api}/api/ciphers", headers=self.headers, json={"type": 1, "name": e(name), "login": login})
        assert r.status_code == 200, r.text
        return r.json()["id"]


def fake_twofa(route) -> None:
    """Wat VaultX de browser van 2FA Directory zou geven (backlog 225), zonder internet."""
    route.fulfill(
        status=200,
        content_type="application/json",
        body=json.dumps(
            {
                "source": "https://api.2fa.directory/v4/totp.json",
                "fetched_at": "2026-12-09T06:00:00+00:00",
                "attempted_at": "2026-12-09T06:00:00+00:00",
                "error": None,
                "count": 2,
                "sites": {"example.org": "https://example.org/help/2fa", "voorbeeld.example": ""},
                "attribution": "Data sourced from 2FA Directory by 2factorauth",
            }
        ),
    )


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
            ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="nl-BE")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None
            )
            page.on("dialog", lambda d: d.accept())
            ctx.route("**/api/v1/password-health/pwned/*", fake_hibp)
            # Wat de webkluis over gelekte wachtwoorden aan de server meldt (enkel ids, backlog 117).
            leak_puts: list[dict] = []
            page.on(
                "request",
                lambda r: (
                    leak_puts.append(r.post_data_json)
                    if r.method == "PUT" and r.url.endswith("/api/v1/password-health/leaks")
                    else None
                ),
            )

            step("Inloggen via (nep-)Authentik en kluis activeren")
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

            step("Een Bitwarden-client zet een item klaar (met eigen itemsleutel en passkey)")
            client = PyClient(api)
            client.create_login_with_item_key()

            step("Webkluis ontgrendelen")
            page.get_by_label(re.compile("Master password voor")).fill("fout-wachtwoord")
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.locator(".error-box")).to_contain_text("onjuist", timeout=30_000)
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            item = page.locator(".wv-items button", has_text="Grafana")
            expect(item).to_be_visible(timeout=30_000)
            expect(item).to_contain_text("admin")

            step("Item bekijken: velden, website-link en live TOTP-code")
            item.click()
            detail = page.locator(".wv-detail")
            expect(detail.get_by_role("heading", name="Grafana")).to_be_visible()
            expect(detail.get_by_text("admin", exact=True)).to_be_visible()
            expect(detail.get_by_text("eerste-wachtwoord")).to_be_hidden()
            detail.get_by_role("button", name="Tonen").first.click()
            expect(detail.get_by_text("eerste-wachtwoord")).to_be_visible()
            link = detail.get_by_role("link", name="https://grafana.example.com")
            expect(link).to_have_attribute("href", "https://grafana.example.com/")
            shown = detail.locator(".wv-totp").inner_text().replace(" ", "")
            valid = {totp.code_at(TOTP_SECRET, time.time() + d) for d in (-30, 0, 30)}
            assert shown in valid, (shown, valid)
            shot(page, "01-item-bekijken")
            a11y_check(page, "webkluis: item bekijken")

            step("Wachtwoord wijzigen met de generator")
            detail.get_by_role("button", name="Bewerken").click()
            # exact: naast de gebruikersnaam staat ook een knop "Gebruikersnaam genereren" (backlog 277).
            page.get_by_role("button", name="Genereren", exact=True).click()
            new_pw = page.get_by_label("Wachtwoord", exact=True).input_value()
            assert len(new_pw) == 20, new_pw
            # Wachtzin uit de EFF-lijst, daarna terug naar een wachtwoord (de keuze blijft bewaard).
            page.get_by_role("button", name="Instellingen van de generator").click()
            page.get_by_label("Soort", exact=True).select_option("passphrase")
            # De woordenlijst laadt pas bij de eerste wachtzin (backlog 267): wachten op de nieuwe waarde.
            expect(page.get_by_label("Wachtwoord", exact=True)).to_have_value(
                re.compile(r"^([A-Z][a-z-]+\d?-){4}[A-Z][a-z-]+\d?$")
            )
            phrase = page.get_by_label("Wachtwoord", exact=True).input_value()
            page.get_by_label("Soort", exact=True).select_option("password")
            new_pw = page.get_by_label("Wachtwoord", exact=True).input_value()
            assert len(new_pw) == 20, new_pw
            shot(page, "02-bewerken")
            a11y_check(page, "webkluis: item bewerken met generator")
            page.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("button", name="Bewerken")).to_be_visible(timeout=30_000)
            expect(detail.get_by_role("button", name=re.compile("Wachtwoordgeschiedenis"))).to_be_visible()

            c, key = client.by_name("Grafana")
            assert client.dec(c["login"]["password"], key) == new_pw
            assert client.dec(c["passwordHistory"][0]["password"], key) == "eerste-wachtwoord"
            assert client.dec(c["notes"], key) == "Dashboard van het homelab"
            # De passkey bleef (opnieuw versleuteld met de itemsleutel, zelfde inhoud).
            creds = c["login"]["fido2Credentials"]
            assert len(creds) == 1, "passkey ging verloren bij opslaan"
            assert {k: client.dec(creds[0][k], key) for k in PASSKEY} == PASSKEY, creds
            assert creds[0]["creationDate"].startswith("2026-12-01T10:00:00")
            assert c["favorite"] is True

            step("Gebruikersnaam genereren: woord, plus-adres en catch-all (backlog 277, plugin gebruikersnamen)")
            detail.get_by_role("button", name="Bewerken").click()
            editor = page.locator(".wv-editor")
            user = editor.get_by_label("Gebruikersnaam", exact=True)
            expect(user).to_have_value("admin")
            editor.get_by_role("button", name="Gebruikersnaam genereren").click()
            # Standaard een woord uit de EFF-lijst met vier cijfers (de lijst laadt pas nu).
            expect(user).to_have_value(re.compile(r"^[a-z-]+\d{4}$"))
            editor.get_by_role("button", name="Instellingen voor gebruikersnamen").click()
            editor.get_by_label("Soort gebruikersnaam").select_option("plus")
            # Leeg e-mailadres = het e-mailadres van de kluis.
            expect(user).to_have_value(re.compile(r"^jonas\+[a-z0-9]{8}@example\.com$"))
            editor.get_by_label("In het adres").select_option("website")
            expect(user).to_have_value("jonas+grafana.example.com@example.com")
            # Catch-all zonder domein: het veld blijft staan; Genereren zegt wat ontbreekt.
            editor.get_by_label("Soort gebruikersnaam").select_option("catchall")
            expect(user).to_have_value("jonas+grafana.example.com@example.com")
            editor.get_by_role("button", name="Gebruikersnaam genereren").click()
            expect(editor.get_by_role("alert")).to_have_text("Vul eerst je domein in, zoals example.com.")
            editor.get_by_label("Domein", exact=True).fill("@Example.ORG")
            editor.get_by_label("Domein", exact=True).press("Tab")
            expect(user).to_have_value("grafana.example.com@example.org")
            expect(editor.get_by_role("alert")).to_have_count(0)
            editor.get_by_label("In het adres").select_option("random")
            expect(user).to_have_value(re.compile(r"^[a-z0-9]{8}@example\.org$"))
            a11y_check(page, "webkluis: gebruikersnaam genereren")
            shot(page, "02-gebruikersnaam")
            editor.get_by_role("button", name="Annuleren").click()
            expect(detail.get_by_role("button", name="Bewerken")).to_be_visible(timeout=30_000)
            c, key = client.by_name("Grafana")
            assert client.dec(c["login"]["username"], key) == "admin"
            # Plugin uit: een gewoon veld, zonder knoppen.
            r = page.request.put(
                f"{ui}/api/v1/plugins", headers={"X-VaultX-CSRF": "1"}, data={"changes": {"gebruikersnamen": False}}
            )
            assert r.ok, r.text()
            page.reload()
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            page.locator(".wv-items button", has_text="Grafana").click()
            detail.get_by_role("button", name="Bewerken").click()
            expect(editor.get_by_label("Gebruikersnaam", exact=True)).to_have_value("admin")
            expect(editor.get_by_role("button", name="Gebruikersnaam genereren")).to_have_count(0)
            expect(editor.get_by_role("button", name="Genereren", exact=True)).to_have_count(1)
            editor.get_by_role("button", name="Annuleren").click()
            r = page.request.put(
                f"{ui}/api/v1/plugins", headers={"X-VaultX-CSRF": "1"}, data={"changes": {"gebruikersnamen": True}}
            )
            assert r.ok, r.text()
            expect(detail.get_by_role("button", name="Klonen")).to_be_visible(timeout=30_000)

            step("Klonen: nieuw item met dezelfde inhoud, zonder passkey en wachtwoordgeschiedenis")
            detail.get_by_role("button", name="Klonen").click()
            expect(page.get_by_role("status").filter(has_text="Niet mee gekopieerd")).to_have_text(
                "Niet mee gekopieerd: 1 passkey en de wachtwoordgeschiedenis (die horen bij het origineel)."
            )
            expect(page.get_by_label("Naam", exact=True)).to_have_value("Grafana - kopie")
            a11y_check(page, "webkluis: item klonen")
            shot(page, "02a-klonen")
            page.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("heading", name="Grafana - kopie")).to_be_visible(timeout=30_000)
            kopie, kopie_key = client.by_name("Grafana - kopie")
            assert kopie["id"] != c["id"]
            for field in ("username", "password", "totp"):
                assert client.dec(kopie["login"][field], kopie_key) == client.dec(c["login"][field], key), field
            assert client.dec(kopie["login"]["uris"][0]["uri"], kopie_key) == client.dec(
                c["login"]["uris"][0]["uri"], key
            )
            assert client.dec(kopie["notes"], kopie_key) == "Dashboard van het homelab"
            assert not kopie.get("passwordHistory"), kopie["passwordHistory"]
            assert not kopie["login"].get("fido2Credentials"), kopie["login"]
            assert kopie["favorite"] is True
            # Het origineel bleef zoals het was; de kopie gaat weer weg zodat de rest van de test klopt.
            c, key = client.by_name("Grafana")
            assert len(c["login"]["fido2Credentials"]) == 1 and len(c["passwordHistory"]) == 1
            r = httpx.delete(f"{api}/api/ciphers/{kopie['id']}", headers=client.headers)
            assert r.status_code == 200, r.text
            page.get_by_role("button", name="Synchroniseren").click()
            expect(page.locator(".wv-items button", has_text="kopie")).to_have_count(0, timeout=30_000)
            page.locator(".wv-items button", has_text="Grafana").click()
            expect(detail.get_by_role("heading", name="Grafana")).to_be_visible()

            step("Passkey: tonen bij het item en verwijderen (plugin passkeys)")
            group = detail.get_by_role("group", name="Passkeys")
            expect(group).to_contain_text("admin@grafana op grafana.example.com")
            assert PASSKEY["keyValue"] not in page.content()
            detail.get_by_role("button", name="Bewerken").click()
            page.get_by_role("button", name="Passkey admin@grafana op grafana.example.com verwijderen").click()
            expect(page.get_by_role("status").filter(has_text="Na Opslaan is de passkey weg")).to_be_visible()
            a11y_check(page, "webkluis: passkey verwijderen")
            page.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("button", name="Bewerken")).to_be_visible(timeout=30_000)
            expect(detail.get_by_role("group", name="Passkeys")).to_have_count(0)
            c, key = client.by_name("Grafana")
            assert c["login"].get("fido2Credentials") is None, c["login"]
            assert client.dec(c["login"]["password"], key) == new_pw

            step("Map maken")
            page.get_by_role("button", name="+ map").click()
            dialog = page.locator("dialog[open]")
            dialog.get_by_label("Naam").fill("Thuis")
            a11y_check(page, "webkluis: map maken")
            dialog.get_by_role("button", name="Opslaan").click()
            expect(page.locator(".wv-nav button", has_text="Thuis")).to_be_visible()

            step("Nieuw login-item met map en verborgen eigen veld")
            page.get_by_role("button", name="+ Nieuw").click()
            page.get_by_role("menuitem", name="Login").click()
            page.get_by_label("Naam", exact=True).fill("NAS")
            page.get_by_label("Map", exact=True).select_option(label="Thuis")
            page.get_by_label("Gebruikersnaam", exact=True).fill("root")
            page.get_by_label("Wachtwoord", exact=True).fill("nas-geheim-123")
            page.get_by_label("Website 1", exact=True).fill("nas.lan")
            page.get_by_role("button", name="+ veld").click()
            page.get_by_label("Soort veld 1").select_option("1")
            page.get_by_label("Naam veld 1").fill("PIN")
            page.get_by_label("Waarde veld 1").fill("1234")
            page.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("heading", name="NAS")).to_be_visible(timeout=30_000)
            expect(detail.get_by_text("Thuis")).to_be_visible()

            c, key = client.by_name("NAS")
            assert c["key"] is None
            folders = {f["id"]: client.dec(f["name"], client.user_key) for f in client.sync()["folders"]}
            assert folders[c["folderId"]] == "Thuis", folders
            assert client.dec(c["login"]["username"], key) == "root"
            assert client.dec(c["login"]["password"], key) == "nas-geheim-123"
            uri = c["login"]["uris"][0]
            assert client.dec(uri["uri"], key) == "nas.lan"
            checksum = base64.b64encode(hashlib.sha256(b"nas.lan").digest()).decode()
            assert client.dec(uri["uriChecksum"], key) == checksum
            assert c["fields"][0]["type"] == 1 and client.dec(c["fields"][0]["value"], key) == "1234"

            step("Bijlage uploaden en weer downloaden")
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / "router-backup.txt"
                src.write_bytes(ATTACHMENT)
                detail.get_by_label("Bijlage toevoegen").set_input_files(str(src))
                expect(detail.get_by_text("router-backup.txt")).to_be_visible(timeout=30_000)
                with page.expect_download() as dl:
                    detail.get_by_role("button", name="Downloaden").click()
                assert Path(dl.value.path()).read_bytes() == ATTACHMENT
            c, key = client.by_name("NAS")
            att = c["attachments"][0]
            assert client.dec(att["fileName"], key) == "router-backup.txt"
            blob = httpx.get(att["url"]).content
            assert ATTACHMENT[:20] not in blob, "bijlage staat onversleuteld op de server"
            shot(page, "03-nieuw-item-met-bijlage")

            step("Naar de prullenbak en terug")
            detail.get_by_role("button", name="Naar prullenbak").click()
            expect(page.locator(".wv-items button", has_text="NAS")).to_be_hidden()
            page.locator(".wv-nav button", has_text="Prullenbak").click()
            page.locator(".wv-items button", has_text="NAS").click()
            detail.get_by_role("button", name="Terugzetten").click()
            page.locator(".wv-nav button", has_text="Alle items").click()
            expect(page.locator(".wv-items button", has_text="NAS")).to_be_visible()

            step("Zoeken")
            page.get_by_label("Zoeken in de kluis").fill("grafana.example")
            expect(page.locator(".wv-items .wv-row")).to_have_count(1)
            page.get_by_label("Zoeken in de kluis").fill("")
            shot(page, "04-overzicht")

            step("Bulkacties: twee items samen naar een map, de prullenbak en weg")
            for name in ("Bulk A", "Bulk B"):
                client.create_plain_login(name, None)
            page.get_by_role("button", name="Synchroniseren").click()
            expect(page.locator(".wv-items button", has_text="Bulk B")).to_be_visible(timeout=30_000)
            page.get_by_role("button", name="Selecteren").click()
            bulk = page.get_by_role("region", name="Bulkacties")
            page.get_by_label("Bulk A selecteren").check()
            page.get_by_label("Bulk B selecteren").check()
            expect(bulk).to_contain_text("2 geselecteerd")
            a11y_check(page, "webkluis: bulkacties")
            bulk.get_by_label("Naar map").select_option(label="Thuis")
            bulk.get_by_role("button", name="Naar map").click()
            expect(bulk).to_contain_text("Niets geselecteerd", timeout=30_000)
            folders = client.sync()["folders"]
            thuis = next(f["id"] for f in folders if client.dec(f["name"], client.user_key) == "Thuis")
            for name in ("Bulk A", "Bulk B"):
                assert client.by_name(name)[0]["folderId"] == thuis, name
            page.get_by_label("Bulk A selecteren").check()
            page.get_by_label("Bulk B selecteren").check()
            bulk.get_by_role("button", name="Naar prullenbak").click()
            expect(page.locator(".wv-items button", has_text="Bulk A")).to_be_hidden(timeout=30_000)
            page.locator(".wv-nav button", has_text="Prullenbak").click()
            bulk.get_by_label("Alles selecteren").check()
            expect(bulk).to_contain_text("2 geselecteerd")
            bulk.get_by_role("button", name="Definitief verwijderen").click()
            bulk.get_by_role("button", name=re.compile("Zeker")).click()
            expect(page.locator(".wv-items button", has_text="Bulk")).to_have_count(0, timeout=30_000)
            names = {client.dec(c["name"], client.key_for(c)) for c in client.sync()["ciphers"]}
            assert not {"Bulk A", "Bulk B"} & names, names
            page.get_by_role("button", name="Selecteren").click()
            page.locator(".wv-nav button", has_text="Alle items").click()

            step("Apps uit ClusterForge: wat ontbreekt in de kluis, item maken, 'geen login'")
            r = page.request.put(
                f"{ui}/api/v1/inventory/clusterforge",
                headers={"x-vaultx-csrf": "1"},
                data={
                    "apps": [
                        {"id": "grafana", "name": "Grafana", "url": "https://grafana.example.com/"},
                        {"id": "kuma", "name": "Uptime Kuma", "url": "http://kuma.lan:3001", "login": "app"},
                        {"id": "dash", "name": "Dashboard", "url": "https://dash.lan"},
                    ]
                },
            )
            assert r.status == 200, r.text()
            page.get_by_role("button", name="Apps controleren…").click()
            dialog = page.locator("dialog[open]", has=page.get_by_role("heading", name="Apps in je kluis"))
            missing = dialog.get_by_role("region", name="Ontbreekt in je kluis")
            expect(missing).to_contain_text("Uptime Kuma")
            expect(missing).to_contain_text("Dashboard")
            expect(dialog.get_by_role("region", name="In je kluis", exact=True)).to_contain_text("Grafana")
            a11y_check(page, "webkluis: apps in je kluis")
            shot(page, "04a-apps-in-kluis")
            dialog.get_by_role("button", name="Dashboard: geen login").click()
            expect(dialog.get_by_role("region", name="Geen login", exact=True)).to_contain_text("Dashboard", timeout=30_000)
            missing.locator(".wv-app-row", has_text="Uptime Kuma").get_by_role("button", name="Item maken").click()
            detail = page.locator(".wv-detail")
            expect(detail.get_by_label("Naam", exact=True)).to_have_value("Uptime Kuma")
            detail.get_by_label("Gebruikersnaam", exact=True).fill("kuma-admin")
            detail.get_by_role("button", name="Opslaan").click()
            expect(page.locator(".wv-items button", has_text="Uptime Kuma")).to_be_visible(timeout=30_000)
            kuma, kuma_key = client.by_name("Uptime Kuma")
            assert client.dec(kuma["login"]["uris"][0]["uri"], kuma_key) == "http://kuma.lan:3001"
            page.get_by_role("button", name="Apps controleren…").click()
            expect(dialog.get_by_role("region", name="Ontbreekt in je kluis")).to_have_count(0)
            expect(dialog).to_contain_text("Geen enkele app in je kluis heeft een zwak, hergebruikt")
            dialog.get_by_role("button", name="Sluiten").click()

            step("Gelekte wachtwoorden: vanzelf gecontroleerd na ontgrendelen, onthouden, per app")
            grafana_id = client.by_name("Grafana")[0]["id"]
            nas_id = client.by_name("NAS")[0]["id"]
            # Bij het ontgrendelen stond enkel Grafana in de kluis, met een gelekt wachtwoord.
            assert leak_puts == [{"items": [grafana_id], "passwords": 1}], leak_puts
            state = page.request.get(f"{ui}/api/v1/password-health/leaks").json()
            assert [i["cipher_id"] for i in state["items"]] == [grafana_id], state
            assert state["checked_at"] and state["due"] is False, state
            page.locator(".wv-nav button", has_text="Gelekte wachtwoorden").click()
            expect(page.get_by_text(re.compile("Laatst gecontroleerd"))).to_be_visible()
            # Het wachtwoord van Grafana is daarna gewijzigd: dat telt niet meer als gelekt.
            expect(page.get_by_text("Niets gevonden: goed zo.")).to_be_visible()
            LEAKED[new_pw] = 7
            with page.expect_response(
                lambda r: r.request.method == "PUT" and r.url.endswith("/api/v1/password-health/leaks")
            ) as answer:
                page.get_by_role("button", name=re.compile("^Opnieuw controleren")).click()
            sent = answer.value.request.post_data_json
            assert set(sent) == {"items", "passwords"} and sent["passwords"] == 2, sent
            assert set(sent["items"]) == {grafana_id, nas_id}, sent
            out = answer.value.json()
            assert out["new"] == 1 and out["resolved"] == 0, out
            since = {i["cipher_id"]: i["since"] for i in out["items"]}
            assert since[grafana_id] < since[nas_id], since
            listed = page.locator(".wv-items button")
            expect(listed.filter(has_text="NAS")).to_contain_text("3× gelekt", timeout=30_000)
            expect(listed.filter(has_text="Grafana")).to_contain_text("7× gelekt")
            expect(page.locator(".wv-items .wv-row")).to_have_count(2)
            a11y_check(page, "webkluis: gelekte wachtwoorden")
            shot(page, "04b-gelekte-wachtwoorden")
            page.get_by_role("button", name="Apps controleren…").click()
            in_vault = dialog.get_by_role("region", name="In je kluis", exact=True)
            expect(in_vault.locator(".wv-app-row").first).to_contain_text("Grafana")
            expect(in_vault.locator(".wv-app-row", has_text="Grafana")).to_contain_text("gelekt")
            expect(in_vault.locator(".wv-app-row", has_text="Uptime Kuma")).not_to_contain_text("gelekt")
            expect(dialog).to_contain_text("1 van de 2 apps in je kluis heeft een zwak, hergebruikt")
            a11y_check(page, "webkluis: apps met een gelekt wachtwoord")
            shot(page, "04c-apps-gelekt")
            dialog.get_by_role("button", name="Sluiten").click()
            page.locator(".wv-nav button", has_text="Alle items").click()

            step("Sneltoetsen en kopiëren vanuit de lijst")
            ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=ui)
            page.locator(".wv-detail").click(position={"x": 5, "y": 5})
            page.keyboard.press("/")
            expect(page.get_by_label("Zoeken in de kluis")).to_be_focused()
            page.keyboard.type("grafana")
            page.keyboard.press("Escape")
            expect(page.get_by_label("Zoeken in de kluis")).not_to_be_focused()
            page.keyboard.press("j")
            expect(page.locator(".wv-items button.active")).to_contain_text("Grafana")
            page.keyboard.press("u")
            expect(page.locator(".wv-keys")).to_contain_text("Gebruikersnaam gekopieerd")
            assert page.evaluate("navigator.clipboard.readText()") == "admin"
            page.keyboard.press("t")  # backlog 169: de verificatiecode van nu
            expect(page.locator(".wv-keys")).to_contain_text("Verificatiecode gekopieerd")
            valid = {totp.code_at(TOTP_SECRET, time.time() + d) for d in (-30, 0, 30)}
            assert page.evaluate("navigator.clipboard.readText()") in valid
            row = page.locator(".wv-row", has_text="Grafana")
            row.hover()
            expect(row.get_by_role("button", name="Verificatiecode van Grafana kopiëren")).to_be_visible()
            row.get_by_role("button", name="Wachtwoord van Grafana kopiëren").click()
            expect(page.locator(".wv-keys")).to_contain_text("Wachtwoord gekopieerd")
            assert page.evaluate("navigator.clipboard.readText()") not in ("", "admin")
            page.keyboard.press("Escape")
            expect(page.locator(".wv-items button.active")).to_have_count(0)
            page.keyboard.press("n")
            expect(page.locator(".wv-detail").get_by_role("heading", name=re.compile("Nieuw item"))).to_be_visible()
            page.locator(".wv-detail").get_by_role("button", name="Annuleren").click()
            page.get_by_label("Zoeken in de kluis").fill("")
            shot(page, "04b-sneltoetsen")

            step("Verificatiecodes: de code van nu in elke rij, klikken kopieert (backlog 188)")
            page.locator(".wv-nav button", has_text="Verificatiecodes").click()
            expect(page.locator(".wv-items .wv-row", has_text="NAS")).to_have_count(0)  # geen TOTP-sleutel
            code_btn = page.locator(".wv-row", has_text="Grafana").get_by_role(
                "button", name="Verificatiecode van Grafana kopiëren"
            )
            expect(code_btn).to_be_visible()  # ook zonder hover
            expect(code_btn.locator(".mono")).to_have_text(re.compile(r"^\d{3} \d{3}$"), timeout=10_000)
            valid = {totp.code_at(TOTP_SECRET, time.time() + d) for d in (-30, 0, 30)}
            assert code_btn.locator(".mono").inner_text().replace(" ", "") in valid
            expect(code_btn.locator(".wv-code-left")).to_have_text(re.compile(r"^\d{1,2}s$"))
            code_btn.click()
            expect(page.locator(".wv-keys")).to_contain_text("Verificatiecode gekopieerd")
            assert page.evaluate("navigator.clipboard.readText()") in valid
            a11y_check(page, "webkluis: verificatiecodes")
            shot(page, "04c-verificatiecodes")
            page.locator(".wv-nav button", has_text="Alle items").click()

            step("Ctrl+O: item openen op naam, gebruikersnaam of website, recent bovenaan (backlog 163)")
            search_box = page.get_by_label("Zoeken in de kluis")
            search_box.fill("grafana")  # NAS staat nu niet in de lijst
            page.keyboard.press("Control+o")  # ook vanuit het zoekveld
            box = page.get_by_role("combobox", name="Item zoeken op naam, gebruikersnaam of website")
            expect(box).to_be_focused()
            listbox = page.get_by_role("listbox", name="Items", exact=True)
            options = listbox.get_by_role("option")
            box.fill("nas.lan")  # website
            expect(options).to_have_count(1)
            expect(options.first).to_contain_text("NAS")
            expect(options.first).to_contain_text("root · nas.lan")
            page.keyboard.press("Enter")
            # Meteen u, zonder eerst te wachten: de focus staat dan al op het item, niet meer in het
            # zoekveld waar de snelkiezer vandaan kwam (backlog 209: met een setTimeout kwam de toets er
            # soms vóór en belandde de u in het zoekveld).
            page.keyboard.press("u")
            expect(page.locator(".wv-keys")).to_contain_text("Gebruikersnaam gekopieerd")
            expect(box).to_be_hidden()
            expect(search_box).to_have_value("")
            expect(page.locator(".wv-items button.active")).to_contain_text("NAS")
            expect(page.locator(".wv-detail").get_by_role("heading", name="NAS")).to_be_visible()
            assert page.evaluate("navigator.clipboard.readText()") == "root"
            # NAS heeft geen TOTP: geen ⏱ en t doet niets.
            nas_row = page.locator(".wv-row", has_text="NAS")
            expect(nas_row.get_by_role("button", name="Gebruikersnaam van NAS kopiëren")).to_be_attached()
            expect(nas_row.get_by_role("button", name=re.compile("Verificatiecode"))).to_have_count(0)
            page.keyboard.press("t")
            assert page.evaluate("navigator.clipboard.readText()") == "root"
            page.keyboard.press("Control+o")
            box.fill("admin")  # gebruikersnaam
            expect(options.first).to_contain_text("Grafana")
            page.keyboard.press("Enter")
            expect(page.locator(".wv-items button.active")).to_contain_text("Grafana")
            # Zonder zoekterm: recent geopend eerst, het open item zelf niet.
            page.keyboard.press("Control+o")
            expect(options.first).to_contain_text("NAS")
            expect(options.first).to_contain_text("recent geopend")
            expect(listbox).not_to_contain_text("Grafana")
            a11y_check(page, "webkluis: item openen (Ctrl+O)")
            shot(page, "04d-item-openen")
            page.keyboard.press("Escape")
            expect(box).to_be_hidden()
            recent = page.evaluate("JSON.parse(localStorage.getItem('vaultx.vault.recent'))")
            assert recent[:2] == [grafana_id, nas_id], recent  # enkel id's, nieuwste eerst

            step("Generatorgeschiedenis: versleuteld in deze browser, kopiëren, terugzetten en wissen (backlog 182)")
            stored = page.evaluate("() => JSON.stringify(localStorage)")
            assert "vaultx.webVault.generatorHistory." in stored, list(page.evaluate("() => Object.keys(localStorage)"))
            assert new_pw not in stored and phrase not in stored, "generatorgeschiedenis staat leesbaar in de browser"
            page.get_by_role("button", name="Generatorgeschiedenis…").click()
            dialog = page.locator("dialog[open]")
            rows = dialog.get_by_role("list", name="Gemaakte wachtwoorden").get_by_role("listitem")
            expect(rows.first).to_be_visible(timeout=30_000)
            assert rows.count() >= 2, rows.count()  # het eerste met Genereren en wat nu in Grafana staat
            expect(dialog).not_to_contain_text(new_pw)
            rows.first.get_by_role("button", name=re.compile("^Tonen")).click()
            expect(rows.first).to_contain_text(new_pw)  # nieuwste eerst
            rows.first.get_by_role("button", name=re.compile("^Kopiëren")).click()
            expect(rows.first.get_by_role("button", name=re.compile("^Gekopieerd"))).to_be_visible()
            assert page.evaluate("navigator.clipboard.readText()") == new_pw
            a11y_check(page, "webkluis: generatorgeschiedenis")
            shot(page, "04e-generatorgeschiedenis")
            dialog.locator(".form-actions").get_by_role("button", name="Sluiten").click()
            expect(page.locator("dialog[open]")).to_have_count(0)
            # In de editor zet "Gebruiken" een vorig wachtwoord terug, zonder het formulier te versturen.
            detail.get_by_role("button", name="Bewerken").click()
            page.get_by_role("button", name="Instellingen van de generator").click()
            page.get_by_role("button", name="Geschiedenis…", exact=True).click()
            rows.nth(1).get_by_role("button", name=re.compile("^Tonen")).click()
            older = rows.nth(1).locator(".wv-field-value").inner_text()
            assert older and older != new_pw, older
            rows.nth(1).get_by_role("button", name=re.compile("^Gebruiken")).click()
            expect(page.locator("dialog[open]")).to_have_count(0)
            expect(page.get_by_label("Wachtwoord", exact=True)).to_have_value(older)
            detail.get_by_role("button", name="Annuleren").click()
            expect(detail.get_by_role("button", name="Bewerken")).to_be_visible()
            c, key = client.by_name("Grafana")
            assert client.dec(c["login"]["password"], key) == new_pw, "Gebruiken mag niets bewaren"
            page.get_by_role("button", name="Generatorgeschiedenis…").click()
            dialog.get_by_role("button", name="Wissen").click()
            dialog.get_by_role("button", name="Zeker? Alles wissen").click()
            expect(dialog).to_contain_text("Nog niets")
            keys = page.evaluate("() => Object.keys(localStorage)")
            assert not [k for k in keys if "generatorHistory" in k], keys
            dialog.locator(".form-actions").get_by_role("button", name="Sluiten").click()

            step("De webkluis staat in de apparatenlijst")
            page.get_by_role("link", name="Apps, apparaten en beveiliging").click()
            expect(page.get_by_text("VaultX-webkluis (Chrome)", exact=True)).to_be_visible()
            a11y_check(page, "webkluis: apps, apparaten en beveiliging")

            step("API-sleutel voor bw login --apikey tonen en ermee inloggen")
            card = page.locator(".card", has=page.get_by_role("heading", name="API-sleutel voor de Bitwarden-CLI"))
            card.get_by_label("Master password voor de API-sleutel").fill(PASSWORD)
            card.get_by_role("button", name="Sleutel tonen").click()
            expect(card.get_by_text(re.compile(r"^user\."))).to_be_visible(timeout=30_000)
            client_id = card.get_by_text(re.compile(r"^user\.")).inner_text()
            client_secret = card.locator("dd code").nth(1).inner_text()
            r = httpx.post(
                f"{api}/identity/connect/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "scope": "api",
                    "deviceType": "8",
                    "deviceIdentifier": "e2e-apikey",
                    "deviceName": "server",
                },
            )
            assert r.status_code == 200, r.text

            step("VaultX Invuller: wat ze invulde, mislukte logins en items die ze niet kan invullen")
            router = client.create_plain_login("Router", "http://192.168.1.1")
            client.create_plain_login("Zonder adres", None)
            grafana = client.by_name("Grafana")[0]["id"]
            events = [
                {"item_id": grafana, "host": "grafana.example.com", "kind": "fill"},
                {"item_id": grafana, "host": "grafana.example.com", "kind": "fill"},
                {"item_id": router, "host": "192.168.1.1", "kind": "fill"},
                {"item_id": router, "host": "192.168.1.1", "kind": "failed"},
            ]
            r = httpx.post(f"{api}/api/vaultx/fill-events", headers=client.headers, json={"events": events})
            assert r.json() == {"saved": 4}, r.text
            page.reload()
            # Na herladen is de webkluis dicht: enkel ids en hosts, geen namen.
            card = page.locator(".card", has=page.get_by_role("heading", name="VaultX Invuller"))
            expect(card.get_by_text("grafana.example.com")).to_be_visible(timeout=30_000)
            expect(card.get_by_text("Open de webkluis")).to_be_visible()
            expect(card.get_by_text("Grafana", exact=True)).to_have_count(0)
            page.get_by_role("link", name="Items", exact=True).click()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)
            page.get_by_label("Master password").fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.locator(".wv-items button", has_text="Router")).to_be_visible(timeout=30_000)
            page.get_by_role("link", name="Apps, apparaten en beveiliging").click()
            expect(card.get_by_role("cell", name="Grafana", exact=True)).to_be_visible(timeout=30_000)
            expect(card.get_by_text("Login mislukt na invullen")).to_be_visible()
            expect(card.locator("p", has_text="zonder adres")).to_contain_text("Zonder adres")
            expect(card.locator("p", has_text="enkel http")).to_contain_text("Router")
            shot(page, "06-invuller-inzicht", card)

            step("Na herladen: VaultX onthield welke items gelekt zijn, zonder nieuwe controle")
            page.get_by_role("link", name="Items", exact=True).click()
            page.locator(".wv-nav button", has_text="Gelekte wachtwoorden").click()
            for name in ("NAS", "Grafana"):
                row = page.locator(".wv-items button", has_text=name)
                expect(row).to_contain_text("gelekt", timeout=30_000)
                expect(row).not_to_contain_text("×")
            expect(page.locator(".wv-items .wv-row")).to_have_count(2)
            assert len(leak_puts) == 2, leak_puts

            step("Lekcheck niet bereikbaar (webcheck 13/12): een rustige melding, geen kale 502")

            def hibp_down(route) -> None:
                body = {"error": "leakcheck_unreachable", "detail": "Lekcheck niet bereikbaar (ConnectError)."}
                route.fulfill(status=503, content_type="application/json", body=json.dumps(body))

            page.route("**/api/v1/password-health/pwned/*", hibp_down)
            page.get_by_role("button", name=re.compile("^Opnieuw controleren")).click()
            notice = page.get_by_role("status").filter(has_text="Lekcheck niet bereikbaar.")
            expect(notice).to_be_visible(timeout=30_000)
            expect(notice).to_contain_text("api.pwnedpasswords.com")
            expect(page.locator(".wv-health .error-box")).to_have_count(0)
            # Niets onthouden: de items van de vorige controle blijven als gelekt staan.
            expect(page.locator(".wv-items .wv-row")).to_have_count(2)
            assert len(leak_puts) == 2, leak_puts
            shot(page, "04d-lekcheck-niet-bereikbaar")
            page.unroute("**/api/v1/password-health/pwned/*", hibp_down)

            step("Onveilige websites (backlog 238): logins op http://, in de browser uitgerekend")
            unsafe = page.locator(".wv-nav button", has_text="Onveilige websites")
            unsafe.click()
            router_row = page.locator(".wv-items button", has_text="Router")
            expect(router_row).to_contain_text("http://192.168.1.1 (LAN)", timeout=30_000)
            expect(page.locator(".wv-items button", has_text="Uptime Kuma")).to_contain_text("http://kuma.lan:3001 (LAN)")
            expect(page.locator(".wv-items button", has_text="Grafana")).to_have_count(0)
            expect(page.locator(".wv-items .wv-row")).to_have_count(2)  # Router en Uptime Kuma
            expect(unsafe.locator(".muted")).to_have_text("2")
            expect(page.locator(".wv-health")).to_contain_text("Alles gebeurt in je browser")
            router_row.click()
            hint = page.locator(".wv-detail .wv-unsecured-hint")
            expect(hint).to_contain_text("http://192.168.1.1")
            expect(hint.get_by_role("link", name="Probeer https://192.168.1.1")).to_have_attribute(
                "href", "https://192.168.1.1/"
            )
            a11y_check(page, "webkluis: onveilige websites")

            step("Waar kan tweestapsverificatie aan (plugin tweestap-mogelijk): de browser vergelijkt")
            client.create_plain_login("Forum", "https://forum.example.org/login")
            # In het echt haalt VaultX de lijst bij 2FA Directory; hier antwoordt de test (geen internet).
            ctx.route("**/api/v1/tweestap/sites", fake_twofa)
            r = page.request.put(
                f"{ui}/api/v1/plugins", headers={"X-VaultX-CSRF": "1"}, data={"changes": {"tweestap-mogelijk": True}}
            )
            assert r.ok, r.text()
            page.reload()
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            twofa = page.locator(".wv-nav button", has_text="Tweestap mogelijk")
            # Grafana (example.com) heeft al een TOTP-sleutel, NAS en Router staan op het thuisnetwerk.
            expect(twofa.locator(".muted")).to_have_text("1", timeout=30_000)
            twofa.click()
            expect(page.locator(".wv-items .wv-row")).to_have_count(1)
            forum = page.locator(".wv-items button", has_text="Forum")
            expect(forum).to_contain_text("example.org")
            expect(page.get_by_text(re.compile(r"Lijst van .* \(2 sites\)"))).to_be_visible()
            expect(page.get_by_role("button", name="Lijst nu ophalen")).to_be_visible()  # beheerder
            expect(page.get_by_role("link", name="2FA Directory")).to_have_attribute("href", "https://2fa.directory")
            forum.click()
            how = page.locator(".wv-detail").get_by_role("link", name="Hoe zet je het aan?")
            expect(how).to_have_attribute("href", "https://example.org/help/2fa")
            a11y_check(page, "webkluis: tweestap mogelijk")
            shot(page, "08-tweestap-mogelijk")

            page.get_by_role("link", name="Apps, apparaten en beveiliging").click()

            step("Tweestapsverificatie aan: de webkluis vraagt de code bij ontgrendelen")
            card = page.locator(".card", has=page.get_by_role("heading", name="Tweestapsverificatie"))
            card.get_by_label("Master password").fill(PASSWORD)
            card.get_by_role("button", name="Instellen met een authenticator-app").click()
            expect(card.locator("img.qr")).to_be_visible(timeout=30_000)
            secret = card.locator("code").first.inner_text().strip()
            card.get_by_label("Code uit de app").fill(totp.code_at(secret))
            card.get_by_role("button", name="Aanzetten").click()
            expect(card.locator(".recovery-code")).to_be_visible()
            a11y_check(page, "webkluis: tweestapsverificatie aangezet")

            page.get_by_role("link", name="Items", exact=True).click()
            page.get_by_role("button", name="Vergrendelen").click()
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            code_field = page.get_by_label(re.compile("Code uit je authenticator-app"))
            expect(code_field).to_be_visible(timeout=30_000)
            a11y_check(page, "webkluis: code bij ontgrendelen")
            shot(page, "05-tweestap-bij-ontgrendelen")
            code_field.fill(totp.code_at(secret, time.time() + 30))
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.locator(".wv-items button", has_text="Grafana")).to_be_visible(timeout=30_000)

            step("Kluis exporteren als .zip met bijlagen, zonder en met wachtwoord (plugin kluis-export)")

            def mine() -> list[dict]:
                ciphers = client.sync()["ciphers"]
                return [c for c in ciphers if not c.get("organizationId") and not c.get("deletedDate")]

            before = mine()
            nas_before = client.by_name("NAS")[0]
            page.get_by_role("button", name="Exporteren…").click()
            dialog = page.locator("dialog[open]")
            expect(dialog.get_by_role("heading", name="Kluis exporteren")).to_be_visible()
            expect(dialog).to_contain_text("1 bijlage")
            a11y_check(page, "webkluis: exporteren")
            dialog.get_by_label("Met een wachtwoord versleutelen (aangeraden)").uncheck()
            expect(dialog.get_by_role("note")).to_contain_text("leesbaar")
            dialog.get_by_label("Master password (ter bevestiging)").fill(PASSWORD)
            with page.expect_download() as dl:
                dialog.get_by_role("button", name="Exporteren").click()
            name = dl.value.suggested_filename
            assert re.fullmatch(r"vaultx-export-\d{4}-\d\d-\d\d\.zip", name), name
            with zipfile.ZipFile(dl.value.path()) as z:
                # De indeling van Bitwarden: de bijlage leesbaar in een map met de naam van het item.
                assert z.read("attachments/NAS/router-backup.txt") == ATTACHMENT, z.namelist()
                data = json.loads(z.read("data.json"))
            assert data["encrypted"] is False, data.keys()
            assert len(data["items"]) == len(before), (len(data["items"]), len(before))
            nas = next(i for i in data["items"] if i["name"] == "NAS")
            assert nas["vaultxAttachments"] == [
                {"path": "attachments/NAS/router-backup.txt", "fileName": "router-backup.txt"}
            ], nas
            expect(dialog).to_contain_text("niet versleuteld")
            dialog.locator(".form-actions").get_by_role("button", name="Sluiten").click()

            page.get_by_role("button", name="Exporteren…").click()
            dialog.get_by_label("Wachtwoord voor de export").fill("export-e2e-ww")
            dialog.get_by_label("Nog eens").fill("export-e2e-ww")
            dialog.get_by_label("Master password (ter bevestiging)").fill(PASSWORD)
            with page.expect_download() as dl:
                dialog.get_by_role("button", name="Exporteren").click()
            expect(dialog).to_contain_text("versleuteld met je exportwachtwoord")
            dialog.locator(".form-actions").get_by_role("button", name="Sluiten").click()
            with tempfile.TemporaryDirectory() as tmp:
                sealed = Path(tmp) / dl.value.suggested_filename
                dl.value.save_as(sealed)
                raw = sealed.read_bytes()
                with zipfile.ZipFile(sealed) as z:
                    assert z.namelist() == ["data.json", "LEESMIJ.txt", "attachments/1/1.bin"], z.namelist()
                    head = json.loads(z.read("data.json"))
                assert head["encrypted"] is True and head["passwordProtected"] is True, head.keys()
                # Geen namen van items of bijlagen, geen inhoud: alles zit in de versleutelde data.json.
                for secret in (b"router-backup", ATTACHMENT[:20], b"Grafana", b"nas-geheim"):
                    assert secret not in raw, secret

                step("Die export weer importeren: items, map en bijlage komen terug")
                page.get_by_role("button", name="Importeren…").click()
                expect(dialog.get_by_role("heading", name="Importeren in je kluis")).to_be_visible()
                dialog.get_by_label("Bestand (.json, .zip of .csv)").set_input_files(str(sealed))
                dialog.get_by_label("Wachtwoord van de export").fill("fout-wachtwoord")
                dialog.get_by_role("button", name="Openen").click()
                expect(dialog.get_by_role("alert")).to_contain_text("Verkeerd wachtwoord", timeout=30_000)
                dialog.get_by_label("Wachtwoord van de export").fill("export-e2e-ww")
                dialog.get_by_role("button", name="Openen").click()
                summary = dialog.get_by_role("status")
                expect(summary).to_contain_text(f"{len(before)} items", timeout=30_000)
                expect(summary).to_contain_text("1 bijlage")
                a11y_check(page, "webkluis: importeren")
                shot(page, "07-importeren")
                dialog.get_by_role("button", name="Importeren").click()
                expect(dialog).to_contain_text("Klaar:", timeout=60_000)
                expect(dialog).to_contain_text("1 bijlage geïmporteerd")
                dialog.locator(".form-actions").get_by_role("button", name="Sluiten").click()
            after = mine()
            assert len(after) == 2 * len(before), (len(after), len(before))
            copies = [c for c in after if c["id"] != nas_before["id"]]
            copies = [c for c in copies if client.dec(c["name"], client.key_for(c)) == "NAS"]
            assert len(copies) == 1, copies
            copy, key = copies[0], client.key_for(copies[0])
            # Dezelfde kluis: de map met hetzelfde id wordt hergebruikt, geen tweede "Thuis".
            assert copy["folderId"] == nas_before["folderId"], copy["folderId"]
            assert client.dec(copy["login"]["password"], key) == client.dec(
                nas_before["login"]["password"], client.key_for(nas_before)
            )
            att = copy["attachments"][0]
            assert client.dec(att["fileName"], key) == "router-backup.txt"
            att_key = decrypt(att["key"], key[:32], key[32:])
            assert decrypt_blob(httpx.get(att["url"]).content, att_key) == ATTACHMENT
            expect(page.locator(".wv-items button", has_text="NAS")).to_have_count(2, timeout=30_000)

            step("Importeren uit de CSV van Edge (backlog 256): dubbels overslaan, in een eigen map")
            nas, nas_key = client.by_name("NAS")
            nas_pw = client.dec(nas["login"]["password"], nas_key)
            before_csv = mine()
            csv_text = (
                "name,url,username,password,note\r\n"
                'Modem,https://modem.example.com/login,beheer,"ge,heim""1","twee\nregels"\r\n'
                'Modem,https://modem.example.com/login,beheer,"ge,heim""1",\r\n'
                f"NAS,https://nas.lan/,root,{nas_pw},\r\n"
                ",android://abc@com.example.app/,app-user,app-ww,\r\n"
            )
            with tempfile.TemporaryDirectory() as tmp:
                csv_path = Path(tmp) / "Microsoft Edge Passwords.csv"
                csv_path.write_text(csv_text, encoding="utf-8")
                page.get_by_role("button", name="Importeren…").click()
                expect(dialog.get_by_role("heading", name="Importeren in je kluis")).to_be_visible()
                dialog.get_by_label("Bestand (.json, .zip of .csv)").set_input_files(str(csv_path))
                summary = dialog.get_by_role("status")
                expect(summary).to_contain_text("CSV van Edge, Chrome of een andere Chromium-browser", timeout=30_000)
                expect(summary).to_contain_text("In dit bestand: 4 items")
                expect(summary).to_contain_text("Er komen 2 items bij")
                # De tweede Modem staat twee keer in het bestand, NAS al in de kluis.
                expect(dialog.get_by_label(re.compile("2 items staan al in je kluis"))).to_be_checked()
                expect(dialog.get_by_label(re.compile('in de map "Uit Edge of Chrome"'))).to_be_checked()
                a11y_check(page, "webkluis: importeren uit een CSV")
                shot(page, "07b-importeren-csv")
                dialog.get_by_role("button", name="Importeren").click()
                expect(dialog).to_contain_text("Klaar: 2 items", timeout=60_000)
                expect(dialog.get_by_role("note")).to_contain_text("Verwijder het CSV-bestand")
                dialog.locator(".form-actions").get_by_role("button", name="Sluiten").click()
            after_csv = mine()
            assert len(after_csv) == len(before_csv) + 2, (len(after_csv), len(before_csv))
            modem, mkey = client.by_name("Modem")
            assert client.dec(modem["login"]["password"], mkey) == 'ge,heim"1'
            assert client.dec(modem["notes"], mkey) == "twee\nregels"
            assert client.dec(modem["login"]["uris"][0]["uri"], mkey) == "https://modem.example.com/login"
            app, akey = client.by_name("com.example.app")
            assert client.dec(app["login"]["uris"][0]["uri"], akey) == "androidapp://com.example.app"
            folders = {f["id"]: client.dec(f["name"], client.user_key) for f in client.sync()["folders"]}
            assert folders[modem["folderId"]] == "Uit Edge of Chrome", folders
            assert app["folderId"] == modem["folderId"]
            expect(page.locator(".wv-items button", has_text="NAS")).to_have_count(2)

            step("Zwakke sleutelafleiding (backlog 276): waarschuwing en met één knop naar Argon2id")
            weak_ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="nl-BE")
            weak = weak_ctx.new_page()
            weak.on("pageerror", lambda e: errors.append(str(e)))
            fake.next_claims = {
                "sub": "zwak",
                "email": "zwak@example.com",
                "email_verified": True,
                "preferred_username": "zwak",
                "name": "Zwak",
                "groups": [],
            }
            weak.goto(f"{ui}/auth/login?next=/")
            expect(weak.locator("main h1").first).to_be_visible(timeout=30_000)
            # Een kluis zoals een Bitwarden-client hem kan aanmaken: Argon2id met 16 MiB (toegelaten, maar zwak).
            weak_pw = "zwak-master-password"
            _, payload = new_enrollment("zwak@example.com", weak_pw)
            weak_user_key = os.urandom(64)
            old_mkey = argon2_master_key(weak_pw, "zwak@example.com", 2, 16, 1)
            payload.update(
                kdf=1,
                kdf_iterations=2,
                kdf_memory=16,
                kdf_parallelism=1,
                master_password_hash=master_password_hash(old_mkey, weak_pw),
                user_key=encrypt(weak_user_key, *stretch(old_mkey)),
            )
            r = weak.request.post(f"{ui}/api/v1/me/vault", data=payload, headers={"X-VaultX-CSRF": "1"})
            assert r.status == 201, r.text()
            weak.goto(f"{ui}/vault/settings")
            card = weak.locator(".card", has=weak.get_by_role("heading", name="Je kluis is zwakker beveiligd"))
            expect(card).to_contain_text("Argon2id met 16 MiB geheugen", timeout=30_000)
            a11y_check(weak, "/vault/settings (zwakke sleutelafleiding)")
            shot(weak, "kluis-zwakke-sleutelafleiding", card)
            card.get_by_label("Huidig master password").fill("fout-wachtwoord")
            card.get_by_role("button", name="Overschakelen naar Argon2id").click()
            expect(card.locator(".error-box")).to_be_visible(timeout=30_000)
            card.get_by_label("Huidig master password").fill(weak_pw)
            card.get_by_role("button", name="Overschakelen naar Argon2id").click()
            expect(weak.get_by_role("status").filter(has_text="Je kluis gebruikt nu Argon2id")).to_be_visible(
                timeout=60_000
            )
            status = weak.request.get(f"{ui}/api/v1/me/vault").json()
            assert (status["kdf"], status["kdf_iterations"], status["kdf_memory"], status["kdf_parallelism"]) == (
                1,
                3,
                64,
                4,
            ), status
            # Hetzelfde master password, nieuwe master key: de user key is dezelfde gebleven.
            new_mkey = argon2_master_key(weak_pw, "zwak@example.com", 3, 64, 4)
            r = weak.request.post(
                f"{ui}/api/v1/me/vault/unlock",
                data={"master_password_hash": master_password_hash(new_mkey, weak_pw)},
                headers={"X-VaultX-CSRF": "1"},
            )
            assert r.status == 200, r.text()
            assert unwrap_user_key(new_mkey, r.json()["user_key"]) == weak_user_key
            weak.reload()
            expect(weak.get_by_role("heading", name="Vergrendelen na inactiviteit")).to_be_visible(timeout=30_000)
            expect(weak.get_by_role("heading", name="Je kluis is zwakker beveiligd")).to_have_count(0)

            step("Mijn kluis > Apps, apparaten en beveiliging in het Engels: de hele inhoud volgt de taal")
            csrf = {"X-VaultX-CSRF": "1"}
            r = weak.request.put(f"{ui}/api/v1/me/locale", data={"locale": "en"}, headers=csrf)
            assert r.ok, r.text()
            weak.goto(f"{ui}/vault/settings")
            expect(weak.locator("main h1")).to_have_text("My vault", timeout=30_000)
            expect(weak.get_by_role("link", name="Apps, devices and security")).to_be_visible()
            for heading in ("Connect a Bitwarden app", "Devices", "Two-step verification", "Change master password"):
                expect(weak.get_by_role("heading", name=heading, exact=True)).to_be_visible()
            main = weak.locator("main")
            expect(main).to_contain_text("Argon2id, 3 iterations, 64 MiB, parallelism 4")
            for dutch in ("Mijn kluis", "Apparaten", "Tweestapsverificatie", "Afmelden", "Kluis leegmaken", "iteraties"):
                expect(main).not_to_contain_text(dutch)
            a11y_check(weak, "/vault/settings (Engels)")
            if shots:
                weak.screenshot(path=str(shots / "kluis-instellingen-engels.png"), full_page=True)

            step("Mijn kluis > Items in het Engels: ontgrendelen, lijst, nieuw item, details en snelkiezer")
            weak.goto(f"{ui}/vault")
            expect(weak.get_by_role("heading", name="Unlock vault")).to_be_visible(timeout=30_000)
            main = weak.locator("main")
            expect(main).to_contain_text("Your browser derives your key from your master password")
            weak.get_by_label("Master password for zwak@example.com").fill(weak_pw)
            weak.get_by_role("button", name="Unlock", exact=True).click()
            expect(main).to_contain_text("Pick an item, or create a new one.", timeout=60_000)
            for label in ("All items", "Favorites", "Secure note", "Identity", "SSH key", "No folder", "Trash"):
                expect(weak.locator(".wv-nav button", has_text=label).first).to_be_visible()
            for head in ("Types", "Folders"):
                expect(weak.locator(".wv-nav-head", has_text=head)).to_be_visible()
            weak.get_by_role("button", name="+ New").click()
            weak.get_by_role("menuitem", name="Login").click()
            detail = weak.locator(".wv-detail")
            expect(detail.get_by_role("heading", name="New item: Login")).to_be_visible()
            weak.get_by_label("Name", exact=True).fill("Router")
            expect(weak.get_by_label("Folder", exact=True)).to_contain_text("No folder")
            weak.get_by_label("Username", exact=True).fill("admin")
            weak.get_by_label("Password", exact=True).fill("router-geheim-123")
            weak.get_by_label("Website 1", exact=True).fill("router.example.com")
            weak.get_by_role("button", name="+ field").click()
            expect(weak.get_by_label("Type of field 1")).to_contain_text("Hidden")
            weak.get_by_label("Type of field 1").select_option("1")
            weak.get_by_label("Name of field 1").fill("PIN")
            weak.get_by_label("Value of field 1").fill("1234")
            weak.get_by_role("button", name="Save", exact=True).click()
            expect(detail.get_by_role("heading", name="Router")).to_be_visible(timeout=30_000)
            for text in ("Username", "Password", "Custom fields", "Last modified"):
                expect(detail).to_contain_text(text)
            for button in ("Edit", "Clone", "Move to trash", "Add to favorites"):
                expect(detail.get_by_role("button", name=button, exact=True)).to_be_visible()
            for dutch in ("Gebruikersnaam", "Wachtwoord", "Eigen velden", "Bewerken", "Klonen", "Laatst gewijzigd", "Tonen"):
                expect(main).not_to_contain_text(dutch)
            a11y_check(weak, "/vault (Engels)")
            if shots:
                weak.screenshot(path=str(shots / "kluis-items-engels.png"), full_page=True)
            weak.keyboard.press("Escape")
            weak.keyboard.press("Control+o")
            box = weak.get_by_role("combobox", name="Search items by name, username or website")
            expect(box).to_be_focused()
            expect(weak.get_by_role("listbox", name="Items", exact=True).get_by_role("option").first).to_contain_text(
                "admin · router.example.com"
            )
            weak.keyboard.press("Escape")

            step("Delen en noodtoegang in het Engels: Emergency access, Sends en Share via link")
            weak.get_by_role("button", name="Emergency access…").click()
            dialog = weak.locator("dialog[open]")
            expect(dialog.get_by_role("heading", name="Who may access my vault")).to_be_visible(timeout=30_000)
            expect(dialog.get_by_role("heading", name="Add trusted person")).to_be_visible()
            expect(dialog).to_contain_text("Give a trusted person access to your vault in case something happens to you.")
            expect(dialog).to_contain_text("Your fingerprint phrase:")
            for dutch in ("Noodtoegang", "Wie mag", "Vertrouwd persoon", "vingerafdrukzin"):
                expect(dialog).not_to_contain_text(dutch)
            dialog.get_by_role("button", name="Close").first.click()
            weak.get_by_role("button", name="Sends…").click()
            dialog = weak.locator("dialog[open]")
            expect(dialog.get_by_role("heading", name="Open links (0)")).to_be_visible(timeout=30_000)
            expect(dialog).to_contain_text("Share a password, text or file with someone without VaultX")
            expect(dialog.get_by_label("Valid for")).to_contain_text("1 hour")
            expect(dialog.get_by_label("Valid for")).to_contain_text("7 days")
            dialog.get_by_role("button", name="Close").first.click()
            weak.locator(".wv-items button", has_text="Router").first.click()
            detail.get_by_role("button", name="Share via link…").click()
            dialog = weak.locator("dialog[open]")
            expect(dialog.get_by_text("What do you share?")).to_be_visible(timeout=30_000)
            expect(dialog.get_by_role("button", name="Create link")).to_be_visible()
            expect(dialog).to_contain_text("Username")
            for dutch in ("Wat deel je", "Eenmalig", "Gebruikersnaam", "Wachtwoord"):
                expect(dialog).not_to_contain_text(dutch)
            if shots:
                dialog.screenshot(path=str(shots / "delen-via-link-engels.png"))
            dialog.get_by_role("button", name="Close").first.click()

            step("Exporteren, importeren en noodkit in het Engels: vensters, README.txt, CSV-map en afdrukblad")
            weak.get_by_role("button", name="Export…").click()
            dialog = weak.locator("dialog[open]")
            expect(dialog.get_by_role("heading", name="Export vault")).to_be_visible(timeout=30_000)
            expect(dialog).to_contain_text(re.compile(r"Your personal items \(\d+, without the trash and shared vaults\)"))
            expect(dialog).to_contain_text(re.compile(r"\.zip with attachments \(\d+ attachments?"))
            dialog.get_by_label("Encrypt with a password (recommended)").uncheck()
            expect(dialog.get_by_role("note")).to_contain_text("everything in the file is readable")
            dialog.get_by_label("Master password (to confirm)").fill(weak_pw)
            with weak.expect_download() as dl:
                dialog.get_by_role("button", name="Export", exact=True).click()
            expect(dialog).to_contain_text(re.compile(r"Done: \d+ items? and \d+ attachments? saved in"), timeout=30_000)
            expect(dialog).to_contain_text(", not encrypted.")
            for dutch in ("Klaar", "bijlage", "versleuteld"):
                expect(dialog).not_to_contain_text(dutch)
            with zipfile.ZipFile(dl.value.path()) as z:
                names = z.namelist()
                assert "README.txt" in names and "LEESMIJ.txt" not in names, names
                readme = z.read("README.txt").decode()
            assert "NO PASSWORD: everything in this zip is readable" in readme, readme
            assert re.search(r"data\.json +\d+ items? in Bitwarden's JSON format", readme), readme
            dialog.locator(".form-actions").get_by_role("button", name="Close").click()

            with tempfile.TemporaryDirectory() as tmp:
                csv_path = Path(tmp) / "Microsoft Edge Passwords.csv"
                csv_path.write_text(
                    "name,url,username,password,note\r\nSwitch,https://switch.example.com/,admin,switch-geheim,\r\n",
                    encoding="utf-8",
                )
                weak.get_by_role("button", name="Import…").click()
                dialog = weak.locator("dialog[open]")
                expect(dialog.get_by_role("heading", name="Import into your vault")).to_be_visible(timeout=30_000)
                expect(dialog).to_contain_text("An export from VaultX or Bitwarden:")
                dialog.get_by_label("File (.json, .zip or .csv)").set_input_files(str(csv_path))
                summary = dialog.get_by_role("status")
                expect(summary).to_contain_text("CSV from Edge, Chrome or another Chromium browser.", timeout=30_000)
                expect(summary).to_contain_text("In this file: 1 item,")
                expect(dialog.get_by_label('Put what has no folder in the folder "From Edge or Chrome"')).to_be_checked()
                dialog.get_by_role("button", name="Import", exact=True).click()
                expect(dialog).to_contain_text("Done: imported 1 item, 1 new folder and 0 attachments.", timeout=60_000)
                expect(dialog.get_by_role("note")).to_contain_text("Delete the CSV file now")
                if shots:
                    dialog.screenshot(path=str(shots / "importeren-csv-engels.png"))
                dialog.locator(".form-actions").get_by_role("button", name="Close").click()
            expect(weak.locator(".wv-nav button", has_text="From Edge or Chrome")).to_be_visible(timeout=30_000)

            weak.get_by_role("button", name="Emergency kit…").click()
            dialog = weak.locator("dialog[open]")
            expect(dialog.get_by_role("heading", name="Create emergency kit")).to_be_visible(timeout=30_000)
            dialog.get_by_label("Master password (to confirm)").fill(weak_pw)
            dialog.get_by_label("Password for the export").fill("kit-e2e-ww")
            dialog.get_by_label("Repeat", exact=True).fill("kit-e2e-ww")
            with weak.expect_event("download", predicate=lambda d: d.suggested_filename.endswith(".html")) as sheet_dl:
                dialog.get_by_role("button", name="Create emergency kit").click()
            assert re.fullmatch(r"vaultx-emergency-kit-sheet-\d{4}-\d\d-\d\d\.html", sheet_dl.value.suggested_filename)
            sheet = Path(sheet_dl.value.path()).read_text(encoding="utf-8")
            assert '<html lang="en">' in sheet and "<h1>VaultX emergency kit</h1>" in sheet, sheet[:500]
            assert "PBKDF2-SHA256 with 600,000 iterations" in sheet, sheet
            assert "Tools &#62; Import data &#62; &#34;Bitwarden (json)&#34;" in sheet, sheet
            assert "bw import bitwardenjson vaultx-emergency-kit-" in sheet, sheet
            for dutch in ("Terugzetten", "wachtwoord", "Noodkit", "iteraties"):
                assert dutch not in sheet, (dutch, sheet)
            expect(dialog).to_contain_text("Done:", timeout=30_000)
            dialog.get_by_role("button", name="Close").first.click()

            step("Notities ontgrendelen in het Engels, en de webkluis heet zo in de apparatenlijst")
            weak.goto(f"{ui}/notes")
            card = weak.locator(".card", has=weak.get_by_role("heading", name="Unlock vault", exact=True))
            expect(card).to_be_visible(timeout=30_000)
            expect(card).to_contain_text(
                re.compile(r"After \d+ (minutes?|hours?) without activity the vault locks itself \(change\)\.")
            )
            expect(card.get_by_role("link", name="change", exact=True)).to_have_attribute("href", "/vault/settings")
            card.get_by_label("Master password for zwak@example.com").fill(weak_pw)
            card.get_by_role("button", name="Unlock", exact=True).click()
            expect(card).to_be_hidden(timeout=60_000)
            weak.goto(f"{ui}/vault/settings")
            expect(weak.get_by_text("VaultX web vault (Chrome)", exact=True)).to_be_visible(timeout=30_000)
            expect(weak.get_by_text("VaultX-webkluis (Chrome)", exact=True)).to_have_count(0)
            r = weak.request.put(f"{ui}/api/v1/me/locale", data={"locale": None}, headers=csrf)
            assert r.ok, r.text()
            weak_ctx.close()

            assert not errors, errors
            browser.close()
        step("OK: webkluis bekijkt en bewerkt items, versleuteld zoals de Bitwarden-clients")
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(timeout=10)
        vite.wait(timeout=10)


if __name__ == "__main__":
    main()
