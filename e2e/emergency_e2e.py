"""Noodtoegang in Chromium (backlog 24): Jonas geeft Bob noodtoegang, Bob vraagt aan, Jonas keurt
goed, Bob bekijkt de kluis van Jonas (enkel lezen) en ontsleutelt alles in de eigen browser.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/emergency_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402
from shared_vault_e2e import login  # noqa: E402

from tests.bw_crypto import fingerprint_phrase  # noqa: E402

PASSWORD = "noodtoegang-master-password"


def activate(page: Page) -> None:
    page.get_by_label("Master password", exact=True).fill(PASSWORD)
    page.get_by_label("Herhaal master password").fill(PASSWORD)
    page.get_by_label("Ik begrijp").check()
    page.get_by_role("button", name="Kluis activeren").click()
    unlock(page)


def unlock(page: Page) -> None:
    expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)
    page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
    page.get_by_role("button", name="Ontgrendelen").click()
    expect(page.get_by_role("button", name="+ Nieuw")).to_be_visible(timeout=30_000)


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

            def new_page() -> Page:
                ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="nl-BE")
                p = ctx.new_page()
                p.on("pageerror", lambda e: errors.append(str(e)))
                p.on("console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None)
                return p

            def shot(p: Page, name: str, locator=None) -> None:
                if shots:
                    (locator or p).screenshot(path=str(shots / f"{name}.png"))

            step("Jonas en Bob activeren hun webkluis")
            jonas = new_page()
            login(fake, jonas, ui, "jonas", [])
            activate(jonas)
            bob = new_page()
            login(fake, bob, ui, "bob", [])
            activate(bob)

            step("Jonas bewaart een item")
            jonas.get_by_role("button", name="+ Nieuw").click()
            jonas.get_by_role("menuitem", name="Login").click()
            jonas.get_by_label("Naam", exact=True).fill("Proxmox")
            jonas.get_by_label("Gebruikersnaam", exact=True).fill("root@pam")
            jonas.get_by_label("Wachtwoord", exact=True).fill("pve-geheim")
            jonas.get_by_role("button", name="Opslaan").click()
            expect(jonas.locator(".wv-detail").get_by_text("root@pam")).to_be_visible(timeout=30_000)

            step("Bob leest zijn vingerafdrukzin voor (uit zijn eigen private key, backlog 187)")
            bob.get_by_role("button", name="Noodtoegang…").click()
            bdialog = bob.locator("dialog[open]")
            own = bdialog.locator(".wv-own-phrase .wv-phrase")
            expect(own).to_have_text(re.compile(r"^[a-z]+(-[a-z]+){4,}$"), timeout=30_000)
            bob_phrase = own.inner_text()
            shot(bob, "00-eigen-vingerafdrukzin", bdialog)
            bdialog.get_by_role("button", name="Sluiten").first.click()

            step("Jonas geeft Bob noodtoegang na dezelfde vijf woorden (wachttijd 1 dag, master password)")
            jonas.get_by_role("button", name="Noodtoegang…").click()
            dialog = jonas.locator("dialog[open]")
            dialog.get_by_label("E-mailadres van de kluis").fill("bob@example.com")
            dialog.get_by_role("button", name="Zoeken").click()
            expect(dialog.locator(".wv-grant .wv-phrase")).to_have_text(bob_phrase, timeout=30_000)
            cand = jonas.request.get(f"{ui}/api/v1/me/vault/emergency/lookup?email=bob@example.com").json()
            assert fingerprint_phrase(cand["user_id"], cand["public_key"]) == bob_phrase, (cand, bob_phrase)
            dialog.get_by_label("Wachttijd").select_option("1")
            dialog.get_by_label("Master password voor noodtoegang").fill("fout")
            dialog.get_by_role("button", name="Toegang geven").click()
            expect(dialog.get_by_text("Fout master password")).to_be_visible(timeout=30_000)
            dialog.get_by_label("Master password voor noodtoegang").fill(PASSWORD)
            dialog.get_by_role("button", name="Toegang geven").click()
            expect(dialog.get_by_text("klaar, wachttijd 1 dag")).to_be_visible(timeout=30_000)
            shot(jonas, "01-noodtoegang-gegeven", dialog)
            dialog.get_by_role("button", name="Sluiten").first.click()

            step("Bob vraagt toegang aan: nog niets te zien")
            bob.get_by_role("button", name="Noodtoegang…").click()
            bdialog = bob.locator("dialog[open]")
            bdialog.get_by_role("button", name="Toegang aanvragen").click()
            expect(bdialog.get_by_text(re.compile("aangevraagd, vrij op"))).to_be_visible(timeout=30_000)
            expect(bdialog.get_by_role("button", name="Kluis bekijken")).to_have_count(0)
            shot(bob, "02-aangevraagd", bdialog)
            bdialog.get_by_role("button", name="Sluiten").first.click()

            step("Jonas ziet de aanvraag bovenaan zijn kluis en keurt goed")
            jonas.reload()
            unlock(jonas)
            banner = jonas.get_by_role("alert").filter(has_text="vraagt noodtoegang")
            expect(banner).to_be_visible(timeout=30_000)
            shot(jonas, "03-aanvraag-melding")
            banner.get_by_role("button", name="Nu goedkeuren").click()
            expect(jonas.get_by_text("heeft noodtoegang tot je kluis")).to_be_visible(timeout=30_000)

            step("Bob bekijkt de kluis van Jonas, enkel lezen")
            bob.reload()
            unlock(bob)
            bob.get_by_role("button", name="Noodtoegang…").click()
            bdialog = bob.locator("dialog[open]")
            bdialog.get_by_role("button", name="Kluis bekijken").click()
            expect(bdialog.get_by_role("cell", name="Proxmox", exact=True)).to_be_visible(timeout=30_000)
            expect(bdialog.get_by_role("cell", name="root@pam", exact=True)).to_be_visible()
            assert "pve-geheim" not in bdialog.inner_text()
            bdialog.get_by_role("button", name="Wachtwoord van Proxmox tonen").click()
            expect(bdialog.get_by_text("pve-geheim")).to_be_visible()
            shot(bob, "04-kluis-bekeken", bdialog)
            bdialog.get_by_role("button", name="Sluiten").first.click()

            step("Jonas zet de toegang weer dicht")
            jonas.get_by_role("button", name="Toegang dichtzetten").click()
            expect(jonas.get_by_text("heeft noodtoegang tot je kluis")).to_have_count(0, timeout=30_000)

            step("Jonas staat overnemen toe")
            jonas.get_by_role("button", name="Noodtoegang…").click()
            dialog = jonas.locator("dialog[open]")
            dialog.get_by_role("button", name="Noodtoegang van Bob wijzigen").click()
            dialog.get_by_role("button", name="Sleutel ophalen").click()
            dialog.get_by_label(re.compile("Je kluis overnemen")).check()
            expect(dialog.get_by_text("Na overnemen werkt je huidige master password niet meer")).to_be_visible()
            dialog.get_by_label("Master password voor noodtoegang").fill(PASSWORD)
            shot(jonas, "05-overnemen-toestaan", dialog)
            a11y_check(jonas, "noodtoegang geven")
            dialog.get_by_role("button", name="Toegang geven").click()
            expect(dialog.get_by_text("mag overnemen")).to_be_visible(timeout=30_000)
            dialog.get_by_role("button", name="Sluiten").first.click()

            step("Bob vraagt opnieuw aan, Jonas keurt goed")
            bob.reload()
            unlock(bob)
            bob.get_by_role("button", name="Noodtoegang…").click()
            bdialog = bob.locator("dialog[open]")
            bdialog.get_by_role("button", name="Toegang aanvragen").click()
            expect(bdialog.get_by_text(re.compile("aangevraagd, vrij op"))).to_be_visible(timeout=30_000)
            bdialog.get_by_role("button", name="Sluiten").first.click()
            jonas.reload()
            unlock(jonas)
            jonas.get_by_role("alert").filter(has_text="vraagt noodtoegang").get_by_role(
                "button", name="Nu goedkeuren"
            ).click()
            expect(jonas.get_by_text("heeft noodtoegang tot je kluis")).to_be_visible(timeout=30_000)

            step("Bob neemt de kluis van Jonas over met een nieuw master password")
            new_pw = "overgenomen-door-bob-2026"
            bob.reload()
            unlock(bob)
            bob.get_by_role("button", name="Noodtoegang…").click()
            bdialog = bob.locator("dialog[open]")
            bdialog.get_by_role("button", name="Kluis overnemen…").click()
            bdialog.get_by_label("Nieuw master password").fill(new_pw)
            bdialog.get_by_label("Nog eens").fill(new_pw + "x")
            expect(bdialog.get_by_text("De twee wachtwoorden verschillen")).to_be_visible()
            bdialog.get_by_label("Nog eens").fill(new_pw)
            expect(bdialog.get_by_role("button", name="Kluis overnemen", exact=True)).to_be_disabled()
            bdialog.get_by_label("Ik begrijp dat dit niet ongedaan te maken is").check()
            shot(bob, "06-overnemen", bdialog)
            a11y_check(bob, "noodtoegang overnemen")
            bdialog.get_by_role("button", name="Kluis overnemen", exact=True).click()
            expect(bdialog.get_by_text("Kluis overgenomen.")).to_be_visible(timeout=60_000)
            expect(bdialog.get_by_text("jonas@example.com")).to_be_visible()
            shot(bob, "07-overgenomen", bdialog)

            step("Het oude master password van Jonas werkt niet meer, het nieuwe wel")
            jonas.reload()
            expect(jonas.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)
            jonas.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            jonas.get_by_role("button", name="Ontgrendelen").click()
            expect(jonas.get_by_role("alert").first).to_be_visible(timeout=30_000)
            expect(jonas.get_by_role("button", name="+ Nieuw")).to_have_count(0)
            jonas.get_by_label(re.compile("Master password voor")).fill(new_pw)
            jonas.get_by_role("button", name="Ontgrendelen").click()
            expect(jonas.get_by_text("Proxmox").first).to_be_visible(timeout=30_000)

            assert not errors, errors
            step("OK: noodtoegang geven, aanvragen, goedkeuren, bekijken, dichtzetten en overnemen")
            browser.close()
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(timeout=10)
        vite.wait(timeout=10)


if __name__ == "__main__":
    main()
