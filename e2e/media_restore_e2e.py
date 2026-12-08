"""Terugzetten vanuit media in Chromium (backlog 73).

1. VaultX A: Jonas zet zijn kluis aan (master password), maakt een item en een notitie en vult bij
   *Integraties* > *Sync met media* URL, token en wachtzin in. *Opslaan* stuurt meteen een snapshot
   naar een nep-media en toont het resultaat zonder herladen (bugfix 8/12): eerst weigert media
   (rechten op /data/vaultx, zoals in de media-testronde), daarna lukt het.
2. De database wordt gewist (zoals een nieuwe, lege VaultX) en VaultX B start op dezelfde nep-media.
   Jonas logt in via Authentik (zijn gebruiker bestaat dus al: terugzetten hergebruikt hem),
   kiest de snapshot bij *Terugzetten in deze VaultX…* en typt TERUGZETTEN.
3. Daarna logt een Bitwarden-client in met hetzelfde master password en ziet het item en de
   notitie terug; een tweede keer terugzetten wordt geweigerd (er is nu een kluis).

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/media_restore_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))
sys.path.insert(0, str(ROOT / "backend"))

from a11y import problems as a11y_problems
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http

CSRF = {"X-VaultX-CSRF": "1"}
PASSWORD = "een-heel-lang-master-password-42"
PASSPHRASE = "lange-wachtzin-voor-media-42"
MEDIA_TOKEN = "nep-media-token-0123456789"
API = "/api/vaultx-sync/v1"


class FakeMedia:
    """Het ontvangende deel van media, zo klein mogelijk: snapshots bewaren en teruggeven."""

    def __init__(self) -> None:
        self.snapshots: dict[str, bytes] = {}
        self.viewer: bytes | None = None
        self.fail = False  # zoals de permissiebug op /data/vaultx in de media-testronde van 8/12
        media = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # stil
                pass

            def _auth(self) -> bool:
                if self.headers.get("Authorization") != f"Bearer {MEDIA_TOKEN}":
                    self.send_response(401)
                    self.end_headers()
                    return False
                return True

            def _send(
                self, code: int, body: bytes, ctype: str = "application/json"
            ) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PUT(self) -> None:
                if not self._auth():
                    return
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                if media.fail:
                    return self._send(
                        500,
                        b"PermissionError: [Errno 13] Permission denied: '/data/vaultx'",
                        "text/plain",
                    )
                if self.path == f"{API}/viewer":
                    media.viewer = body
                elif self.path.startswith(f"{API}/snapshots/"):
                    media.snapshots[self.path.rsplit("/", 1)[1]] = body
                else:
                    return self._send(404, b"{}")
                self._send(200, b'{"ok": true}')

            def do_GET(self) -> None:
                if not self._auth():
                    return
                if self.path == f"{API}/snapshots":
                    items = [
                        {"id": k, "size": len(v)}
                        for k, v in sorted(media.snapshots.items(), reverse=True)
                    ]
                    return self._send(200, json.dumps({"snapshots": items}).encode())
                if self.path.startswith(f"{API}/snapshots/"):
                    key = self.path.rsplit("/", 1)[1]
                    if key == "latest" and media.snapshots:
                        key = max(media.snapshots)
                    if key in media.snapshots:
                        return self._send(
                            200, media.snapshots[key], "application/octet-stream"
                        )
                self._send(404, b"{}")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

    from tests.bw_crypto import new_enrollment
    from tests.fake_oidc import FakeOIDCProvider

    fake = FakeOIDCProvider()
    fake.start()
    media = FakeMedia()
    media.start()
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
        "VAULTX_MEDIA_SYNC_INTERVAL_HOURS": "0",
    }
    # VaultX A krijgt media via Integraties (zoals Jonas), VaultX B (lege database) via env.
    media_env = {
        "VAULTX_MEDIA_SYNC_URL": media.url,
        "VAULTX_MEDIA_SYNC_TOKEN": MEDIA_TOKEN,
        "VAULTX_MEDIA_SYNC_PASSPHRASE": PASSPHRASE,
    }

    def fresh_db() -> None:
        subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "base"],
            cwd=BACKEND,
            env=env,
            check=True,
        )
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND,
            env=env,
            check=True,
        )

    def start_backend(with_media_env: bool) -> subprocess.Popen:
        proc = subprocess.Popen(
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
            env={**env, **(media_env if with_media_env else {})},
        )
        wait_http(f"{api}/health", "backend")
        return proc

    def stop(proc: subprocess.Popen | None) -> None:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=20)

    admin_claims = {
        "sub": "jonas",
        "email": "jonas@example.com",
        "email_verified": True,
        "preferred_username": "jonas",
        "name": "Jonas",
        "groups": ["vaultx-admins"],
    }
    account, enrollment = new_enrollment("jonas@example.com", PASSWORD)

    fresh_db()
    backend: subprocess.Popen | None = start_backend(with_media_env=False)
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

            step("VaultX A: kluis aanzetten, item en notitie maken")
            fake.next_claims = dict(admin_claims)
            page.goto(f"{ui}/auth/login?next=/")
            expect(page.locator("main h1").first).to_be_visible(timeout=30_000)
            r = ctx.request.post(f"{ui}/api/v1/me/vault", data=enrollment, headers=CSRF)
            assert r.status == 201, r.text()
            with httpx.Client(base_url=api) as bw:
                token = bw.post(
                    "/identity/connect/token",
                    data={
                        "grant_type": "password",
                        "username": account.email,
                        "password": account.password_hash,
                        "scope": "api offline_access",
                        "client_id": "cli",
                        "deviceType": "25",
                        "deviceIdentifier": "media-e2e-a",
                        "deviceName": "linux",
                    },
                )
                assert token.status_code == 200, token.text
                h = {"Authorization": f"Bearer {token.json()['access_token']}"}
                item = {
                    "type": 1,
                    "name": account.enc("Proxmox root"),
                    "notes": None,
                    "favorite": False,
                    "folderId": None,
                    "organizationId": None,
                    "reprompt": 0,
                    "login": {
                        "username": account.enc("root@pam"),
                        "password": account.enc("terug-van-media-123"),
                        "uris": [
                            {
                                "uri": account.enc("https://pve.example.lan:8006"),
                                "match": None,
                            }
                        ],
                        "totp": None,
                    },
                    "fields": [],
                }
                r = bw.post("/api/ciphers", json=item, headers=h)
                assert r.status_code == 200, r.text
            note = {
                "content": account.enc(
                    json.dumps(
                        {
                            "v": 1,
                            "title": "Herstelplan",
                            "folder": "",
                            "body": "Stap 1: media",
                            "pinned": False,
                        }
                    )
                ),
            }
            r = ctx.request.post(f"{ui}/api/v1/me/notes", data=note, headers=CSRF)
            assert r.status == 201, r.text()

            step(
                "VaultX A: media instellen bij Integraties, Opslaan stuurt meteen een snapshot"
            )
            page.goto(f"{ui}/instellingen/integraties")
            group = page.locator("section.card").filter(
                has=page.get_by_role("heading", name="Sync met media")
            )
            card = page.locator("section.card").filter(
                has=page.get_by_role("heading", name="Snapshots op media")
            )
            expect(card).to_contain_text("Vul hierboven de URL", timeout=30_000)
            # Eerst weigert media (rechten op /data/vaultx): de fout staat meteen bij het
            # formulier én in de statuskaart, zonder herladen.
            media.fail = True
            group.get_by_label("URL van media").fill(media.url)
            group.get_by_label("Token van media").fill(MEDIA_TOKEN)
            group.get_by_label("Wachtzin voor de snapshot").fill(PASSPHRASE)
            group.get_by_role("button", name="Opslaan").click()
            expect(group).to_contain_text(
                "De snapshot naar media lukte niet", timeout=60_000
            )
            expect(group).to_contain_text("HTTP 500")
            expect(card).to_contain_text("Laatste fout:", timeout=30_000)
            expect(card).to_contain_text("/data/vaultx")
            assert not media.snapshots, (
                "media gaf een fout maar kreeg toch een snapshot"
            )
            # Media in orde: opnieuw Opslaan (token opnieuw getypt) en de snapshot staat er.
            media.fail = False
            group.get_by_label("Token van media").fill(MEDIA_TOKEN)
            group.get_by_role("button", name="Opslaan").click()
            expect(group).to_contain_text("staat op media", timeout=60_000)
            expect(card).to_contain_text("1 snapshot(s) op media", timeout=30_000)
            expect(card).to_contain_text("op tijd")
            expect(card).not_to_contain_text("Laatste fout:")
            # Backlog 105: per snapshot waarom hij blijft, en wat de laatste push opruimde.
            expect(card).to_contain_text("hoefde er niets opgeruimd te worden")
            card.locator("details.media-snapshots > summary").click()
            row = card.locator("details.media-snapshots tbody tr")
            expect(row).to_have_count(1)
            expect(row.locator(".badge")).to_have_text(["laatste", "week", "maand"])
            expect(card.locator("details.media-snapshots")).to_contain_text("VaultX houdt de laatste 14")
            # Backlog 125: de snapshot nu controleren (zoals media-verify) en het resultaat zien.
            verify = card.locator(".media-verify")
            expect(verify).to_contain_text("nooit gecontroleerd")
            verify.get_by_role("button", name="Nu controleren").click()
            findings = verify.get_by_role("status", name="Uitkomst van de controle")
            expect(findings).to_contain_text("Geopend met de wachtzin", timeout=60_000)
            expect(findings).to_contain_text("notities 1 (live 1)")
            expect(verify).to_contain_text("snapshot werkt")
            expect(verify).to_contain_text("laatste controle")
            problems = a11y_problems(page, "integraties (media opgeslagen)")
            assert not problems, "\n".join(problems)
            if shots:
                page.screenshot(
                    path=str(shots / "00-media-opgeslagen.png"), full_page=True
                )
            assert len(media.snapshots) == 1 and media.viewer, (
                "media kreeg geen snapshot of viewer"
            )
            blob = next(iter(media.snapshots.values()))
            assert b"Proxmox" not in blob and b"Herstelplan" not in blob, (
                "snapshot niet versleuteld"
            )
            # Een VaultX met een kluis biedt geen terugzetten aan.
            expect(card.get_by_text("Terugzetten in deze VaultX…")).to_have_count(0)
            ctx.clear_cookies()

            step("Database wissen: VaultX B start leeg op dezelfde media")
            stop(backend)
            backend = None
            fresh_db()
            backend = start_backend(with_media_env=True)

            step("VaultX B: inloggen via Authentik en terugzetten in de webinterface")
            fake.next_claims = dict(admin_claims)
            page.goto(f"{ui}/auth/login?next=/instellingen/integraties")
            card = page.locator("section.card").filter(
                has=page.get_by_role("heading", name="Snapshots op media")
            )
            expect(card).to_be_visible(timeout=30_000)
            card.get_by_text("Terugzetten in deze VaultX…").click()
            restore = card.locator("details.media-restore")
            expect(restore.get_by_role("combobox", name="Snapshot")).to_have_value(
                next(iter(media.snapshots))
            )
            # Backlog 82: de kop van de snapshot staat er vóór je bevestigt.
            expect(restore.locator(".media-snapshot-head")).to_contain_text(
                "1 kluis(en), 1 item(s), 1 notitie(s)", timeout=30_000
            )
            expect(restore.get_by_role("alert")).to_have_count(0)  # schema past
            button = restore.get_by_role("button", name="Terugzetten")
            expect(button).to_be_disabled()
            restore.get_by_role(
                "textbox", name="Typ TERUGZETTEN om te bevestigen"
            ).fill("TERUGZETTEN")
            problems = a11y_problems(page, "integraties (terugzetten)")
            assert not problems, "\n".join(problems)
            if shots:
                page.screenshot(path=str(shots / "01-terugzetten.png"), full_page=True)
            button.click()
            expect(card).to_contain_text("teruggezet", timeout=60_000)
            expect(card).to_contain_text("1 kluis(en), 1 item(s), 1 notitie(s)")
            if shots:
                page.screenshot(path=str(shots / "02-teruggezet.png"), full_page=True)

            step(
                "Kluis openen met hetzelfde master password: item en notitie zijn terug"
            )
            with httpx.Client(base_url=api) as bw:
                pre = bw.post(
                    "/identity/accounts/prelogin", json={"email": account.email}
                )
                assert pre.status_code == 200, pre.text
                token = bw.post(
                    "/identity/connect/token",
                    data={
                        "grant_type": "password",
                        "username": account.email,
                        "password": account.password_hash,
                        "scope": "api offline_access",
                        "client_id": "cli",
                        "deviceType": "25",
                        "deviceIdentifier": "media-e2e-b",
                        "deviceName": "linux",
                    },
                )
                assert token.status_code == 200, token.text
                h = {"Authorization": f"Bearer {token.json()['access_token']}"}
                sync = bw.get("/api/sync", headers=h)
                assert sync.status_code == 200, sync.text
                ciphers = sync.json()["ciphers"]
                names = [account.dec(c["name"]) for c in ciphers]
                assert names == ["Proxmox root"], names
                assert (
                    account.dec(ciphers[0]["login"]["password"])
                    == "terug-van-media-123"
                )
            r = ctx.request.get(f"{ui}/api/v1/me/notes")
            assert r.status == 200, r.text()
            bodies = [json.loads(account.dec(n["content"])) for n in r.json()]
            assert [b["title"] for b in bodies] == ["Herstelplan"], bodies

            step("Een tweede keer terugzetten wordt geweigerd")
            r = ctx.request.post(
                f"{ui}/api/v1/media-sync/restore",
                data={"snapshot": "latest", "confirm": "TERUGZETTEN"},
                headers=CSRF,
            )
            assert r.status == 422 and "lege kluis" in r.text(), r.text()
            assert not errors, "\n".join(errors)
            browser.close()
        print(
            "==> OK: snapshot van media teruggezet in een lege VaultX, kluis en notities open met hetzelfde master password"
        )
    finally:
        stop(backend)
        vite.terminate()
        fake.stop()
        media.stop()


if __name__ == "__main__":
    main()
