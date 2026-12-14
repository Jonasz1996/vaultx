"""End-to-end test: Bitwarden-apps via Authentik (plugin bitwarden-sso, backlog 177-178).

De officiële Bitwarden CLI meldt aan met `bw login --sso`, precies zoals op een laptop: de CLI opent
`{webkluis}/#/sso?...` (hier vangt een nep-xdg-open die URL op en opent Chromium ze), de webinterface
van VaultX stuurt door naar /identity/connect/authorize, (nep-)Authentik meldt aan, VaultX stuurt de
code terug naar de CLI op http://localhost:8065 en de CLI ruilt ze in. Daarna `bw unlock` met het
master password en een item maken en lezen. Ook: de plugin staat standaard uit (de pagina zegt dat),
en /sso-connector.html geeft de code aan een (nagebootste) extensie zoals de webkluis van Bitwarden.

    npm install -g --ignore-scripts @bitwarden/cli   # of: BW=/pad/naar/bw
    cd frontend && npm run build
    cd backend && python ../e2e/bitwarden_sso_e2e.py [map-voor-screenshots]

Vereist een lege PostgreSQL-database in VAULTX_DATABASE_URL.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "e2e"))

from bitwarden_e2e import BW, EMAIL, PASSWORD, Bw, login, self_signed_cert  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

CSRF = {"X-VaultX-CSRF": "1"}


def fake_xdg_open(directory: str) -> tuple[str, Path]:
    """De CLI opent de SSO-pagina met xdg-open (Linux): hier schrijven we de URL weg."""
    bin_dir = Path(directory) / "bin"
    bin_dir.mkdir()
    target = Path(directory) / "geopend.txt"
    script = bin_dir / "xdg-open"
    script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$1" >> "{target}"\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(bin_dir), target


def wait_for(path: Path, what: str, timeout: float = 30) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return path.read_text().strip().splitlines()[-1]
        time.sleep(0.2)
    raise SystemExit(f"geen {what} binnen {timeout:.0f} s")


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

    from tests.fake_oidc import FakeOIDCProvider

    fake = FakeOIDCProvider()
    fake.start()
    work = tempfile.mkdtemp(prefix="bw-sso-e2e-")
    cert, key = self_signed_cert(work)
    api_port, ui_port = free_port(), free_port()
    api = f"https://127.0.0.1:{api_port}"
    ui = f"http://127.0.0.1:{ui_port}"
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "e2e-secret-key-e2e-secret-key-0123456789",
        # De browser ziet VaultX op de webinterface (vite preview, zoals nginx in productie); de CLI
        # praat met de API over https (de Bitwarden-clients willen TLS).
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
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            str(api_port),
            "--log-level",
            "warning",
            "--ssl-certfile",
            cert,
            "--ssl-keyfile",
            key,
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
        # De proxy van vite praat met de https-backend en vertrouwt ons eigen certificaat.
        env={**os.environ, "VAULTX_BACKEND_URL": api, "NODE_EXTRA_CA_CERTS": cert},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    cli: subprocess.Popen | None = None
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{api}/health", verify=cert).status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.2)
        else:
            raise SystemExit("backend start niet")
        wait_http(ui, "webinterface")

        step("Beheerder en gebruiker via (nep-)Authentik; kluis activeren met de browsercode")
        admin = httpx.Client(base_url=ui)
        login(admin, fake, "admin-e2e", "admin@example.com", ["vaultx-admins"])
        user = httpx.Client(base_url=ui)
        login(user, fake, "jonas-e2e", EMAIL, [])
        payload = subprocess.run(
            [
                "node",
                "--experimental-strip-types",
                "--import",
                (ROOT / "e2e" / "ts_resolve.mjs").as_uri(),
                str(ROOT / "e2e" / "vault_enroll.mts"),
                EMAIL,
                PASSWORD,
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        r = user.post(
            "/api/v1/me/vault", content=payload, headers={**CSRF, "Content-Type": "application/json"}
        )
        assert r.status_code == 201, r.text
        email = r.json()["email"]

        bin_dir, opened = fake_xdg_open(work)
        bw = Bw(work, cert)
        # `bw login --sso` werkt enkel interactief (BW_NOINTERACTION mag niet "true" zijn).
        bw.env.pop("BW_NOINTERACTION")
        bw.env["PATH"] = f"{bin_dir}:{os.environ['PATH']}"
        bw.run("config", "server", api, "--web-vault", ui)

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(locale="nl-BE")
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(f"JS-fout {e}"))

            step("Plugin staat standaard uit: de SSO-pagina zegt dat")
            start = (
                f"{ui}/#/sso?clientId=cli&redirectUri=http%3A%2F%2Flocalhost%3A8065&state=e2eStateUit123"
                "&codeChallenge=Q2hhbGxlbmdlLXZhbi1kZS1hcHAtNDMtdGVrZW5zLWxhbmc"
            )
            page.goto(start)
            page.get_by_role("alert").wait_for()
            assert "staat uit" in page.get_by_role("alert").inner_text()
            if shots:
                page.screenshot(path=str(shots / "01-plugin-uit.png"))

            step("Plugin aanzetten (Instellingen > Plugins)")
            r = admin.put("/api/v1/plugins", json={"changes": {"bitwarden-sso": True}}, headers=CSRF)
            assert r.status_code == 200, r.text

            step("bw login --sso: de CLI opent de webinterface, Authentik, terug naar de CLI")
            cli = subprocess.Popen(
                [BW, "login", "--sso"],
                env=bw.env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            url = wait_for(opened, "URL van de CLI")
            assert url.startswith(f"{ui}/#/sso?clientId=cli&redirectUri=http%3A%2F%2Flocalhost%3A806"), url
            fake.next_claims = {
                "sub": "jonas-e2e",
                "email": EMAIL,
                "email_verified": True,
                "preferred_username": "jonas-e2e",
                "name": "Jonas",
                "groups": [],
            }
            # Zoals xdg-open: een nieuw tabblad.
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(f"JS-fout {e}"))
            page.goto(url)
            try:
                page.wait_for_url(re.compile(r"^http://localhost:806\d/"), timeout=30_000)
            except PlaywrightTimeout:
                raise SystemExit(f"niet terug bij de CLI: {page.url}\n{page.content()[:1500]}") from None
            assert "Successfully authenticated" in page.content(), page.content()[:500]
            if shots:
                page.screenshot(path=str(shots / "02-terug-naar-cli.png"))
            out, err = cli.communicate(timeout=120)
            assert cli.returncode == 0, f"bw login --sso faalde:\n{out}\n{err}"
            assert "You are logged in!" in out, out
            cli = None

            step("bw unlock met het master password, item maken en lezen")
            bw.session = bw.run("unlock", PASSWORD, "--raw").stdout.strip()
            assert bw.session, "geen sessiesleutel"
            status = bw.json("status")
            assert status["status"] == "unlocked" and status["userEmail"] == email, status
            template = bw.json("get", "template", "item")
            login_tpl = bw.json("get", "template", "item.login")
            created = bw.json(
                "create",
                "item",
                bw.encode(
                    {
                        **template,
                        "name": "Via Authentik",
                        "login": {**login_tpl, "username": "jonas", "password": "p"},
                    }
                ),
            )
            names = [i["name"] for i in bw.json("list", "items")]
            assert created["name"] == "Via Authentik" and "Via Authentik" in names, names
            devices = user.get("/api/v1/me/vault").json()["devices"]
            assert [d["login_via"] for d in devices] == ["authentik"], devices

            step("Extensie: /sso-connector.html geeft de code aan het inhoudsscript (nagebootst)")
            page.add_init_script(
                "window.__bw = []; window.addEventListener('message', (e) => window.__bw.push(e.data));"
            )
            page.goto(
                f"{ui}/sso-connector.html?code=c0de&state=s7ate%3AclientId%3Dbrowser_identifier%3Dvaultx"
            )
            page.wait_for_function("window.__bw.length > 0")
            got = page.evaluate("window.__bw[0]")
            assert got == {
                "command": "authResult",
                "code": "c0de",
                "state": "s7ate:clientId=browser_identifier=vaultx",
                "lastpass": False,
            }, got
            if shots:
                page.screenshot(path=str(shots / "03-connector-extensie.png"))
            page.goto(f"{ui}/sso-connector.html?code=c0de&state=andere-app")
            page.wait_for_selector("#msg:not([hidden])")
            assert page.evaluate("window.__bw.length") == 0
            assert "niet van de extensie" in page.inner_text("#msg")
            assert not errors, errors
            browser.close()
        print("OK: Bitwarden CLI via Authentik (SSO), unlock, connector voor de extensie", flush=True)
    finally:
        if cli is not None and cli.poll() is None:
            cli.kill()
        vite.terminate()
        backend.terminate()
        vite.wait(timeout=10)
        backend.wait(timeout=10)
        fake.stop()


if __name__ == "__main__":
    main()
