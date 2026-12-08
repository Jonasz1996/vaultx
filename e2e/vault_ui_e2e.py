"""Fase 9: Mijn kluis in een echte browser (Chromium via Playwright).

Kluis activeren, inloggen met apparaat (backlog 195: een "Bitwarden-client" vraagt aan, de
webkluis toont de vingerafdrukzin en keurt goed of weigert, de client opent de user key en meldt
aan), tweestapsverificatie instellen (QR-code, eerste code, herstelcode), het master password
wijzigen naar Argon2id (WebAssembly onder de strikte CSP), daarna notities ontgrendelen met het
nieuwe wachtwoord. Tot slot logt de "Bitwarden-client" (Python, onafhankelijke crypto uit
backend/tests) in met het nieuwe wachtwoord en een TOTP-code.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/vault_ui_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

from app.services import totp  # noqa: E402
from tests.bw_crypto import (  # noqa: E402
    argon2_master_key,
    decrypt,
    fingerprint_phrase,
    master_key,
    master_password_hash,
)
from tests.fake_oidc import FakeOIDCProvider  # noqa: E402

EMAIL = "jonas@example.com"
OLD_PW = "mijn-eerste-master-password"
NEW_PW = "mijn-nieuwe-langere-master-password"


class Phone:
    """Een Bitwarden-app die met een ander toestel aanmeldt (inloggen met apparaat), zoals de clients:
    een eigen RSA-sleutelpaar, een toegangscode van 25 tekens en de aanvraag zonder token."""

    IDENTIFIER = "e2e-gsm"

    def __init__(self, api: str) -> None:
        self.api = api
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        spki = self.private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.public_key = base64.b64encode(spki).decode()
        self.code = base64.b32encode(os.urandom(20)).decode()[:25]
        self.form = {
            "client_id": "mobile",
            "deviceType": "0",
            "deviceIdentifier": self.IDENTIFIER,
            "deviceName": "Pixel e2e",
        }

    def login_once(self, password: str) -> None:
        """Eén keer gewoon aanmelden: daarna is dit toestel bekend."""
        pre = httpx.post(f"{self.api}/identity/accounts/prelogin/password", json={"email": EMAIL}).json()
        mkey = master_key(password, pre["salt"], pre["kdfSettings"]["iterations"])
        login = {"grant_type": "password", "username": EMAIL, "password": master_password_hash(mkey, password)}
        form = {**self.form, **login}
        r = httpx.post(f"{self.api}/identity/connect/token", data=form)
        assert r.status_code == 200, r.text
        known = httpx.get(
            f"{self.api}/api/devices/knowndevice",
            headers={
                "X-Request-Email": base64.urlsafe_b64encode(EMAIL.encode()).decode(),
                "X-Device-Identifier": self.IDENTIFIER,
            },
        )
        self.known = known.json()

    def ask(self) -> str:
        body = {
            "email": EMAIL,
            "publicKey": self.public_key,
            "deviceIdentifier": self.IDENTIFIER,
            "accessCode": self.code,
            "type": 0,
        }
        r = httpx.post(
            f"{self.api}/api/auth-requests/", json=body, headers={"Device-Type": "0", "Device-Identifier": self.IDENTIFIER}
        )
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def answer(self, request_id: str) -> dict:
        r = httpx.get(f"{self.api}/api/auth-requests/{request_id}/response", params={"code": self.code})
        assert r.status_code == 200, r.text
        return r.json()

    def open_user_key(self, key: str) -> bytes:
        assert key.startswith("4."), key
        oaep = padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None)  # noqa: S303
        return self.private.decrypt(base64.b64decode(key[2:]), oaep)

    def login_with(self, request_id: str) -> httpx.Response:
        login = {"grant_type": "password", "username": EMAIL, "password": self.code, "authRequest": request_id}
        form = {**self.form, **login}
        return httpx.post(f"{self.api}/identity/connect/token", data=form)


def login_with_device(page: Page, ui: str, api: str, shot) -> None:
    """Backlog 194/195: de webkluis keurt een aanmelding van een bekend toestel goed (en weigert er een)."""
    expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)  # kluis bestaat
    phone = Phone(api)
    phone.login_once(OLD_PW)
    assert phone.known is False  # zonder de plugin toont de app de knop niet
    r = page.request.put(
        f"{ui}/api/v1/plugins", headers={"X-VaultX-CSRF": "1"}, data={"changes": {"inloggen-met-apparaat": True}}
    )
    assert r.ok, r.text()
    phone.login_once(OLD_PW)
    assert phone.known is True
    page.reload()
    expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)
    page.get_by_label(re.compile("Master password voor")).fill(OLD_PW)
    page.get_by_role("button", name="Ontgrendelen").click()
    expect(page.get_by_role("button", name="+ Nieuw")).to_be_visible(timeout=30_000)

    rid = phone.ask()
    banner = page.locator(".wv-login-requests")
    expect(banner.get_by_text("Een toestel vraagt aan te melden")).to_be_visible(timeout=25_000)
    # Dezelfde vijf woorden als de app op het nieuwe toestel toont (e-mailadres + publieke sleutel).
    expect(banner.locator("code.wv-phrase")).to_have_text(fingerprint_phrase(EMAIL, phone.public_key))
    expect(banner.get_by_text("Android", exact=True)).to_be_visible()
    a11y_check(page, "Webkluis met een aanmeldaanvraag van een ander toestel")
    shot(page, "00a-aanmeldaanvraag", banner)
    banner.get_by_role("button", name=re.compile("^Bevestigen")).click()
    dialog = page.locator("dialog[open]")
    expect(dialog.locator("code.wv-phrase")).to_have_text(fingerprint_phrase(EMAIL, phone.public_key))
    dialog.get_by_label("Je master password").fill("fout-wachtwoord")
    dialog.get_by_role("button", name="Bevestigen", exact=True).click()
    expect(dialog.get_by_text("Fout master password")).to_be_visible(timeout=30_000)
    a11y_check(page, "Aanmelding goedkeuren (dialoog)")
    shot(page, "00b-aanmelding-goedkeuren", dialog)
    dialog.get_by_label("Je master password").fill(OLD_PW)
    dialog.get_by_role("button", name="Bevestigen", exact=True).click()
    expect(page.get_by_text("Goedgekeurd: Android meldt nu aan bij je kluis.")).to_be_visible(timeout=30_000)
    expect(banner).to_be_hidden()

    # De client opent de user key met zijn private sleutel en meldt één keer aan.
    answer = phone.answer(rid)
    assert answer["requestApproved"] is True, answer
    user_key = phone.open_user_key(answer["key"])
    r = phone.login_with(rid)
    assert r.status_code == 200, r.text
    sync = httpx.get(f"{api}/api/sync", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert decrypt(sync["profile"]["privateKey"], user_key[:32], user_key[32:])
    assert phone.login_with(rid).status_code == 400  # eenmalig

    # Een tweede aanvraag weigeren: het toestel hoort het en meldt niet aan.
    phone.code = base64.b32encode(os.urandom(20)).decode()[:25]
    rid = phone.ask()
    expect(banner.get_by_text("Een toestel vraagt aan te melden")).to_be_visible(timeout=25_000)
    banner.get_by_role("button", name=re.compile("^Weigeren")).click()
    expect(page.get_by_text("Geweigerd: Android meldt niet aan.")).to_be_visible(timeout=30_000)
    answer = phone.answer(rid)
    assert answer["requestApproved"] is False and answer["key"] is None, answer
    assert phone.login_with(rid).status_code == 400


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
        env={**os.environ, "VAULTX_BACKEND_URL": f"http://127.0.0.1:{api_port}"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_http(f"http://127.0.0.1:{api_port}/health", "backend")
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
            page.on("dialog", lambda d: d.accept())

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

            step("Inloggen met apparaat: de webkluis keurt een Bitwarden-client goed en weigert er een")
            login_with_device(page, ui, f"http://127.0.0.1:{api_port}", shot)

            page.get_by_role("link", name="Apps, apparaten en beveiliging").click(timeout=30_000)
            expect(page.get_by_text("Verbinden met een Bitwarden-app")).to_be_visible()
            expect(page.get_by_text("via ander toestel")).to_be_visible()

            step("Tweestapsverificatie instellen")
            card = page.locator(".card", has=page.get_by_role("heading", name="Tweestapsverificatie"))
            card.get_by_label("Master password").fill(OLD_PW)
            card.get_by_role("button", name="Instellen met een authenticator-app").click()
            expect(card.locator("img.qr")).to_be_visible(timeout=30_000)
            secret = card.locator("code").first.inner_text().strip()
            assert re.fullmatch(r"[A-Z2-7]{32}", secret), secret
            shot(page, "01-tweestap-qr", card)
            card.get_by_label("Code uit de app").fill(totp.code_at(secret))
            card.get_by_role("button", name="Aanzetten").click()
            recovery = card.locator(".recovery-code")
            expect(recovery).to_be_visible()
            assert re.fullmatch(r"([A-Z2-7]{4}-){7}[A-Z2-7]{4}", recovery.inner_text().strip())
            expect(card.get_by_text("aan", exact=True)).to_be_visible()
            shot(page, "02-tweestap-herstelcode", card)

            step("Equivalente domeinen (plugin domeinen)")
            dom = page.locator(".card", has=page.get_by_role("heading", name="Equivalente domeinen"))
            dom.get_by_role("button", name="+ Groep").click()
            dom.get_by_label("Groep 1", exact=True).fill("Example.com, https://192.168.1.10:8443/")
            dom.get_by_role("button", name="Bewaren").click()
            expect(dom.get_by_text("Bewaard.")).to_be_visible()
            # De server schoont op: kleine letters, zonder schema, pad of poort.
            expect(dom.get_by_label("Groep 1", exact=True)).to_have_value("example.com, 192.168.1.10")
            a11y_check(page, "Mijn kluis > Apps, apparaten en beveiliging, met equivalente domeinen")
            dom.get_by_role("button", name="+ Groep").click()
            dom.get_by_role("button", name="+ Groep").click()
            dom.get_by_label("Groep 3", exact=True).fill("alleen.example")
            dom.get_by_role("button", name="Bewaren").click()
            # Ook met een lege rij ertussen noemt de fout dezelfde groep als het scherm.
            expect(dom.get_by_text("Groep 3 heeft maar één domein (alleen.example)")).to_be_visible()
            dom.get_by_role("button", name="Verwijderen (groep 3)").click()
            expect(dom.get_by_text("heeft maar één domein")).to_be_hidden()
            dom.get_by_role("button", name="Verwijderen (groep 2)").click()
            expect(dom.get_by_role("button", name="Bewaren")).to_be_disabled()
            shot(page, "02b-equivalente-domeinen", dom)

            step("Master password wijzigen naar Argon2id")
            pw_card = page.locator(".card", has=page.get_by_role("heading", name="Master password wijzigen"))
            pw_card.get_by_label("Huidig master password").fill(OLD_PW)
            pw_card.get_by_label("Nieuw master password", exact=True).fill(NEW_PW)
            pw_card.get_by_label("Herhaal nieuw master password").fill(NEW_PW)
            pw_card.get_by_label("Sleutelafleiding").select_option("1")
            shot(page, "03-master-password-wijzigen", pw_card)
            pw_card.get_by_role("button", name="Wijzigen en alle apparaten afmelden").click()
            expect(pw_card.get_by_text("Master password gewijzigd")).to_be_visible(timeout=60_000)
            expect(page.get_by_text("Argon2id, 3 iteraties, 64 MiB, parallelisme 4")).to_be_visible()

            step("Notities ontgrendelen met het nieuwe wachtwoord (Argon2id in de browser)")
            page.goto(f"{ui}/notes")
            page.get_by_label(re.compile("Master password")).fill(NEW_PW)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(page.get_by_role("button", name="Ontgrendelen")).to_be_hidden(timeout=60_000)
            assert not errors, errors
            browser.close()

        step("Bitwarden-client logt in met het nieuwe wachtwoord en een code")
        api = f"http://127.0.0.1:{api_port}"
        pre = httpx.post(f"{api}/identity/accounts/prelogin/password", json={"email": EMAIL}).json()
        assert pre["kdfSettings"]["kdfType"] == 1, pre
        mkey = argon2_master_key(NEW_PW, EMAIL, 3, 64, 4)
        form = {
            "grant_type": "password",
            "username": EMAIL,
            "password": master_password_hash(mkey, NEW_PW),
            "client_id": "cli",
            "deviceType": "25",
            "deviceIdentifier": "e2e-device",
            "deviceName": "e2e",
        }
        r = httpx.post(f"{api}/identity/connect/token", data=form)
        assert r.status_code == 400 and "TwoFactorProviders2" in r.json(), r.text
        code = totp.code_at(secret, time.time() + 30)
        r = httpx.post(
            f"{api}/identity/connect/token", data={**form, "twoFactorToken": code, "twoFactorProvider": "0"}
        )
        assert r.status_code == 200, r.text
        bearer = {"Authorization": f"Bearer {r.json()['access_token']}"}
        domains = httpx.get(f"{api}/api/sync", headers=bearer).json()["domains"]
        assert domains["equivalentDomains"] == [["example.com", "192.168.1.10"]], domains
        step("OK: tweestapsverificatie, equivalente domeinen en master password wijzigen werken")
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(timeout=10)
        vite.wait(timeout=10)


if __name__ == "__main__":
    main()
