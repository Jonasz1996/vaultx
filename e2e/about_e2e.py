"""Over & updates in een echte browser (Chromium via Playwright): het live updatelogboek, de uitleg voor
ClusterForge, de sponsorknoppen en Crashrapporten (aanzetten, een browserfout opvangen, bug melden op
GitHub, exporteren en wissen).

Start een nep-Authentik (OIDC), de backend en de gebouwde webinterface (`vite preview`). De zelfupdate
is nagebootst: een map met helper.json, status.json (bezig) en update.log zoals selfupdate.sh ze schrijft.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/about_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from a11y import check as a11y_check
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http
from tests.fake_oidc import FakeOIDCProvider


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    if not (FRONTEND / "dist" / "index.html").exists():
        raise SystemExit("Bouw eerst de webinterface: cd frontend && npm run build")

    state = Path(tempfile.mkdtemp(prefix="vaultx-selfupdate-"))
    (state / "helper.json").write_text(
        json.dumps(
            {"version": 1, "origin": "https://github.com/jbogaert-labs/vaultx.git"}
        )
    )
    (state / "status.json").write_text(
        json.dumps({"state": "bezig", "step": "Frontend bouwen", "to": "v9.9.9"})
    )
    log = state / "update.log"
    log.write_text(
        "==> Releases ophalen\n==> Back-up naar /var/backups/vaultx\n==> Frontend bouwen\n"
    )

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
        "VAULTX_DEFAULT_LOCALE": "nl",
        "VAULTX_SELFUPDATE_STATE_DIR": str(state),
        "VAULTX_SELFUPDATE_REQUEST_DIR": str(state / "req"),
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
        env={**os.environ, "VAULTX_BACKEND_URL": f"http://127.0.0.1:{api_port}"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_http(f"http://127.0.0.1:{api_port}/health", "backend")
        wait_http(ui, "webinterface")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(
                viewport={"width": 1440, "height": 1000},
                locale="nl-BE",
                accept_downloads=True,
            )
            page = ctx.new_page()
            errors: list[str] = []
            page.on(
                "console",
                lambda m: (
                    errors.append(m.text)
                    if "Content Security Policy" in m.text
                    else None
                ),
            )
            page.on("dialog", lambda d: d.accept())

            step("Inloggen als beheerder")
            fake.next_claims = {
                "sub": "jonas",
                "email": "jonas@example.com",
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins"],
            }
            page.goto(f"{ui}/auth/login?next=/over")
            expect(
                page.get_by_role("heading", name="Over & updates", level=1)
            ).to_be_visible()

            step("Zelfupdate bezig: het logboek loopt live mee")
            live = page.get_by_label("Updatelogboek (live)", exact=True)
            expect(live).to_contain_text("==> Frontend bouwen")
            with log.open("a") as f:
                f.write(
                    "vite v8 building for production...\n==> Herstarten (de migraties lopen bij het starten)\n"
                )
            expect(live).to_contain_text("==> Herstarten", timeout=10_000)
            expect(page.get_by_label("Einde volgen")).to_be_checked()

            step("Uitleg voor ClusterForge en de sponsorknoppen")
            page.get_by_text("Draait VaultX in ClusterForge?").click()
            expect(page.get_by_text("de cluster kan stukgaan")).to_be_visible()
            support = page.locator(
                ".card", has=page.get_by_role("heading", name="VaultX steunen")
            )
            expect(
                support.get_by_role("link", name="💖 Sponsor op GitHub")
            ).to_have_attribute("href", "https://github.com/sponsors/Jonasz1996")
            expect(
                support.get_by_role("link", name="☕ Buy me a coffee")
            ).to_have_attribute("href", "https://buymeacoffee.com/jbogaertlabs")

            step(
                "Crashrapporten: aanzetten, een browserfout opvangen, melden, exporteren en wissen"
            )
            crash = page.locator(
                ".card", has=page.get_by_role("heading", name="Crashrapporten")
            )
            expect(
                crash.get_by_role("link", name="🐞 Bug melden op GitHub")
            ).to_have_attribute(
                "href",
                __import__("re").compile(
                    r"/issues/new\?template=bug_report\.yml&version=v"
                ),
            )
            crash.get_by_role("button", name="Crashrapporten aanzetten").click()
            expect(
                crash.get_by_text("Geen crashrapporten. Goed nieuws.")
            ).to_be_visible()
            if shots:
                page.screenshot(path=str(shots / "over-updates.png"), full_page=True)
            a11y_check(page, "over & updates")
            page.evaluate(
                "setTimeout(() => { throw new TypeError('e2e kapot voor jonas@example.com') })"
            )
            page.wait_for_timeout(500)
            page.reload()
            crash = page.locator(
                ".card", has=page.get_by_role("heading", name="Crashrapporten")
            )
            item = crash.locator(".crash-list li").first
            expect(item).to_contain_text("TypeError", timeout=10_000)
            expect(item).to_contain_text("/over")
            item.locator("summary").click()
            expect(item).to_contain_text("e2e kapot voor [weg]")
            report = item.get_by_role("link", name="Dit melden op GitHub")
            href = report.get_attribute("href") or ""
            assert (
                "template=bug_report.yml" in href
                and "title=Browser%3A+TypeError" in href
            ), href
            assert "jonas%40example.com" not in href, href
            if shots:
                page.screenshot(path=str(shots / "crashrapporten.png"), full_page=True)
            a11y_check(page, "over & updates (crashrapporten)")
            with page.expect_download() as dl:
                crash.get_by_role("button", name="Exporteren (JSON)").click()
            data = json.loads(Path(dl.value.path()).read_text())
            assert (
                data["reports"][0]["kind"] == "TypeError" and data["vaultx"]["version"]
            ), data
            assert dl.value.suggested_filename.startswith("vaultx-crashrapporten-"), (
                dl.value.suggested_filename
            )
            crash.get_by_role("button", name="Wissen").click()
            expect(
                crash.get_by_text("Geen crashrapporten. Goed nieuws.")
            ).to_be_visible()
            crash.get_by_role("button", name="Uitzetten").click()
            expect(
                crash.get_by_role("button", name="Crashrapporten aanzetten")
            ).to_be_visible()

            assert not errors, errors
            browser.close()
        step("OK: Over & updates en Crashrapporten werken in de browser")
    finally:
        backend.terminate()
        vite.terminate()
        fake.stop()


if __name__ == "__main__":
    main()
