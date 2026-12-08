"""SSO-plugins in Chromium (backlog 89): toestel toevoegen, host key bevestigen, uitrollen met een
private key, status en logboek zien, controleren en weer van het toestel halen. Daarna Home Assistant
(sso_login, uitrol via ClusterForge): enkel registreren en controleren, zonder SSH.

Het "toestel" is een asyncssh-server in dit script die de commando's lokaal uitvoert met
PREFIX=<tmp>/fs (zoals tests/test_sso_plugins.py), plus een kleine webserver met een gewoon
loginformulier en de SSO-knop die naar Authentik doorstuurt. Er verandert niets aan het systeem.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/sso_plugins_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import asyncio
import http.server
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import asyncssh
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import problems as a11y_problems
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http

REMOTE_BASE = "/root/vaultx-sso"  # zoals app.services.sso_plugins.REMOTE_BASE
PASSPHRASE = "passphrase-voor-de-e2e-sleutel"
CLIENT_KEY = asyncssh.generate_private_key("ssh-ed25519")
HOST_KEY = asyncssh.generate_private_key("ssh-ed25519")


class FakeBox:
    """SSH-server + webinterface van een nep-firewall, in een eigen thread met event loop."""

    def __init__(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="sso-e2e-"))
        self.fs = self.tmp / "fs"
        self.fs.mkdir()
        self.remote = str(self.tmp / "root" / "vaultx-sso")
        self.commands: list[str] = []
        self.sso_ok = True
        self.ha_loaded = True  # Home Assistant: is de integratie sso_login geladen?
        self.loop = asyncio.new_event_loop()
        self.ssh_port = 0
        box = self

        class Server(asyncssh.SSHServer):
            def begin_auth(self, username: str) -> bool:
                return True

            def public_key_auth_supported(self) -> bool:
                return True

            def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
                return username == "root" and key.public_data == CLIENT_KEY.public_data

        async def handle(process: asyncssh.SSHServerProcess) -> None:
            cmd = (process.command or "").replace(REMOTE_BASE, box.remote)
            box.commands.append(cmd)
            data = await process.stdin.read()
            proc = await asyncio.create_subprocess_exec(
                "/bin/sh",
                "-c",
                cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**os.environ, "PREFIX": str(box.fs)},
            )
            out, err = await proc.communicate(data or b"")
            process.stdout.write(out)
            process.stderr.write(err)
            process.exit(proc.returncode or 0)

        async def start() -> None:
            server = await asyncssh.create_server(
                Server,
                "127.0.0.1",
                0,
                server_host_keys=[HOST_KEY],
                process_factory=handle,
                encoding=None,
            )
            box.ssh_port = server.sockets[0].getsockname()[1]

        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        asyncio.run_coroutine_threadsafe(start(), self.loop).result(10)

        class Web(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_OPTIONS(self) -> None:
                # Home Assistant: een bestaande route geeft 403 (CORS-preflight zonder Origin), anders 404.
                ok = self.path.startswith("/auth/sso_login/callback") and box.ha_loaded
                self.send_response(403 if ok else 404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:
                if self.path.startswith("/auth/providers"):
                    body = b'{"providers":[{"name":"Home Assistant Local","id":null,"type":"homeassistant"}]}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path.startswith("/authentik-sso/login.php"):
                    if box.sso_ok:
                        self.send_response(302)
                        self.send_header(
                            "Location",
                            "https://authentik.example.org/application/o/authorize/?x=1",
                        )
                        self.end_headers()
                        return
                    self.send_response(500)
                    self.end_headers()
                    return
                body = b'<html><form><input type="password" name="passwordfld"></form></html>'
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
        self.web_url = f"http://127.0.0.1:{self.web.server_address[1]}"
        threading.Thread(target=self.web.serve_forever, daemon=True).start()


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")
    sys.path.insert(0, str(BACKEND))
    from tests.fake_oidc import FakeOIDCProvider

    box = FakeBox()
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
        "VAULTX_SSO_PLUGINS_CHECK_HOURS": "0",
        "VAULTX_LOG_LEVEL": "WARNING",
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
    )
    backend = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            str(api_port),
            "--log-level",
            "warning",
        ],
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
            ctx = browser.new_context(
                viewport={"width": 1400, "height": 900}, locale="nl-BE"
            )
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(f"JS-fout {e}"))
            page.on(
                "response",
                lambda r: (
                    errors.append(f"{r.status} op {r.url}") if r.status >= 500 else None
                ),
            )

            step("Inloggen als beheerder en toestel toevoegen")
            fake.next_claims = {
                "sub": "jonas",
                "email": "jonas@example.com",
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins"],
            }
            page.goto(f"{ui}/auth/login?next=/sso/plugins")
            expect(
                page.get_by_role("heading", name="SSO-plugins", level=1)
            ).to_be_visible(timeout=30_000)
            page.get_by_role("button", name="Toestel toevoegen").click()
            form = page.get_by_role("dialog")
            form.get_by_label("Naam", exact=True).fill("Firewall e2e")
            form.get_by_label("Adres (SSH)").fill("127.0.0.1")
            form.get_by_label("Poort", exact=True).fill(str(box.ssh_port))
            form.get_by_label("Webinterface").fill(box.web_url)
            form.get_by_label("client_id (slug van de app in Authentik)").fill(
                "opnsense-e2e"
            )
            form.get_by_label("Koppeling Authentik-gebruiker = lokale gebruiker").fill(
                "jonas=root"
            )
            form.get_by_label("Issuer (leeg = Authentik uit Integraties)").fill(
                "https://authentik.example.org/application/o/opnsense-e2e/"
            )
            form.get_by_role("button", name="Bewaren").click()
            row = page.locator("tr", has_text="Firewall e2e")
            expect(row).to_contain_text("nog niet uitgerold")

            step(
                "Uitrollen: host key ophalen en bevestigen, private key met passphrase"
            )
            row.get_by_role("button", name="Uitrollen…").click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_role("button", name="Host key ophalen").click()
            fp = HOST_KEY.get_fingerprint("sha256")
            expect(dialog.get_by_text(fp)).to_be_visible()
            dialog.get_by_role("button", name="Klopt, bevestigen").click()
            expect(dialog.get_by_text(f"Bevestigd: {fp}")).to_be_visible()
            dialog.get_by_role("radio", name="Private key").check()
            dialog.get_by_label("Private key voor root@127.0.0.1").fill(
                CLIENT_KEY.export_private_key("openssh", PASSPHRASE).decode()
            )
            dialog.get_by_label("Passphrase (als de sleutel versleuteld is)").fill(
                PASSPHRASE
            )
            dialog.get_by_role("checkbox").check()
            problems = a11y_problems(page, "/sso-plugins (uitrollen)")
            assert not problems, "\n".join(problems)
            dialog.get_by_role("button", name="Uitrollen", exact=True).click()
            expect(dialog.get_by_text("gelukt", exact=True)).to_be_visible(
                timeout=60_000
            )
            expect(dialog.locator("pre.sso-log")).to_contain_text(
                "SSH naar root@127.0.0.1"
            )
            if shots:
                page.screenshot(path=str(shots / "01-uitgerold.png"), full_page=True)
            assert (box.fs / "usr/local/www/authentik-sso/login.php").is_file()
            secret_line = (
                CLIENT_KEY.export_private_key("openssh", PASSPHRASE)
                .decode()
                .splitlines()[1]
            )
            assert not any(PASSPHRASE in c or secret_line in c for c in box.commands)
            page.keyboard.press("Escape")
            expect(row).to_contain_text("geïnstalleerd")
            # Backlog 109: de hash van de bundel op het toestel staat bij het toestel en in het register.
            sha = (box.fs / "usr/local/etc/authentik-sso.sha256").read_text().strip()
            assert len(sha) == 64, sha
            expect(row).to_contain_text(f"bundel {sha[:12]}")
            register = page.locator(".plugin-row").filter(has_text="OPNsense")
            expect(register).to_contain_text(f"bundel {sha[:12]}")

            step("Controleren: SSO-knop kapot, daarna weer goed")
            box.sso_ok = False
            row.get_by_role("button", name="Controleren").click()
            expect(row).to_contain_text("fout", timeout=30_000)
            box.sso_ok = True
            row.get_by_role("button", name="Controleren").click()
            expect(row).to_contain_text("geïnstalleerd", timeout=30_000)

            step("Nakijken op het toestel: met de hand gewijzigd bestand, daarna weer in orde")
            # Backlog 124: status van de installer vergelijkt de geplaatste bestanden met de bundel.
            login_php = box.fs / "usr/local/www/authentik-sso/login.php"
            original = login_php.read_bytes()
            login_php.write_bytes(original + b"\n// met de hand\n")

            def nakijken() -> None:
                row.get_by_role("button", name="Nakijken op het toestel…").click()
                dialog = page.get_by_role("dialog")
                expect(dialog).to_contain_text("Er wordt niets geïnstalleerd")
                dialog.get_by_role("radio", name="Private key").check()
                dialog.get_by_label("Private key voor root@127.0.0.1").fill(
                    CLIENT_KEY.export_private_key("openssh", PASSPHRASE).decode()
                )
                dialog.get_by_label("Passphrase (als de sleutel versleuteld is)").fill(
                    PASSPHRASE
                )
                expect(dialog.get_by_role("checkbox")).to_have_count(0)
                dialog.get_by_role("button", name="Nakijken", exact=True).click()
                expect(dialog.get_by_text("gelukt", exact=True)).to_be_visible(
                    timeout=60_000
                )

            nakijken()
            dialog = page.get_by_role("dialog")
            changes = dialog.get_by_role("list", name="Gewijzigd op het toestel")
            expect(changes).to_contain_text("/usr/local/www/authentik-sso/login.php gewijzigd")
            problems = a11y_problems(page, "/sso-plugins (nakijken)")
            assert not problems, "\n".join(problems)
            if shots:
                page.screenshot(path=str(shots / "02-nakijken.png"), full_page=True)
            page.keyboard.press("Escape")
            expect(row).to_contain_text("gewijzigd op het toestel")
            expect(row).to_contain_text("/usr/local/www/authentik-sso/login.php")
            assert login_php.read_bytes() != original  # nakijken installeert niets
            login_php.write_bytes(original)
            nakijken()
            page.keyboard.press("Escape")
            expect(row).to_contain_text("bestanden ongewijzigd")
            expect(row).not_to_contain_text("gewijzigd op het toestel")

            step("Logboek en van het toestel halen")
            row.get_by_role("button", name="Logboek").click()
            expect(page.get_by_role("dialog")).to_contain_text(
                "Controle: gewone login aanwezig"
            )
            page.keyboard.press("Escape")
            row.get_by_role("button", name="Van toestel halen…").click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_role("radio", name="Private key").check()
            dialog.get_by_label("Private key voor root@127.0.0.1").fill(
                CLIENT_KEY.export_private_key("openssh", PASSPHRASE).decode()
            )
            dialog.get_by_label("Passphrase (als de sleutel versleuteld is)").fill(
                PASSPHRASE
            )
            dialog.get_by_role("button", name="Van toestel halen").click()
            expect(dialog.get_by_text("gelukt", exact=True)).to_be_visible(
                timeout=60_000
            )
            page.keyboard.press("Escape")
            expect(row).to_contain_text("verwijderd")
            assert not (box.fs / "usr/local/www/authentik-sso").exists()

            step("Home Assistant registreren: uitrol via ClusterForge, VaultX controleert enkel")
            # Een domein, geen IP: de SSO-knop van sso_login werkt enkel via het domein.
            ha_url = box.web_url.replace("127.0.0.1", "localhost")
            page.get_by_role("button", name="Toestel toevoegen").click()
            form = page.get_by_role("dialog")
            form.get_by_role("combobox", name="Plugin").select_option(
                label="Home Assistant: knop Inloggen met Authentik (sso_login)"
            )
            expect(form.get_by_label("Adres (SSH)")).to_have_count(0)
            expect(form.get_by_label("Verplichte groep in Authentik")).to_have_value(
                "homeassistant-admins"
            )
            form.get_by_label("Naam", exact=True).fill("Home Assistant e2e")
            form.get_by_label("Webinterface").fill(box.web_url)
            form.get_by_role("button", name="Registreren").click()
            expect(form.get_by_text("niet via een IP-adres")).to_be_visible()
            form.get_by_label("Webinterface").fill(ha_url)
            form.get_by_role("button", name="Registreren").click()
            ha = page.locator("tr", has_text="Home Assistant e2e")
            expect(ha).to_contain_text("geïnstalleerd", timeout=30_000)
            expect(ha).to_contain_text("uitrol buiten VaultX")
            expect(ha).to_contain_text("/auth/sso_login/callback")
            expect(ha.get_by_role("button", name="Uitrollen…")).to_have_count(0)
            problems = a11y_problems(page, "/sso-plugins (Home Assistant)")
            assert not problems, "\n".join(problems)
            box.ha_loaded = False
            ha.get_by_role("button", name="Controleren").click()
            expect(ha).to_contain_text("custom_components/sso_login", timeout=30_000)
            box.ha_loaded = True
            ha.get_by_role("button", name="Controleren").click()
            expect(ha).to_contain_text("geïnstalleerd", timeout=30_000)
            ha.get_by_role("button", name="Logboek").click()
            expect(page.get_by_role("dialog")).to_contain_text("integratie geladen")
            page.keyboard.press("Escape")
            if shots:
                page.screenshot(path=str(shots / "03-home-assistant.png"), full_page=True)
            assert not errors, "\n".join(errors)
            browser.close()
        print(
            "==> OK: SSO-plugin toegevoegd, uitgerold met een private key, gecontroleerd, op het toestel "
            "nagekeken (gewijzigd bestand gezien) en verwijderd; "
            "Home Assistant geregistreerd en gecontroleerd"
        )
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(timeout=20)
        fake.stop()
        box.web.shutdown()


if __name__ == "__main__":
    main()
