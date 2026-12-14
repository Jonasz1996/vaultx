"""Rooktest: elke pagina van de webinterface laadt in Chromium zonder fouten.

Als instantiebeheerder met een organisatie, team en catalogus-app opent de test elke route
rechtstreeks (zoals na een herlaadbeurt of een bladwijzer) en daarna via de zijbalk. Faalt bij
een JavaScript-fout, een fout in de console (ook Content-Security-Policy), een API-antwoord 5xx
of een pagina zonder titel. Vangt zo fouten in het lazy laden van pagina's en in de CSP.

Per pagina draait ook axe-core (toegankelijkheid, backlog 40): een overtreding met impact
"serious" of "critical" (knop zonder naam, veld zonder label, te weinig contrast, ...) laat de
test falen. ``E2E_AXE_REPORT=1`` toont alle overtredingen zonder te falen.

    cd frontend && npm ci && npm run build && cd ..
    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/smoke_pages_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import psycopg
from playwright.sync_api import expect, sync_playwright
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))

from a11y import problems as a11y_problems  # noqa: E402
from notes_e2e import BACKEND, DB, FRONTEND, free_port, step, wait_http  # noqa: E402

CSRF = {"X-VaultX-CSRF": "1"}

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
        # Een ontwikkelrepo: dan linkt Nieuw in deze versie de PR's (de publieke repo krijgt er geen).
        "VAULTX_UPDATES_REPO": "example/vaultx",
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
            ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="nl-BE")
            page = ctx.new_page()
            problems: list[str] = []
            where = {"url": ""}
            page.on("pageerror", lambda e: problems.append(f"{where['url']}: JS-fout {e}"))
            page.on(
                "console",
                lambda m: problems.append(f"{where['url']}: console {m.text}") if m.type == "error" else None,
            )
            def on_response(r) -> None:
                # Met alle plugins uit mag de kern ook geen 404 krijgen van een uitgezette API.
                if r.status >= 500 or (r.status == 404 and "plugins uit" in where["url"]):
                    problems.append(f"{where['url']}: {r.status} op {r.url}")

            page.on("response", on_response)
            page.on("dialog", lambda d: d.dismiss())

            step("Loginpagina en een onbekende Send-link, nog niet ingelogd")
            a11y: list[str] = []
            for route in ("/login", "/#/send/onbekend/sleutel"):
                page.goto(f"{ui}{route}")
                expect(page.locator("h1").first).to_be_visible(timeout=30_000)
                page.wait_for_load_state("networkidle")
                a11y += a11y_problems(page, route)

            step("Inloggen als instantiebeheerder, organisatie met team en app")
            fake.next_claims = {
                "sub": "jonas",
                "email": "jonas@example.com",
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins"],
            }
            page.goto(f"{ui}/auth/login?next=/")
            expect(page.locator("main h1").first).to_be_visible(timeout=30_000)
            r = ctx.request.post(f"{ui}/api/v1/organizations", data={"slug": "acme", "name": "Acme"}, headers=CSRF)
            assert r.status == 201, r.text()
            org = r.json()["id"]
            r = ctx.request.post(
                f"{ui}/api/v1/organizations/{org}/teams", data={"slug": "ops", "name": "Ops"}, headers=CSRF
            )
            assert r.status == 201, r.text()
            team = r.json()["id"]
            r = ctx.request.post(
                f"{ui}/api/v1/organizations/{org}/applications",
                data={"name": "Grafana", "url": "https://grafana.example.com"},
                headers=CSRF,
            )
            assert r.status == 201, r.text()
            app_id = r.json()["id"]
            me = ctx.request.get(f"{ui}/api/v1/me").json()["id"]
            r = ctx.request.post(
                f"{ui}/api/v1/sso-plugins/targets",
                data={
                    "plugin_key": "opnsense-authentik",
                    "name": "Firewall",
                    "host": "192.0.2.1",
                    "web_url": "https://192.0.2.1",
                    "settings": {
                        "client_id": "opnsense-fw",
                        "user_map": "jonas=root",
                        "issuer": "https://authentik.example.org/application/o/opnsense-fw/",
                    },
                },
                headers=CSRF,
            )
            assert r.status == 201, r.text()

            routes = [
                "/",
                "/vault",
                "/vault/settings",
                "/notes",
                "/configs",
                "/links",
                "/users",
                "/kluizen",
                f"/users/{me}",
                "/organizations",
                f"/organizations/{org}",
                f"/organizations/{org}/teams/{team}",
                "/teams",
                "/catalog",
                f"/catalog/{org}/{app_id}",
                "/sso",
                "/sso/migratie",
                "/sso/plugins",
                "/npm",
                "/audit",
                "/config-exports",
                "/verloop",
                "/systeem",
                "/browserextensies",
                "/toegang",
                "/mijn-apps",
                "/instellingen/integraties",
                "/instellingen/plugins",
                "/over",
            ]
            report = os.environ.get("E2E_AXE_REPORT") == "1"
            for route in routes:
                step(f"Rechtstreeks: {route}")
                where["url"] = route
                page.goto(f"{ui}{route}")
                expect(page.locator("main h1").first).to_be_visible(timeout=30_000)
                page.wait_for_load_state("networkidle")
                a11y += a11y_problems(page, route)
                if shots:
                    name = route.strip("/").replace("/", "_")[:60] or "dashboard"
                    page.screenshot(path=str(shots / f"{name}.png"))

            step("Browserextensies: sha256 bij de download (client-apps 14/12, punt 3)")
            where["url"] = "/browserextensies (sha256)"
            pkg = page.request.get(f"{ui}/extensies/versie.json").json()
            zip_body = page.request.get(f"{ui}/extensies/{pkg['files']['chromium']}").body()
            digest = hashlib.sha256(zip_body).hexdigest()
            assert digest == pkg["sha256"]["chromium"], (digest, pkg)
            page.goto(f"{ui}/browserextensies")
            sums = page.get_by_role("list", name="SHA-256 van de downloads")
            expect(sums.first).to_contain_text(digest, timeout=30_000)
            expect(page.locator(".checksums").first).to_contain_text(f"sha256sum {pkg['files']['chromium']}")

            step("Browserextensies: store-pakket voor Chrome en Edge en het updatekanaal voor Firefox (client-apps 14/12, punt 1)")
            where["url"] = "/browserextensies (updates)"
            store = page.request.get(f"{ui}/extensies/{pkg['files']['store']}").body()
            assert hashlib.sha256(store).hexdigest() == pkg["sha256"]["store"], pkg
            with zipfile.ZipFile(io.BytesIO(store)) as z:
                assert "manifest.json" in z.namelist(), z.namelist()[:5]  # bovenaan, zoals de winkels het willen
            expect(page.get_by_role("link", name=f"Store-pakket downloaden ({pkg['version']})")).to_have_attribute(
                "href", f"/extensies/{pkg['files']['store']}"
            )
            expect(page.locator("code", has_text="/api/v1/browser-extensions/updates.json")).to_be_visible()
            updates = page.request.get(f"{ui}/api/v1/browser-extensions/updates.json").json()
            assert updates == {"addons": {"vaultx-invuller@vaultx.local": {"updates": []}}}, updates
            a11y += a11y_problems(page, "/browserextensies (beheerder)")

            step("SSO-plugins: uitrolvenster met wachtwoord en met private key (axe)")
            where["url"] = "/sso/plugins (uitrollen)"
            page.goto(f"{ui}/sso/plugins")
            page.get_by_role("button", name="Uitrollen…").first.click()
            dialog = page.get_by_role("dialog")
            expect(dialog.get_by_label("Wachtwoord van root@192.0.2.1")).to_be_visible()
            a11y += a11y_problems(page, "/sso-plugins (uitrollen, wachtwoord)")
            dialog.get_by_role("radio", name="Private key").check()
            expect(dialog.get_by_label("Private key voor root@192.0.2.1")).to_be_visible()
            a11y += a11y_problems(page, "/sso-plugins (uitrollen, private key)")
            if shots:
                page.screenshot(path=str(shots / "sso-plugins-uitrollen.png"))
            page.keyboard.press("Escape")

            step("Nieuw in deze versie: melding op het dashboard en kaart op Systeemstatus (backlog 183)")
            where["url"] = "/systeem (nieuw in deze versie)"
            prs = [int(n) for n in re.findall(r"^\| #(\d+) \|", (ROOT / "CHANGELOG.md").read_text(), re.M)]
            # Zoals een update na het vertrekpunt: de twee nieuwste PR's zijn nieuw.
            with psycopg.connect(DB.replace("+psycopg", ""), autocommit=True) as conn:
                conn.execute(
                    "INSERT INTO vaultx_releases (commit_sha, version, prs, known_prs, baseline, created_at) "
                    "VALUES (%s, 'e2e', %s, %s, false, now())",
                    ("e" * 40, Jsonb(prs[:2]), Jsonb(sorted(set(prs)))),
                )
            page.goto(f"{ui}/")
            notice = page.get_by_role("status").filter(has_text="VaultX is bijgewerkt")
            expect(notice).to_contain_text("2 PR's nieuw", timeout=30_000)
            notice.get_by_role("link", name="Wat is er nieuw?").click()
            card = page.locator(".card", has=page.get_by_role("heading", name="Nieuw in deze versie"))
            expect(card.get_by_role("link", name=f"#{prs[0]}", exact=True)).to_have_attribute(
                "href", f"https://github.com/example/vaultx/pull/{prs[0]}", timeout=30_000
            )
            expect(card).to_contain_text("eeeeeee")
            a11y += a11y_problems(page, "/systeem (nieuw in deze versie)")
            if shots:
                page.screenshot(path=str(shots / "systeem-nieuw-in-deze-versie.png"))
            card.get_by_role("button", name="Gezien").click()
            expect(card).to_contain_text("De laatste update, al gezien")
            page.goto(f"{ui}/")
            expect(page.get_by_role("heading", name="Dashboard")).to_be_visible(timeout=30_000)
            expect(page.get_by_text("VaultX is bijgewerkt")).to_have_count(0)

            step("Nieuwere versie op GitHub (plugin updates, backlog 184; GitHub nagebootst in de browser)")
            where["url"] = "/systeem (nieuwere versie)"
            r = page.request.put(f"{ui}/api/v1/plugins", headers=CSRF, data={"changes": {"updates": True}})
            assert r.status == 200, r.text()
            main_sha = "f" * 40
            newer = {
                "repo": "example/vaultx",
                "branch": "main",
                "checked_at": "2026-12-08T18:00:00Z",
                "running": {"commit": "e" * 40, "commit_short": "eeeeeee", "version": "0.7.0"},
                "latest": {
                    "commit": main_sha,
                    "commit_short": "fffffff",
                    "date": "2026-12-08T17:30:00Z",
                    "url": f"https://github.com/example/vaultx/commit/{main_sha}",
                },
                "status": "nieuwer",
                "message": None,
                "items": [
                    {
                        "pr": 999,
                        "title": "Iets nieuws",
                        "migration": "0099",
                        "on_update": "Zet in *Integraties* `X` aan",
                        "kind": "doen",
                        "url": "https://github.com/example/vaultx/pull/999",
                    }
                ],
                "counts": {"prs": 1, "doen": 1, "weten": 0, "migrations": 1},
                "cached": False,
            }
            page.route(
                "**/api/v1/system/updates*",
                lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(newer)),
            )
            # Backlog 270: Authentik en NPM, met hun versie en de nieuwste.
            parts = {
                "checked_at": "2026-12-08T18:00:00Z",
                "how": "VaultX werkt dit niet bij: dat doe je waar het draait, na de release-notes.",
                "cached": False,
                "components": [
                    {
                        "key": "authentik",
                        "name": "Authentik",
                        "connection": None,
                        "running": "2026.8.3",
                        "latest": "2026.10.1",
                        "status": "nieuwer",
                        "source": "authentik",
                        "message": None,
                        "url": "https://docs.goauthentik.io/releases/2026.10",
                    },
                    {
                        "key": "npm:1",
                        "name": "Nginx Proxy Manager",
                        "connection": "NPM",
                        "running": "2.13.0",
                        "latest": None,
                        "status": "onbekend",
                        "source": None,
                        "message": "Nieuwste versie op GitHub: GitHub antwoordde 503.",
                        "url": None,
                    },
                ],
            }
            page.route(
                "**/api/v1/system/updates/components*",
                lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(parts)),
            )
            page.goto(f"{ui}/systeem")
            card = page.locator(".card", has=page.get_by_role("heading", name="Nieuwere versie"))
            expect(card).to_contain_text("Op GitHub staat een nieuwere VaultX", timeout=30_000)
            expect(card.locator("code", has_text=main_sha)).to_be_visible()
            expect(card.get_by_role("link", name="#999", exact=True)).to_be_visible()
            expect(card).to_contain_text("Erbij: 1 PR nieuw, waarvan 1 iets vraagt bij de update")
            ak_row = card.locator("tr", has_text="Authentik")
            expect(ak_row).to_contain_text("2026.8.3")
            expect(ak_row).to_contain_text("2026.10.1 · volgens Authentik")
            expect(ak_row.get_by_role("link", name="Release-notes")).to_have_attribute(
                "href", "https://docs.goauthentik.io/releases/2026.10"
            )
            expect(card.locator("tr", has_text="Nginx Proxy Manager (NPM)")).to_contain_text("GitHub antwoordde 503")
            a11y += a11y_problems(page, "/systeem (nieuwere versie)")
            if shots:
                page.screenshot(path=str(shots / "systeem-nieuwere-versie.png"))
            page.unroute("**/api/v1/system/updates*")
            page.unroute("**/api/v1/system/updates/components*")
            r = page.request.put(f"{ui}/api/v1/plugins", headers=CSRF, data={"changes": {"updates": None}})
            assert r.status == 200, r.text()

            step("Systeemstatus: achtergrondtaken per node (backlog 279)")
            where["url"] = "/systeem (achtergrondtaken)"
            r = page.request.get(f"{ui}/api/v1/system/jobs")
            assert r.status == 200, r.text()
            jobs_api = r.json()
            assert jobs_api["table"] is True and len(jobs_api["jobs"]) == 16, jobs_api
            page.goto(f"{ui}/systeem")
            jobs = page.locator("#achtergrondtaken")
            expect(jobs.get_by_role("heading", name="Achtergrondtaken")).to_be_visible(timeout=30_000)
            expect(jobs.locator("tr", has_text="Controle van de auditketen")).to_contain_text("elk uur")
            # Standaard leegt VaultX de prullenbak niet vanzelf (VAULTX_VAULT_TRASH_DAYS=0).
            expect(jobs.locator("tr", has_text="Prullenbak van de kluis legen")).to_contain_text(
                "uitgezet in de instellingen"
            )
            jobs.scroll_into_view_if_needed()
            a11y += a11y_problems(page, "/systeem (achtergrondtaken)")
            if shots:
                jobs.screenshot(path=str(shots / "systeem-achtergrondtaken.png"))

            step("Systeemstatus: websockets in NPM herstellen (backlog 174; NPM nagebootst in de browser)")
            where["url"] = "/systeem (websockets herstellen)"
            themed = 'location / {\n    proxy_set_header Accept-Encoding "";\n    include conf.d/include/proxy.conf;\n}\n'
            hub_block = (
                "# >>> vaultx:websockets (live sync van de Bitwarden-apps, gezet via Systeemstatus)\n"
                "location ^~ /notifications/hub {\n    proxy_set_header Upgrade $http_upgrade;\n"
                "    proxy_set_header Connection $http_connection;\n}\n# <<< vaultx:websockets\n"
            )
            gap = "de eigen location / in Advanced zet zelf proxy_set_header, maar niet Upgrade en Connection."
            canned = {
                "checks": {
                    "status": "warn",
                    "ready": True,
                    "version": "e2e",
                    "node": "vaultx-e2e",
                    "counts": {"ok": 1, "warn": 1, "fail": 0, "info": 0},
                    "findings": [
                        {"check": "npm NPM websockets", "level": "warn", "message": f"Proxy host vaultx.example.com: {gap}"},
                        {"check": "database", "level": "ok", "message": "verbonden"},
                    ],
                },
                "hosts": [
                    {
                        "connection_id": "00000000-0000-4000-8000-000000000001",
                        "connection": "NPM",
                        "check": "npm NPM websockets",
                        "npm_id": 60,
                        "domains": ["vaultx.example.com"],
                        "gap": gap,
                        "how": "block",
                        "write_enabled": True,
                        "blocked": [],
                    }
                ],
                "preview": {
                    "can_apply": True,
                    "checks": [],
                    "steps": ["NPM: in Advanced van deze host het blok vaultx:websockets zetten."],
                    "before": {"advanced_config": themed},
                    "after": {"advanced_config": themed + hub_block},
                    "expect": "geen nginx-fout (geen 5xx en bereikbaar)",
                    "probe_url": "https://vaultx.example.com/",
                },
                "apply": {"status": "applied", "message": "Toegepast en gecontroleerd.", "nginx_error": None},
            }

            def fake_system(route) -> None:
                url = route.request.url.split("?")[0]
                key = (
                    "checks"
                    if url.endswith("/system/checks")
                    else "hosts"
                    if url.endswith("/system/live-sync/npm")
                    else "preview"
                    if url.endswith("/preview")
                    else "apply"
                    if url.endswith("/apply")
                    else None
                )
                if key is None:
                    route.continue_()
                else:
                    route.fulfill(status=200, content_type="application/json", body=json.dumps(canned[key]))

            page.route("**/api/v1/system/**", fake_system)
            page.goto(f"{ui}/systeem")
            row = page.locator("tr", has_text="npm NPM websockets")
            row.get_by_role("button", name="Herstellen…").click()
            dialog = page.get_by_role("dialog")
            expect(dialog.get_by_text("Wat VaultX in NPM doet")).to_be_visible(timeout=30_000)
            expect(dialog.get_by_role("region", name="Advanced van de host: nu en na het herstel")).to_contain_text(
                "location ^~ /notifications/hub"
            )
            a11y += a11y_problems(page, "/systeem (websockets herstellen)")
            if shots:
                page.screenshot(path=str(shots / "systeem-websockets-herstellen.png"))
            dialog.get_by_role("button", name="Toepassen").click()
            expect(dialog.get_by_text("Toegepast en gecontroleerd.")).to_be_visible()
            page.keyboard.press("Escape")
            page.unroute("**/api/v1/system/**")

            step("NPM beheren > Beveiliging: aanvinken, voorbeeld en toepassen (backlog 199; NPM nagebootst)")
            where["url"] = "/npm (beveiliging)"
            npm_conn = "00000000-0000-4000-8000-000000000002"
            npm_base = f"/api/v1/organizations/{org}/npm-connections/{npm_conn}"
            # (naam, wat ontbreekt, zonder certificaat, bewust zo, Authentik forward auth)
            npm_hosts = {
                1: ("grafana.example.com", ["ssl_forced", "http2_support", "hsts_enabled"], *(False,) * 3),
                2: ("nas.example.com", ["block_exploits"], True, False, False),
                3: ("oud.example.com", ["hsts_enabled"], False, True, False),
                4: ("veilig.example.com", [], False, False, False),
                5: ("intern.example.com", ["block_exploits"], True, False, True),
            }
            stamp = "2026-12-01T00:00:00Z"
            npm_overview = {
                "proxy_host": [
                    {
                        "id": i,
                        "label": label,
                        "enabled": True,
                        "domain_names": [label],
                        "hardening": dict(missing=missing, no_cert=no_cert, skip=skip, forward_auth=fa),
                    }
                    for i, (label, missing, no_cert, skip, fa) in npm_hosts.items()
                ],
                **{k: [] for k in ("redirection_host", "dead_host", "stream", "access_list", "certificate")},
            }
            npm_connection = {
                "id": npm_conn,
                "organization_id": org,
                "name": "Thuis-NPM",
                "base_url": "http://npm.example.com:81",
                "identity": "vaultx@example.com",
                "verify_tls": True,
                "enabled": True,
                "npm_version": "2.16.0",
                "last_sync_at": None,
                "last_sync_status": None,
                "last_sync_error": None,
                "write_enabled": True,
                "authentik_outpost_url": None,
                "probe_host": None,
                "probe_http_port": 80,
                "probe_https_port": 443,
                "authentik_outpost_pk": None,
                "theme_css_template": None,
                "created_at": stamp,
                "updated_at": stamp,
                "host_count": len(npm_hosts),
            }
            npm_sent: dict[str, list[dict]] = {"preview": [], "apply": []}

            def fake_npm(route) -> None:
                url = route.request.url.split("?")[0]
                if url.endswith(npm_base):
                    body = npm_connection
                elif url.endswith(f"{npm_base}/manage"):
                    body = npm_overview
                elif url.endswith(("/proxy_host/preview", "/proxy_host/apply")):
                    sent = route.request.post_data_json
                    npm_sent["preview" if url.endswith("/preview") else "apply"].append(sent)
                    label = npm_hosts[sent["npm_id"]][0]
                    changes = [{"field": k, "before": False, "after": True} for k in sent["data"]]
                    body = (
                        {
                            "kind": "proxy_host",
                            "action": "update",
                            "npm_id": sent["npm_id"],
                            "label": label,
                            "modified_on": stamp,
                            "can_apply": True,
                            "checks": [],
                            "steps": [f"Proxy host {label} bijwerken in NPM"],
                            "changes": changes,
                            "expect": "geen nginx-fout",
                            "probe_url": f"https://{label}/",
                            "certificate_check": None,
                        }
                        if url.endswith("/preview")
                        else {
                            "id": f"00000000-0000-4000-8000-00000000010{sent['npm_id']}",
                            "object_type": "proxy_host",
                            "npm_id": sent["npm_id"],
                            "domain": label,
                            "action": "update",
                            "status": "applied",
                            "verified": True,
                            "actor_label": "Jonas",
                            "message": f"Proxy host {label} bijgewerkt en gecontroleerd.",
                            "nginx_error": None,
                            "before": {},
                            "after": {"changes": changes},
                            "probe_before": None,
                            "probe_after": None,
                            "created_at": stamp,
                            "finished_at": stamp,
                        }
                    )
                else:
                    route.continue_()
                    return
                route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

            page.route(f"**{npm_base}**", fake_npm)
            page.goto(f"{ui}/npm/{org}/{npm_conn}/beheer?tab=beveiliging")
            card = page.locator(".card", has=page.get_by_role("heading", name="Beveiliging van proxy hosts"))
            tls = card.get_by_role("checkbox", name="grafana.example.com: TLS afdwingen aanzetten")
            expect(tls).to_be_checked(timeout=30_000)
            hsts = card.get_by_role("checkbox", name="grafana.example.com: HSTS aanzetten")
            expect(hsts).not_to_be_checked()
            nas = card.get_by_role("checkbox", name="nas.example.com: Block Common Exploits aanzetten")
            expect(nas).to_be_checked()
            expect(card.locator("tbody tr")).to_have_count(3)
            # Authentik forward auth over http: Block Common Exploits zou de aanmelding breken.
            intern = card.get_by_role("checkbox", name="intern.example.com: Block Common Exploits aanzetten")
            expect(intern).not_to_be_checked()
            intern_row = card.locator("tr", has_text="intern.example.com")
            expect(intern_row).to_contain_text("niet vooraf aangevinkt")
            expect(card).to_contain_text("Bewust zo")
            a11y += a11y_problems(page, "/npm beheren (beveiliging)")
            if shots:
                page.screenshot(path=str(shots / "npm-beheren-beveiliging.png"))
            card.get_by_role("checkbox", name="grafana.example.com: HTTP/2 aanzetten").uncheck()
            card.get_by_role("button", name="Voorbeeld voor 2 host(s)").click()
            expect(card.get_by_text("klaar om toe te passen")).to_have_count(2)
            card.get_by_role("button", name="Toepassen op 2 host(s)").click()
            expect(card.get_by_text("bijgewerkt en gecontroleerd.")).to_have_count(2)
            applied = npm_sent["apply"]
            assert [s["data"] for s in applied] == [{"ssl_forced": True}, {"block_exploits": True}], applied
            assert all(s["expected_modified_on"] == stamp and s["verify"] for s in applied), applied
            a11y += a11y_problems(page, "/npm beheren (beveiliging, toegepast)")
            page.unroute(f"**{npm_base}**")

            step("NPM: meerdere hosts tegelijk beschermen met Authentik (backlog 251; NPM nagebootst)")
            where["url"] = "/npm/koppeling (meerdere hosts)"
            bulk_conn = {
                **npm_connection,
                "authentik_outpost_url": "http://authentik.example.com:9000",
                "authentik_outpost_pk": "op-1",
            }

            def bulk_host(n: int, domain: str, auth: str = "none", managed: bool = False) -> dict:
                return {
                    "id": f"00000000-0000-4000-8000-0000000002{n:02d}",
                    "connection_id": npm_conn,
                    "npm_id": n,
                    "domain_names": [domain],
                    "forward_scheme": "http",
                    "forward_host": "192.0.2.10",
                    "forward_port": 3000 + n,
                    "enabled": True,
                    "nginx_online": True,
                    "ssl": True,
                    "ssl_forced": True,
                    "access_list": None,
                    "forward_auth": auth == "forward_auth",
                    "detected_app_type": None,
                    "detected_auth": auth,
                    "labels": {},
                    "warnings": [],
                    "ignored": False,
                    "vaultx_managed": managed,
                    "vaultx_published": False,
                    "first_seen_at": stamp,
                    "last_seen_at": stamp,
                    "removed_at": None,
                    "application": None,
                }

            bulk_hosts = [
                bulk_host(1, "grafana.example.com"),
                bulk_host(2, "nas.example.com"),
                bulk_host(3, "wiki.example.com"),
                bulk_host(4, "docs.example.com"),
                bulk_host(5, "intern.example.com", auth="forward_auth"),
                bulk_host(6, "oud.example.com", managed=True),
            ]
            by_id = {h["id"]: h for h in bulk_hosts}
            by_id_wiki = bulk_hosts[2]["id"]
            outcome = {"grafana.example.com": "applied", "wiki.example.com": "rolled_back", "docs.example.com": "applied"}
            bulk_sent: dict[str, list] = {"preview": [], "apply": []}
            hold = {"on": False}
            held: list = []  # POSTs die de test zelf beantwoordt (om te stoppen terwijl er een loopt)

            def bulk_plan(h: dict, access: str) -> dict:
                domain = h["domain_names"][0]
                blocked = domain == "nas.example.com"
                if blocked:
                    checks = [
                        {
                            "code": "satisfy_any",
                            "level": "block",
                            "message": 'Access list op "Satisfy Any": een toegelaten IP-adres zou Authentik overslaan.',
                        }
                    ]
                elif domain == "wiki.example.com":
                    checks = [{"code": "tls_not_forced", "level": "warn", "message": "TLS wordt niet afgedwongen."}]
                else:
                    checks = []
                return {
                    "action": "protect",
                    "npm_id": h["npm_id"],
                    "domain": domain,
                    "modified_on": f"2026-12-13T10:00:0{h['npm_id']}Z",
                    "can_apply": not blocked,
                    "checks": checks,
                    "steps": [] if blocked else [f"Authentik: provider en applicatie voor {domain}", "NPM: forward auth"],
                    "before": {"advanced_config": "", "locations": []},
                    "after": {"advanced_config": "# >>> vaultx:authentik", "locations": []},
                    # wiki heeft enkel een wildcard-domein in dit voorbeeld: VaultX kan ze niet controleren.
                    "probe_url": None if domain == "wiki.example.com" else f"https://{domain}/",
                    "authentik": {
                        "external_host": f"https://{domain}",
                        "outpost": "Ingebouwde outpost",
                        "groups": ["vaultx:acme/ops" if access == "team:ops" else "vaultx:acme"],
                        "access_label": access,
                    },
                }

            def bulk_change(h: dict, status: str) -> dict:
                return {
                    "id": f"00000000-0000-4000-8000-0000000003{h['npm_id']:02d}",
                    "connection_id": npm_conn,
                    "host_id": h["id"],
                    "npm_id": h["npm_id"],
                    "domain": h["domain_names"][0],
                    "action": "protect",
                    "status": status,
                    "verified": True,
                    "actor_label": "Jonas",
                    "message": "Authentik-bescherming staat aan."
                    if status == "applied"
                    else "Na de wijziging stuurt de host niet naar Authentik. De vorige config is teruggezet.",
                    "nginx_error": None,
                    "before": {"advanced_config": "", "locations": []},
                    "after": None,
                    "probe_before": None,
                    "probe_after": None,
                    "authentik": None,
                    "created_at": stamp,
                    "finished_at": stamp,
                }

            def fake_bulk(route) -> None:
                req = route.request
                url = req.url.split("?")[0]
                host_id = url.split("/hosts/")[1].split("/")[0] if "/hosts/" in url else None
                if url.endswith(npm_base):
                    body = bulk_conn
                elif url.endswith(f"{npm_base}/hosts"):
                    body = bulk_hosts
                elif url.endswith(f"{npm_base}/changes"):
                    body = []
                elif url.endswith("/protection") and req.method == "GET" and host_id:
                    access = dict(parse_qsl(urlsplit(req.url).query)).get("access", "organization")
                    bulk_sent["preview"].append((by_id[host_id]["domain_names"][0], access))
                    body = bulk_plan(by_id[host_id], access)
                elif url.endswith("/protection") and req.method == "POST" and host_id:
                    h = by_id[host_id]
                    domain = h["domain_names"][0]
                    bulk_sent["apply"].append((domain, req.post_data_json))
                    if outcome[domain] == "applied":
                        h["vaultx_managed"] = True
                        h["detected_auth"] = "forward_auth"
                    if hold["on"]:
                        held.append((route, bulk_change(h, outcome[domain])))
                        return
                    body = bulk_change(h, outcome[domain])
                else:
                    route.continue_()
                    return
                route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

            outposts = {
                "configured": True,
                "api_url": "https://authentik.example.com",
                "outposts": [
                    {
                        "pk": "op-1",
                        "name": "Ingebouwde outpost",
                        "managed": "goauthentik.io/outposts/embedded",
                        "authentik_host": None,
                        "provider_count": 3,
                    }
                ],
                "error": None,
            }
            outposts_url = f"**/api/v1/organizations/{org}/authentik/outposts"
            page.route(f"**{npm_base}**", fake_bulk)
            page.route(
                outposts_url,
                lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(outposts)),
            )
            page.goto(f"{ui}/npm/{org}/{npm_conn}")
            bar = page.get_by_role("region", name="Meerdere hosts beschermen")
            expect(bar).to_contain_text("Vink hosts aan", timeout=30_000)
            protect_picked = bar.get_by_role("button", name="Aangevinkte hosts beschermen")
            expect(protect_picked).to_be_disabled()
            # Enkel hosts die VaultX kan beschermen krijgen een vinkje, zoals de knop per host.
            for d in ("intern.example.com", "oud.example.com"):
                expect(page.get_by_role("checkbox", name=f"{d} aanvinken")).to_have_count(0)
            for d in ("grafana.example.com", "nas.example.com", "wiki.example.com"):
                page.get_by_role("checkbox", name=f"{d} aanvinken").check()
            expect(bar.get_by_role("status")).to_have_text("3 hosts aangevinkt")
            pick_all = page.get_by_role("checkbox", name="Alle hosts aanvinken die VaultX kan beschermen")
            expect(pick_all).to_have_js_property("indeterminate", True)
            protect_picked.click()
            dialog = page.get_by_role("dialog", name="Beschermen met Authentik: 3 hosts")
            status = dialog.get_by_role("status")
            expect(status).to_have_text("2 van 3 hosts klaar om te beschermen.", timeout=30_000)
            # Eén toegang voor alle hosts: een andere keuze maakt elk voorbeeld opnieuw (wiki is de laatste).
            with page.expect_response(lambda r: "access=team%3Aops" in r.url and "/hosts/" + by_id_wiki in r.url):
                dialog.get_by_label("Wie mag de applicaties openen").select_option("team:ops")
            expect(status).to_have_text("2 van 3 hosts klaar om te beschermen.")
            assert [a for _, a in bulk_sent["preview"][-3:]] == ["team:ops"] * 3, bulk_sent["preview"]
            nas_row = dialog.locator("tr", has_text="nas.example.com")
            expect(nas_row).to_contain_text("kan niet")
            expect(nas_row).to_contain_text("Satisfy Any")
            wiki_row = dialog.locator("tr", has_text="wiki.example.com")
            expect(wiki_row).to_contain_text("klaar om te beschermen")
            expect(wiki_row).to_contain_text("zonder controle: enkel wildcard-domeinen")
            expect(wiki_row).to_contain_text("TLS wordt niet afgedwongen.")
            a11y += a11y_problems(page, "/npm koppeling (meerdere hosts, voorbeeld)")
            if shots:
                page.screenshot(path=str(shots / "npm-meerdere-hosts.png"))
            dialog.get_by_role("button", name="2 hosts beschermen").click()
            expect(status).to_have_text("1 host beschermd, 1 teruggezet (de controle faalde).", timeout=30_000)
            close = dialog.locator(".form-actions").get_by_role("button", name="Sluiten")
            expect(close).to_be_focused()
            applied = bulk_sent["apply"]
            assert [d for d, _ in applied] == ["grafana.example.com", "wiki.example.com"], applied
            assert applied[0][1] == {
                "action": "protect",
                "expected_modified_on": "2026-12-13T10:00:01Z",
                "verify": True,
                "access": "team:ops",
            }, applied
            # Zonder controleadres (enkel wildcard) gaat die host zonder controle, zoals bij één host.
            assert applied[1][1]["verify"] is False and applied[1][1]["expected_modified_on"] == "2026-12-13T10:00:03Z"
            expect(dialog.locator("tr", has_text="grafana.example.com")).to_contain_text("Authentik-bescherming staat aan.")
            expect(wiki_row).to_contain_text("Teruggezet")
            expect(nas_row).to_contain_text("kan niet")
            a11y += a11y_problems(page, "/npm koppeling (meerdere hosts, klaar)")
            if shots:
                page.screenshot(path=str(shots / "npm-meerdere-hosts-klaar.png"))
            close.click()
            expect(dialog).to_have_count(0)
            # grafana staat nu achter Authentik (geen vinkje meer); nas en wiki blijven aangevinkt voor een nieuwe poging.
            expect(page.get_by_role("checkbox", name="grafana.example.com aanvinken")).to_have_count(0)
            expect(bar.get_by_role("status")).to_have_text("2 hosts aangevinkt")
            expect(pick_all).to_be_focused()

            # Stoppen terwijl er een host loopt: die maakt VaultX af, de rest slaat het over.
            page.get_by_role("checkbox", name="docs.example.com aanvinken").check()
            hold["on"] = True
            protect_picked.click()
            expect(status).to_have_text("2 van 3 hosts klaar om te beschermen.", timeout=30_000)
            dialog.get_by_role("button", name="2 hosts beschermen").click()
            stop = dialog.get_by_role("button", name="Stoppen na deze host")
            expect(stop).to_be_focused()
            expect(status).to_have_text("Bezig met wiki.example.com (1 van 2)…")
            stop.click()
            expect(dialog.get_by_role("button", name="Stopt na deze host…")).to_be_disabled()
            for _ in range(100):
                if held:
                    break
                page.wait_for_timeout(100)
            assert len(held) == 1, held
            held_route, held_body = held.pop()
            hold["on"] = False
            held_route.fulfill(status=200, content_type="application/json", body=json.dumps(held_body))
            expect(status).to_have_text("1 teruggezet (de controle faalde), 1 overgeslagen.", timeout=30_000)
            expect(dialog.locator("tr", has_text="docs.example.com")).to_contain_text("overgeslagen")
            assert [d for d, _ in bulk_sent["apply"]] == [
                "grafana.example.com",
                "wiki.example.com",
                "wiki.example.com",
            ], bulk_sent["apply"]
            expect(dialog.locator(".form-actions").get_by_role("button", name="Sluiten")).to_be_focused()
            a11y += a11y_problems(page, "/npm koppeling (meerdere hosts, gestopt)")
            dialog.locator(".form-actions").get_by_role("button", name="Sluiten").click()
            page.unroute(f"**{npm_base}**")
            page.unroute(outposts_url)

            step("Toegang: wie heeft geen tweede factor in Authentik (backlog 200; Authentik nagebootst)")
            where["url"] = "/toegang (tweede factor)"
            person = {"name": "", "is_superuser": False, "last_login": None, "recovery_only": False}
            mfa = {
                "authentik": True,
                "error": None,
                "missing_rights": [],
                "checked": 5,
                "with_mfa": 2,
                "kinds": {"TOTP": 1, "WebAuthn": 1},
                "truncated": False,
                "without": [
                    {
                        **person,
                        "pk": 4,
                        "username": "akadmin",
                        "name": "authentik Default Admin",
                        "is_superuser": True,
                        "unconfirmed": False,
                        "link": "https://authentik.example.org/if/admin/#/identity/users/4",
                    },
                    {**person, "pk": 7, "username": "bob", "recovery_only": True, "unconfirmed": False, "link": None},
                    {**person, "pk": 9, "username": "eve", "unconfirmed": True, "link": None},
                ],
            }
            answer = {"body": mfa}
            page.route(
                "**/api/v1/authentik-mfa",
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(answer["body"])
                ),
            )
            page.goto(f"{ui}/toegang")
            card = page.locator(".card", has=page.get_by_role("heading", name="Tweede factor in Authentik"))
            expect(card).to_contain_text("2 van 5", timeout=30_000)
            expect(card.locator("tr", has_text="akadmin")).to_contain_text("beheerder")
            expect(card.locator("tr", has_text="bob")).to_contain_text("enkel herstelcodes")
            # De naam van de gebruiker staat in een sr-only span (absoluut gepositioneerd: een eigen blok,
            # dus met een spatie ervoor in de toegankelijke naam).
            open_akadmin = card.get_by_role("link", name=re.compile(r"^Openen in Authentik\s*: akadmin$"))
            expect(open_akadmin).to_have_attribute(
                "href", mfa["without"][0]["link"]
            )
            a11y += a11y_problems(page, "/toegang (tweede factor)")
            if shots:
                page.screenshot(path=str(shots / "toegang-tweede-factor.png"), full_page=True)
            answer["body"] = {
                **mfa,
                "error": "Het Authentik-token mag niet alles lezen wat hiervoor nodig is.",
                "missing_rights": ["authentik_stages_authenticator_webauthn.view_webauthndevice"],
                "without": [],
                "checked": 0,
            }
            card.get_by_role("button", name="Opnieuw nakijken").click()
            expect(card).to_contain_text("view_webauthndevice")
            a11y += a11y_problems(page, "/toegang (tweede factor, rechten ontbreken)")
            page.unroute("**/api/v1/authentik-mfa")

            step("Toegang: lang niet aangemeld bij Authentik (backlog 278; Authentik nagebootst)")
            where["url"] = "/toegang (lang niet aangemeld)"
            bob_id = "5b0b5c1e-0000-4000-8000-000000000278"
            inactive = {
                "authentik": True,
                "error": None,
                "missing_rights": [],
                "checked": 6,
                "days": 90,
                "never": 1,
                "truncated": False,
                "inactive": [
                    {
                        "pk": 4,
                        "username": "akadmin",
                        "name": "authentik Default Admin",
                        "is_superuser": True,
                        "last_login": None,
                        "days": None,
                        "default_admin": True,
                        "vaultx": None,
                        "link": "https://authentik.example.org/if/admin/#/identity/users/4",
                    },
                    {
                        "pk": 7,
                        "username": "bob",
                        "name": "Bob",
                        "is_superuser": False,
                        "last_login": "2026-08-01T10:00:00Z",
                        "days": 134,
                        "default_admin": False,
                        "vaultx": {"id": bob_id, "label": "Bob", "active": False},
                        "link": "https://authentik.example.org/if/admin/#/identity/users/7",
                    },
                ],
            }
            page.route(
                "**/api/v1/authentik-inactive",
                lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(inactive)),
            )
            page.goto(f"{ui}/")
            page.goto(f"{ui}/toegang#lang-niet-aangemeld")
            card = page.locator(".card", has=page.get_by_role("heading", name="Lang niet aangemeld bij Authentik"))
            expect(card).to_contain_text(
                "2 van de 6 actieve gebruikers meldden zich 90 dagen of langer niet aan.", timeout=30_000
            )
            expect(card).to_contain_text("1 daarvan nog nooit.")
            expect(card).to_be_in_viewport()
            akadmin_row = card.locator("tr", has_text="akadmin")
            expect(akadmin_row).to_contain_text("beheerder")
            expect(akadmin_row).to_contain_text("nooit")
            expect(akadmin_row).to_contain_text("Niet verwijderen.")
            bob_row = card.locator("tr", has_text="bob")
            expect(bob_row).to_contain_text("134 dagen geleden")
            expect(bob_row).to_contain_text("gedeactiveerd")
            expect(bob_row.get_by_role("link", name="Bob", exact=True)).to_have_attribute("href", f"/users/{bob_id}")
            expect(card.get_by_role("link", name=re.compile(r"^Openen in Authentik\s*: akadmin$"))).to_have_attribute(
                "href", inactive["inactive"][0]["link"]
            )
            a11y += a11y_problems(page, "/toegang (lang niet aangemeld)")
            if shots:
                card.screenshot(path=str(shots / "toegang-lang-niet-aangemeld.png"))
            page.unroute("**/api/v1/authentik-inactive")

            step("Toegang: sessies in Authentik bekijken en afmelden (backlog 212; Authentik nagebootst)")
            where["url"] = "/toegang (sessies)"
            firefox = {
                "browser": "Firefox 133",
                "os": "Windows 10",
                "device": None,
                "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
                "place": "Gent, BE",
                "network": "Voorbeeld ISP",
                "last_used": "2026-12-09T08:00:00Z",
                "expires": "2026-12-23T08:00:00Z",
            }
            iphone = {**firefox, "browser": "Mobile Safari 18", "os": "iOS 18", "device": "iPhone", "network": None}
            ak_sessions = {
                "authentik": True,
                "error": None,
                "missing_rights": [],
                "total": 3,
                "truncated": False,
                "hint": None,
                "users": [
                    {
                        "pk": 4,
                        "username": "akadmin",
                        "name": "authentik Default Admin",
                        "is_superuser": True,
                        "link": "https://authentik.example.org/if/admin/#/identity/users/4",
                        "sessions": [
                            {**firefox, "uuid": "11111111-1111-4111-8111-111111111111", "last_ip": "192.0.2.10"},
                            {**iphone, "uuid": "22222222-2222-4222-8222-222222222222", "last_ip": "192.0.2.11"},
                        ],
                    },
                    {
                        "pk": 7,
                        "username": "bob",
                        "name": "",
                        "is_superuser": False,
                        "link": None,
                        "sessions": [
                            {**firefox, "uuid": "33333333-3333-4333-8333-333333333333", "last_ip": "192.0.2.12"}
                        ],
                    },
                ],
            }
            sess = {"body": json.loads(json.dumps(ak_sessions)), "calls": []}

            def fake_sessions(route) -> None:
                req = route.request
                rest = req.url.split("/api/v1/authentik-sessions", 1)[1]
                sess["calls"].append((req.method, rest))
                body = sess["body"]
                ended = 0
                if req.method == "DELETE":
                    for u in body["users"]:
                        before = len(u["sessions"])
                        u["sessions"] = [x for x in u["sessions"] if rest != f"/{x['uuid']}"]
                        ended += before - len(u["sessions"])
                elif req.method == "POST":
                    for u in body["users"]:
                        if rest == f"/users/{u['pk']}/logout":
                            ended, u["sessions"] = len(u["sessions"]), []
                body["users"] = [u for u in body["users"] if u["sessions"]]
                body["total"] = sum(len(u["sessions"]) for u in body["users"])
                answer_body = body if req.method == "GET" else {"ended": ended}
                route.fulfill(status=200, content_type="application/json", body=json.dumps(answer_body))

            page.route("**/api/v1/authentik-sessions**", fake_sessions)
            page.goto(f"{ui}/toegang")
            card = page.locator(".card", has=page.get_by_role("heading", name="Sessies in Authentik"))
            expect(card).to_contain_text("3 sessies in Authentik, van 2 gebruikers", timeout=30_000)
            bob_row = card.locator("tr", has_text="192.0.2.12")
            expect(bob_row).to_contain_text("Firefox 133 · Windows 10")
            expect(bob_row).to_contain_text("Gent, BE · Voorbeeld ISP")
            expect(card.locator("tbody", has_text="akadmin")).to_contain_text("Mobile Safari 18 · iOS 18 · iPhone")
            a11y += a11y_problems(page, "/toegang (sessies)")
            if shots:
                page.screenshot(path=str(shots / "toegang-sessies.png"), full_page=True)
            # Afmelden vraagt eerst "Zeker?"; pas de tweede klik beëindigt de sessie. Met het toetsenbord:
            # Enter, dan nog eens Enter op dezelfde knop.
            card.get_by_role("button", name=re.compile(r"^Afmelden\s*: bob, Firefox 133")).press("Enter")
            sure = card.get_by_role("button", name=re.compile(r"^Zeker\? Afmelden\s*: bob"))
            expect(sure).to_be_visible()
            expect(sure).to_be_focused()
            assert [c for c in sess["calls"] if c[0] != "GET"] == [], sess["calls"]
            page.keyboard.press("Enter")
            expect(card.get_by_role("status")).to_have_text("Sessie van bob afgemeld.")
            expect(card).to_contain_text("2 sessies in Authentik, van 1 gebruiker")
            # De rij is weg: de focus staat op de kop van de kaart, niet op <body> (backlog 230).
            expect(card.get_by_role("heading", name="Sessies in Authentik")).to_be_focused()
            assert ("DELETE", "/33333333-3333-4333-8333-333333333333") in sess["calls"], sess["calls"]
            # Alles van één gebruiker (bv. een verloren laptop).
            card.get_by_role("button", name=re.compile(r"^Alles afmelden\s*: akadmin")).click()
            card.get_by_role("button", name=re.compile(r"^Zeker\? Alle 2 afmelden\s*: akadmin")).click()
            expect(card.get_by_role("status")).to_have_text("2 sessies van akadmin afgemeld.")
            expect(card).to_contain_text("Niemand is aangemeld in Authentik.")
            assert ("POST", "/users/4/logout") in sess["calls"], sess["calls"]
            a11y += a11y_problems(page, "/toegang (sessies, afgemeld)")
            # Zonder leesrecht geeft Authentik stil enkel de sessies van het token: geen "Niemand is aangemeld".
            sess["body"] = {
                **ak_sessions,
                "users": [],
                "total": 0,
                "hint": "Authentik toont enkel sessies van het token van VaultX zelf, of geen. "
                "Zonder het recht authentik_core.view_authenticatedsession toont Authentik enkel de eigen "
                "sessies van het token, zonder foutmelding.",
            }
            card.get_by_role("button", name="Opnieuw laden").click()
            expect(card).to_contain_text("zonder foutmelding")
            expect(card.get_by_text("Niemand is aangemeld in Authentik.")).to_have_count(0)
            a11y += a11y_problems(page, "/toegang (sessies, enkel eigen sessies)")
            # Zonder leesrecht: geen lege lijst, maar het recht dat ontbreekt.
            sess["body"] = {
                **ak_sessions,
                "users": [],
                "total": 0,
                "error": "Het Authentik-token mag niet alles lezen wat hiervoor nodig is.",
                "missing_rights": ["authentik_core.view_authenticatedsession"],
            }
            card.get_by_role("button", name="Opnieuw laden").click()
            expect(card).to_contain_text("authentik_core.view_authenticatedsession")
            page.unroute("**/api/v1/authentik-sessions**")

            step("Toegang: tokens in Authentik die nooit verlopen (backlog 213; Authentik nagebootst)")
            where["url"] = "/toegang (tokens)"
            owner = {"pk": 1, "username": "jonas", "name": "Jonas", "is_active": True}
            ak_tokens = {
                "authentik": True,
                "error": None,
                "missing_rights": [],
                "hint": None,
                "checked": 4,
                "never": 2,
                "far": 1,
                "far_days": 365,
                "truncated": False,
                "items": [
                    {
                        "identifier": "bob-mail",
                        "description": "",
                        "intent": "app_password",
                        "kind": "app-wachtwoord",
                        "owner": {"pk": 2, "username": "bob", "name": "", "is_active": False},
                        "own": False,
                        "never": True,
                        "expires": None,
                        "days_left": None,
                        "link": "https://authentik.example.org/if/admin/#/identity/users/2",
                    },
                    {
                        "identifier": "vaultx-api",
                        "description": "VaultX",
                        "intent": "api",
                        "kind": "API-token",
                        "owner": {"pk": 7, "username": "vaultx-api", "name": "", "is_active": True},
                        "own": True,
                        "never": True,
                        "expires": None,
                        "days_left": None,
                        "link": "https://authentik.example.org/if/admin/#/identity/users/7",
                    },
                    {
                        "identifier": "jonas-script",
                        "description": "Back-up script",
                        "intent": "api",
                        "kind": "API-token",
                        "owner": owner,
                        "own": False,
                        "never": False,
                        "expires": "2028-01-15T08:00:00Z",
                        "days_left": 401,
                        "link": "https://authentik.example.org/if/admin/#/identity/users/1",
                    },
                ],
            }
            tok = {"body": ak_tokens}
            page.route(
                "**/api/v1/authentik-tokens",
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(tok["body"])
                ),
            )
            # Elke kaart heeft een eigen adres (backlog 241): /toegang#tokens springt naar de kaart, ook al
            # verschijnt die pas na "wie ben ik" en haar gegevens. Eerst een andere pagina: van /toegang naar
            # /toegang#tokens laadt de browser niets opnieuw (enkel het anker verandert).
            page.goto(f"{ui}/")
            page.goto(f"{ui}/toegang#tokens")
            card = page.locator(".card", has=page.get_by_role("heading", name="Tokens die nooit verlopen"))
            expect(card).to_contain_text("verlopen er 2 nooit en 1 pas over meer dan 365 dagen", timeout=30_000)
            expect(card).to_have_attribute("id", "tokens")
            expect(card).to_be_in_viewport()
            assert page.evaluate("window.scrollY") > 0, "niet naar #tokens gesprongen"
            toc = page.get_by_role("navigation", name="Op deze pagina")
            for label, anchor in (
                ("Tweede factor in Authentik", "#tweede-factor"),
                ("Lang niet aangemeld", "#lang-niet-aangemeld"),
                ("Herstellink", "#herstellink"),
                ("Sessies in Authentik", "#sessies"),
                ("Tokens die nooit verlopen", "#tokens"),
                ("Mislukte aanmeldingen", "#reputatie"),
                ("Toegangsaanvragen", "#aanvragen"),
                ("Per app", "#per-app"),
            ):
                expect(toc.get_by_role("link", name=label, exact=True)).to_have_attribute("href", anchor)
                expect(page.locator(anchor)).to_have_count(1)
            toc.get_by_role("link", name="Sessies in Authentik").click()
            expect(page).to_have_url(re.compile(r"/toegang#sessies$"))
            expect(page.locator("#sessies")).to_be_in_viewport()
            page.go_back()  # terug naar #tokens, zoals de knop Terug van de browser
            expect(page).to_have_url(re.compile(r"/toegang#tokens$"))
            expect(card).to_be_in_viewport()
            expect(card.locator("tr", has_text="bob-mail")).to_contain_text("uitgeschakeld")
            expect(card.locator("tr", has_text="vaultx-api")).to_contain_text("serviceaccount van VaultX")
            expect(card.locator("tr", has_text="jonas-script")).to_contain_text("over 401 dagen")
            expect(card.get_by_role("link", name=re.compile(r"^Openen in Authentik\s*: bob$"))).to_have_attribute(
                "href", "https://authentik.example.org/if/admin/#/identity/users/2"
            )
            a11y += a11y_problems(page, "/toegang (tokens)")
            if shots:
                card.screenshot(path=str(shots / "toegang-tokens.png"))
            tok["body"] = {**ak_tokens, "items": [], "checked": 0, "never": 0, "far": 0, "hint": "zonder foutmelding"}
            card.get_by_role("button", name="Opnieuw nakijken").click()
            expect(card).to_contain_text("zonder foutmelding")
            expect(card.get_by_text("Elk token verloopt")).to_have_count(0)
            page.unroute("**/api/v1/authentik-tokens")

            step("Toegang: mislukte aanmeldingen per IP en gebruikersnaam (backlog 237; Authentik nagebootst)")
            where["url"] = "/toegang (mislukte aanmeldingen)"
            bad = {
                "pk": "6f1c7f0e-0000-4000-8000-000000000001",
                "identifier": "admin",
                "ip": "203.0.113.5",
                "score": -5,
                "updated": "2026-12-13T09:15:00Z",
                "place": "Gent, BE",
                "network": "Voorbeeld ISP (AS64496)",
            }
            meh = {**bad, "pk": "6f1c7f0e-0000-4000-8000-000000000002", "identifier": "jonas", "ip": "192.0.2.10",
                   "score": -2, "place": "", "network": ""}
            rep = {
                "body": {
                    "authentik": True,
                    "error": None,
                    "missing_rights": [],
                    "items": [bad, meh],
                    "ips": 2,
                    "identifiers": 2,
                    "truncated": False,
                    "link": "https://authentik.example.org/if/admin/#/policy/reputation",
                }
            }
            cleared: list[str] = []

            def reputation(route) -> None:
                if route.request.method == "DELETE":
                    cleared.append(route.request.url.rsplit("/", 1)[1])
                    rep["body"] = {**rep["body"], "items": [meh], "ips": 1, "identifiers": 1}
                    route.fulfill(status=200, content_type="application/json", body=json.dumps(bad))
                else:
                    route.fulfill(status=200, content_type="application/json", body=json.dumps(rep["body"]))

            page.route("**/api/v1/authentik-reputation**", reputation)
            page.goto(f"{ui}/")
            page.goto(f"{ui}/toegang#reputatie")
            card = page.locator("#reputatie")
            expect(card).to_contain_text("2 combinaties van gebruikersnaam en IP-adres", timeout=30_000)
            expect(card).to_be_in_viewport()
            expect(card.locator("tr", has_text="203.0.113.5")).to_contain_text("Gent, BE · Voorbeeld ISP (AS64496)")
            expect(card.get_by_role("link", name="Openen in Authentik")).to_have_attribute(
                "href", "https://authentik.example.org/if/admin/#/policy/reputation"
            )
            a11y += a11y_problems(page, "/toegang (mislukte aanmeldingen)")
            if shots:
                card.screenshot(path=str(shots / "toegang-mislukte-aanmeldingen.png"))
            # Twee keer klikken: eerst "Zeker?", dan wissen; de rij verdwijnt en de focus gaat naar de kop.
            card.get_by_role("button", name=re.compile(r"^Score wissen\s*: admin op 203\.0\.113\.5$")).click()
            assert cleared == []
            card.get_by_role("button", name=re.compile(r"^Zeker\? Wissen\s*: admin op 203\.0\.113\.5$")).click()
            expect(card.get_by_role("status")).to_have_text("Score van admin op 203.0.113.5 gewist.")
            expect(card.locator("tbody tr")).to_have_count(1)
            expect(card.get_by_role("heading", name="Mislukte aanmeldingen in Authentik")).to_be_focused()
            assert cleared == [bad["pk"]], cleared
            a11y += a11y_problems(page, "/toegang (mislukte aanmeldingen, gewist)")
            page.unroute("**/api/v1/authentik-reputation**")

            step("Toegang: herstellink voor een gebruiker (backlog 227; Authentik nagebootst)")
            where["url"] = "/toegang (herstellink)"
            once = "https://authentik.example.org/if/flow/default-recovery-flow/?flow_token=e2e-eenmalig"
            rec = {
                "status": {
                    "authentik": True,
                    "error": None,
                    "flow": "default-recovery-flow",
                    "domain": "authentik.example.org",
                },
                "calls": [],
            }

            def fake_recovery(route) -> None:
                req = route.request
                rest = req.url.split("/api/v1/authentik-recovery", 1)[1]
                rec["calls"].append((req.method, rest))
                if req.method == "POST":
                    body = {"username": "an", "link": once}
                elif rest.startswith("/users"):
                    body = [
                        {
                            "pk": 5,
                            "username": "an",
                            "name": "An Peeters",
                            "email": "an@example.org",
                            "is_superuser": False,
                            "last_login": "2026-12-08T09:00:00Z",
                            "link": None,
                        }
                    ]
                else:
                    body = rec["status"]
                route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

            page.route("**/api/v1/authentik-recovery**", fake_recovery)
            page.goto(f"{ui}/toegang")
            card = page.locator(".card", has=page.get_by_role("heading", name="Herstellink voor een gebruiker"))
            card.get_by_label("Gebruiker in Authentik").fill("an")
            card.get_by_role("button", name="Zoeken").click()
            expect(card.locator("tr", has_text="An Peeters")).to_contain_text("an@example.org", timeout=30_000)
            assert ("POST", "/users/5") not in rec["calls"], rec["calls"]  # zoeken maakt nog niets
            card.get_by_role("button", name="Herstellink maken: an").press("Enter")
            expect(card.get_by_label("Herstellink voor an")).to_have_value(once)
            # Meteen in het veld en geselecteerd, klaar om te kopiëren (backlog 230).
            expect(card.get_by_label("Herstellink voor an")).to_be_focused()
            expect(card.get_by_role("status")).to_contain_text("Werkt één keer")
            assert ("POST", "/users/5") in rec["calls"], rec["calls"]
            a11y += a11y_problems(page, "/toegang (herstellink)")
            if shots:
                card.screenshot(path=str(shots / "toegang-herstellink.png"))
            card.get_by_role("button", name="Verbergen").press("Enter")
            expect(card.get_by_label("Herstellink voor an")).to_have_count(0)
            expect(card.get_by_role("button", name="Herstellink maken: an")).to_be_focused()  # waar je vandaan kwam
            # Zonder herstelflow in Authentik: geen zoekveld, wel wat er ontbreekt.
            rec["status"] = {
                "authentik": True,
                "error": "Authentik heeft geen herstelflow voor de brand die VaultX gebruikt (authentik.example.org)",
                "flow": None,
                "domain": "authentik.example.org",
            }
            page.reload()
            expect(card.locator(".warn-box")).to_contain_text("geen herstelflow", timeout=30_000)
            expect(card.get_by_label("Gebruiker in Authentik")).to_have_count(0)
            a11y += a11y_problems(page, "/toegang (herstellink, geen herstelflow)")
            page.unroute("**/api/v1/authentik-recovery**")

            step("Toegang: tweede factor per app (backlog 228; Authentik nagebootst)")
            where["url"] = "/toegang (tweede factor per app)"

            def app_row(slug: str, name: str, kind: str, label: str, verdict: str, **extra) -> dict:
                return {
                    "slug": slug,
                    "name": name,
                    "kind": kind,
                    "kind_label": label,
                    "flow": "default-authentication-flow",
                    "own_flow": False,
                    "verdict": verdict,
                    "every_visit": False,
                    "classes": [] if verdict == "none" else ["static", "totp", "webauthn"],
                    "notes": [],
                    "link": f"https://authentik.example.org/if/admin/#/core/applications/{slug}",
                } | extra

            apps_mfa = {
                "authentik": True,
                "error": None,
                "missing_rights": [],
                "default_flow": {
                    "slug": "default-authentication-flow",
                    "name": "Welcome to authentik!",
                    "verdict": "optional",
                    "classes": ["static", "totp", "webauthn"],
                    "fallback": False,
                },
                "weakest_flow": {
                    "slug": "pw-only",
                    "name": "Enkel wachtwoord",
                    "verdict": "none",
                    "classes": [],
                    "apps": ["Printer"],
                },
                "apps": [
                    app_row("printer", "Printer", "oauth2", "OIDC", "none", flow="pw-only", own_flow=True),
                    app_row("nas", "NAS", "ldap", "LDAP", "none", flow="ldap-bind"),
                    app_row("wiki", "Wiki", "proxy", "Proxy", "none", notes=[
                        "default-authentication-flow vraagt meer, maar wie al aangemeld is via pw-only, komt "
                        "binnen zonder die flow: een Authentik-sessie geldt voor alle apps."
                    ]),
                    app_row("proxmox", "Proxmox", "oauth2", "OIDC", "required", every_visit=True, notes=[
                        "Bij elke toegang vraagt de autorisatieflow step-up een tweede factor."
                    ]),
                ],
                "counts": {"none": 3, "required": 1},
            }

            held: list = []  # verzoeken die de test even vasthoudt (knop uit tijdens het verzoek)

            def fake_apps_mfa(route) -> None:
                if held == ["vasthouden"]:
                    held.append(route)
                    return
                route.fulfill(status=200, content_type="application/json", body=json.dumps(apps_mfa))

            page.route("**/api/v1/authentik-mfa/apps", fake_apps_mfa)
            page.goto(f"{ui}/toegang")
            card = page.locator(".card", has=page.get_by_role("heading", name="Tweede factor per app"))
            expect(card.locator(".warn-box")).to_contain_text("pw-only", timeout=30_000)
            expect(card).to_contain_text("1 van 4")
            rows = card.locator("tbody tr")
            expect(rows).to_have_count(4)
            expect(rows.first).to_contain_text("Printer")
            expect(rows.first).to_contain_text("eigen aanmeldflow")
            expect(card.locator("tr", has_text="NAS")).to_contain_text("bindflow")
            expect(card.locator("tr", has_text="Proxmox")).to_contain_text("verplicht, bij elke toegang")
            # De sr-only-span telt als blok: de naam is "Openen in Authentik : Wiki".
            expect(card.locator("tr", has_text="Wiki").get_by_role("link")).to_have_attribute(
                "href", "https://authentik.example.org/if/admin/#/core/applications/wiki"
            )
            recheck = card.get_by_role("button", name="Opnieuw nakijken: tweede factor per app")
            expect(recheck).to_be_enabled()
            # Opnieuw nakijken met Enter: tijdens het verzoek is de knop uit (Chromium haalt er dan de focus
            # af), daarna staat de focus er weer op (backlog 230).
            held.append("vasthouden")
            recheck.press("Enter")
            expect(recheck).to_be_disabled()
            for _ in range(100):
                if len(held) > 1:
                    break
                page.wait_for_timeout(100)
            assert len(held) == 2, "Opnieuw nakijken vroeg niets op"
            lost = page.evaluate("() => document.activeElement === document.body")
            print("    focus tijdens het verzoek:", "kwijt" if lost else "op de knop")
            held.pop().fulfill(status=200, content_type="application/json", body=json.dumps(apps_mfa))
            held.clear()
            expect(recheck).to_be_enabled()
            expect(recheck).to_be_focused()
            a11y += a11y_problems(page, "/toegang (tweede factor per app)")
            if shots:
                card.screenshot(path=str(shots / "toegang-tweede-factor-per-app.png"))
            page.unroute("**/api/v1/authentik-mfa/apps")

            step("Integraties: Authentik-token in VaultX zelf zetten")
            where["url"] = "/instellingen/integraties"
            page.goto(f"{ui}/instellingen/integraties")
            card = page.locator(".card", has=page.get_by_role("heading", name="Authentik-API"))
            card.get_by_label("URL van Authentik").fill("https://authentik.example.org")
            card.get_by_label("API-token").fill("e2e-token-uit-de-webinterface-9876")
            card.get_by_role("button", name="Opslaan").click()
            expect(card.get_by_text("ingesteld in VaultX").first).to_be_visible()
            expect(card.get_by_label("API-token")).to_have_attribute("placeholder", "ingesteld (…9876); leeg laten = ongewijzigd")
            if shots:
                page.screenshot(path=str(shots / "integraties-ingesteld.png"), full_page=True)

            step("SSO-migratie: opruimlijst voor Authentik (backlog 201; Authentik nagebootst)")
            where["url"] = "/sso/migratie (opruimen)"
            base_ak = "https://authentik.example.org/if/admin/#/core"
            cleanup = {
                "authentik": True,
                "error": None,
                "days": 90,
                "retention_days": 365,
                "warnings": [],
                "checked": {"applications": 6, "with_events": 5},
                "items": [
                    {
                        "type": "application",
                        "name": "Plex",
                        "slug": "plex",
                        "provider_pk": 3,
                        "method_label": "forward-auth",
                        "link": f"{base_ak}/applications/plex",
                        "reasons": [
                            {
                                "code": "host_weg",
                                "message": "plex.example.com staat niet meer in NPM",
                                "since": "2026-11-02T10:00:00Z",
                            },
                            {
                                "code": "geen_aanmelding",
                                "message": "Nog geen aanmelding in de gebeurtenissen die Authentik bewaart",
                                "since": None,
                            },
                        ],
                    },
                    {
                        "type": "provider",
                        "name": "oude-app",
                        "slug": None,
                        "provider_pk": 12,
                        "method_label": "OAuth2/OpenID Provider",
                        "link": f"{base_ak}/providers/12",
                        "reasons": [
                            {"code": "zonder_app", "message": "Provider zonder applicatie", "since": None}
                        ],
                    },
                ],
            }
            page.route(
                "**/api/v1/sso-migration/opruimen",
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(cleanup)
                ),
            )
            page.goto(f"{ui}/sso/migratie")
            card = page.locator(".card", has=page.get_by_role("heading", name="Opruimen in Authentik"))
            expect(card.locator("tr", has_text="Plex")).to_contain_text("niet meer in NPM", timeout=30_000)
            expect(card.locator("tr", has_text="oude-app")).to_contain_text("Provider zonder applicatie")
            a11y += a11y_problems(page, "/sso/migratie (opruimen)")
            if shots:
                card.screenshot(path=str(shots / "sso-migratie-opruimen.png"))
            page.unroute("**/api/v1/sso-migration/opruimen")

            step("Gebruikers: deactiveren en meteen afmelden in Authentik (backlog 269; Authentik nagebootst)")
            bob_ctx = browser.new_context()
            fake.next_claims = {
                "sub": "bob",
                "email": "bob@example.com",
                "email_verified": True,
                "preferred_username": "bob",
                "name": "Bob",
                "groups": [],
            }
            bob_page = bob_ctx.new_page()
            bob_page.goto(f"{ui}/auth/login?next=/")
            expect(bob_page.locator("main h1").first).to_be_visible(timeout=30_000)
            bob_id = bob_ctx.request.get(f"{ui}/api/v1/me").json()["id"]
            bob_ctx.close()
            ak_logout = {"calls": 0, "fail": True}

            def fake_ak_logout(route) -> None:
                ak_logout["calls"] += 1
                if ak_logout["fail"]:
                    detail = {"detail": "Het Authentik-token mag geen sessies beëindigen."}
                    route.fulfill(status=422, content_type="application/json", body=json.dumps(detail))
                    return
                done = {"ended": 2, "accounts": ["bob"], "skipped": ["akadmin"], "not_found": 0}
                route.fulfill(status=200, content_type="application/json", body=json.dumps(done))

            page.route(f"**/api/v1/users/{bob_id}/authentik-logout", fake_ak_logout)
            where["url"] = "deactiveren"
            page.goto(f"{ui}/users/{bob_id}")
            page.get_by_role("button", name="Deactiveren…").click()
            dialog = page.get_by_role("dialog", name="Bob deactiveren")
            expect(dialog).to_contain_text("Alle sessies in VaultX stoppen meteen")
            box = dialog.get_by_label("Ook overal afmelden in Authentik")
            expect(box).not_to_be_checked()  # enkel als je het aanvinkt
            box.check()
            a11y += a11y_problems(page, "/users/<id> (deactiveren)")
            if shots:
                dialog.screenshot(path=str(shots / "gebruiker-deactiveren.png"))
            dialog.get_by_role("button", name="Deactiveren", exact=True).click()
            # Authentik weigert: de gebruiker blijft gedeactiveerd, met opnieuw proberen.
            outcome = page.locator("[role=status].warn-box")
            expect(outcome).to_contain_text("Bob is gedeactiveerd, maar afmelden in Authentik lukte niet")
            expect(page.locator("main")).to_contain_text("gedeactiveerd")
            assert ctx.request.get(f"{ui}/api/v1/users/{bob_id}").json()["is_active"] is False
            # De browser meldt de 422 in de console; dat is hier de bedoeling.
            problems[:] = [x for x in problems if not x.startswith("deactiveren: console Failed to load resource")]
            ak_logout["fail"] = False
            outcome.get_by_role("button", name="Opnieuw afmelden in Authentik").click()
            done = page.locator("[role=status].info-box")
            expect(done).to_contain_text("Bob is gedeactiveerd en afgemeld in Authentik: 2 sessies beëindigd (bob).")
            expect(done).to_contain_text("De authentik Default Admin (akadmin) is overgeslagen")
            assert ak_logout["calls"] == 2, ak_logout
            a11y += a11y_problems(page, "/users/<id> (gedeactiveerd)")
            page.unroute(f"**/api/v1/users/{bob_id}/authentik-logout")

            step("Gebruikers: één sessie afmelden en alle andere (backlog 275)")
            jonas_claims = {
                "sub": "jonas",
                "email": "jonas@example.com",
                "email_verified": True,
                "preferred_username": "jonas",
                "name": "Jonas",
                "groups": ["vaultx-admins"],
            }
            others = []
            for _ in range(2):
                other_ctx = browser.new_context()
                fake.next_claims = dict(jonas_claims)
                other_page = other_ctx.new_page()
                other_page.goto(f"{ui}/auth/login?next=/")
                expect(other_page.locator("main h1").first).to_be_visible(timeout=30_000)
                others.append(other_ctx)
            page.goto(f"{ui}/users/{me}")
            sessions_card = page.locator(".card", has=page.get_by_role("heading", name="Actieve sessies"))
            rows = sessions_card.locator("tbody tr")
            expect(rows).to_have_count(3, timeout=30_000)
            # De huidige sessie heeft geen knop; een andere wel.
            current = sessions_card.locator("tbody tr", has_text="deze sessie")
            expect(current.get_by_role("button")).to_have_count(0)
            sessions_card.locator("tbody tr", has_not_text="deze sessie").first.get_by_role(
                "button", name="afmelden"
            ).click()
            expect(rows).to_have_count(2)
            statuses = sorted(o.request.get(f"{ui}/api/v1/me").status for o in others)
            assert statuses == [200, 401], statuses
            a11y += a11y_problems(page, "/users/<eigen> (sessies)")
            if shots:
                sessions_card.screenshot(path=str(shots / "gebruiker-sessies.png"))
            sessions_card.get_by_role("button", name="Alle andere afmelden").click()
            expect(rows).to_have_count(1)
            expect(sessions_card.get_by_role("button", name="Alle andere afmelden")).to_have_count(0)
            assert [o.request.get(f"{ui}/api/v1/me").status for o in others] == [401, 401]
            assert page.request.get(f"{ui}/api/v1/me").status == 200
            for o in others:
                o.close()

            step("Kluizen: passkeys om te ontgrendelen per kluis (backlog 274; overzicht nagebootst)")
            vault_row = {
                "user_id": bob_id,
                "name": "Bob",
                "email": "bob@example.com",
                "is_active": True,
                "has_vault": True,
                "vault_email": "bob@example.com",
                "created_at": "2026-12-01T10:00:00Z",
                "kdf": "PBKDF2, 600.000 iteraties",
                "kdf_weak": False,
                "totp": True,
                "security_keys": 1,
                "unlock_passkeys": 2,
                "devices": 1,
                "last_sync_at": None,
                "items": 3,
                "trashed": 0,
                "sends": 0,
                "shared_vaults": 0,
                "emergency_contacts": 0,
                "api_key": False,
                "locked_until": None,
            }
            vaults = {
                "items": [vault_row],
                "total": 1,
                "limit": 100,
                "offset": 0,
                "totals": {"users": 2, "vaults": 1, "with_2fa": 1, "without_2fa": 0, "with_unlock_passkey": 1},
            }
            page.route(
                "**/api/v1/admin/vaults*",
                lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(vaults)),
            )
            page.goto(f"{ui}/kluizen")
            bob_vault = page.locator("tr", has_text="bob@example.com")
            # De plugin kluis-passkey staat standaard uit: het aantal staat er, met de waarschuwing erbij.
            expect(bob_vault).to_contain_text("2 passkeys om te ontgrendelen (plugin uit)", timeout=30_000)
            expect(bob_vault).to_contain_text("authenticator-app + 1 sleutel")
            stat = page.locator(".stat", has_text="Met passkey om te ontgrendelen")
            expect(stat).to_contain_text("plugin uit: ze werken nu niet")
            a11y += a11y_problems(page, "/kluizen (passkeys om te ontgrendelen)")
            if shots:
                page.screenshot(path=str(shots / "kluizen-ontgrendel-passkeys.png"))

            step("Kluizen en Gebruikers in het Engels: ook de inhoud, met de vertaling die met de pagina laadt")
            r = page.request.put(f"{ui}/api/v1/me/locale", data={"locale": "en"}, headers=CSRF)
            assert r.ok, r.text()
            page.goto(f"{ui}/kluizen")
            bob_vault = page.locator("tr", has_text="bob@example.com")
            expect(bob_vault).to_contain_text("2 passkeys to unlock (plugin off)", timeout=30_000)
            expect(bob_vault).to_contain_text("authenticator app + 1 key")
            expect(page.locator("main thead")).to_contain_text("Two-step verification")
            expect(page.locator(".stat", has_text="With a passkey to unlock")).to_contain_text(
                "plugin off: they don't work now"
            )
            for dutch in ("Kluizen", "Tweestapsverificatie", "ontgrendelen", "sleutel"):
                expect(page.locator("main")).not_to_contain_text(dutch)
            page.goto(f"{ui}/users")
            expect(page.locator("main h1")).to_have_text("Users", timeout=30_000)
            page.goto(f"{ui}/users/{me}")
            sessions_card = page.locator(".card", has=page.get_by_role("heading", name="Active sessions"))
            expect(sessions_card.locator("tbody tr")).to_have_count(1, timeout=30_000)
            expect(sessions_card).to_contain_text("this session")
            keys_card = page.locator(".card", has=page.get_by_role("heading", name="API keys for your dashboard"))
            expect(keys_card.get_by_role("button", name="Create key")).to_be_visible()
            for card in (sessions_card, keys_card):
                for dutch in ("Afmelden", "deze sessie", "Aangemaakt", "Sleutel", "sleutel"):
                    expect(card).not_to_contain_text(dutch)
            a11y += a11y_problems(page, "/users/<eigen> (Engels)")
            if shots:
                page.screenshot(path=str(shots / "gebruiker-engels.png"), full_page=True)
            r = page.request.put(f"{ui}/api/v1/me/locale", data={"locale": None}, headers=CSRF)
            assert r.ok, r.text()
            page.unroute("**/api/v1/admin/vaults*")

            step("Links: de gsm-app van Linkwarden staat als experimenteel (client-apps 14/12, punt 5)")
            r = page.request.put(f"{ui}/api/v1/plugins", headers=CSRF, data={"changes": {"links-linkwarden": True}})
            assert r.ok, r.text()
            page.goto(f"{ui}/links")
            page.get_by_role("button", name="Linkwarden-extensie", exact=True).click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_contain_text("Gsm-app van Linkwarden:", timeout=30_000)
            expect(dialog.locator(".badge", has_text="experimenteel")).to_be_visible()
            a11y += a11y_problems(page, "/links (Linkwarden-extensie)")
            if shots:
                dialog.screenshot(path=str(shots / "links-linkwarden-app-experimenteel.png"))
            page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            r = page.request.put(f"{ui}/api/v1/plugins", headers=CSRF, data={"changes": {"links-linkwarden": None}})
            assert r.ok, r.text()

            step("Via de zijbalk (lazy geladen pagina's na elkaar)")
            page.goto(f"{ui}/")
            links = page.locator("aside nav a[href^='/']")
            expect(links.first).to_be_visible(timeout=30_000)
            hrefs = [links.nth(i).get_attribute("href") for i in range(links.count())]
            assert len(hrefs) >= 8, hrefs
            for href in hrefs:
                where["url"] = f"zijbalk {href}"
                page.locator(f"aside nav a[href='{href}']").first.click()
                expect(page).to_have_url(f"{ui}{href}")
                expect(page.locator("main h1").first).to_be_visible(timeout=30_000)
                page.wait_for_load_state("networkidle")

            step("Plugins: alles uit via Instellingen > Plugins, kern blijft zonder fouten")
            where["url"] = "/instellingen/plugins"
            page.goto(f"{ui}/instellingen/plugins")
            boxes = page.locator(".plugin-row input[type=checkbox]")
            expect(boxes.first).to_be_visible(timeout=30_000)
            assert boxes.count() >= 10, boxes.count()
            for i in range(boxes.count()):
                box = boxes.nth(i)
                if box.is_checked():
                    box.click()  # gecontroleerd veld: verandert pas na het antwoord van de server
                    expect(box).not_to_be_checked()
                    expect(box).to_be_enabled()
            expect(page.locator(".plugin-row input[type=checkbox]:checked")).to_have_count(0)
            for route in ["/", "/vault", "/instellingen/integraties", "/audit"]:
                where["url"] = f"plugins uit {route}"
                page.goto(f"{ui}{route}")
                expect(page.locator("main h1").first).to_be_visible(timeout=30_000)
                page.wait_for_load_state("networkidle")
            expect(page.locator("aside nav a[href='/notes']")).to_have_count(0)
            expect(page.locator("aside nav a[href='/configs']")).to_have_count(0)
            expect(page.locator("aside nav a[href='/npm']")).to_have_count(0)
            expect(page.locator("aside nav a[href='/instellingen/plugins']")).to_have_count(1)
            if shots:
                page.screenshot(path=str(shots / "plugins-uit.png"), full_page=True)

            assert not problems, "\n".join(problems)
            if report:
                print("\n".join(a11y) or "Geen overtredingen")
            else:
                assert not a11y, "Toegankelijkheid:\n" + "\n".join(a11y)
            browser.close()
        step(f"OK: {len(routes)} pagina's rechtstreeks en {len(hrefs)} via de zijbalk, zonder fouten")
    finally:
        backend.terminate()
        vite.terminate()
        backend.wait(timeout=10)
        vite.wait(timeout=10)


if __name__ == "__main__":
    main()
