"""VaultX Invuller (extension/) in een echte Chromium, tegen de echte VaultX-backend.

Een Python-"Bitwarden-client" zet testitems klaar in de kluis. De extensie wordt geladen,
aangemeld via het popupvenster (e-mail + master password, zoals de Bitwarden-API dat vraagt) en
bezoekt dan testpagina's op verschillende hosts (*.localhost wijst in Chromium altijd naar deze
machine). Gecontroleerd:

- gewone login: gebruikersnaam en wachtwoord ingevuld, Enter, binnen;
- login in twee stappen (eerst gebruikersnaam, dan wachtwoord);
- TOTP-stap na het wachtwoord: de code uit het item;
- een app die enkel op input-events en Enter reageert (zoals React, zonder <form>);
- meerdere passende items: keuzemenu, pas na een klik ingevuld; daarna is dat item de standaard;
- de instelling "zelf op Enter drukken" uit: wel invullen, niet versturen;
- vx:enter = nee: ingevuld, niet verstuurd;
- een nagemaakt domein (p1ain.localhost), dezelfde pagina in een iframe van een vreemd domein
  en http bij een https-item: niets ingevuld;
- fout wachtwoord: precies één poging en de melding "wachtwoord klopt niet meer?";
- de kluis in het popupvenster (zoals de Bitwarden-extensie): zoeken, item bekijken, master
  password opnieuw vragen, login toevoegen voor de open site (en die daarna invullen), bewerken
  met wachtwoordgeschiedenis, bijlage, map, prullenbak, generator, vergrendelen en Engels.

    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/invuller_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import httpx
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))
sys.path.insert(0, str(ROOT / "backend"))

from bitwarden_e2e import login  # noqa: E402
from notes_e2e import BACKEND, DB, free_port, step, wait_http  # noqa: E402

from app.services import totp  # noqa: E402
from tests.bw_crypto import decrypt, encrypt, new_enrollment  # noqa: E402
from tests.fake_oidc import FakeOIDCProvider  # noqa: E402

# Standaard de bron; CI test het Chromium-pakket uit extension/build.mjs (VAULTX_INVULLER_DIR).
EXTENSION = Path(os.environ.get("VAULTX_INVULLER_DIR") or ROOT / "extension")
EMAIL = "jonas@example.com"
MASTER = "invuller-master-password"
TOTP_SECRET = "JBSWY3DPEHPK3PXP"
GOOD = {
    "plain": "plain-pw",
    "twostep": "twostep-pw",
    "mfa": "mfa-pw",
    "spa": "spa-pw",
    "multi": "multi-pw-b",
    "noenter": "noenter-pw",
    "wrong": "het-nieuwe-wachtwoord",
    "secure": "secure-pw",
    "p1ain": "plain-pw",
    "created": "created-pw",
}


# ---------------------------------------------------------------------------- testsites

PAGE = """<!doctype html><html><head><meta charset=utf-8><title>{title}</title>
<style>body{{font:15px system-ui;margin:3em}}input{{display:block;margin:.4em 0 1em;padding:.4em}}</style>
</head><body><h1>{title}</h1>{body}</body></html>"""


class Sites:
    """Eén HTTP-server; de host (plain.localhost, twostep.localhost …) bepaalt de site."""

    def __init__(self) -> None:
        self.port = free_port()
        self.posts: list[tuple[str, str, dict[str, str]]] = []  # (site, pad, formulier)
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), self._handler())

    def url(self, site: str, path: str = "/", scheme: str = "http") -> str:
        return f"{scheme}://{site}.localhost:{self.port}{path}"

    def posted(self, site: str) -> list[dict[str, str]]:
        return [f for s, _, f in self.posts if s == site]

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _handler(self):
        sites = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:
                pass

            @property
            def site(self) -> str:
                return (self.headers.get("Host") or "").split(".localhost")[0]

            def page(self, title: str, body: str, status: int = 200) -> None:
                data = PAGE.format(title=html.escape(title), body=body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def login_form(self, error: str = "") -> None:
                err = f"<p id=error style='color:#b42318'>{error}</p>" if error else ""
                self.page(
                    f"Aanmelden bij {self.site}",
                    f"""{err}<form method=post action=/login>
                    <label>Gebruikersnaam<input name=username autocomplete=username></label>
                    <label>Wachtwoord<input name=password type=password autocomplete=current-password></label>
                    <button type=submit>Aanmelden</button></form>""",
                )

            def welcome(self) -> None:
                self.page("Welkom", f"<p id=ok>Ingelogd op {html.escape(self.site)}</p>")

            def do_GET(self) -> None:  # noqa: N802
                site, path = self.site, self.path.split("?")[0]
                if site == "evil" and path == "/":
                    return self.page(
                        "Gewone website",
                        f"<p>Een andere site met een iframe.</p><iframe id=frame src='{sites.url('plain')}' "
                        "width=600 height=400></iframe>",
                    )
                if site == "twostep" and path == "/":
                    return self.page(
                        "Twee stappen",
                        """<form method=post action=/step1>
                        <label>E-mail of gebruikersnaam<input name=uid autocomplete=username></label>
                        <button type=submit>Volgende</button></form>""",
                    )
                if site == "spa" and path == "/":
                    return self.page("SPA", SPA)
                if path == "/":
                    return self.login_form()
                self.send_error(404)

            def do_POST(self) -> None:  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode()
                if self.headers.get("Content-Type", "").startswith("application/json"):
                    import json

                    form = json.loads(body)
                else:
                    form = {k: v[0] for k, v in parse_qs(body).items()}
                site, path = self.site, self.path
                sites.posts.append((site, path, form))
                if site == "twostep" and path == "/step1":
                    if form.get("uid") != "tweestaps":
                        return self.page("Fout", "<p>onbekende gebruiker</p>", 400)
                    return self.page(
                        "Twee stappen: wachtwoord",
                        """<form method=post action=/step2><p>Aanmelden als tweestaps</p>
                        <label>Wachtwoord<input name=password type=password></label>
                        <button type=submit>Aanmelden</button></form>""",
                    )
                if site == "twostep" and path == "/step2":
                    return (
                        self.welcome()
                        if form.get("password") == GOOD["twostep"]
                        else self.page("Fout", "", 401)
                    )
                if site == "mfa" and path == "/login":
                    if form.get("password") != GOOD["mfa"]:
                        return self.login_form("Fout wachtwoord")
                    return self.page(
                        "Tweestapsverificatie",
                        """<form method=post action=/otp>
                        <label>Code uit je app<input name=otp inputmode=numeric autocomplete=one-time-code
                        maxlength=6></label><button type=submit>Bevestigen</button></form>""",
                    )
                if site == "mfa" and path == "/otp":
                    ok = totp.verify(TOTP_SECRET, form.get("otp", ""), None) is not None
                    return self.welcome() if ok else self.page("Fout", "<p>foute code</p>", 401)
                if site == "spa" and path == "/api/login":
                    ok = form.get("user") == "spa-user" and form.get("pass") == GOOD["spa"]
                    data = b'{"ok":true}' if ok else b'{"ok":false}'
                    self.send_response(200 if ok else 401)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return None
                if path == "/login":
                    if form.get("password") == GOOD.get(site):
                        return self.welcome()
                    return self.login_form("Gebruikersnaam of wachtwoord klopt niet")
                self.send_error(404)

        return H


# Zoals een React-app: de toestand komt enkel uit input-events, versturen met Enter via fetch.
SPA = """<div id=root></div><script>
const state = {user: "", pass: ""};
const root = document.getElementById("root");
function field(label, key, type) {
  const l = document.createElement("label"); l.textContent = label;
  const i = document.createElement("input"); i.type = type;
  i.autocomplete = key === "user" ? "username" : "current-password";
  i.addEventListener("input", (e) => { state[key] = e.target.value; });
  i.addEventListener("keydown", async (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const r = await fetch("/api/login", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(state)});
    root.innerHTML = r.ok ? "<p id=ok>Ingelogd in de app</p>" : "<p id=error>Fout</p>";
  });
  l.append(i); root.append(l);
}
setTimeout(() => { field("Gebruiker", "user", "text"); field("Wachtwoord", "pass", "password"); }, 300);
</script>"""


# ---------------------------------------------------------------------------- kluis vullen


def extension_worker(ctx):
    """De service worker van de extensie. wait_for_event mist hem als hij net vóór het wachten
    start (race in Playwright), dus kijken we in een lus en openen we desnoods een tab om hem te wekken."""
    for i in range(60):
        if ctx.service_workers:
            return ctx.service_workers[0]
        if i == 10:
            ctx.new_page().goto("about:blank")
        time.sleep(0.5)
    raise TimeoutError("De service worker van de extensie startte niet binnen 30 s")


def seed_vault(api: str, fake: FakeOIDCProvider, sites: Sites):
    web = httpx.Client(base_url=api, trust_env=False, timeout=60, headers={"X-VaultX-CSRF": "1"})
    login(web, fake, "jonas", EMAIL, ["vaultx-admins"])
    account, payload = new_enrollment(EMAIL, MASTER)
    web.post("/api/v1/me/vault", json=payload).raise_for_status()
    r = httpx.post(
        f"{api}/identity/connect/token",
        data={
            "grant_type": "password",
            "username": EMAIL,
            "password": account.password_hash,
            "client_id": "cli",
            "deviceType": "25",
            "deviceIdentifier": "e2e-seed",
            "deviceName": "e2e",
        },
    )
    r.raise_for_status()
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def item(
        name: str,
        uri: str,
        username: str,
        password: str,
        *,
        totp_uri: str | None = None,
        fields: dict[str, str] | None = None,
        reprompt: int = 0,
    ) -> None:
        item_key = os.urandom(64)
        uk = account.user_key

        def e(text: str) -> str:
            return encrypt(text.encode(), item_key[:32], item_key[32:])

        body = {
            "type": 1,
            "key": encrypt(item_key, uk[:32], uk[32:]),
            "name": e(name),
            "reprompt": reprompt,
            "login": {
                "username": e(username),
                "password": e(password),
                "totp": e(totp_uri) if totp_uri else None,
                "uris": [{"uri": e(uri), "match": None}],
            },
            "fields": [{"name": e(k), "value": e(v), "type": 0} for k, v in (fields or {}).items()],
        }
        httpx.post(f"{api}/api/ciphers", headers=headers, json=body).raise_for_status()

    item("Plain", sites.url("plain"), "plain-user", GOOD["plain"])
    item("Twee stappen", sites.url("twostep"), "tweestaps", GOOD["twostep"])
    item(
        "Met MFA",
        sites.url("mfa"),
        "mfa-user",
        GOOD["mfa"],
        totp_uri=f"otpauth://totp/Mfa:mfa-user?secret={TOTP_SECRET}&issuer=Mfa",
    )
    item("SPA", sites.url("spa"), "spa-user", GOOD["spa"])
    item("Multi A", sites.url("multi"), "multi-a", "multi-pw-a")
    item("Multi B", sites.url("multi"), "multi-b", GOOD["multi"])
    item("Zonder Enter", sites.url("noenter"), "noenter-user", GOOD["noenter"], fields={"vx:enter": "nee"})
    item("Oud wachtwoord", sites.url("wrong"), "wrong-user", "het-oude-wachtwoord")
    item("Enkel https", sites.url("secure", scheme="https"), "secure-user", GOOD["secure"])
    item("Opnieuw vragen", sites.url("reprompt"), "rp-user", "rp-pw", reprompt=1)
    return account, headers


def decrypt_cipher(c: dict, user_key: bytes) -> dict[str, str]:
    """Een item uit /api/sync zoals een Bitwarden-client het leest (met of zonder itemsleutel)."""
    k = decrypt(c["key"], user_key[:32], user_key[32:]) if c.get("key") else user_key

    def d(v: str | None) -> str:
        return decrypt(v, k[:32], k[32:]).decode() if v else ""

    login = c.get("login") or {}
    return {
        "name": d(c["name"]),
        "username": d(login.get("username")),
        "password": d(login.get("password")),
        "uri": d((login.get("uris") or [{}])[0].get("uri")),
        "history": ",".join(d(h["password"]) for h in c.get("passwordHistory") or []),
    }


# ---------------------------------------------------------------------------- kluis in het popupvenster


def vault_steps(ctx, sites: Sites, api: str, account, headers: dict, open_popup, nav, visit, shot) -> None:
    """De kluis in het popupvenster, zoals de Bitwarden-extensie."""
    step("Kluis: zoeken, item bekijken en het wachtwoord tonen")
    popup = open_popup()
    nav(popup, "Kluis")
    search = popup.get_by_label("Zoeken in de kluis")
    search.fill("multi")
    expect(popup.get_by_text("2 resultaten")).to_be_visible()
    expect(popup.locator(".item-row")).to_have_count(2)
    popup.get_by_role("button", name="Multi B").click()
    expect(popup.get_by_role("heading", name="Item bekijken")).to_be_visible()
    expect(popup.get_by_text("multi-b", exact=True)).to_be_visible()
    assert GOOD["multi"] not in popup.content()
    popup.get_by_role("button", name="Tonen", exact=True).click()
    expect(popup.get_by_text(GOOD["multi"], exact=True)).to_be_visible()
    shot(popup, "09-item")
    popup.get_by_role("button", name="Terug").click()

    step("Verificatiecode van het item, live in het venster")
    search.fill("mfa")
    popup.get_by_role("button", name="Met MFA").click()
    expect(popup.locator(".mono.big")).to_have_text(re.compile(r"^\d{3} \d{3}$"), timeout=5000)
    popup.get_by_role("button", name="Terug").click()

    step("Item met 'master password opnieuw vragen': eerst het master password (fout, dan juist)")
    search.fill("opnieuw")
    popup.get_by_role("button", name="Opnieuw vragen").click()
    dialog = popup.get_by_role("dialog")
    expect(dialog).to_be_visible()
    dialog.get_by_label("Master password").fill("fout")
    dialog.get_by_role("button", name="Bevestigen").click()
    expect(dialog.get_by_role("alert")).to_have_text("Master password klopt niet")
    dialog.get_by_label("Master password").fill(MASTER)
    dialog.get_by_role("button", name="Bevestigen").click()
    expect(popup.get_by_text("rp-user", exact=True)).to_be_visible()
    popup.get_by_role("button", name="Terug").click()
    search.fill("")
    popup.close()

    step("Tab: login toevoegen voor de open site; daarna vult de extensie die zelf in")
    site = visit(sites.url("created"))
    expect(site.locator("input[name=password]")).to_be_visible()
    popup = open_popup()
    nav(popup, "Tab")
    expect(popup.get_by_text(f"Logins voor created.localhost:{sites.port}")).to_be_visible(timeout=15000)
    popup.get_by_role("button", name="Login toevoegen voor deze site").click()
    expect(popup.get_by_role("heading", name="Nieuw item")).to_be_visible()
    expect(popup.get_by_label("Naam", exact=True)).to_have_value("created.localhost")
    expect(popup.get_by_label("Website 1")).to_have_value(f"http://created.localhost:{sites.port}")
    popup.get_by_label("Gebruikersnaam", exact=True).fill("created-user")
    popup.get_by_label("Wachtwoord", exact=True).fill(GOOD["created"])
    shot(popup, "10-nieuw-item")
    popup.get_by_role("button", name="Opslaan").click()
    expect(popup.get_by_role("heading", name="Item bekijken")).to_be_visible(timeout=15000)
    expect(popup.get_by_text("created-user", exact=True)).to_be_visible()
    # Een nieuw tabblad: het oude kan nog laat invullen (timers in een tabblad op de achtergrond),
    # en dan geldt dezelfde pagina binnen 30 s als "login lukte niet".
    site.close()
    site = visit(sites.url("created"))
    expect(site.locator("#ok")).to_have_text("Ingelogd op created", timeout=15000)
    assert sites.posted("created")[-1] == {"username": "created-user", "password": GOOD["created"]}, (
        sites.posts
    )
    site.close()
    sync = httpx.get(f"{api}/api/sync", headers=headers).json()
    mine = [decrypt_cipher(c, account.user_key) for c in sync["ciphers"]]
    created = [c for c in mine if c["name"] == "created.localhost"]
    assert created == [
        {
            "name": "created.localhost",
            "username": "created-user",
            "password": GOOD["created"],
            "uri": f"http://created.localhost:{sites.port}",
            "history": "",
        }
    ], created

    step("Bewerken: nieuw wachtwoord, het oude gaat naar de wachtwoordgeschiedenis")
    popup.get_by_role("button", name="Bewerken").click()
    expect(popup.get_by_role("heading", name="Item bewerken")).to_be_visible()
    popup.get_by_label("Wachtwoord", exact=True).fill("created-pw-2")
    popup.get_by_role("button", name="Opslaan").click()
    expect(popup.get_by_text("Wachtwoordgeschiedenis (1)")).to_be_visible(timeout=15000)
    sync = httpx.get(f"{api}/api/sync", headers=headers).json()
    mine = [decrypt_cipher(c, account.user_key) for c in sync["ciphers"]]
    created = [c for c in mine if c["name"] == "created.localhost"]
    assert created[0]["password"] == "created-pw-2" and created[0]["history"] == GOOD["created"], created

    step("Bijlage: versleuteld uploaden, downloaden en verwijderen")
    popup.get_by_role("button", name="Bewerken").click()
    popup.get_by_role("button", name="Bijlagen (0)").click()
    expect(popup.get_by_role("heading", name="Bijlagen")).to_be_visible()
    content = b"interface lan\n  address 192.168.10.1/24\n" * 50
    upload = {"name": "router.conf", "mimeType": "text/plain", "buffer": content}
    popup.get_by_label("Bestand kiezen").set_input_files(upload)
    popup.get_by_role("button", name="Uploaden").click()
    expect(popup.get_by_text("router.conf", exact=True)).to_be_visible(timeout=15000)
    popup.get_by_role("button", name="Terug").click()  # bewerken
    popup.get_by_role("button", name="Terug").click()  # item
    expect(popup.get_by_role("heading", name="Item bekijken")).to_be_visible()
    with popup.expect_download() as dl:
        popup.get_by_role("button", name="Downloaden").click()
    assert dl.value.suggested_filename == "router.conf"
    assert Path(dl.value.path()).read_bytes() == content
    sync = httpx.get(f"{api}/api/sync", headers=headers).json()
    raw = next(
        c for c in sync["ciphers"] if decrypt_cipher(c, account.user_key)["name"] == "created.localhost"
    )
    assert len(raw["attachments"]) == 1 and "router.conf" not in json.dumps(raw), raw
    popup.get_by_role("button", name="Bewerken").click()
    popup.get_by_role("button", name="Bijlagen (1)").click()
    popup.get_by_role("button", name="Bijlage verwijderen").click()
    popup.get_by_role("dialog").get_by_role("button", name="Verwijderen").click()
    expect(popup.get_by_text("Nog geen bijlagen.")).to_be_visible(timeout=15000)
    popup.get_by_role("button", name="Terug").click()
    popup.get_by_role("button", name="Terug").click()

    step("Mappen: nieuwe map in Instellingen, item erin, filter in Kluis")
    nav(popup, "Instellingen")
    popup.get_by_role("button", name="Mappen").click()
    popup.get_by_role("button", name="Nieuwe map").click()
    dialog = popup.get_by_role("dialog")
    dialog.get_by_label("Naam").fill("Werk")
    dialog.get_by_role("button", name="Opslaan").click()
    expect(popup.get_by_text("Werk", exact=True)).to_be_visible(timeout=15000)
    nav(popup, "Kluis")
    search = popup.get_by_label("Zoeken in de kluis")
    search.fill("created")
    popup.get_by_role("button", name="created.localhost").click()
    popup.get_by_role("button", name="Bewerken").click()
    popup.get_by_label("Map", exact=True).select_option(label="Werk")
    popup.get_by_role("button", name="Opslaan").click()
    expect(popup.get_by_text("Login · Mijn kluis · Werk")).to_be_visible(timeout=15000)
    popup.get_by_role("button", name="Terug").click()
    search.fill("")
    popup.get_by_label("Map", exact=True).select_option(label="Werk")
    expect(popup.get_by_text("1 resultaat")).to_be_visible()
    popup.get_by_label("Map", exact=True).select_option(label="Alle mappen")

    step("Prullenbak: verwijderen, terugvinden en terugzetten")
    search.fill("created")
    popup.get_by_role("button", name="created.localhost").click()
    popup.get_by_role("button", name="Verwijderen", exact=True).click()
    popup.get_by_role("dialog").get_by_role("button", name="Verwijderen").click()
    expect(popup.get_by_text("Geen items gevonden.")).to_be_visible(timeout=15000)
    popup.get_by_role("button", name="Prullenbak").click()
    popup.get_by_role("button", name="created.localhost").click()
    expect(popup.get_by_text("In de prullenbak sinds")).to_be_visible()
    popup.get_by_role("button", name="Terugzetten").click()
    expect(popup.get_by_role("button", name="Bewerken")).to_be_visible(timeout=15000)
    popup.get_by_role("button", name="Terug").click()
    popup.get_by_role("button", name="Prullenbak").click()
    search.fill("")
    expect(popup.get_by_text("11 items ·")).to_be_visible()

    step("Generator: wachtwoord, wachtzin en de geschiedenis")
    nav(popup, "Generator")
    out = popup.get_by_test_id("generated")
    expect(out).to_have_text(re.compile(r"^\S{20}$"))
    popup.get_by_role("button", name="Kopiëren").click()
    expect(popup.get_by_role("status")).to_have_text("Wachtwoord gekopieerd")
    popup.get_by_role("tab", name="Wachtzin").click()
    expect(out).to_have_text(re.compile(r"^\S+(-\S+){4}$"))
    shot(popup, "11-generator")
    popup.get_by_role("button", name="Geschiedenis").click()
    expect(popup.get_by_role("heading", name="Geschiedenis van de generator")).to_be_visible()
    expect(popup.locator(".line")).to_have_count(1)
    popup.get_by_role("button", name="Terug").click()

    step("Vergrendelen en weer ontgrendelen met het master password")
    nav(popup, "Kluis")
    popup.get_by_role("button", name="Vergrendelen").click()
    expect(popup.get_by_text("Kluis vergrendeld.")).to_be_visible()
    popup.get_by_label("Master password").fill(MASTER)
    popup.get_by_role("button", name="Ontgrendelen", exact=True).click()
    expect(popup.get_by_role("navigation")).to_be_visible(timeout=60000)

    step("Taal: English in Instellingen, elk scherm in het Engels; Automatisch volgt de browser")
    nav(popup, "Instellingen")
    popup.get_by_label("Taal").select_option("en")
    expect(popup.get_by_role("navigation").get_by_role("button", name="Settings", exact=True)).to_be_visible()
    assert popup.evaluate("document.documentElement.lang") == "en"
    nav(popup, "Vault")
    expect(popup.get_by_text("11 items ·")).to_be_visible()
    popup.get_by_label("Search the vault").fill("plain")
    popup.get_by_role("button", name="Plain").click()
    expect(popup.get_by_role("heading", name="View item")).to_be_visible()
    expect(popup.get_by_text("Username", exact=True)).to_be_visible()
    popup.get_by_role("button", name="Edit").click()
    expect(popup.get_by_role("heading", name="Edit item")).to_be_visible()
    popup.get_by_role("button", name="Cancel").click()
    popup.get_by_role("button", name="Back").click()
    popup.get_by_label("Search the vault").fill("")
    nav(popup, "Generator")
    popup.get_by_role("tab", name="Username").click()
    nav(popup, "Tab")
    expect(popup.get_by_text("Logins for this page")).to_be_visible()
    nav(popup, "Settings")
    shot(popup, "12-english")
    popup.get_by_label("Language").select_option("auto")
    dutch = popup.get_by_role("navigation").get_by_role("button", name="Instellingen", exact=True)
    expect(dutch).to_be_visible()
    popup.close()


# ---------------------------------------------------------------------------- test


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    def shot(page: Page, name: str) -> None:
        if shots:
            page.screenshot(path=str(shots / f"{name}.png"), animations="disabled")

    fake = FakeOIDCProvider()
    fake.start()
    sites = Sites()
    sites.start()
    port = free_port()
    api = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "e2e-secret-key-e2e-secret-key-0123456789",
        "VAULTX_PUBLIC_URL": api,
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
    backend = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=BACKEND,
        env=env,
    )
    try:
        wait_http(f"{api}/health", "backend")
        step("Kluis met testitems (Python-client, itemsleutels zoals de nieuwste Bitwarden-clients)")
        account, headers = seed_vault(api, fake, sites)

        with sync_playwright() as pw, tempfile.TemporaryDirectory() as profile:
            ctx = pw.chromium.launch_persistent_context(
                profile,
                channel="chromium",
                headless=True,
                locale="nl-BE",
                viewport={"width": 1100, "height": 760},
                args=[
                    f"--disable-extensions-except={EXTENSION}",
                    f"--load-extension={EXTENSION}",
                    "--lang=nl-BE",
                ],
            )
            worker = extension_worker(ctx)
            ext_id = worker.url.split("/")[2]
            errors: list[str] = []

            def console(m) -> None:
                # Een tekst zonder Engelse vertaling (lib/i18n.js) is een fout.
                if "i18n" in m.text:
                    errors.append(m.text)

            def open_popup(height: int = 600) -> Page:
                p = ctx.new_page()
                p.set_viewport_size({"width": 380, "height": height})
                p.on("pageerror", lambda e: errors.append(str(e)))
                p.on("console", console)
                p.goto(f"chrome-extension://{ext_id}/popup.html")
                return p

            def nav(p: Page, name: str) -> None:
                p.get_by_role("navigation").get_by_role("button", name=name, exact=True).click()

            step("Extensie instellen: adres, e-mail en master password (Bitwarden-API, client_id browser)")
            popup = open_popup(520)
            popup.get_by_label("Adres van VaultX").fill(api)
            popup.get_by_label("E-mail").fill(EMAIL)
            popup.get_by_label("Master password").fill(MASTER)
            shot(popup, "01-instellen")
            popup.get_by_role("button", name="Aanmelden").click()
            expect(popup.get_by_role("navigation")).to_be_visible(timeout=60000)
            assert popup.evaluate("document.documentElement.lang") == "nl"  # taal van de browser
            nav(popup, "Kluis")
            expect(popup.get_by_text("10 items ·")).to_be_visible()
            shot(popup, "02-ontgrendeld")
            popup.close()

            def visit(url: str) -> Page:
                p = ctx.new_page()
                p.on("pageerror", lambda e: errors.append(str(e)))
                p.goto(url)
                return p

            step("Gewone login: invullen en Enter")
            p = visit(sites.url("plain"))
            expect(p.locator("#ok")).to_have_text("Ingelogd op plain", timeout=15000)
            assert sites.posted("plain") == [{"username": "plain-user", "password": GOOD["plain"]}], (
                sites.posts
            )
            shot(p, "03-gewone-login-binnen")
            p.close()

            step("Login in twee stappen: eerst de gebruikersnaam, dan het wachtwoord")
            p = visit(sites.url("twostep"))
            expect(p.locator("#ok")).to_have_text("Ingelogd op twostep", timeout=15000)
            assert [f.get("uid") or f.get("password") for f in sites.posted("twostep")] == [
                "tweestaps",
                GOOD["twostep"],
            ]
            p.close()

            step("Wachtwoord en daarna de TOTP-code uit het item")
            p = visit(sites.url("mfa"))
            expect(p.locator("#ok")).to_have_text("Ingelogd op mfa", timeout=20000)
            codes = [f["otp"] for f in sites.posted("mfa") if "otp" in f]
            assert len(codes) == 1 and len(codes[0]) == 6, sites.posted("mfa")
            p.close()

            step("App zonder formulier die enkel op input-events en Enter let (zoals React)")
            p = visit(sites.url("spa"))
            expect(p.locator("#ok")).to_have_text("Ingelogd in de app", timeout=15000)
            p.close()

            step("Meerdere passende items: keuzemenu, pas na een klik invullen")
            p = visit(sites.url("multi"))
            menu = p.locator("vaultx-invuller")
            expect(menu).to_have_count(1, timeout=15000)
            p.wait_for_timeout(500)
            shot(p, "04-keuzemenu")
            assert not sites.posted("multi")
            assert p.locator("input[name=password]").input_value() == ""
            # Het menu zit in een gesloten shadow root (de pagina kan het niet lezen): met het toetsenbord.
            p.locator("input[name=password]").focus()
            p.keyboard.press("ArrowDown")
            p.keyboard.press("ArrowDown")
            p.keyboard.press("Enter")
            expect(p.locator("#ok")).to_have_text("Ingelogd op multi", timeout=15000)
            assert sites.posted("multi") == [{"username": "multi-b", "password": GOOD["multi"]}]
            p.close()

            step("Tweede bezoek: het gekozen item is de standaard voor de site en vult zichzelf in")
            p = visit(sites.url("multi"))
            expect(p.locator("#ok")).to_have_text("Ingelogd op multi", timeout=15000)
            assert sites.posted("multi")[-1] == {"username": "multi-b", "password": GOOD["multi"]}
            expect(p.locator("vaultx-invuller")).to_have_count(0)
            p.close()

            step("Instelling 'zelf op Enter drukken' uit: ingevuld, niet verstuurd; daarna weer aan")
            popup = open_popup()
            nav(popup, "Instellingen")
            enter = popup.get_by_label("Daarna zelf op Enter drukken")
            expect(enter).to_be_checked(timeout=15000)
            expect(popup.get_by_label("Automatisch invullen als het adres past")).to_be_checked()
            enter.uncheck()
            popup.wait_for_timeout(300)
            shot(popup, "04b-instellingen")
            before = len(sites.posted("plain"))
            p = visit(sites.url("plain"))
            expect(p.locator("input[name=password]")).to_have_value(GOOD["plain"], timeout=15000)
            p.wait_for_timeout(2000)
            assert len(sites.posted("plain")) == before, sites.posted("plain")
            p.close()
            popup.reload()
            nav(popup, "Instellingen")
            popup.get_by_label("Daarna zelf op Enter drukken").check()
            popup.wait_for_timeout(300)
            popup.close()

            step("vx:enter = nee: ingevuld, niet verstuurd")
            p = visit(sites.url("noenter"))
            expect(p.locator("input[name=password]")).to_have_value(GOOD["noenter"], timeout=15000)
            expect(p.locator("input[name=username]")).to_have_value("noenter-user")
            p.wait_for_timeout(2000)
            assert not sites.posted("noenter")
            p.close()

            step("Niet invullen: nagemaakt domein, vreemd iframe, http bij een https-item, opnieuw vragen")
            for site, url in (
                ("p1ain", sites.url("p1ain")),
                ("secure", sites.url("secure")),
                ("reprompt", sites.url("reprompt")),
            ):
                p = visit(url)
                p.wait_for_timeout(2500)
                assert p.locator("input[name=password]").input_value() == "", site
                assert p.locator("input[name=username]").input_value() == "", site
                assert not sites.posted(site), (site, sites.posts)
                if site == "p1ain":
                    shot(p, "05-nagemaakt-domein")
                p.close()
            p = visit(sites.url("evil"))
            frame = p.frame_locator("#frame")
            expect(frame.locator("input[name=password]")).to_be_visible()
            p.wait_for_timeout(2500)
            assert frame.locator("input[name=password]").input_value() == ""
            assert not sites.posted("plain")[1:], sites.posts  # enkel de eerste, gewone login
            shot(p, "06-vreemd-iframe")
            p.close()

            step("Fout wachtwoord: één poging en een melding (meldingen staan standaard uit)")
            assert worker.evaluate("settings().then((s) => s.notices)") is False
            worker.evaluate(
                "(async () => { await local.set('settings', { ...(await settings()), notices: true }); })()"
            )
            p = visit(sites.url("wrong"))
            expect(p.locator("#error")).to_be_visible(timeout=15000)
            banner = p.locator("vaultx-invuller")
            expect(banner).to_have_count(1, timeout=15000)
            expect(banner).to_have_attribute(
                "aria-label", "VaultX: inloggen lukte niet. Wachtwoord klopt niet meer?"
            )
            p.wait_for_timeout(3000)
            assert len(sites.posted("wrong")) == 1, sites.posted("wrong")
            shot(p, "07-fout-wachtwoord")
            p.close()

            step("Inzicht: de extensie meldde wat ze invulde (id en host), Mijn kluis toont het")
            worker.evaluate("flushFills()")
            web = httpx.Client(base_url=api, trust_env=False, timeout=60, headers={"X-VaultX-CSRF": "1"})
            login(web, fake, "jonas", EMAIL, ["vaultx-admins"])
            d = web.get("/api/v1/vault/fill-insights").json()
            hosts = {i["host"].split(".")[0] for i in d["items"]}
            assert {"plain", "twostep", "mfa", "spa", "multi", "noenter", "wrong"} <= hosts, d
            assert not hosts & {"evil", "p1ain", "secure", "reprompt"}, d
            assert (
                d["failures"] == 1
                and d["items"][0]["host"].startswith("wrong.")
                and d["items"][0]["failures"] == 1
            ), d
            inv = web.get("/api/v1/stats").json()["invuller"]
            assert inv["fills_last_24h"] == d["fills"] and inv["failed_logins_last_24h"] == 1, inv
            assert "Plain" not in str(d) and GOOD["plain"] not in str(d)

            step("Versie per apparaat: VaultX kent de Invuller en zijn versie (geen Bitwarden-melding)")
            version = json.loads((EXTENSION / "manifest.json").read_text())["version"]
            devices = web.get("/api/v1/me/vault").json()["devices"]
            mine = [d for d in devices if d["client_name"] == "vaultx-invuller"]
            assert mine and mine[0]["client_version"] == version and not mine[0]["outdated"], devices

            step("Browserextensies: de VaultX-pagina ziet de extensie (enkel op het eigen adres)")
            ping = """() => new Promise((res) => {
                window.addEventListener('message', (e) => { if (e.data?.type === 'vaultx-invuller-pong') res(e.data); });
                const t = setInterval(() => window.postMessage({ type: 'vaultx-invuller-ping' }, location.origin), 200);
                setTimeout(() => { clearInterval(t); res(null); }, 4000);
            })"""
            p = ctx.new_page()
            p.goto(f"{api}/health")
            pong = p.evaluate(ping)
            assert pong and pong["version"] == version and pong["browser"] == "chromium", pong
            p.goto(sites.url("plain", "/geen-formulier"))  # andere site: geen antwoord
            assert p.evaluate(ping) is None
            p.close()

            step("VaultX-profiel: bladwijzers versleuteld naar VaultX, weg, en een versie terugzetten")
            worker.evaluate(
                "(async () => { await local.set('settings', { ...((await local.get('settings')) || {}), profileSync: true }); })()"
            )
            worker.evaluate(
                """(async () => {
                    const bar = VXProfile.pickRoots(await ext.bookmarks.getTree()).balk;
                    const f = await ext.bookmarks.create({ parentId: bar.id, title: 'VaultX e2e' });
                    await ext.bookmarks.create({ parentId: f.id, title: 'Grafana', url: 'https://grafana.example.com/' });
                })()"""
            )
            st = worker.evaluate("profileSync()")
            assert st["revision"]["bladwijzers"] == 1 and st["bookmarks"] == 1 and not st["error"], st
            raw = worker.evaluate("api('GET', '/api/vaultx/profile')")
            blob = {x["section"]: x for x in raw["sections"]}
            assert blob["bladwijzers"]["data"].startswith("2.") and "Grafana" not in json.dumps(raw), raw
            assert "instellingen" in blob, raw
            worker.evaluate(
                """(async () => {
                    const bar = VXProfile.pickRoots(await ext.bookmarks.getTree()).balk;
                    for (const c of await ext.bookmarks.getChildren(bar.id)) await ext.bookmarks.removeTree(c.id);
                })()"""
            )
            st = worker.evaluate("profileSync()")
            assert st["revision"]["bladwijzers"] == 2 and st["bookmarks"] == 0, st
            st = worker.evaluate("profileRestore('bladwijzers', 1)")
            assert st["revision"]["bladwijzers"] == 3 and st["bookmarks"] == 1, st
            tree = worker.evaluate("ext.bookmarks.getTree().then((t) => VXProfile.readTree(t))")
            assert tree["balk"] == [
                {"t": "VaultX e2e", "c": [{"t": "Grafana", "u": "https://grafana.example.com/"}]}
            ], tree
            popup = open_popup(640)
            nav(popup, "Instellingen")
            expect(popup.get_by_text("1 bladwijzer ·")).to_be_visible(timeout=15000)
            shot(popup, "08-vaultx-profiel")
            popup.close()

            vault_steps(ctx, sites, api, account, headers, open_popup, nav, visit, shot)

            assert not errors, errors
            ctx.close()
        step("OK: VaultX Invuller vult in en verstuurt waar het mag, en nergens anders")
    finally:
        backend.terminate()
        try:
            backend.wait(timeout=10)
        except subprocess.TimeoutExpired:
            backend.kill()
        time.sleep(0.1)


if __name__ == "__main__":
    main()
