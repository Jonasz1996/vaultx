"""Screenshots en een korte demo-GIF voor de README en de docs-site, met demodata.

Alles is verzonnen: de gebruiker "Alex", items voor example.com, voorbeeldnotities en links. Er
komt geen echte naam, hostnaam of IP-adres in. De Authentik-login is de nep-OIDC-provider uit de
tests, dus er is geen echte Authentik nodig.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/demo_media.py [website/assets/screenshots] [--gif]

Schrijft `<map>/<taal>/<naam>.png` voor elke taal in LANGS en met `--gif` ook `<map>/demo.gif`
(ffmpeg nodig). Opnieuw draaien geeft dezelfde beelden; doe het na elke vertaalde pagina.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from notes_e2e import BACKEND, CSRF, DB, FRONTEND, free_port, open_note, step, wait_http  # noqa: E402

from tests.bw_crypto import encrypt, master_key, master_password_hash, unwrap_user_key  # noqa: E402

EMAIL = "alex@example.com"
PASSWORD = "demo master password for screenshots"
LANGS = ("en", "nl")
VIEWPORT = {"width": 1440, "height": 900}
TOTP_SECRET = "JBSWY3DPEHPK3PXP"

FOLDERS = ("Work", "Home lab", "Finance")
LOGINS = [
    # naam, map, gebruiker, wachtwoord, url, totp, favoriet
    ("GitHub", "Work", "alex-demo", "correct-Horse-Battery-42", "https://github.com", True, True),
    ("Grafana", "Home lab", "admin", "Gr4fana-demo-only!", "https://grafana.example.com", True, True),
    ("Nextcloud", "Home lab", "alex", "nextcloud-demo-pass", "https://cloud.example.com", False, False),
    ("Proxmox VE", "Home lab", "root@pam", "pve-demo-pass-123", "https://pve.example.com:8006", True, False),
    ("Router", "Home lab", "admin", "password", "https://router.example.com", False, False),
    ("Mail", "Work", "alex@example.com", "mail-demo-pass", "https://mail.example.com", False, False),
    ("Online bank", "Finance", "alex.demo", "B4nk-demo-pass-!", "https://bank.example.com", True, False),
]
LINKS = [
    ("https://docs.example.com/getting-started", "Getting started with the home lab"),
    ("https://blog.example.com/backups-3-2-1", "The 3-2-1 backup rule explained"),
    ("https://wiki.example.com/proxmox/cluster", "Proxmox cluster notes"),
    ("https://news.example.com/self-hosting", "Why self-hosting is worth it"),
]
APPS = [
    ("Grafana", "https://grafana.example.com", "grafana"),
    ("Nextcloud", "https://cloud.example.com", "nextcloud"),
    ("Proxmox VE", "https://pve.example.com:8006", "proxmox"),
]


class DemoClient:
    """Een minimale Bitwarden-client die de demokluis vult (zelfde crypto als de officiële apps)."""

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
                "deviceIdentifier": "demo-seed",
                "deviceName": "demo",
            },
        )
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        self.key = unwrap_user_key(mkey, r.json()["Key"])

    def e(self, text: str) -> str:
        return encrypt(text.encode(), self.key[:32], self.key[32:])

    def post(self, path: str, body: dict) -> dict:
        r = httpx.post(f"{self.api}{path}", headers=self.headers, json=body)
        assert r.status_code == 200, r.text
        return r.json()

    def seed(self) -> None:
        folders = {name: self.post("/api/folders", {"name": self.e(name)})["id"] for name in FOLDERS}
        for name, folder, user, password, url, with_totp, favorite in LOGINS:
            login = {
                "username": self.e(user),
                "password": self.e(password),
                "uris": [{"uri": self.e(url), "match": None}],
            }
            if with_totp:
                login["totp"] = self.e(f"otpauth://totp/{name}:{user}?secret={TOTP_SECRET}&issuer={name}")
            self.post(
                "/api/ciphers",
                {
                    "type": 1,
                    "name": self.e(name),
                    "folderId": folders[folder],
                    "favorite": favorite,
                    "login": login,
                },
            )
        self.post(
            "/api/ciphers",
            {
                "type": 3,
                "name": self.e("Visa (demo)"),
                "folderId": folders["Finance"],
                "card": {
                    "cardholderName": self.e("Alex Demo"),
                    "brand": self.e("Visa"),
                    "number": self.e("4111111111111111"),
                    "expMonth": self.e("12"),
                    "expYear": self.e("2030"),
                    "code": self.e("123"),
                },
            },
        )
        self.post(
            "/api/ciphers",
            {
                "type": 2,
                "name": self.e("Wi-Fi at home"),
                "folderId": folders["Home lab"],
                "notes": self.e("SSID: demo-network\nPassword: demo-wifi-password"),
                "secureNote": {"type": 0},
            },
        )


def unlock_if_locked(page: Page) -> None:
    field = page.get_by_label(re.compile("Master password"))
    try:
        field.first.wait_for(state="visible", timeout=4_000)
    except Exception:
        return
    field.first.fill(PASSWORD)
    page.get_by_role("button", name=re.compile("^(Ontgrendelen|Unlock)$")).first.click()
    expect(field.first).to_be_hidden(timeout=30_000)


def hide_getting_started(page: Page) -> None:
    """De kaart "Aan de slag" en de melding "nieuw apparaat" opzij, zodat de kluis in beeld staat."""
    for name in ("^(Verbergen|Hide)$", "^(Gezien|Seen)$"):
        button = page.get_by_role("button", name=re.compile(name))
        if button.count():
            button.first.click()
            expect(button).to_have_count(0)


def settle(page: Page) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(400)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = Path(args[0]) if args else ROOT / "website" / "assets" / "screenshots"
    want_gif = "--gif" in sys.argv
    if want_gif and not shutil.which("ffmpeg"):
        raise SystemExit("--gif heeft ffmpeg nodig")
    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

    from tests.fake_oidc import FakeOIDCProvider

    fake = FakeOIDCProvider()
    fake.start()
    claims = {
        "sub": "alex",
        "email": EMAIL,
        "email_verified": True,
        "preferred_username": "alex",
        "name": "Alex Demo",
        "groups": ["vaultx-admins"],
    }
    api_port, ui_port = free_port(), free_port()
    ui, api = f"http://127.0.0.1:{ui_port}", f"http://127.0.0.1:{api_port}"
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "demo-secret-key-demo-secret-key-0123456789",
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
        "VAULTX_HIBP_ENABLED": "false",
        "VAULTX_LOG_LEVEL": "WARNING",
        # De selectors hieronder lezen Nederlands bij het vullen; de beelden zelf volgen LANGS.
        "VAULTX_DEFAULT_LOCALE": "nl",
        "VAULTX_COMMIT": os.environ.get("VAULTX_COMMIT", "0000000"),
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
            ctx = browser.new_context(viewport=VIEWPORT, locale="en-US")
            page = ctx.new_page()
            page.on("dialog", lambda d: d.accept())

            step("Demogebruiker aanmelden via (nep-)Authentik en de kluis activeren")
            fake.next_claims = claims
            page.goto(f"{ui}/auth/login?next=/vault")
            page.get_by_label("Master password", exact=True).fill(PASSWORD)
            page.get_by_label("Herhaal master password").fill(PASSWORD)
            page.get_by_label("Ik begrijp").check()
            page.get_by_role("button", name="Kluis activeren").click()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)

            step("Demokluis vullen (mappen, logins met TOTP, kaart, notitie)")
            DemoClient(api).seed()

            step("Organisatie met apps en links")
            org = page.request.post(
                f"{ui}/api/v1/organizations", data={"slug": "home", "name": "Home"}, headers=CSRF
            )
            assert org.ok, org.text()
            for name, url, kind in APPS:
                r = page.request.post(
                    f"{ui}/api/v1/organizations/{org.json()['id']}/applications",
                    data={"name": name, "url": url, "app_type": kind},
                    headers=CSRF,
                )
                assert r.ok, r.text()
            col = page.request.post(f"{ui}/api/v1/links/collections", headers=CSRF, data={"name": "Home lab"})
            assert col.ok, col.text()
            for url, name in LINKS:
                r = page.request.post(
                    f"{ui}/api/v1/links",
                    headers=CSRF,
                    data={"url": url, "name": name, "collection_id": col.json()["id"], "tags": ["homelab"]},
                )
                assert r.ok, r.text()

            step("Voorbeeldnotities")
            page.goto(f"{ui}/notes")
            unlock_if_locked(page)
            page.get_by_role("button", name="Voorbeeldnotities maken").click()
            expect(page.locator(".preview .md h1").first).to_be_visible(timeout=30_000)

            for lang in LANGS:
                step(f"Screenshots ({lang})")
                target = out / lang
                target.mkdir(parents=True, exist_ok=True)
                r = page.request.put(f"{ui}/api/v1/me/locale", data={"locale": lang}, headers=CSRF)
                assert r.ok, r.text()

                login_ctx = browser.new_context(
                    viewport=VIEWPORT, locale="en-US" if lang == "en" else "nl-BE"
                )
                lp = login_ctx.new_page()
                lp.add_init_script(f"localStorage.setItem('vaultx.locale', '{lang}')")
                lp.goto(f"{ui}/login")
                settle(lp)
                lp.screenshot(path=str(target / "login.png"))
                login_ctx.close()

                page.goto(f"{ui}/")
                settle(page)
                page.screenshot(path=str(target / "dashboard.png"))

                page.goto(f"{ui}/vault")
                unlock_if_locked(page)
                item = page.locator(".wv-items button", has_text="Grafana")
                expect(item).to_be_visible(timeout=30_000)
                hide_getting_started(page)
                item.click()
                settle(page)
                page.screenshot(path=str(target / "vault.png"))

                page.goto(f"{ui}/notes")
                unlock_if_locked(page)
                open_note(page, "Welkom")
                settle(page)
                page.screenshot(path=str(target / "notes.png"))

                page.goto(f"{ui}/links")
                expect(page.get_by_text(LINKS[0][1])).to_be_visible(timeout=30_000)
                settle(page)
                page.screenshot(path=str(target / "links.png"))

                page.goto(f"{ui}/over")
                settle(page)
                page.screenshot(path=str(target / "about.png"))

                page.goto(f"{ui}/instellingen/plugins")
                settle(page)
                page.screenshot(path=str(target / "plugins.png"))

            if want_gif:
                step("Demo-GIF opnemen")
                page.request.put(f"{ui}/api/v1/me/locale", data={"locale": "en"}, headers=CSRF)
                with tempfile.TemporaryDirectory() as tmp:
                    rec = browser.new_context(
                        viewport={"width": 1280, "height": 800},
                        locale="en-US",
                        record_video_dir=tmp,
                        record_video_size={"width": 1280, "height": 800},
                    )
                    rec.add_init_script("localStorage.setItem('vaultx.locale', 'en')")
                    gp = rec.new_page()
                    gp.goto(f"{ui}/login")
                    settle(gp)
                    gp.wait_for_timeout(1200)
                    fake.next_claims = claims
                    gp.locator("a[href*='/auth/login'], button").filter(
                        has_text=re.compile("Authentik")
                    ).first.click()
                    settle(gp)
                    gp.wait_for_timeout(1500)
                    gp.goto(f"{ui}/vault")
                    unlock_if_locked(gp)
                    item = gp.locator(".wv-items button", has_text="Grafana")
                    expect(item).to_be_visible(timeout=30_000)
                    hide_getting_started(gp)
                    gp.wait_for_timeout(800)
                    item.click()
                    gp.wait_for_timeout(1500)
                    gp.locator(".wv-detail").get_by_role("button", name="Tonen").first.click()
                    gp.wait_for_timeout(1500)
                    gp.goto(f"{ui}/notes")
                    unlock_if_locked(gp)
                    open_note(gp, "Welkom")
                    settle(gp)
                    gp.wait_for_timeout(1500)
                    gp.goto(f"{ui}/links")
                    settle(gp)
                    gp.wait_for_timeout(1500)
                    gp.goto(f"{ui}/over")
                    settle(gp)
                    gp.wait_for_timeout(1800)
                    video = gp.video.path()
                    rec.close()
                    gif = out / "demo.gif"
                    palette = Path(tmp) / "palette.png"
                    flt = "fps=6,scale=960:-1:flags=lanczos"
                    subprocess.run(
                        [
                            "ffmpeg",
                            "-y",
                            "-loglevel",
                            "error",
                            "-i",
                            video,
                            "-vf",
                            f"{flt},palettegen=max_colors=96",
                            str(palette),
                        ],
                        check=True,
                    )
                    subprocess.run(
                        [
                            "ffmpeg",
                            "-y",
                            "-loglevel",
                            "error",
                            "-i",
                            video,
                            "-i",
                            str(palette),
                            "-lavfi",
                            f"{flt}[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4",
                            str(gif),
                        ],
                        check=True,
                    )
                    print(f"GIF: {gif} ({gif.stat().st_size // 1024} KB)")
            browser.close()
    finally:
        backend.terminate()
        vite.terminate()
        fake.stop()


if __name__ == "__main__":
    main()
