"""SSH-kluis in Chromium (plugin ssh-kluis, backlog 118).

1. Een Bitwarden-client (Python) zet een login "Proxmox root" klaar met een ssh://-adres.
2. In de webkluis: *+ Nieuw* > *SSH-sleutel* > *Sleutel maken* (Ed25519 in de browser), koppelen aan
   de login en opslaan. De Python-client leest de sleutel met de OpenSSH-lezer van `cryptography`
   (en met `ssh-keygen` als dat er is): publieke sleutel en vingerafdruk kloppen.
3. Bij het item staat *Hoort bij* met de login; bij de login staan de SSH-sleutels.
4. Een geplakte PEM-sleutel (PKCS#8, P-384) krijgt zijn publieke sleutel en vingerafdruk; een
   sleutel met wachtzin geeft een duidelijke fout.
5. Plugin uit: geen *Sleutel maken* meer, de koppeling staat gewoon bij de eigen velden.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/ssh_kluis_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

from tests.bw_crypto import (
    decrypt,
    encrypt,
    master_key,
    master_password_hash,
    unwrap_user_key,
)  # noqa: E402

EMAIL = "jonas@example.com"
PASSWORD = "ssh-kluis-master-password"
CSRF = {"X-VaultX-CSRF": "1"}


def openssh_public(private_text: str) -> str:
    """Publieke sleutel (type + base64) volgens de OpenSSH-lezer van cryptography."""
    key = serialization.load_ssh_private_key(private_text.encode(), password=None)
    line = key.public_key().public_bytes(
        serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
    )
    return " ".join(line.decode().split()[:2])


def fingerprint(public_line: str) -> str:
    blob = base64.b64decode(public_line.split()[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip(
        "="
    )


def ssh_keygen_public(private_text: str) -> str | None:
    """Dezelfde controle met de echte ssh-keygen, als die op dit toestel staat (CI: ja)."""
    if not shutil.which("ssh-keygen"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sleutel"
        path.write_text(private_text)
        path.chmod(0o600)
        out = subprocess.run(
            ["ssh-keygen", "-y", "-f", str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
        return " ".join(out.stdout.split()[:2])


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
                "deviceIdentifier": "e2e-ssh-python",
                "deviceName": "e2e",
            },
        )
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        self.user_key = unwrap_user_key(mkey, r.json()["Key"])

    def e(self, text: str) -> str:
        return encrypt(text.encode(), self.user_key[:32], self.user_key[32:])

    def dec(self, value: str | None) -> str | None:
        return (
            decrypt(value, self.user_key[:32], self.user_key[32:]).decode()
            if value
            else None
        )

    def create_login(self, name: str, username: str, uris: list[str]) -> str:
        login = {
            "username": self.e(username),
            "password": self.e("geheim"),
            "uris": [{"uri": self.e(u), "match": None} for u in uris],
        }
        r = httpx.post(
            f"{self.api}/api/ciphers",
            headers=self.headers,
            json={"type": 1, "name": self.e(name), "login": login},
        )
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def by_name(self, name: str) -> dict:
        r = httpx.get(f"{self.api}/api/sync", headers=self.headers)
        assert r.status_code == 200, r.text
        for c in r.json()["ciphers"]:
            if self.dec(c["name"]) == name:
                assert not c.get("key"), "de webkluis zet geen eigen itemsleutel"
                return c
        raise AssertionError(f"item {name} niet gevonden")


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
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
            errors: list[str] = []
            ctx = browser.new_context(
                viewport={"width": 1400, "height": 900}, locale="nl-BE"
            )
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "console",
                lambda m: (
                    errors.append(m.text)
                    if "Content Security Policy" in m.text
                    else None
                ),
            )
            page.on("dialog", lambda d: d.accept())

            step("Inloggen via (nep-)Authentik, kluis activeren en ontgrendelen")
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
            expect(
                page.get_by_role("heading", name="Kluis ontgrendelen")
            ).to_be_visible(timeout=30_000)
            client = PyClient(api)
            login_id = client.create_login(
                "Proxmox root",
                "root",
                ["https://proxmox.example:8006", "ssh://192.168.1.5"],
            )
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            expect(
                page.locator(".wv-items button", has_text="Proxmox root")
            ).to_be_visible(timeout=30_000)
            detail = page.locator(".wv-detail")

            step("Nieuwe SSH-sleutel maken in de browser en koppelen aan de login")
            page.get_by_role("button", name="+ Nieuw").click()
            page.get_by_role("menuitem", name="SSH-sleutel").click()
            page.get_by_label("Naam", exact=True).fill("Proxmox sleutel")
            expect(detail.get_by_label("Soort sleutel")).to_have_value("ed25519")
            detail.get_by_role("button", name="Sleutel maken").click()
            public = detail.get_by_label("Publieke sleutel")
            expect(public).to_have_value(
                re.compile(r"^ssh-ed25519 AAAA\S+ Proxmox sleutel$"), timeout=30_000
            )
            expect(detail.get_by_label("Vingerafdruk")).to_have_value(
                re.compile(r"^SHA256:")
            )
            expect(detail.get_by_role("button", name="Sleutel maken")).to_have_count(0)
            detail.get_by_label("Login koppelen").select_option(
                label="Proxmox root (root)"
            )
            expect(detail).to_contain_text("root@192.168.1.5")
            a11y_check(page, "SSH-sleutel bewerken")
            if shots:
                page.screenshot(
                    path=str(shots / "01-sleutel-maken.png"), full_page=True
                )
            shown_public = public.input_value()
            detail.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("heading", name="Proxmox sleutel")).to_be_visible(
                timeout=30_000
            )

            step(
                "De sleutel staat versleuteld bij de server en is een geldige OpenSSH-sleutel"
            )
            c = client.by_name("Proxmox sleutel")
            assert c["type"] == 5
            private = client.dec(c["sshKey"]["privateKey"]) or ""
            assert private.startswith("-----BEGIN OPENSSH PRIVATE KEY-----"), private[
                :40
            ]
            stored_public = client.dec(c["sshKey"]["publicKey"]) or ""
            assert stored_public == shown_public, (stored_public, shown_public)
            assert openssh_public(private) == " ".join(stored_public.split()[:2])
            assert client.dec(c["sshKey"]["keyFingerprint"]) == fingerprint(
                stored_public
            )
            real = ssh_keygen_public(private)
            if real is not None:
                assert real == " ".join(stored_public.split()[:2]), (
                    real,
                    stored_public,
                )
            links = [
                client.dec(f["value"])
                for f in c.get("fields") or []
                if client.dec(f["name"]) == "vx:login"
            ]
            assert links == [login_id], links

            step("Hoort bij: de login, en bij de login de SSH-sleutel")
            expect(detail.locator(".wv-group", has_text="Hoort bij")).to_contain_text(
                "Proxmox root"
            )
            expect(detail).not_to_contain_text("Eigen velden")
            a11y_check(page, "SSH-sleutel bekijken")
            if shots:
                page.screenshot(path=str(shots / "02-hoort-bij.png"), full_page=True)
            detail.get_by_role("button", name="Proxmox root").click()
            expect(detail.get_by_role("heading", name="Proxmox root")).to_be_visible()
            keys = detail.locator(".wv-group", has_text="SSH-sleutels")
            expect(keys).to_contain_text("Proxmox sleutel")
            expect(keys).to_contain_text(fingerprint(stored_public))
            keys.get_by_role("button", name="Proxmox sleutel").click()
            expect(
                detail.get_by_role("heading", name="Proxmox sleutel")
            ).to_be_visible()

            step(
                "Een bestaande PEM-sleutel plakken: publieke sleutel en vingerafdruk volgen"
            )
            p384 = ec.generate_private_key(ec.SECP384R1())
            pem = p384.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode()
            want = (
                p384.public_key()
                .public_bytes(
                    serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
                )
                .decode()
            )
            page.get_by_role("button", name="+ Nieuw").click()
            page.get_by_role("menuitem", name="SSH-sleutel").click()
            page.get_by_label("Naam", exact=True).fill("NAS sleutel")
            detail.get_by_label("Private sleutel").fill(pem)
            expect(public).to_have_value(f"{want} NAS sleutel", timeout=30_000)
            expect(detail.get_by_label("Vingerafdruk")).to_have_value(fingerprint(want))
            expect(public).to_have_attribute("readonly", "")

            step("Een sleutel met wachtzin: duidelijke fout")
            locked = (
                ed25519.Ed25519PrivateKey.generate()
                .private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.OpenSSH,
                    serialization.BestAvailableEncryption(b"een-wachtzin"),
                )
                .decode()
            )
            detail.get_by_label("Private sleutel").fill(locked)
            expect(detail.get_by_role("alert")).to_contain_text(
                "wachtzin", timeout=30_000
            )
            detail.get_by_label("Private sleutel").fill(pem)
            expect(detail.get_by_role("alert")).to_have_count(0, timeout=30_000)
            detail.get_by_role("button", name="Opslaan").click()
            expect(detail.get_by_role("heading", name="NAS sleutel")).to_be_visible(
                timeout=30_000
            )
            assert (
                client.dec(client.by_name("NAS sleutel")["sshKey"]["publicKey"])
                == f"{want} NAS sleutel"
            )

            step("Plugin uit: SSH-items blijven, zonder sleutel maken of koppelen")
            r = ctx.request.put(
                f"{ui}/api/v1/plugins",
                data={"changes": {"ssh-kluis": False}},
                headers=CSRF,
            )
            assert r.status == 200, r.text()
            page.reload()
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            page.get_by_role("button", name="Ontgrendelen").click()
            page.locator(".wv-items button", has_text="Proxmox sleutel").click()
            expect(detail.get_by_role("heading", name="Proxmox sleutel")).to_be_visible(
                timeout=30_000
            )
            expect(detail).to_contain_text("Eigen velden")
            expect(detail).to_contain_text("vx:login")
            expect(detail.locator(".wv-group", has_text="Hoort bij")).to_have_count(0)
            page.get_by_role("button", name="+ Nieuw").click()
            expect(page.get_by_role("menuitem", name="SSH-sleutel")).to_have_count(0)
            page.keyboard.press("Escape")
            r = ctx.request.put(
                f"{ui}/api/v1/plugins",
                data={"changes": {"ssh-kluis": None}},
                headers=CSRF,
            )
            assert r.status == 200, r.text()

            assert not errors, "\n".join(errors)
            browser.close()
        step("OK: SSH-sleutels maken, lezen en koppelen in de webkluis")
    finally:
        backend.terminate()
        vite.terminate()
        fake.stop()


if __name__ == "__main__":
    main()
