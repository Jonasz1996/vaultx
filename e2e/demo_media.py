"""Screenshots en een korte demo-GIF voor de README en de docs-site, met demodata.

Alles is verzonnen: de gebruiker "Alex", items voor example.com, voorbeeldnotities en links. Er
komt geen echte naam, hostnaam of IP-adres in. De Authentik-login is de nep-OIDC-provider uit de
tests, dus er is geen echte Authentik nodig.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/demo_media.py [docs/assets/screenshots] [--gif]

Schrijft `<map>/<taal>/<naam>.png` voor elke taal in LANGS en met `--gif` ook `<map>/demo.gif`
(ffmpeg nodig; Playwright neemt de video op met zijn eigen ffmpeg in PLAYWRIGHT_BROWSERS_PATH).
Opnieuw draaien geeft dezelfde beelden; doe het na elke vertaalde pagina. De README gebruikt
dashboard, my-apps, vault, sso-overview en browser-extensions (die namen niet wijzigen). Het
SSO-overzicht en Mijn apps lezen de nep-Authentik uit de tests, hier over HTTP; of de apps werken,
controleert de backend via een nep-proxy (HTTPS_PROXY) die voor elk adres "200" antwoordt.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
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
    # naam, url, soort, SSO via Authentik (anders een eigen login die de Invuller invult)
    ("Grafana", "https://grafana.example.com", "grafana", True),
    ("Nextcloud", "https://cloud.example.com", "nextcloud", True),
    ("Proxmox VE", "https://pve.example.com:8006", "proxmox", True),
    ("Router", "https://router.example.com", "opnsense", False),
]


class DemoAuthentik:
    """De nep-Authentik uit de tests (``tests/fake_authentik.py``) over HTTP, met een paar verzonnen apps:
    OIDC, forward-auth en SAML, zoals in een homelab. Enkel voor de schermafbeeldingen."""

    def __init__(self) -> None:
        from tests.fake_authentik import TOKEN, FakeAuthentik

        self.fake = FakeAuthentik()
        self.token = TOKEN
        fake = self.fake
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def _any(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path.startswith("/application/"):  # OIDC-discovery en SAML-metadata: publiek
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "2")
                    self.end_headers()
                    self.wfile.write(b"{}")
                    return
                request = httpx.Request(
                    self.command,
                    f"http://authentik.example.com{self.path}",
                    headers=list(self.headers.items()),
                    content=body,
                )
                with lock:
                    response = fake._handle(request)
                    response.read()
                self.send_response(response.status_code)
                self.send_header("Content-Type", response.headers.get("content-type", "application/json"))
                self.send_header("Content-Length", str(len(response.content)))
                self.end_headers()
                self.wfile.write(response.content)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _any

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()

    def seed(self) -> None:
        """Apps die enkel in Authentik staan; de apps uit de catalogus krijgen hun OIDC-provider van VaultX
        zelf (Automatisch inloggen, verderop)."""
        fake = self.fake
        alex = fake.add_person("alex", uid="alex")  # sub van de nep-OIDC-login
        for name in ("vaultx:home", "vaultx:home:admin", "homelab-admins", "homelab-users"):
            fake.add_group(name, users=[alex])
        users, admins = fake.group("homelab-users"), fake.group("homelab-admins")
        assert users is not None and admins is not None
        ha = fake.add_oauth2_provider(
            {
                "name": "home-assistant",
                "client_type": "confidential",
                "redirect_uris": [
                    {"matching_mode": "strict", "url": "https://ha.example.com/auth/oidc/callback"}
                ],
            }
        )
        fake.add_app("home-assistant", ha["pk"], name="Home Assistant", launch="https://ha.example.com")
        fake.bind("home-assistant", group=users["pk"])
        status = fake.add_provider("https://status.example.com", name="uptime-kuma")
        fake.add_app("uptime-kuma", status["pk"], name="Uptime Kuma", launch="https://status.example.com")
        fake.bind("uptime-kuma", group=admins["pk"])
        wiki = fake.add_saml_provider("wiki", "https://wiki.example.com/saml/acs")
        fake.add_app("wiki", wiki["pk"], name="Wiki", launch="https://wiki.example.com")
        fake.bind("wiki", group=users["pk"])


class DemoWeb:
    """Nep-proxy voor de demo: elke app (http, en https via CONNECT met een zelfondertekend certificaat)
    antwoordt 200, zodat het SSO-overzicht de apps bereikbaar ziet zonder internet. VaultX controleert
    interne apps zonder certificaatcontrole; enkel de backend van de demo gebruikt deze proxy."""

    PAGE = b"<!doctype html><title>Demo app</title><p>Demo app"

    def __init__(self, tmp: Path) -> None:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "example.com")])
        now = dt.datetime.now(dt.UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("*.example.com")]), critical=False)
            .sign(key, hashes.SHA256())
        )
        (tmp / "demo-cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (tmp / "demo-key.pem").write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(tmp / "demo-cert.pem", tmp / "demo-key.pem")
        page = self.PAGE

        def answer(conn: socket.socket) -> None:
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 65536:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                head += chunk
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n"
                + f"Content-Length: {len(page)}\r\n\r\n".encode()
                + page
            )

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_CONNECT(self) -> None:
                self.send_response(200, "Connection established")
                self.end_headers()
                try:
                    with tls.wrap_socket(self.connection, server_side=True) as inner:
                        answer(inner)
                except (OSError, ssl.SSLError):
                    pass
                self.close_connection = True

            def _plain(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(page)

            do_GET = do_HEAD = do_POST = do_OPTIONS = _plain

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()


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

    def seed(self) -> dict[str, str]:
        """Vult de kluis; geeft per login de id van het kluisitem (voor de noodlogins op de SSO-pagina)."""
        folders = {name: self.post("/api/folders", {"name": self.e(name)})["id"] for name in FOLDERS}
        ids: dict[str, str] = {}
        for name, folder, user, password, url, with_totp, favorite in LOGINS:
            login = {
                "username": self.e(user),
                "password": self.e(password),
                "uris": [{"uri": self.e(url), "match": None}],
            }
            if with_totp:
                login["totp"] = self.e(f"otpauth://totp/{name}:{user}?secret={TOTP_SECRET}&issuer={name}")
            ids[name] = self.post(
                "/api/ciphers",
                {
                    "type": 1,
                    "name": self.e(name),
                    "folderId": folders[folder],
                    "favorite": favorite,
                    "login": login,
                },
            )["id"]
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
        return ids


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
    out = Path(args[0]) if args else ROOT / "docs" / "assets" / "screenshots"
    want_gif = "--gif" in sys.argv
    if want_gif and not shutil.which("ffmpeg"):
        raise SystemExit("--gif heeft ffmpeg nodig")
    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

    from tests.fake_oidc import FakeOIDCProvider

    fake = FakeOIDCProvider()
    fake.start()
    authentik = DemoAuthentik()
    authentik.seed()
    authentik.start()
    certs = tempfile.TemporaryDirectory()
    web = DemoWeb(Path(certs.name))
    web.start()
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
        "VAULTX_AUTHENTIK_API_URL": authentik.url,
        "VAULTX_AUTHENTIK_API_TOKEN": authentik.token,
        "VAULTX_AUTHENTIK_PUBLIC_URL": authentik.url,
        # Uitgaand verkeer naar de apps gaat naar de nep-proxy; de eigen diensten rechtstreeks.
        "HTTPS_PROXY": web.url,
        "HTTP_PROXY": web.url,
        "https_proxy": web.url,
        "http_proxy": web.url,
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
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
            cipher_ids = DemoClient(api).seed()

            step("Organisatie met apps en links")
            org = page.request.post(
                f"{ui}/api/v1/organizations", data={"slug": "home", "name": "Home"}, headers=CSRF
            )
            assert org.ok, org.text()
            me = page.request.get(f"{ui}/api/v1/me")
            assert me.ok, me.text()
            r = page.request.post(
                f"{ui}/api/v1/organizations/{org.json()['id']}/members",
                data={"user_id": me.json()["id"], "role": "owner"},
                headers=CSRF,
            )
            assert r.ok, r.text()
            users = {name: user for name, _folder, user, *_rest in LOGINS}
            for name, url, kind, sso in APPS:
                r = page.request.post(
                    f"{ui}/api/v1/organizations/{org.json()['id']}/applications",
                    data={
                        "name": name,
                        "url": url,
                        "app_type": kind,
                        "auth_method": "oidc" if sso else "app",
                    },
                    headers=CSRF,
                )
                assert r.ok, r.text()
                app_url = f"{ui}/api/v1/organizations/{org.json()['id']}/applications/{r.json()['id']}"
                if not sso:
                    # Eigen login: de Invuller vult het kluisitem in.
                    r = page.request.put(
                        f"{app_url}/sso-beheer/autofill", data={"cipher_id": cipher_ids[name]}, headers=CSRF
                    )
                    assert r.ok, r.text()
                    continue
                # Automatisch inloggen: VaultX maakt de OIDC-provider en de app in (nep-)Authentik.
                r = page.request.post(
                    f"{app_url}/login", data={"redirect_uris": [f"{url}/oauth/callback"]}, headers=CSRF
                )
                assert r.ok, r.text()
                # Noodlogin: de lokale beheerder van de app, met het wachtwoord in de kluis.
                r = page.request.post(
                    f"{app_url}/sso-migration/breakglass",
                    data={"username": users[name], "cipher_id": cipher_ids[name]},
                    headers=CSRF,
                )
                assert r.ok, r.text()
                r = page.request.post(f"{app_url}/sso-migration/breakglass/tested", headers=CSRF)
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

                page.goto(f"{ui}/mijn-apps")
                settle(page)
                expect(page.get_by_text("Grafana").first).to_be_visible(timeout=30_000)
                settle(page)
                page.screenshot(path=str(target / "my-apps.png"))

                page.goto(f"{ui}/sso")
                settle(page)
                expect(page.get_by_text("Uptime Kuma").first).to_be_visible(timeout=30_000)
                settle(page)
                page.screenshot(path=str(target / "sso-overview.png"))

                page.goto(f"{ui}/browserextensies")
                settle(page)
                page.screenshot(path=str(target / "browser-extensions.png"))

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
                    # Enkel pagina's die al volledig in het Engels staan (Notities en Links nog niet).
                    gp.goto(f"{ui}/mijn-apps")
                    settle(gp)
                    expect(gp.get_by_text("Grafana").first).to_be_visible(timeout=30_000)
                    gp.wait_for_timeout(1500)
                    gp.goto(f"{ui}/vault")
                    unlock_if_locked(gp)
                    item = gp.locator(".wv-items button", has_text="Grafana")
                    expect(item).to_be_visible(timeout=30_000)
                    hide_getting_started(gp)
                    gp.wait_for_timeout(800)
                    item.click()
                    gp.wait_for_timeout(1500)
                    gp.locator(".wv-detail").get_by_role(
                        "button", name=re.compile(r"^(Show|Tonen)$")
                    ).first.click()
                    gp.wait_for_timeout(1500)
                    gp.goto(f"{ui}/sso")
                    settle(gp)
                    expect(gp.get_by_text("Uptime Kuma").first).to_be_visible(timeout=30_000)
                    gp.wait_for_timeout(2000)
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
        authentik.stop()
        web.stop()
        certs.cleanup()


if __name__ == "__main__":
    main()
