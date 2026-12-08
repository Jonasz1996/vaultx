"""Webkluis met 5000 items: openen, zoeken, filteren en scrollen blijven vlot (backlog 190).

Een Python-client (onafhankelijke crypto uit backend/tests) importeert 5000 versleutelde items in
20 mappen, zoals een export uit Bitwarden. De browser ontgrendelt de kluis en meet hoe lang het duurt
tot de lijst er staat, tot een zoekopdracht en een andere map de lijst bijwerken, en of de lijst tot
het laatste item scrolt. Toetsenbord (j/k), selectie en het detailpaneel blijven werken. Elke meting
heeft een grens (ruim genoeg voor CI); de tijden komen in de uitvoer.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/web_vault_perf_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import check as a11y_check  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

from tests.bw_crypto import encrypt, master_key, master_password_hash, unwrap_user_key  # noqa: E402

EMAIL = "jonas@example.com"
PASSWORD = "webkluis-master-password"
ITEMS = int(os.environ.get("VAULTX_PERF_ITEMS", "5000"))
FOLDERS = 20
# Grenzen in seconden, ruim voor een trage CI-runner; lokaal is het een fractie daarvan.
LIMITS = {
    "openen": float(os.environ.get("VAULTX_PERF_OPEN_S", "15")),
    "zoeken": 1.5,
    "map": 1.5,
    "alle items": 1.5,
    "scrollen": 2.0,
}


def until(page, condition: str, arg: object = None, timeout: float = 60_000) -> None:
    """Wachten tot ``condition`` (JavaScript) waar is, elke frame nagekeken: nauwkeuriger dan expect,
    dat steeds langer wacht tussen twee pogingen (tot 1 s)."""
    page.wait_for_function(condition, arg=arg, polling="raf", timeout=timeout)


ROW_SHOWN = """([text, count]) => {
    const rows = [...document.querySelectorAll('.wv-items > li.wv-row')];
    return rows.some((r) => r.textContent.includes(text)) && (count === null || rows.length === count);
}"""


def login_client(api: str) -> tuple[dict[str, str], bytes]:
    mkey = master_key(PASSWORD, EMAIL)
    r = httpx.post(
        f"{api}/identity/connect/token",
        data={
            "grant_type": "password",
            "username": EMAIL,
            "password": master_password_hash(mkey, PASSWORD),
            "client_id": "cli",
            "deviceType": "25",
            "deviceIdentifier": "e2e-perf",
            "deviceName": "e2e-perf",
        },
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, unwrap_user_key(mkey, r.json()["Key"])


def import_items(api: str, headers: dict[str, str], user_key: bytes) -> None:
    """5000 logins (elke tiende met TOTP), verdeeld over 20 mappen, in één import zoals de apps."""
    enc_key, mac_key = user_key[:32], user_key[32:]

    def e(text: str) -> str:
        return encrypt(text.encode(), enc_key, mac_key)

    folders = [{"id": str(uuid.uuid4()), "name": e(f"Map {i:02d}")} for i in range(FOLDERS)]
    ciphers = []
    relations = []
    for i in range(ITEMS):
        login = {
            "username": e(f"gebruiker{i:04d}@example.com"),
            "password": e(f"geheim-{i:04d}-{uuid.uuid4().hex[:8]}"),
            "uris": [{"uri": e(f"https://dienst{i:04d}.example.com/login"), "match": None}],
        }
        if i % 10 == 0:
            login["totp"] = e("JBSWY3DPEHPK3PXP")
        ciphers.append({"type": 1, "name": e(f"Dienst {i:04d}"), "notes": e(f"Notitie {i}"), "login": login})
        relations.append({"key": i, "value": i % FOLDERS})
    t = time.monotonic()
    r = httpx.post(
        f"{api}/api/ciphers/import",
        headers=headers,
        json={"ciphers": ciphers, "folders": folders, "folderRelationships": relations},
        timeout=300,
    )
    assert r.status_code == 200, r.text[:500]
    print(f"    import van {ITEMS} items: {time.monotonic() - t:.1f} s")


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
        "VAULTX_HIBP_ENABLED": "false",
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
    took: dict[str, float] = {}
    try:
        wait_http(f"{api}/health", "backend")
        wait_http(ui, "webinterface")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            errors: list[str] = []
            ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="nl-BE")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))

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
            page.get_by_label("Master password", exact=True).fill(PASSWORD)
            page.get_by_label("Herhaal master password").fill(PASSWORD)
            page.get_by_label("Ik begrijp").check()
            page.get_by_role("button", name="Kluis activeren").click()
            expect(page.get_by_role("heading", name="Kluis ontgrendelen")).to_be_visible(timeout=30_000)

            step(f"Een Bitwarden-client importeert {ITEMS} items in {FOLDERS} mappen")
            headers, user_key = login_client(api)
            import_items(api, headers, user_key)

            step("Openen: ontgrendelen tot de lijst er staat")
            page.get_by_label(re.compile("Master password voor")).fill(PASSWORD)
            t = time.monotonic()
            page.get_by_role("button", name="Ontgrendelen").click()
            until(page, ROW_SHOWN, ["Dienst 0000", None], timeout=120_000)
            took["openen"] = time.monotonic() - t
            all_items = page.locator(".wv-nav button", has_text="Alle items")
            expect(all_items).to_contain_text(str(ITEMS))
            rows = page.locator(".wv-items > li.wv-row").count()
            print(f"    {took['openen']:.2f} s; {rows} rijen in de DOM voor {ITEMS} items")
            if ITEMS >= 1000:
                assert rows < 100, f"{rows} rijen in de DOM: de lijst is niet virtueel"

            step("Zoeken: één item op naam")
            target = f"Dienst {ITEMS - 679 if ITEMS >= 1000 else ITEMS // 2:04d}"
            search = page.get_by_label("Zoeken in de kluis")
            t = time.monotonic()
            search.fill(target.lower())
            until(page, ROW_SHOWN, [target, 1])
            took["zoeken"] = time.monotonic() - t
            expect(page.locator(".wv-items button", has_text=target)).to_be_visible()
            search.fill("")

            step("Andere map: Map 07 (250 items), en terug naar alle items")
            t = time.monotonic()
            page.locator(".wv-nav button", has_text="Map 07").click()
            until(page, ROW_SHOWN, ["Dienst 0007", None])
            took["map"] = time.monotonic() - t
            expect(page.locator(".wv-items button", has_text="Dienst 0000")).to_have_count(0)
            t = time.monotonic()
            all_items.click()
            until(page, ROW_SHOWN, ["Dienst 0000", None])
            took["alle items"] = time.monotonic() - t

            step("Scrollen tot het laatste item; selectie en toetsenbord blijven werken")
            t = time.monotonic()
            page.locator(".wv-items").evaluate("el => { el.scrollTop = el.scrollHeight; }")
            until(page, ROW_SHOWN, [f"Dienst {ITEMS - 1:04d}", None])
            took["scrollen"] = time.monotonic() - t
            last = page.locator(".wv-items button", has_text=f"Dienst {ITEMS - 1:04d}")
            expect(last).to_be_in_viewport()
            last.click()
            detail = page.locator(".wv-detail")
            expect(detail.get_by_role("heading", name=f"Dienst {ITEMS - 1:04d}")).to_be_visible()
            for _ in range(3):
                page.keyboard.press("k")  # vorige
            expect(detail.get_by_role("heading", name=f"Dienst {ITEMS - 4:04d}")).to_be_visible()
            active = page.locator(".wv-items button.active")
            expect(active).to_be_in_viewport()
            # Helemaal naar boven gescrold: j kiest het volgende item en de lijst scrolt er weer naartoe.
            page.locator(".wv-items").evaluate("el => { el.scrollTop = 0; }")
            expect(page.locator(".wv-items button", has_text="Dienst 0000")).to_be_visible()
            page.keyboard.press("j")
            expect(detail.get_by_role("heading", name=f"Dienst {ITEMS - 3:04d}")).to_be_visible()
            expect(active).to_have_count(1)
            expect(active).to_contain_text(f"Dienst {ITEMS - 3:04d}")
            expect(active).to_be_in_viewport()
            expect(active).to_be_focused()

            step("Ctrl+O naar een item midden in de lijst: de lijst scrolt ernaartoe, de focus staat erop")
            middle = f"Dienst {ITEMS // 2:04d}"
            page.locator(".wv-items").evaluate("el => { el.scrollTop = 0; }")
            expect(page.locator(".wv-items button", has_text=middle)).to_have_count(0)  # nog niet gerenderd
            page.keyboard.press("Control+o")
            box = page.get_by_role("combobox", name="Item zoeken op naam, gebruikersnaam of website")
            box.fill(middle.lower())
            page.get_by_role("listbox", name="Items", exact=True).get_by_role("option").first.click()
            expect(detail.get_by_role("heading", name=middle)).to_be_visible()
            expect(active).to_contain_text(middle)
            expect(active).to_be_in_viewport()
            expect(active).to_be_focused()
            for what, seconds in took.items():
                print(f"    {what}: {seconds:.2f} s (grens {LIMITS[what]:g} s)")
            if shots:
                page.screenshot(path=str(shots / "01-5000-items.png"))
            a11y_check(page, "webkluis: 5000 items")
            slow = {k: round(v, 2) for k, v in took.items() if v > LIMITS[k]}
            assert not slow, f"te traag: {slow}"
            assert not errors, errors
            browser.close()
        step("OK: webkluis blijft vlot met 5000 items")
    finally:
        backend.terminate()
        vite.terminate()
        fake.stop()


if __name__ == "__main__":
    main()
