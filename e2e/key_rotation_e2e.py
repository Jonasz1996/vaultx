"""Backlog 203: de encryptiesleutel van de kluis vervangen in een echte browser (Chromium via Playwright).

Een "Bitwarden-client" (Python, onafhankelijke crypto uit backend/tests) maakt een map, een item en
een notitie. In de webkluis vervangt de browser de sleutel (master password blijft), daarna:
de oude token werkt niet meer, de client meldt opnieuw aan en krijgt een nieuwe user key die alles
opent (de oude niet meer), een tabblad met de vorige sleutel bewaart niets, en Notities ontgrendelen
toont de notitie. Ongedaan maken zet de vorige sleutel terug. Tot slot opnieuw vervangen met een nieuw
master password en de back-up meteen wissen.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/key_rotation_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

from tests.bw_crypto import decrypt, encrypt, master_key, master_password_hash, unwrap_user_key  # noqa: E402
from tests.fake_oidc import FakeOIDCProvider  # noqa: E402

EMAIL = "jonas@example.com"
OLD_PW = "mijn-eerste-master-password"
NEW_PW = "mijn-nieuwe-langere-master-password"


def bw_login(api: str, password: str) -> tuple[dict, bytes]:
    """Aanmelden zoals een Bitwarden-app: bearer-header en de user key."""
    pre = httpx.post(f"{api}/identity/accounts/prelogin/password", json={"email": EMAIL}).json()
    mkey = master_key(password, pre["salt"], pre["kdfSettings"]["iterations"])
    form = {
        "grant_type": "password",
        "username": EMAIL,
        "password": master_password_hash(mkey, password),
        "scope": "api offline_access",
        "client_id": "cli",
        "deviceType": "25",
        "deviceIdentifier": "e2e-cli",
        "deviceName": "e2e",
    }
    r = httpx.post(f"{api}/identity/connect/token", data=form)
    assert r.status_code == 200, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, unwrap_user_key(mkey, data["Key"])


def enc(key: bytes, text: str) -> str:
    return encrypt(text.encode(), key[:32], key[32:])


def dec(key: bytes, value: str) -> str:
    return decrypt(value, key[:32], key[32:]).decode()


def opens(key: bytes, value: str) -> bool:
    try:
        dec(key, value)
    except Exception:  # noqa: BLE001 - verkeerde sleutel: MAC klopt niet
        return False
    return True


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    def shot(page: Page, name: str, locator=None) -> None:
        if shots:
            (locator or page).screenshot(path=str(shots / f"{name}.png"))

    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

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
            ctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="nl-BE")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None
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
            page.get_by_label("Master password", exact=True).fill(OLD_PW)
            page.get_by_label("Herhaal master password").fill(OLD_PW)
            page.get_by_label("Ik begrijp").check()
            page.get_by_role("button", name="Kluis activeren").click()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)

            step("Een Bitwarden-client maakt een map en een item, de browser een notitie")
            bearer, old_key = bw_login(api, OLD_PW)
            folder = httpx.post(f"{api}/api/folders", json={"name": enc(old_key, "Infra")}, headers=bearer)
            assert folder.status_code == 200, folder.text
            item = {
                "type": 1,
                "name": enc(old_key, "Grafana"),
                "notes": None,
                "favorite": False,
                "folderId": folder.json()["id"],
                "organizationId": None,
                "reprompt": 0,
                "login": {
                    "username": enc(old_key, "admin"),
                    "password": enc(old_key, "grafana-wachtwoord"),
                    "uris": [{"uri": enc(old_key, "https://grafana.example.com"), "match": None}],
                    "totp": None,
                },
                "fields": [],
            }
            r = httpx.post(f"{api}/api/ciphers", json=item, headers=bearer)
            assert r.status_code == 200, r.text
            cipher_id = r.json()["id"]
            blob = {"v": 1, "title": "Wifi thuis", "folder": "", "body": "sleutel: geheim", "pinned": False}
            note = {"content": enc(old_key, json.dumps(blob))}
            r = page.request.post(f"{ui}/api/v1/me/notes", headers={"X-VaultX-CSRF": "1"}, data=note)
            assert r.ok, r.text()

            step("Sleutel vervangen in de webkluis (master password blijft)")
            page.goto(f"{ui}/vault/settings")
            pw_card = page.locator(".card", has=page.get_by_role("heading", name="Master password wijzigen"))
            pw_card.get_by_label("Huidig master password").fill(OLD_PW)
            pw_card.get_by_label("Ook de encryptiesleutel van mijn kluis vervangen").check()
            expect(pw_card.get_by_text("Nieuw master password (leeg = je huidige houden)")).to_be_visible()
            a11y_check(page, "Master password wijzigen met sleutelrotatie")
            shot(page, "01-sleutel-vervangen", pw_card)
            pw_card.get_by_role("button", name="Sleutel vervangen en alle apparaten afmelden").click()
            expect(pw_card.get_by_text("Sleutel van je kluis vervangen")).to_be_visible(timeout=90_000)
            rotation_card = page.locator(".card", has=page.get_by_role("heading", name="Sleutelrotatie"))
            expect(rotation_card.get_by_role("button", name="Ongedaan maken")).to_be_visible()
            a11y_check(page, "Sleutel vervangen: resultaat en back-up")
            shot(page, "02-vervangen", pw_card)
            shot(page, "03-back-up", rotation_card)

            step("De client: oude token weg, opnieuw aanmelden geeft een nieuwe sleutel die alles opent")
            assert httpx.get(f"{api}/api/sync", headers=bearer).status_code == 401
            bearer, new_key = bw_login(api, OLD_PW)
            assert new_key != old_key
            sync = httpx.get(f"{api}/api/sync", headers=bearer).json()
            cipher = next(c for c in sync["ciphers"] if c["id"] == cipher_id)
            assert dec(new_key, cipher["name"]) == "Grafana"
            assert dec(new_key, cipher["login"]["password"]) == "grafana-wachtwoord"
            assert not opens(old_key, cipher["name"])
            assert dec(new_key, sync["folders"][0]["name"]) == "Infra"
            assert decrypt(sync["profile"]["privateKey"], new_key[:32], new_key[32:])

            step("Een tabblad met de vorige sleutel bewaart niets meer (409 key_rotated)")
            stale = page.request.post(
                f"{ui}/api/v1/me/notes",
                headers={"X-VaultX-CSRF": "1", "X-VaultX-Key-Generation": "1"},
                data={"content": enc(old_key, json.dumps({**blob, "title": "Te laat"}))},
            )
            assert stale.status == 409 and stale.json()["error"] == "key_rotated", stale.text()

            step("Notities ontgrendelen: de browser opent de notitie met de nieuwe sleutel")
            page.goto(f"{ui}/notes")
            page.get_by_label(re.compile("Master password")).fill(OLD_PW)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.get_by_text("Wifi thuis").first).to_be_visible(timeout=60_000)

            step("Ongedaan maken: de vorige sleutel geldt weer")
            page.goto(f"{ui}/vault/settings")
            rotation_card.get_by_label("Huidig master password").fill(OLD_PW)
            rotation_card.get_by_role("button", name="Ongedaan maken").click()
            expect(rotation_card.get_by_text("Teruggezet")).to_be_visible(timeout=60_000)
            assert httpx.get(f"{api}/api/sync", headers=bearer).status_code == 401
            bearer, key = bw_login(api, OLD_PW)
            assert key == old_key
            sync = httpx.get(f"{api}/api/sync", headers=bearer).json()
            assert dec(old_key, next(c for c in sync["ciphers"] if c["id"] == cipher_id)["name"]) == "Grafana"

            step("Opnieuw vervangen, nu met een nieuw master password, en de back-up meteen wissen")
            page.goto(f"{ui}/vault/settings")
            pw_card.get_by_label("Huidig master password").fill(OLD_PW)
            pw_card.get_by_label("Ook de encryptiesleutel van mijn kluis vervangen").check()
            pw_card.get_by_label(re.compile("^Nieuw master password")).fill(NEW_PW)
            pw_card.get_by_label("Herhaal nieuw master password").fill(NEW_PW)
            pw_card.get_by_role("button", name="Sleutel vervangen en alle apparaten afmelden").click()
            expect(pw_card.get_by_text("Sleutel van je kluis vervangen")).to_be_visible(timeout=90_000)
            rotation_card.get_by_role("button", name="Back-up nu wissen").click()
            rotation_card.get_by_role("button", name="Ja, back-up wissen").click()
            expect(rotation_card).to_be_hidden(timeout=30_000)
            status = page.request.get(f"{ui}/api/v1/me/vault/key-rotation").json()
            assert status["key_generation"] == 4 and status["last"]["backup_until"] is None, status
            bearer, key = bw_login(api, NEW_PW)
            assert key not in (old_key, new_key)
            sync = httpx.get(f"{api}/api/sync", headers=bearer).json()
            assert dec(key, next(c for c in sync["ciphers"] if c["id"] == cipher_id)["name"]) == "Grafana"
            assert not errors, errors
            browser.close()
        step("OK: sleutel vervangen, ongedaan maken en back-up wissen werken in de browser")
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(timeout=10)
        vite.wait(timeout=10)
        fake.stop()


if __name__ == "__main__":
    main()
