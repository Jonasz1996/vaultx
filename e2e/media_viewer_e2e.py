"""Viewer van de media-snapshot in Chromium: snapshot laden (zoals media hem serveert),
wachtzin, master password, item met wachtwoord en TOTP-code, notitie en bijlage.

Geen VaultX-server nodig: de snapshot wordt hier gemaakt met dezelfde code als de push
(app.services.media_sync.seal) en met kluisdata in het Bitwarden-formaat (tests/bw_crypto).

    python e2e/media_viewer_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import base64
import http.server
import json
import os
import re
import sys
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from playwright.sync_api import expect, sync_playwright  # noqa: E402

from app.services import media_sync  # noqa: E402
from tests.bw_crypto import new_enrollment  # noqa: E402

PASSPHRASE = "lange-wachtzin-voor-media-42"
PASSWORD = "een-heel-lang-master-password-42"


def enc_file(user_key: bytes, data: bytes) -> bytes:
    """EncArrayBuffer zoals de browser: [2][iv][mac][ct]."""
    import hashlib
    import hmac

    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    ct = Cipher(algorithms.AES(user_key[:32]), modes.CBC(iv)).encryptor()
    body = ct.update(padder.update(data) + padder.finalize()) + ct.finalize()
    mac = hmac.new(user_key[32:], iv + body, hashlib.sha256).digest()
    return bytes([2]) + iv + mac + body


CONFIG = "server {\n    listen 443 ssl;\n    server_name vaultx.example.org;\n}"


def png(width: int = 160, height: int = 48) -> bytes:
    """Een kleine PNG (blauwe balk) voor ![[schema.png]] in een notitie."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    rows = b"".join(b"\x00" + bytes((36, 87, 197)) * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body


NETWERK = "# Netwerk\n\n![[schema.png]]\n\nDe firewall staat op het eerste adres.\nUitleg: [[schema.txt]]\n"


def snapshot() -> bytes:
    account, enroll = new_enrollment("jonas@example.com", PASSWORD)
    uid = str(uuid.uuid4())
    cipher = {
        "id": str(uuid.uuid4()),
        "user_id": uid,
        "organization_id": None,
        "folder_id": None,
        "type": 1,
        "favorite": False,
        "deleted_at": None,
        "data": {
            "name": account.enc("Proxmox"),
            "notes": account.enc("breakglass@pve"),
            "login": {
                "username": account.enc("root@pam"),
                "password": account.enc("super-geheim-wachtwoord"),
                "uris": [{"uri": account.enc("https://pve1.lan:8006")}],
                "totp": account.enc("JBSWY3DPEHPK3PXP"),
            },
            "fields": [],
        },
    }
    # Backlog 96: de viewer rendert zoals Notities (callouts, taken, voetnoten, links, Dataview).
    plan = (
        "# Stap 1\nVaultX terugzetten\n\n> [!warning] Let op\n> Eerst de back-up.\n\n"
        "- [ ] DNS nakijken\n- [x] Cluster bouwen\n\nZie [[Contacten]].[^1]\n\n[^1]: Bel eerst.\n\n"
        '```dataview\nLIST FROM "Runbooks"\n```\n'
    )

    def note_row(title: str, body: str) -> dict:
        return {
            "id": str(uuid.uuid4()),
            "user_id": uid,
            "content": account.enc(
                json.dumps({"v": 1, "title": title, "folder": "Runbooks", "body": body, "pinned": False})
            ),
            "revision": 1,
            "created_at": "2026-12-06T10:00:00+00:00",
            "updated_at": "2026-12-06T10:00:00+00:00",
            "deleted_at": None,
        }

    notes = [
        note_row("Herstelplan", plan),
        note_row("Contacten", "Telefoon van de hoster: 0400 00 00 00"),
        note_row("Netwerk", NETWERK),
    ]

    def file_row(name: str, data: bytes) -> dict:
        return {
            "id": str(uuid.uuid4()),
            "user_id": uid,
            "name": account.enc(name),
            "size": len(data) + 65,
            "data": {"$b64": base64.b64encode(enc_file(account.user_key, data)).decode()},
        }

    files = [
        file_row("Runbooks/schema.txt", b"inhoud van de bijlage"),
        file_row("Runbooks/schema.png", png()),
    ]
    # Configs-kluis (backlog 122): het id zit in de versleutelde inhoud; een omgewisselde rij valt weg.
    config_id, swapped_id = str(uuid.uuid4()), str(uuid.uuid4())

    def config_row(row_id: str, doc_id: str) -> dict:
        doc = {"v": 1, "id": doc_id, "kind": "file", "path": "nginx/sites/vaultx.conf", "lang": "", "body": CONFIG}
        return {
            "id": row_id,
            "user_id": uid,
            "content": account.enc(json.dumps(doc)),
            "revision": 1,
            "created_at": "2026-12-06T10:00:00+00:00",
            "updated_at": "2026-12-06T10:00:00+00:00",
            "deleted_at": None,
        }

    payload = {
        "format": "vaultx-snapshot",
        "version": 1,
        "created_at": "2026-12-06T12:00:00+00:00",
        "instance": "https://vaultx.example.org",
        "vaultx_version": "0.7.0",
        "schema": "0043",
        "tables": {
            "users": [{"id": uid, "email": "jonas@example.com", "display_name": "Jonas"}],
            "vault_accounts": [
                {
                    "user_id": uid,
                    "email": "jonas@example.com",
                    "kdf_salt": enroll["salt"],
                    "kdf_type": 0,
                    "kdf_iterations": enroll["kdf_iterations"],
                    "kdf_memory": None,
                    "kdf_parallelism": None,
                    "user_key": enroll["user_key"],
                    "private_key": enroll["private_key"],
                }
            ],
            "vault_ciphers": [cipher],
            "vault_notes": notes,
            "vault_note_files": files,
            "vault_config_files": [config_row(config_id, config_id), config_row(swapped_id, config_id)],
        },
    }
    blob, _ = media_sync.seal(payload, PASSPHRASE)
    return blob


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    blob = snapshot()
    html = media_sync.viewer_html().encode()

    class Media(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/vaultx/":
                body, ctype = html, "text/html; charset=utf-8"
            elif self.path == "/api/vaultx-sync/v1/snapshots/latest":
                body, ctype = blob, "application/octet-stream"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            # De CSP die media voor de viewer zet (docs/media-sync.md).
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; "
                "connect-src 'self'; img-src 'self' data: blob:; form-action 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Media)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/vaultx/"
    errors: list[str] = []
    with sync_playwright() as p:
        exe = os.environ.get("CHROMIUM_PATH")
        browser = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.get_by_role("button", name="Laatste snapshot van media laden").click()
        expect(page.locator("#snap-info")).to_contain_text("1 kluis(sen), 1 items, 3 notities")
        page.get_by_label("Wachtzin van de snapshot").fill("verkeerd-wachtwoord-123")
        page.get_by_role("button", name="Openen").click()
        expect(page.locator("#open-err")).to_contain_text("Verkeerde wachtzin", timeout=30_000)
        page.get_by_label("Wachtzin van de snapshot").fill(PASSPHRASE)
        page.get_by_role("button", name="Openen").click()
        page.get_by_label("Master password").fill("fout")
        page.get_by_role("button", name="Ontgrendelen").click()
        expect(page.locator("#unlock-err")).to_contain_text("Verkeerd master password", timeout=60_000)
        page.get_by_label("Master password").fill(PASSWORD)
        page.get_by_role("button", name="Ontgrendelen").click()
        page.get_by_role("button", name="Proxmox").click()
        detail = page.locator("#detail")
        expect(detail).to_contain_text("root@pam")
        expect(detail).to_contain_text("https://pve1.lan:8006")
        expect(detail).not_to_contain_text("super-geheim-wachtwoord")
        detail.get_by_role("button", name="Tonen").first.click()
        expect(detail).to_contain_text("super-geheim-wachtwoord")
        expect(detail.get_by_role("button", name="Code ")).to_have_count(1)
        if shots:
            page.screenshot(path=str(shots / "01-item.png"))
        page.get_by_role("tab", name="Notities").click()
        page.get_by_role("button", name="Herstelplan").click()
        expect(detail).to_contain_text("VaultX terugzetten")
        md = detail.locator(".md")
        expect(md.locator("h1")).to_have_text("Stap 1")
        expect(md.locator(".callout")).to_contain_text("Eerst de back-up.")
        expect(md.locator("input[type=checkbox]")).to_have_count(2)
        expect(md.locator("input[type=checkbox]:checked")).to_have_count(1)
        expect(md.locator("input[type=checkbox]").first).to_be_disabled()
        expect(md.locator(".footnotes")).to_contain_text("Bel eerst.")
        expect(md.locator(".dataview li")).to_have_count(3)
        detail.get_by_role("button", name="Broncode").click()
        expect(detail.locator("pre")).to_contain_text("> [!warning] Let op")
        detail.get_by_role("button", name="Weergave").click()
        if shots:
            page.screenshot(path=str(shots / "02-notitie.png"))
        md.locator("a.wikilink", has_text="Contacten").first.click()
        expect(detail).to_contain_text("Telefoon van de hoster")

        # Backlog 106: zoeken in de inhoud toont de regel; afbeeldingen staan in de notitie.
        search = page.get_by_label("Zoeken")
        search.fill("firewall staat")
        expect(page.locator("#list button")).to_have_count(1)
        hit = page.locator("#list button .hit")
        expect(hit).to_have_text("regel 5: De firewall staat op het eerste adres.")
        expect(hit.locator("mark")).to_have_text("firewall staat")
        page.locator("#list button", has_text="Netwerk").click()
        expect(detail.locator(".md mark")).to_have_text("firewall staat")
        img = detail.locator(".md img.note-img")
        expect(img).to_have_attribute("src", re.compile(r"^data:image/png;base64,"), timeout=30_000)
        assert img.evaluate("i => i.complete && i.naturalWidth") == 160, "afbeelding niet geladen"
        if shots:
            page.screenshot(path=str(shots / "02b-afbeelding.png"))
        with page.expect_download() as dl:
            detail.locator(".md a.file-link", has_text="schema.txt").click()
        assert Path(dl.value.path()).read_bytes() == b"inhoud van de bijlage"
        search.fill("")
        expect(page.locator("#list button")).to_have_count(3)

        page.get_by_role("tab", name="Configs").click()
        expect(page.locator("#list button")).to_have_count(1)
        search.fill("server_name")
        expect(page.locator("#list button .hit")).to_contain_text("regel 3:")
        page.get_by_role("button", name="vaultx.conf").click()
        expect(detail.locator("pre mark")).to_have_text("server_name")
        search.fill("")
        page.get_by_role("button", name="vaultx.conf").click()
        expect(detail.locator("h2")).to_have_text("vaultx.conf")
        expect(detail).to_contain_text("nginx/sites/vaultx.conf")
        expect(detail.locator("pre")).to_have_text(CONFIG)
        with page.expect_download() as dl:
            detail.get_by_role("button", name="Downloaden").click()
        assert Path(dl.value.path()).read_text() == CONFIG
        page.get_by_role("tab", name="Bijlagen").click()
        page.get_by_role("button", name="Runbooks/schema.txt").click()
        with page.expect_download() as dl:
            detail.get_by_role("button", name="Ontsleutelen en downloaden").click()
        assert Path(dl.value.path()).read_bytes() == b"inhoud van de bijlage"
        if shots:
            page.screenshot(path=str(shots / "03-bijlagen.png"))
        browser.close()
    server.shutdown()
    bad = [e for e in errors if "Verkeerd" not in e]
    assert not bad, bad
    print("OK")


if __name__ == "__main__":
    main()
