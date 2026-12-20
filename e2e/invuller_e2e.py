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
- equivalente domeinen (plugin domeinen): tweeling.localhost in een groep met plain.localhost vult
  de login van plain in; neef.localhost, net als plain onder "localhost" uit een groep, niet;
- fout wachtwoord: precies één poging en de melding "wachtwoord klopt niet meer?";
- de kluis in het popupvenster (zoals de Bitwarden-extensie): zoeken, item bekijken, master
  password opnieuw vragen, login toevoegen voor de open site (en die daarna invullen), bewerken
  met wachtwoordgeschiedenis, bijlage, map, prullenbak, generator, vergrendelen en Engels;
- "Alles kopiëren" (0.9.6): gebruikersnaam, wachtwoord en verificatiecode na elkaar plakken in een
  gewone pagina (elke plak zet het volgende klaar), daarna een leeg klembord;
- een nieuwere versie op VaultX (0.9.7): "↑" op het icoon en een balk bovenaan het venster met
  een link naar Browserextensies, weg zodra de extensie de nieuwste is;
- en verder zoals de Bitwarden-extensie: een zelf getypte login opslaan (badge "+", kaart op Tab,
  en na de login de vraag "Opslaan in VaultX?" in de pagina: Opslaan, Niet nu, Nooit voor deze
  site; geen vraag na een mislukte login; ook in een app zonder nieuwe pagina) en daarna invullen,
  een gewijzigd wachtwoord bijwerken (op Tab en in de pagina), het aantal logins op het icoon, een
  kaart en een identiteit invullen (niet in een vreemd iframe), sneltoets en contextmenu, Send
  (de link opent de tekst, VaultX ziet ze niet), pincode en exporteren (JSON en met wachtwoord);
- passkeys (plugin passkeys): een site vraagt navigator.credentials.get, VaultX Invuller toont een
  venster en ondertekent met de passkey uit de kluis (de site controleert de handtekening), met
  master password voor een item dat het vraagt en een teller die stijgt; Annuleren, afbreken door
  de site, en "Andere sleutel" of een site zonder passkey in de kluis: de browser zelf (een
  virtuele authenticator via CDP).

    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/invuller_e2e.py [map-voor-screenshots]
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))
sys.path.insert(0, str(ROOT / "backend"))

from bitwarden_e2e import login  # noqa: E402
from notes_e2e import BACKEND, DB, free_port, step, wait_http  # noqa: E402

from app.services import totp  # noqa: E402
from tests.bw_crypto import decrypt, encrypt, new_enrollment, stretch  # noqa: E402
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
    "newsite": "newsite-pw",
    "change": "change-new",
    "wissel": "wissel-nieuw",
    "nooit": "nooit-pw",
    "later": "later-pw",
    "spanieuw": "spanieuw-pw",
    "tweeling": "plain-pw",  # equivalent domein van plain: dezelfde login
    "zwak": "welkom",  # grote update 18/12: melding over een zwak wachtwoord na het invullen
}

# Afrekenen met een kaart- en een adresformulier; het iframe van een andere site blijft leeg.
CHECKOUT = """<form id=pay>
<label>Naam op de kaart<input name=ccname autocomplete=cc-name></label>
<label>Kaartnummer<input name=cardnumber autocomplete=cc-number></label>
<label>Vervaldatum (MM/JJ)<input name=exp maxlength=5></label>
<label>CVC<input name=cvc maxlength=4></label>
</form>
<form id=adres>
<label>Voornaam<input name=voornaam></label>
<label>Achternaam<input name=achternaam></label>
<label>E-mail<input type=email name=email></label>
<label>Straat en nummer<input name=straat></label>
<label>Postcode<input name=postcode></label>
<label>Gemeente<input name=gemeente></label>
<label>Land<select name=land><option value="">Kies</option><option value=NL>Nederland</option>
<option value=BE>België</option></select></label>
</form>
<iframe id=betaal src="{frame}" width=500 height=200></iframe>"""
PAYFRAME = """<label>Kaartnummer<input name=cardnumber autocomplete=cc-number></label>
<label>CVC<input name=cvc></label>"""


# ---------------------------------------------------------------------------- testsites

PAGE = """<!doctype html><html><head><meta charset=utf-8><title>{title}</title>
<style>body{{font:15px system-ui;margin:3em}}input{{display:block;margin:.4em 0 1em;padding:.4em}}</style>
</head><body><h1>{title}</h1>{body}</body></html>"""


class Sites:
    """Eén HTTP-server; de host (plain.localhost, twostep.localhost …) bepaalt de site."""

    def __init__(self) -> None:
        self.port = free_port()
        self.posts: list[tuple[str, str, dict[str, str]]] = []  # (site, pad, formulier)
        # Passkeys: laatste challenge per site, publieke sleutels per credential-id (base64url) en
        # wat de sites nakeken.
        self.challenges: dict[str, str] = {}
        self.passkeys: dict[str, dict] = {}
        self.assertions: list[dict] = []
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

            def json_reply(self, status: int, data: dict) -> None:
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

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
                if site in SPA_SITES and path == "/":
                    return self.page("SPA", SPA)
                if site == "checkout" and path == "/":
                    return self.page("Afrekenen", CHECKOUT.format(frame=sites.url("payframe")))
                if site == "payframe" and path == "/":
                    return self.page("Betalen", PAYFRAME)
                if site == "plakken" and path == "/":
                    # Gewone velden, geen login: hier vult de extensie niets in ("Alles kopiëren").
                    return self.page(
                        "Plakken",
                        "<label>Veld 1<input id=v1></label><label>Veld 2<input id=v2></label>"
                        "<label>Veld 3<textarea id=v3></textarea></label>",
                    )
                if site in PASSKEY_SITES and path == "/":
                    return self.page(f"Passkey op {site}", PASSKEY_PAGE)
                if site == "pkmaak" and path == "/":
                    return self.page("Passkey maken", PASSKEY_CREATE_PAGE)
                if site == "regels" and path == "/":
                    return self.page(
                        "Registreren",
                        """<form method=post action=/signup><label>Nieuw wachtwoord<input name=password
                        type=password autocomplete=new-password maxlength=12
                        passwordrules="required: upper; required: digit; allowed: lower; max-consecutive: 2"></label>
                        <button type=submit>Registreren</button></form>""",
                    )
                if site in PASSKEY_SITES and path == "/options":
                    challenge = b64u(os.urandom(32))
                    sites.challenges[site] = challenge
                    allow = [k for k, v in sites.passkeys.items() if v["rp"] == site and v["via"] == "kluis"]
                    q = parse_qs(urlparse(self.path).query)
                    return self.json_reply(
                        200,
                        {"challenge": challenge, "rpId": f"{site}.localhost", "allow": allow if "allow" in q else []},
                    )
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
                if site in PASSKEY_SITES and path == "/verify":
                    ok, data = verify_assertion(sites, site, form)
                    return self.json_reply(200 if ok else 400, data)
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
                if site in SPA_SITES and path == "/api/login":
                    ok = form.get("user") == f"{site}-user" and form.get("pass") == GOOD[site]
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
# spa heeft een item in de kluis, spanieuw niet (opslaan zonder nieuwe pagina).
SPA_SITES = {"spa", "spanieuw"}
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


# Sites die met een passkey aanmelden (WebAuthn, navigator.credentials.get). ?abort=ms breekt de vraag
# af (AbortController), ?allow=1 geeft de lijst met passkeys van de site mee (anders: vindbaar).
PASSKEY_SITES = {"passkey", "pkprompt", "nopasskey"}
PASSKEY_PAGE = r"""<button id=go type=button>Aanmelden met een passkey</button><p id=out></p><script>
const b64d = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((s.length + 3) % 4)),
  (c) => c.charCodeAt(0));
const b64e = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_')
  .replace(/=+$/, '');
document.getElementById('go').addEventListener('click', async () => {
  const out = document.getElementById('out');
  const q = new URLSearchParams(location.search);
  const o = await (await fetch('/options' + location.search)).json();
  const ctl = new AbortController();
  if (q.get('abort')) setTimeout(() => ctl.abort(), Number(q.get('abort')));
  try {
    const cred = await navigator.credentials.get({ signal: ctl.signal, publicKey: {
      challenge: b64d(o.challenge), rpId: o.rpId, userVerification: 'preferred', timeout: 60000,
      allowCredentials: o.allow.map((id) => ({ type: 'public-key', id: b64d(id) })) } });
    const r = cred.response;
    const body = { id: cred.id, rawId: b64e(cred.rawId), type: cred.type, attachment: cred.authenticatorAttachment,
      instance: cred instanceof PublicKeyCredential && r instanceof AuthenticatorAssertionResponse,
      extensions: cred.getClientExtensionResults(), json: cred.toJSON(),
      response: { clientDataJSON: b64e(r.clientDataJSON), authenticatorData: b64e(r.authenticatorData),
        signature: b64e(r.signature), userHandle: r.userHandle ? b64e(r.userHandle) : null } };
    const res = await fetch('/verify', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body) });
    const d = await res.json();
    out.innerHTML = res.ok ? `<span id=ok>Aangemeld als ${d.user} via ${d.via}</span>` : `<span id=error>${d.error}</span>`;
  } catch (e) {
    out.innerHTML = `<span id=error>${e.name}</span>`;
  }
});
</script>"""

# Grote update 18/12, punt 1: een site maakt een passkey (navigator.credentials.create) en meldt zich er
# daarna mee aan; de site kijkt de handtekening na met de publieke sleutel uit het antwoord.
PASSKEY_CREATE_PAGE = r"""<button id=make type=button>Passkey maken</button>
<button id=again type=button>Nog eens maken</button>
<button id=use type=button>Aanmelden met de nieuwe passkey</button><p id=out></p><script>
const b64e = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_')
  .replace(/=+$/, '');
let made = null;
const out = (html) => { document.getElementById('out').innerHTML = html; };
async function make(exclude) {
  try {
    const cred = await navigator.credentials.create({ publicKey: {
      challenge: crypto.getRandomValues(new Uint8Array(32)),
      rp: { name: 'Passkey-maak-site' },
      user: { id: new TextEncoder().encode('pk-new-42'), name: 'pk-nieuw', displayName: 'PK Nieuw' },
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
      authenticatorSelection: { residentKey: 'required', userVerification: 'preferred' },
      excludeCredentials: exclude ? [{ type: 'public-key', id: made.rawId }] : [],
      timeout: 60000 } });
    const r = cred.response;
    const ok = cred instanceof PublicKeyCredential && r instanceof AuthenticatorAttestationResponse
      && r.getPublicKeyAlgorithm() === -7 && r.attestationObject.byteLength > 100;
    made = { rawId: cred.rawId, key: r.getPublicKey(), json: cred.toJSON() };
    out(ok ? `<span id=created>Passkey gemaakt: ${cred.id.length}</span>` : '<span id=error>vreemd antwoord</span>');
  } catch (e) {
    out(`<span id=error>${e.name}</span>`);
  }
}
document.getElementById('make').addEventListener('click', () => make(false));
document.getElementById('again').addEventListener('click', () => make(true));
document.getElementById('use').addEventListener('click', async () => {
  try {
    const challenge = crypto.getRandomValues(new Uint8Array(32));
    const cred = await navigator.credentials.get({ publicKey: { challenge, userVerification: 'preferred',
      allowCredentials: [{ type: 'public-key', id: made.rawId }], timeout: 60000 } });
    const r = cred.response;
    const key = await crypto.subtle.importKey('spki', made.key, { name: 'ECDSA', namedCurve: 'P-256' }, false, ['verify']);
    // DER naar r|s (64 bytes) voor WebCrypto.
    const der = new Uint8Array(r.signature);
    const int = (o) => { const len = der[o + 1]; let v = der.slice(o + 2, o + 2 + len); while (v.length > 32) v = v.slice(1);
      const p = new Uint8Array(32); p.set(v, 32 - v.length); return [p, o + 2 + len]; };
    const [rr, next] = int(2); const [ss] = int(next);
    const sig = new Uint8Array(64); sig.set(rr); sig.set(ss, 32);
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', r.clientDataJSON));
    const data = new Uint8Array(r.authenticatorData.byteLength + 32);
    data.set(new Uint8Array(r.authenticatorData)); data.set(hash, r.authenticatorData.byteLength);
    const ok = await crypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, key, sig, data);
    const client = JSON.parse(new TextDecoder().decode(r.clientDataJSON));
    out(ok && client.challenge === b64e(challenge) ? '<span id=ok>Aangemeld met de nieuwe passkey</span>'
      : '<span id=error>handtekening klopt niet</span>');
  } catch (e) {
    out(`<span id=error>${e.name}</span>`);
  }
});
</script>"""


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def b64u_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_assertion(sites: Sites, site: str, body: dict) -> tuple[bool, dict]:
    """Wat een site met passkeys nakijkt: challenge, origin, rpId, aanwezigheid en de handtekening."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        resp = body["response"]
        client_raw = b64u_decode(resp["clientDataJSON"])
        client = json.loads(client_raw)
        auth = b64u_decode(resp["authenticatorData"])
        key = sites.passkeys.get(body["id"])
        if key is None or body["rawId"] != body["id"]:
            return False, {"error": "onbekende passkey"}
        expected = {
            "type": "webauthn.get",
            "challenge": sites.challenges.get(site),
            "origin": sites.url(site).rstrip("/"),
        }
        if any(client.get(k) != v for k, v in expected.items()) or client.get("crossOrigin", False):
            return False, {"error": f"clientData klopt niet: {client}"}
        # De browser mag er meer in zetten; VaultX Invuller precies deze vier, zoals de browser.
        if key["via"] == "kluis" and list(client) != ["type", "challenge", "origin", "crossOrigin"]:
            return False, {"error": f"clientData klopt niet: {client}"}
        if auth[:32] != hashlib.sha256(f"{site}.localhost".encode()).digest() or not auth[32] & 0x01:
            return False, {"error": "authenticatorData klopt niet"}
        key["public"].verify(
            b64u_decode(resp["signature"]),
            auth + hashlib.sha256(client_raw).digest(),
            ec.ECDSA(hashes.SHA256()),
        )
        if resp.get("userHandle") and b64u_decode(resp["userHandle"]) != key["handle"]:
            return False, {"error": "userHandle klopt niet"}
    except InvalidSignature:
        return False, {"error": "handtekening klopt niet"}
    except (KeyError, ValueError, TypeError) as exc:
        return False, {"error": f"onleesbaar: {exc}"}
    sites.challenges.pop(site, None)  # een challenge geldt één keer
    sites.assertions.append(
        {
            "site": site,
            "via": key["via"],
            "counter": int.from_bytes(auth[33:37], "big"),
            "flags": auth[32],
            "instance": body.get("instance"),
            "attachment": body.get("attachment"),
            "json": body.get("json"),
            "extensions": body.get("extensions"),
        }
    )
    return True, {"user": key["user"], "via": key["via"]}


def new_p256() -> tuple[object, bytes]:
    """Een P-256-sleutel en zijn private key als PKCS#8 (DER), zoals Bitwarden ze bewaart."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    priv = ec.generate_private_key(ec.SECP256R1())
    pkcs8 = priv.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return priv, pkcs8


# ---------------------------------------------------------------------------- kluis vullen


def granted_copy(dest: Path) -> Path:
    """Kopie van de extensie waarin de optionele toestemmingen (bladwijzers, sinds 0.9.13) al gegeven
    zijn, zoals na "Bladwijzers ook syncen" in het venster: de vraag van de browser zelf kan
    Playwright niet beantwoorden. De stap "VaultX-profiel zonder toestemming" doet alsof ze ontbreekt."""
    shutil.copytree(EXTENSION, dest)
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    manifest["permissions"] = [*manifest["permissions"], *manifest.pop("optional_permissions", [])]
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return dest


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
    item(
        "Zonder Enter",
        sites.url("noenter"),
        "noenter-user",
        GOOD["noenter"],
        fields={"vx:enter": "nee"},
    )
    item("Oud wachtwoord", sites.url("wrong"), "wrong-user", "het-oude-wachtwoord")
    item(
        "Enkel https",
        sites.url("secure", scheme="https"),
        "secure-user",
        GOOD["secure"],
    )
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
    expect(popup.get_by_role("button", name="Alles kopiëren")).to_be_visible()
    popup.get_by_role("button", name="Terug").click()

    step("Alles kopiëren (0.9.6): gebruikersnaam, wachtwoord en code na elkaar plakken, daarna is het klembord leeg")
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=sites.url("plakken").rstrip("/"))
    row = popup.locator(".item-row", has=popup.get_by_role("button", name="Met MFA"))
    expect(row.get_by_role("button", name="Verificatiecode kopiëren")).to_be_visible()
    row.get_by_role("button", name="Alles kopiëren").click()
    expect(popup.locator("#toast")).to_have_text(
        "Plak 3× na elkaar in de pagina: gebruikersnaam, wachtwoord, verificatiecode"
    )
    page = visit(sites.url("plakken"))
    page.wait_for_load_state("networkidle")  # het content script komt pas rond onload (document_idle)
    toast = page.locator("vaultx-invuller[role=status]")
    for n in (1, 2, 3):
        page.get_by_label(f"Veld {n}").click()
        page.keyboard.press("Control+V")
        if n < 3:
            what = ("wachtwoord", "verificatiecode")[n - 1]
            expect(toast).to_have_attribute("aria-label", f"VaultX: {what} klaar om te plakken ({n + 1}/3)")
            page.wait_for_timeout(400)  # een tweede plak binnen 300 ms telt niet (toets ingedrukt)
    expect(toast).to_have_attribute("aria-label", "VaultX: alles geplakt, klembord leeggemaakt")
    assert page.get_by_label("Veld 1").input_value() == "mfa-user"
    assert page.get_by_label("Veld 2").input_value() == GOOD["mfa"]
    code = page.get_by_label("Veld 3").input_value()
    assert re.fullmatch(r"\d{6}", code) and totp.verify(TOTP_SECRET, code, None) is not None, code
    assert page.evaluate("navigator.clipboard.readText()") == ""
    shot(page, "09b-alles-kopieren")
    page.close()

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
    assert sites.posted("created")[-1] == {
        "username": "created-user",
        "password": GOOD["created"],
    }, sites.posts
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
    content = b"interface lan\n  address 192.168.1.1/24\n" * 50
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


def add_cipher(api: str, headers: dict, account, plain: dict) -> str:
    """Een item via de API, met een eigen itemsleutel (login, kaart of identiteit)."""
    item_key = os.urandom(64)
    uk = account.user_key

    def e(v):
        return encrypt(v.encode(), item_key[:32], item_key[32:]) if isinstance(v, str) and v else None

    body = {
        "type": plain["type"],
        "key": encrypt(item_key, uk[:32], uk[32:]),
        "name": e(plain["name"]),
        "reprompt": 0,
    }
    if "login" in plain:
        lg = plain["login"]
        body["login"] = {
            "username": e(lg.get("username")),
            "password": e(lg.get("password")),
            "totp": None,
            "uris": [{"uri": e(u), "match": None} for u in lg.get("uris", [])],
        }
    for section in ("card", "identity"):
        if section in plain:
            body[section] = {k: e(v) for k, v in plain[section].items()}
    body["fields"] = [{"name": e(k), "value": e(v), "type": 0} for k, v in plain.get("fields", {}).items()]
    r = httpx.post(f"{api}/api/ciphers", headers=headers, json=body)
    r.raise_for_status()
    return r.json()["id"]


def wait_until(fn, what: str, timeout: float = 15) -> None:
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = fn()
        if last:
            return
        time.sleep(0.25)
    raise AssertionError(f"{what}: {last!r}")


def prompt(ctx, page: Page, role: str = "dialog") -> dict | None:
    """De vraag "Opslaan in VaultX?" van de Invuller. Die zit in een gesloten shadow root (de pagina
    kan er niet aan, Playwright ook niet): tekst en knoppen via CDP (DOM.getDocument met pierce)."""
    cdp = ctx.new_cdp_session(page)
    try:
        return _prompt(cdp, role)
    finally:
        cdp.detach()


def _prompt(cdp, role: str = "dialog") -> dict | None:
    doc = cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})

    def attrs(n: dict) -> dict[str, str]:
        a = n.get("attributes") or []
        return dict(zip(a[::2], a[1::2], strict=False))

    def find(n: dict) -> dict | None:
        if n.get("nodeName") == "VAULTX-INVULLER" and attrs(n).get("role") == role:
            return n
        for c in (n.get("children") or []) + (n.get("shadowRoots") or []):
            hit = find(c)
            if hit:
                return hit
        return None

    def text(n: dict) -> str:
        if n.get("nodeType") == 3:
            return n.get("nodeValue") or ""
        if n.get("nodeName") == "STYLE" or "hidden" in attrs(n):
            return ""
        return " ".join(t for t in (text(c) for c in n.get("children") or []) if t.strip())

    host = find(doc["root"])
    if not host:
        return None
    buttons: dict[str, int] = {}

    def collect(n: dict) -> None:
        if n.get("nodeName") == "BUTTON":
            buttons[text(n).strip()] = n["nodeId"]
        for c in n.get("children") or []:
            collect(c)

    for root in host.get("shadowRoots") or []:
        collect(root)
    return {
        "label": attrs(host).get("aria-label"),
        "text": " ".join(text(r) for r in host.get("shadowRoots") or []),
        "buttons": buttons,
    }


def prompt_click(ctx, page: Page, label: str, role: str = "dialog") -> None:
    """Een echte klik (isTrusted) op een knop van de vraag, midden op de knop. Niet in de eerste
    halve seconde: zo'n klik negeert de Invuller (clickjacking, backlog 180)."""
    page.wait_for_timeout(600)
    cdp = ctx.new_cdp_session(page)
    try:
        info = _prompt(cdp, role)
        assert info and label in info["buttons"], info
        quad = cdp.send("DOM.getBoxModel", {"nodeId": info["buttons"][label]})["model"]["content"]
    finally:
        cdp.detach()
    page.bring_to_front()
    page.mouse.click(sum(quad[0::2]) / 4, sum(quad[1::2]) / 4)


def prompt_text(ctx, page: Page) -> str:
    return (prompt(ctx, page) or {}).get("text", "")


def send_key(seed: bytes) -> bytes:
    """De Send-sleutel uit de 16 bytes in de link (HKDF-SHA256, zoals de Bitwarden-clients)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=64, salt=b"bitwarden-send", info=b"send").derive(seed)


def mine(api: str, headers: dict, account) -> list[dict]:
    sync = httpx.get(f"{api}/api/sync", headers=headers).json()
    return [decrypt_cipher(c, account.user_key) for c in sync["ciphers"]]


def page_steps(
    ctx,
    worker,
    sites: Sites,
    api: str,
    account,
    headers: dict,
    open_popup,
    nav,
    visit,
    shot,
) -> None:
    """Zoals de Bitwarden-extensie: opslaan, bijwerken, badge, kaart en identiteit, sneltoets,
    contextmenu, Send, pincode en exporteren."""

    def badge(url: str):
        return worker.evaluate(
            """async (url) => {
                const t = (await chrome.tabs.query({})).find((x) => (x.url || '').startsWith(url));
                return t ? chrome.action.getBadgeText({ tabId: t.id }) : null;
            }""",
            url,
        )

    def tab_call(expr: str, url: str):
        return worker.evaluate(
            f"""async (url) => {{
                const tab = (await chrome.tabs.query({{}})).find((x) => (x.url || '').startsWith(url));
                return {expr};
            }}""",
            url,
        )

    def no_prompt(page: Page) -> None:
        """Geen vraag in de pagina (die komt 0,7 s na het laden, of na 1,2 s zonder formulier)."""
        page.wait_for_timeout(2500)
        expect(page.locator("vaultx-invuller[role=dialog]")).to_have_count(0)

    step(
        "Login opslaan: zelf getypt op een nieuwe site; na de login 'Opslaan in VaultX?' in de pagina "
        "(en badge '+', kaart op Tab), Opslaan in de pagina; daarna vult ze zichzelf in"
    )
    site = visit(sites.url("newsite"))
    site.locator("input[name=username]").fill("new-user")
    site.locator("input[name=password]").fill(GOOD["newsite"])
    site.locator("input[name=password]").press("Enter")
    expect(site.locator("#ok")).to_have_text("Ingelogd op newsite", timeout=15000)
    vraag = site.locator("vaultx-invuller[role=dialog]")
    expect(vraag).to_have_attribute("aria-label", "VaultX: login opslaan?", timeout=15000)
    info = prompt(ctx, site)
    assert info and "Opslaan in VaultX?" in info["text"], info
    assert f"new-user op newsite.localhost:{sites.port}" in info["text"], info
    assert set(info["buttons"]) == {"×", "Opslaan", "Niet nu", "Nooit voor deze site"}, info
    assert GOOD["newsite"] not in info["text"]
    assert site.evaluate("document.activeElement === document.body"), "de vraag neemt de focus niet"
    shot(site, "13-opslaan-in-de-pagina")
    wait_until(lambda: badge(sites.url("newsite")) == "+", "badge met een voorstel")
    popup = open_popup()
    nav(popup, "Tab")
    card = popup.get_by_role("region", name="Login opslaan?")
    expect(card).to_be_visible(timeout=15000)
    expect(card).to_contain_text("als new-user")
    assert GOOD["newsite"] not in popup.content()
    shot(popup, "13-login-opslaan")
    popup.close()
    prompt_click(ctx, site, "Opslaan")
    wait_until(lambda: "Opgeslagen in VaultX" in prompt_text(ctx, site), "Opgeslagen in VaultX")
    saved = [c for c in mine(api, headers, account) if c["name"] == "newsite.localhost"]
    assert saved == [
        {
            "name": "newsite.localhost",
            "username": "new-user",
            "password": GOOD["newsite"],
            "uri": f"http://newsite.localhost:{sites.port}",
            "history": "",
        }
    ], saved
    wait_until(lambda: badge(sites.url("newsite")) == "1", "badge met het aantal logins")
    expect(vraag).to_have_count(0, timeout=10000)  # na 4 s weg
    site.close()
    site = visit(sites.url("newsite"))
    expect(site.locator("#ok")).to_have_text("Ingelogd op newsite", timeout=15000)
    no_prompt(site)  # ingevuld uit de kluis: niets te vragen
    site.close()

    step("Wachtwoord bijwerken: een ander wachtwoord voor een bekende gebruiker, Bijwerken op Tab")
    change_id = add_cipher(
        api,
        headers,
        account,
        {
            "type": 1,
            "name": "Wijzigen",
            "login": {
                "username": "change-user",
                "password": "change-old",
                "uris": [sites.url("change")],
            },
            "fields": {"vx:invullen": "nee"},
        },
    )
    worker.evaluate("sync()")
    site = visit(sites.url("change"))
    expect(site.locator("input[name=password]")).to_be_visible()
    site.locator("input[name=username]").fill("change-user")
    site.locator("input[name=password]").fill(GOOD["change"])
    site.locator("input[name=password]").press("Enter")
    expect(site.locator("#ok")).to_have_text("Ingelogd op change", timeout=15000)
    vraag = site.locator("vaultx-invuller[role=dialog]")
    expect(vraag).to_have_attribute("aria-label", "VaultX: wachtwoord bijwerken?", timeout=15000)
    info = prompt(ctx, site)
    assert info and "Wachtwoord bijwerken in VaultX?" in info["text"], info
    assert 'Nieuw wachtwoord voor "Wijzigen" (change-user)' in info["text"], info
    assert set(info["buttons"]) == {"×", "Bijwerken", "Niet nu"}, info
    popup = open_popup()
    nav(popup, "Tab")
    card = popup.get_by_role("region", name="Wachtwoord bijwerken?")
    expect(card).to_be_visible(timeout=15000)
    expect(card).to_contain_text("Wijzigen")
    card.get_by_role("button", name="Bijwerken").click()
    expect(popup.get_by_role("status")).to_have_text("Wachtwoord bijgewerkt", timeout=15000)
    changed = [c for c in mine(api, headers, account) if c["name"] == "Wijzigen"]
    assert changed[0]["password"] == GOOD["change"] and changed[0]["history"] == "change-old", changed
    expect(vraag).to_have_count(0, timeout=10000)  # beantwoord op Tab: weg uit de pagina
    popup.close()
    site.close()

    step("Wachtwoord bijwerken in de pagina: 'Wachtwoord bijwerken in VaultX?', Bijwerken")
    add_cipher(
        api,
        headers,
        account,
        {
            "type": 1,
            "name": "Wissel",
            "login": {"username": "wissel-user", "password": "wissel-oud", "uris": [sites.url("wissel")]},
            "fields": {"vx:invullen": "nee"},
        },
    )
    worker.evaluate("sync()")
    site = visit(sites.url("wissel"))
    expect(site.locator("input[name=password]")).to_be_visible()
    site.locator("input[name=username]").fill("wissel-user")
    site.locator("input[name=password]").fill(GOOD["wissel"])
    site.locator("input[name=password]").press("Enter")
    expect(site.locator("#ok")).to_have_text("Ingelogd op wissel", timeout=15000)
    vraag = site.locator("vaultx-invuller[role=dialog]")
    expect(vraag).to_have_attribute("aria-label", "VaultX: wachtwoord bijwerken?", timeout=15000)
    shot(site, "14-bijwerken-in-de-pagina")
    prompt_click(ctx, site, "Bijwerken")
    wait_until(lambda: "Bijgewerkt in VaultX" in prompt_text(ctx, site), "Bijgewerkt in VaultX")
    changed = [c for c in mine(api, headers, account) if c["name"] == "Wissel"]
    assert changed[0]["password"] == GOOD["wissel"] and changed[0]["history"] == "wissel-oud", changed
    site.close()

    step("Nooit voor deze site (in de pagina): daarna geen vraag en geen voorstel meer op die site")
    site = visit(sites.url("nooit"))
    site.locator("input[name=username]").fill("nooit-user")
    site.locator("input[name=password]").fill(GOOD["nooit"])
    site.locator("input[name=password]").press("Enter")
    expect(site.locator("#ok")).to_have_text("Ingelogd op nooit", timeout=15000)
    vraag = site.locator("vaultx-invuller[role=dialog]")
    expect(vraag).to_have_attribute("aria-label", "VaultX: login opslaan?", timeout=15000)
    prompt_click(ctx, site, "Nooit voor deze site")
    expect(vraag).to_have_count(0, timeout=10000)
    assert "nooit.localhost" in worker.evaluate("neverDomains()")
    wait_until(lambda: badge(sites.url("nooit")) == "", "geen badge meer")
    site.close()
    site = visit(sites.url("nooit"))
    site.locator("input[name=username]").fill("nooit-user")
    site.locator("input[name=password]").fill(GOOD["nooit"])
    site.locator("input[name=password]").press("Enter")
    expect(site.locator("#ok")).to_have_text("Ingelogd op nooit", timeout=15000)
    no_prompt(site)
    assert badge(sites.url("nooit")) == ""
    assert not [c for c in mine(api, headers, account) if c["name"] == "nooit.localhost"]
    site.close()

    step("Mislukte login: geen vraag in de pagina; daarna de juiste login: de vraag, Niet nu")
    site = visit(sites.url("later"))
    site.locator("input[name=username]").fill("later-user")
    site.locator("input[name=password]").fill("fout-wachtwoord")
    site.locator("input[name=password]").press("Enter")
    expect(site.locator("#error")).to_be_visible(timeout=15000)
    no_prompt(site)
    site.locator("input[name=username]").fill("later-user")
    site.locator("input[name=password]").fill(GOOD["later"])
    site.locator("input[name=password]").press("Enter")
    expect(site.locator("#ok")).to_have_text("Ingelogd op later", timeout=15000)
    vraag = site.locator("vaultx-invuller[role=dialog]")
    expect(vraag).to_have_attribute("aria-label", "VaultX: login opslaan?", timeout=15000)
    wait_until(lambda: badge(sites.url("later")) == "+", "badge met een voorstel")
    prompt_click(ctx, site, "Niet nu")
    expect(vraag).to_have_count(0, timeout=10000)
    wait_until(lambda: badge(sites.url("later")) == "", "voorstel weg")
    assert not [c for c in mine(api, headers, account) if c["name"] == "later.localhost"]
    site.close()

    step("App zonder nieuwe pagina (SPA): de vraag komt als het loginformulier weg is, Opslaan")
    site = visit(sites.url("spanieuw"))
    expect(site.locator("input[type=password]")).to_be_visible(timeout=15000)
    site.locator("input[type=text]").fill("spanieuw-user")
    site.locator("input[type=password]").fill(GOOD["spanieuw"])
    site.locator("input[type=password]").press("Enter")
    expect(site.locator("#ok")).to_have_text("Ingelogd in de app", timeout=15000)
    vraag = site.locator("vaultx-invuller[role=dialog]")
    expect(vraag).to_have_attribute("aria-label", "VaultX: login opslaan?", timeout=15000)
    assert f"spanieuw-user op spanieuw.localhost:{sites.port}" in prompt_text(ctx, site)
    prompt_click(ctx, site, "Opslaan")
    wait_until(lambda: "Opgeslagen in VaultX" in prompt_text(ctx, site), "Opgeslagen in VaultX")
    saved = [c for c in mine(api, headers, account) if c["name"] == "spanieuw.localhost"]
    assert [(c["username"], c["password"]) for c in saved] == [("spanieuw-user", GOOD["spanieuw"])], saved
    site.close()

    step("Sneltoets 'login invullen' (ook voor een item dat niet automatisch invult)")
    site = visit(sites.url("change"))
    expect(site.locator("input[name=password]")).to_be_visible()
    site.wait_for_timeout(500)
    tab_call("onCommand('autofill_login', tab)", sites.url("change"))
    expect(site.locator("#ok")).to_have_text("Ingelogd op change", timeout=15000)
    assert sites.posted("change")[-1] == {
        "username": "change-user",
        "password": GOOD["change"],
    }
    site.close()

    step("Contextmenu: wachtwoord genereren in het veld met de cursor (en het bevestigingsveld)")
    assert worker.evaluate("buildMenus().then(() => true)") is True
    site = visit(sites.url("signup"))
    site.bring_to_front()
    site.locator("input[name=password]").focus()
    tab_call(
        "onMenuClick({ menuItemId: 'vx-gen', editable: true, frameId: 0 }, tab)",
        sites.url("signup"),
    )
    wait_until(
        lambda: site.locator("input[name=password]").input_value(),
        "gegenereerd wachtwoord",
    )
    value = site.locator("input[name=password]").input_value()
    assert worker.evaluate("genHistory()")[0]["value"] == value
    assert not sites.posted("signup")
    site.close()

    step("Kaart en identiteit invullen in een formulier (Tab), niets in het iframe van een andere site")
    add_cipher(
        api,
        headers,
        account,
        {
            "type": 3,
            "name": "Mijn Visa",
            "card": {
                "cardholderName": "Jonas Bogaert",
                "brand": "Visa",
                "number": "4111 1111 1111 1111",
                "expMonth": "3",
                "expYear": "2029",
                "code": "123",
            },
        },
    )
    add_cipher(
        api,
        headers,
        account,
        {
            "type": 4,
            "name": "Thuis",
            "identity": {
                "firstName": "Jonas",
                "lastName": "Bogaert",
                "email": "jonas@example.com",
                "address1": "Kerkstraat 1",
                "postalCode": "9000",
                "city": "Gent",
                "country": "BE",
            },
        },
    )
    worker.evaluate("sync()")
    site = visit(sites.url("checkout"))
    expect(site.frame_locator("#betaal").locator("input[name=cardnumber]")).to_be_visible()
    popup = open_popup(700, popout=True)
    nav(popup, "Tab")
    popup.locator(".item-row", has_text="Mijn Visa").get_by_role("button", name="Invullen").click()
    expect(popup.get_by_role("status")).to_have_text("4 velden ingevuld", timeout=15000)
    expect(site.locator("input[name=cardnumber]")).to_have_value("4111111111111111")
    expect(site.locator("input[name=ccname]")).to_have_value("Jonas Bogaert")
    expect(site.locator("input[name=exp]")).to_have_value("03/29")
    expect(site.locator("input[name=cvc]")).to_have_value("123")
    frame = site.frame_locator("#betaal")
    assert frame.locator("input[name=cardnumber]").input_value() == ""
    popup.locator(".item-row", has_text="Thuis").get_by_role("button", name="Invullen").click()
    expect(popup.get_by_role("status")).to_have_text("7 velden ingevuld", timeout=15000)
    expect(site.locator("input[name=voornaam]")).to_have_value("Jonas")
    expect(site.locator("input[name=achternaam]")).to_have_value("Bogaert")
    expect(site.locator("input[name=email]")).to_have_value("jonas@example.com")
    expect(site.locator("input[name=straat]")).to_have_value("Kerkstraat 1")
    expect(site.locator("input[name=postcode]")).to_have_value("9000")
    expect(site.locator("input[name=gemeente]")).to_have_value("Gent")
    expect(site.locator("select[name=land]")).to_have_value("BE")
    shot(site, "14-kaart-en-adres")
    popup.close()
    site.close()

    step("Send: tekst delen met een link; de sleutel in de link opent ze, VaultX ziet de tekst niet")
    popup = open_popup(700)
    nav(popup, "Send")
    expect(popup.get_by_text("Nog geen Sends.", exact=False)).to_be_visible(timeout=15000)
    popup.get_by_role("button", name="Nieuwe Send").click()
    popup.get_by_role("dialog").get_by_role("button", name="Tekst").click()
    expect(popup.get_by_role("heading", name="Nieuwe Send (tekst)")).to_be_visible()
    popup.get_by_label("Naam", exact=True).fill("Wifi-code")
    popup.get_by_label("Tekst", exact=True).fill("geheim-wifi-123")
    popup.get_by_label("Maximum aantal keer openen").fill("5")
    shot(popup, "15-send")
    popup.get_by_role("button", name="Opslaan").click()
    expect(popup.get_by_role("status")).to_have_text("Link gekopieerd", timeout=15000)
    expect(popup.get_by_role("button", name="Wifi-code")).to_be_visible()
    sends = worker.evaluate("sendList()")["sends"]
    assert len(sends) == 1 and sends[0]["text"] == "geheim-wifi-123" and sends[0]["maxAccessCount"] == 5, (
        sends
    )
    link = sends[0]["link"]
    assert link.startswith(f"{api}/#/send/"), link
    seed_b64 = link.rsplit("/", 1)[1]
    seed = __import__("base64").urlsafe_b64decode(seed_b64 + "=" * (-len(seed_b64) % 4))
    raw = httpx.get(f"{api}/api/sends", headers=headers).json()["data"]
    assert "geheim-wifi-123" not in json.dumps(raw) and "Wifi-code" not in json.dumps(raw)
    key = send_key(seed)
    assert decrypt(raw[0]["text"]["text"], key[:32], key[32:]).decode() == "geheim-wifi-123"
    popup.get_by_role("button", name="Nieuwe Send").click()
    popup.get_by_role("dialog").get_by_role("button", name="Bestand").click()
    popup.get_by_label("Naam", exact=True).fill("Router-config")
    popup.get_by_label("Bestand kiezen").set_input_files(
        {
            "name": "router.conf",
            "mimeType": "text/plain",
            "buffer": b"interface lan\n" * 100,
        }
    )
    popup.get_by_label("Link kopiëren na opslaan").uncheck()
    popup.get_by_role("button", name="Opslaan").click()
    expect(popup.get_by_role("status")).to_have_text("Send opgeslagen", timeout=15000)
    files = [x for x in worker.evaluate("sendList()")["sends"] if x["type"] == 1]
    assert len(files) == 1 and files[0]["fileName"] == "router.conf", files
    popup.get_by_role("button", name="Router-config").click()
    popup.get_by_role("button", name="Verwijderen").click()
    popup.get_by_role("dialog").get_by_role("button", name="Verwijderen").click()
    expect(popup.get_by_role("status")).to_have_text("Send verwijderd", timeout=15000)
    assert len(httpx.get(f"{api}/api/sends", headers=headers).json()["data"]) == 1
    popup.close()

    step("Pincode: instellen, vergrendelen, fout en juist ontgrendelen")
    popup = open_popup(700)
    nav(popup, "Instellingen")
    popup.get_by_role("button", name="Ontgrendelen met pincode instellen").click()
    dialog = popup.get_by_role("dialog")
    dialog.get_by_label("Pincode").fill("4321")
    dialog.get_by_role("button", name="Instellen").click()
    expect(popup.get_by_text("Ontgrendelen met pincode staat aan", exact=False)).to_be_visible(timeout=60000)
    popup.get_by_text("Ontgrendelen met pincode staat aan", exact=False).scroll_into_view_if_needed()
    shot(popup, "17-instellingen-pincode")
    popup.get_by_role("heading", name="Sneltoetsen").scroll_into_view_if_needed()
    expect(popup.get_by_text("Alt+Shift+L")).to_be_visible()
    shot(popup, "18-sneltoetsen")
    assert "4321" not in json.dumps(worker.evaluate("chrome.storage.local.get('pin')"))
    nav(popup, "Kluis")
    expect(popup.get_by_label("Zoeken in de kluis")).to_be_visible()
    popup.get_by_label("Vergrendelen", exact=True).click()
    pin = popup.get_by_label("Pincode")
    expect(pin).to_be_visible()
    pin.fill("1111")
    popup.get_by_role("button", name="Ontgrendelen", exact=True).click()
    expect(popup.get_by_role("alert")).to_have_text("Pincode klopt niet (nog 4 pogingen)", timeout=60000)
    shot(popup, "16-pincode")
    popup.get_by_label("Pincode").fill("4321")
    popup.get_by_role("button", name="Ontgrendelen", exact=True).click()
    expect(popup.get_by_role("navigation")).to_be_visible(timeout=60000)

    step("Pincode die een herstart overleeft (0.9.11): minstens 6 cijfers, Argon2id met een eigen salt")
    # Invuller ronde 2 (14/12, punt 4): de sleutel komt niet meer uit de sleutelafleiding van het account.
    cfg = worker.evaluate("local.get('pin')")
    assert cfg["v"] == 2 and cfg["ephemeral"] is True and "encUserKey" not in cfg, cfg
    assert cfg["kdf"]["kdf"] == 1 and cfg["kdf"]["memory"] == 64 and len(cfg["kdf"]["salt"]) == 24, cfg
    nav(popup, "Instellingen")
    popup.get_by_role("button", name="Pincode weghalen").click()
    expect(popup.get_by_role("status")).to_have_text("Pincode weggehaald", timeout=15000)
    popup.get_by_role("button", name="Ontgrendelen met pincode instellen").click()
    dialog = popup.get_by_role("dialog")
    dialog.get_by_label("Master password vragen na het opnieuw starten van de browser").uncheck()
    dialog.get_by_label("Pincode").fill("12345")
    dialog.get_by_role("button", name="Instellen").click()
    expect(dialog.get_by_role("alert")).to_have_text("Een pincode die een herstart overleeft, heeft minstens 6 cijfers (enkel cijfers).")
    dialog.get_by_label("Pincode").fill("246810")
    dialog.get_by_role("button", name="Instellen").click()
    expect(popup.get_by_text("Ontgrendelen met pincode staat aan, ook na het opnieuw starten", exact=False)).to_be_visible(timeout=60000)
    cfg = worker.evaluate("local.get('pin')")
    assert cfg["v"] == 2 and cfg["ephemeral"] is False and cfg["encUserKey"].startswith("2."), cfg
    assert "246810" not in json.dumps(cfg)
    # De achtergrond weigert het ook, los van het venster.
    refused = worker.evaluate("setPin({ pin: '1234567a', ephemeral: false }).then(() => 'ok', (e) => e.message)")
    assert refused == "Een pincode die een herstart overleeft, heeft minstens 6 cijfers (enkel cijfers).", refused
    # Herstart van de browser nabootsen: daarna is storage.session leeg.
    restart = "lock(null, { manual: true }).then(() => ext.storage.session.clear()).then(() => session.set('manualLock', true))"
    worker.evaluate(restart)
    popup.reload()
    popup.get_by_label("Pincode").fill("246810")
    popup.get_by_role("button", name="Ontgrendelen", exact=True).click()
    expect(popup.get_by_role("navigation")).to_be_visible(timeout=60000)

    step("Pincode van vóór 0.9.11 (sleutel van het account, 4 cijfers, overleefde een herstart): daarna enkel tot de herstart")
    worker.evaluate(
        """(async () => {
            const auth = await local.get("auth");
            await withKey(async (key) => {
                const pinKey = await pinKeyFor("4321", auth.params);
                await local.set("pin", {
                    protectedPin: await VXVault.encryptString("4321", key),
                    ephemeral: false, forKey: auth.encUserKey, tries: 0,
                    encUserKey: await VXBw.encryptBytes(key, pinKey),
                });
                pinKey.fill(0);
            });
        })()"""
    )
    worker.evaluate(restart)
    popup.reload()
    popup.get_by_label("Pincode").fill("4321")
    popup.get_by_role("button", name="Ontgrendelen", exact=True).click()
    expect(popup.get_by_role("navigation")).to_be_visible(timeout=60000)
    for _ in range(60):
        cfg = worker.evaluate("local.get('pin')")
        if cfg.get("v") == 2:
            break
        time.sleep(0.5)
    assert cfg.get("v") == 2 and cfg["ephemeral"] is True and cfg.get("tooShort") is True and "encUserKey" not in cfg, cfg
    nav(popup, "Instellingen")
    warning = popup.get_by_text("Je pincode heeft geen 6 cijfers", exact=False)
    expect(warning).to_be_visible(timeout=15000)
    warning.scroll_into_view_if_needed()
    shot(popup, "17b-pincode-te-kort")

    step("Exporteren: JSON en JSON met wachtwoord (Bitwarden-formaat), enkel na het master password")
    nav(popup, "Instellingen")
    popup.get_by_role("button", name="Kluis exporteren").click()
    expect(popup.get_by_role("heading", name="Kluis exporteren")).to_be_visible()
    popup.get_by_label("Formaat").select_option("json")
    popup.get_by_label("Master password").fill("fout")
    popup.get_by_role("button", name="Exporteren").click()
    expect(popup.get_by_role("alert")).to_have_text("Master password klopt niet", timeout=60000)
    popup.get_by_label("Master password").fill(MASTER)
    with popup.expect_download(timeout=60000) as dl:
        popup.get_by_role("button", name="Exporteren").click()
    data = json.loads(Path(dl.value.path()).read_text())
    names = {i["name"] for i in data["items"]}
    assert data["encrypted"] is False and {"Plain", "newsite.localhost", "Mijn Visa", "Thuis"} <= names, names
    assert len(data["items"]) == len([c for c in mine(api, headers, account)]), len(data["items"])
    popup.get_by_label("Formaat").select_option("encrypted")
    popup.get_by_label("Wachtwoord voor het bestand").fill("export-wachtwoord")
    popup.get_by_label("Wachtwoord bevestigen").fill("export-wachtwoord")
    popup.get_by_label("Master password").fill(MASTER)
    with popup.expect_download(timeout=120000) as dl:
        popup.get_by_role("button", name="Exporteren").click()
    f = json.loads(Path(dl.value.path()).read_text())
    assert f["encrypted"] is True and f["passwordProtected"] is True and f["kdfIterations"] == 600000, (
        f.keys()
    )
    mkey = hashlib.pbkdf2_hmac("sha256", b"export-wachtwoord", f["salt"].encode(), f["kdfIterations"], 32)
    enc_key, mac_key = stretch(mkey)
    inner = json.loads(decrypt(f["data"], enc_key, mac_key))
    assert {i["name"] for i in inner["items"]} == names
    assert "export-wachtwoord" not in json.dumps(f)
    popup.close()
    assert change_id


# ---------------------------------------------------------------------------- test


def links_steps(ctx, worker, sites: Sites, web: httpx.Client, open_popup, nav, visit, shot, errors: list) -> None:
    """Backlog 211 (0.9.5): een pagina bewaren in Links, zoals de browserextensie van Linkwarden."""

    def menu_click(item: dict, url: str) -> Page:
        """Klik in het contextmenu (zoals de browser het meldt); het venster dat opent."""
        with ctx.expect_page() as info:
            worker.evaluate(
                """async ([item, url]) => {
                    const tab = (await chrome.tabs.query({})).find((x) => (x.url || '').startsWith(url));
                    await onMenuClick({ frameId: 0, pageUrl: tab.url, ...item }, tab);
                }""",
                [item, url],
            )
        pop = info.value
        pop.on("pageerror", lambda e: errors.append(str(e)))
        pop.on("console", lambda m: errors.append(m.text) if "i18n" in m.text else None)
        expect(pop.get_by_role("heading", name="Bewaren in Links")).to_be_visible(timeout=15000)
        return pop

    def saved(url: str) -> list[dict]:
        return [x for x in web.get("/api/v1/links", params={"limit": 200}).json()["items"] if x["url"] == url]

    step(
        "Bewaren in Links (0.9.5): contextmenu met de selectie als beschrijving, collectie en tags; "
        "daarna 'staat al in Links' en bijwerken"
    )
    lezen = web.post("/api/v1/links/collections", json={"name": "Lezen"}).json()
    later = web.post("/api/v1/links/collections", json={"name": "Later", "parent_id": lezen["id"]}).json()
    web.post("/api/v1/links", json={"url": "https://wiki.example.com/", "tags": ["homelab"]}).raise_for_status()
    assert worker.evaluate("refreshPlugins().then(() => buildMenus()).then(() => status())")["links"] is True
    site = visit(sites.url("artikel"))
    url = site.url
    pop = menu_click({"menuItemId": "vx-links-page", "selectionText": "  Een stuk tekst uit het artikel  "}, url)
    expect(pop.get_by_label("Adres")).to_have_value(url)
    expect(pop.get_by_label("Titel")).to_have_value("Aanmelden bij artikel")
    expect(pop.get_by_label("Beschrijving")).to_have_value("Een stuk tekst uit het artikel")
    expect(pop.get_by_role("region", name="Staat al in Links")).to_have_count(0)
    options = pop.get_by_label("Collectie").locator("option").all_inner_texts()
    assert options == ["Zonder collectie", "Lezen", "Lezen › Later"], options
    pop.get_by_label("Collectie").select_option(label="Lezen › Later")
    pop.get_by_label("Tags").fill("lezen, ")
    pop.get_by_role("button", name="Tag homelab toevoegen").click()  # de meest gebruikte tags
    expect(pop.get_by_label("Tags")).to_have_value("lezen, homelab")
    shot(pop, "19-bewaren-in-links")
    pop.get_by_role("button", name="Bewaren in Links").click()
    expect(pop.get_by_role("status").filter(has_text="Bewaard in Links.")).to_be_visible(timeout=15000)
    expect(pop.get_by_role("region", name="Staat al in Links")).to_contain_text("Deze pagina staat al in Links.")
    [link] = saved(url)
    got = (link["name"], link["description"], link["collection_id"], link["tags"])
    assert got == ("Aanmelden bij artikel", "Een stuk tekst uit het artikel", later["id"], ["homelab", "lezen"]), link
    # Bijwerken: een andere collectie en andere tags; geen tweede link.
    pop.get_by_label("Collectie").select_option(label="Lezen")
    pop.get_by_label("Tags").fill("lezen")
    shot(pop, "19-staat-al-in-links")
    pop.get_by_role("button", name="Bijwerken").click()
    expect(pop.get_by_role("status").filter(has_text="Bijgewerkt in Links.")).to_be_visible(timeout=15000)
    [link] = saved(url)
    assert (link["collection_id"], link["tags"]) == (lezen["id"], ["lezen"]), link
    pop.close()

    step("Bewaren in Links: de knop op Tab en een link uit het contextmenu (de vorige collectie staat klaar)")
    popup = open_popup(640)
    nav(popup, "Tab")
    popup.get_by_role("button", name="Bewaren in Links").click()
    expect(popup.get_by_role("region", name="Staat al in Links")).to_be_visible(timeout=15000)
    expect(popup.get_by_label("Adres")).to_have_value(url)
    expect(popup.get_by_label("Collectie")).to_have_value(lezen["id"])  # die van de bestaande link
    popup.close()
    doc = "https://docs.example.com/handleiding#installeren"
    pop = menu_click({"menuItemId": "vx-links-link", "linkUrl": doc, "linkText": " Handleiding "}, url)
    expect(pop.get_by_label("Adres")).to_have_value(doc)
    expect(pop.get_by_label("Titel")).to_have_value("Handleiding")
    expect(pop.get_by_label("Collectie")).to_have_value(lezen["id"])  # de vorige keuze
    pop.get_by_role("button", name="Bewaren in Links").click()
    expect(pop.get_by_role("status").filter(has_text="Bewaard in Links.")).to_be_visible(timeout=15000)
    assert [(x["name"], x["collection_id"]) for x in saved(doc)] == [("Handleiding", lezen["id"])]
    pop.close()
    site.close()

    step("Bewaren in Links: plugin links uit in VaultX, dan geen knop en een duidelijke melding")
    web.put("/api/v1/plugins", json={"changes": {"links": False}}).raise_for_status()
    try:
        assert worker.evaluate("refreshPlugins().then(() => status())")["links"] is False
        site = visit(sites.url("artikel"))
        popup = open_popup(640)
        nav(popup, "Tab")
        expect(popup.get_by_role("button", name="Login toevoegen voor deze site")).to_be_visible(timeout=15000)
        expect(popup.get_by_role("button", name="Bewaren in Links")).to_have_count(0)
        popup.close()
        reply = worker.evaluate("(url) => linksLookup({ url })", site.url)
        assert reply == {"enabled": False, "message": "Links staat uit in VaultX (Instellingen > Plugins)."}, reply
        site.close()
    finally:
        web.put("/api/v1/plugins", json={"changes": {"links": True}}).raise_for_status()
        worker.evaluate("refreshPlugins()")


def passkey_item(
    api: str,
    headers: dict,
    account,
    sites: Sites,
    site: str,
    name: str,
    *,
    user: str,
    reprompt: int = 0,
    counter: str = "0",
) -> str:
    """Een login met een passkey zoals de Bitwarden-apps hem bewaren (elk veld een EncString)."""
    priv, pkcs8 = new_p256()
    cred_id = uuid.uuid4()
    handle = f"{user}-handle".encode()
    item_key = os.urandom(64)
    uk = account.user_key

    def e(v: str) -> str:
        return encrypt(v.encode(), item_key[:32], item_key[32:])

    plain = {
        "credentialId": str(cred_id),
        "keyType": "public-key",
        "keyAlgorithm": "ECDSA",
        "keyCurve": "P-256",
        "keyValue": b64u(pkcs8),
        "rpId": f"{site}.localhost",
        "rpName": site,
        "userHandle": b64u(handle),
        "userName": user,
        "userDisplayName": user.upper(),
        "counter": counter,
        "discoverable": "true",
    }
    body = {
        "type": 1,
        "key": encrypt(item_key, uk[:32], uk[32:]),
        "name": e(name),
        "reprompt": reprompt,
        "login": {
            "username": e(user),
            "password": None,
            "totp": None,
            "uris": [{"uri": e(sites.url(site)), "match": None}],
            "fido2Credentials": [
                {**{k: e(v) for k, v in plain.items()}, "creationDate": "2026-12-08T08:00:00.000Z"}
            ],
        },
        "fields": [],
    }
    r = httpx.post(f"{api}/api/ciphers", headers=headers, json=body)
    r.raise_for_status()
    sites.passkeys[b64u(cred_id.bytes)] = {
        "public": priv.public_key(),
        "user": user,
        "via": "kluis",
        "rp": site,
        "handle": handle,
    }
    return r.json()["id"]


def virtual_authenticator(ctx, page: Page, sites: Sites, site: str, user: str = "browser-user") -> None:
    """De browser zelf (CDP WebAuthn): een authenticator met een eigen passkey voor deze site."""
    priv, pkcs8 = new_p256()
    raw_id = os.urandom(16)
    cdp = ctx.new_cdp_session(page)
    cdp.send("WebAuthn.enable", {"enableUI": False})
    auth = cdp.send(
        "WebAuthn.addVirtualAuthenticator",
        {
            "options": {
                "protocol": "ctap2",
                "transport": "internal",
                "hasResidentKey": True,
                "hasUserVerification": True,
                "isUserVerified": True,
                "automaticPresenceSimulation": True,
            }
        },
    )["authenticatorId"]
    cdp.send(
        "WebAuthn.addCredential",
        {
            "authenticatorId": auth,
            "credential": {
                "credentialId": base64.b64encode(raw_id).decode(),
                "isResidentCredential": True,
                "rpId": f"{site}.localhost",
                "privateKey": base64.b64encode(pkcs8).decode(),
                "userHandle": base64.b64encode(user.encode()).decode(),
                "signCount": 0,
            },
        },
    )
    sites.passkeys[b64u(raw_id)] = {
        "public": priv.public_key(),
        "user": user,
        "via": "browser",
        "rp": site,
        "handle": user.encode(),
    }


def passkey_steps(ctx, worker, sites: Sites, api: str, account, headers: dict, visit, shot, errors: list) -> None:
    """Aanmelden met een passkey uit de kluis (plugin passkeys), zoals de Bitwarden-extensie."""
    passkey_item(api, headers, account, sites, "passkey", "Passkey-site", user="pk-user")
    prompt_id = passkey_item(
        api,
        headers,
        account,
        sites,
        "pkprompt",
        "Passkey met master password",
        user="pk-prompt",
        reprompt=1,
        counter="5",
    )
    worker.evaluate("sync()")
    assert "passkeys" in worker.evaluate("local.get('plugins')")

    def ask(page: Page) -> Page:
        with ctx.expect_page(timeout=15000) as info:
            page.get_by_role("button", name="Aanmelden met een passkey").click()
        win = info.value
        win.on("pageerror", lambda e: errors.append(str(e)))
        win.wait_for_load_state()
        return win

    step("Passkey: de site vraagt, VaultX Invuller toont een venster, de site keurt de handtekening goed")
    site = visit(sites.url("passkey"))
    win = ask(site)
    expect(win.get_by_role("heading", name="Aanmelden met een passkey")).to_be_visible()
    expect(win.get_by_text(f"passkey.localhost:{sites.port} vraagt een passkey voor passkey.localhost.")).to_be_visible()
    expect(win.get_by_text("pk-user", exact=True)).to_be_visible()
    expect(win.get_by_role("textbox", name="Master password")).to_be_hidden()
    shot(win, "21-passkey")
    win.get_by_role("button", name="Aanmelden", exact=True).click()
    expect(site.locator("#ok")).to_have_text("Aangemeld als pk-user via kluis", timeout=15000)
    a = sites.assertions[-1]
    assert a["via"] == "kluis" and a["counter"] == 0 and a["flags"] == 0x1D, a
    assert a["instance"] is True and a["attachment"] == "platform" and a["extensions"] == {}, a
    assert a["json"]["response"]["signature"] and a["json"]["clientExtensionResults"] == {}, a
    site.close()

    step("Met de lijst van de site (allowCredentials) en zonder: dezelfde passkey")
    site = visit(sites.url("passkey", "/?allow=1"))
    win = ask(site)
    win.get_by_role("button", name="Aanmelden", exact=True).click()
    expect(site.locator("#ok")).to_have_text("Aangemeld als pk-user via kluis", timeout=15000)
    site.close()

    step("Item met 'master password opnieuw vragen': eerst het master password; de teller stijgt en wordt bewaard")
    site = visit(sites.url("pkprompt"))
    win = ask(site)
    pw = win.get_by_role("textbox", name="Master password")
    expect(pw).to_be_visible()
    pw.fill("fout")
    win.get_by_role("button", name="Aanmelden", exact=True).click()
    expect(win.get_by_role("alert")).to_have_text("Master password klopt niet")
    pw.fill(MASTER)
    win.get_by_role("button", name="Aanmelden", exact=True).click()
    expect(site.locator("#ok")).to_have_text("Aangemeld als pk-prompt via kluis", timeout=15000)
    assert sites.assertions[-1]["counter"] == 6, sites.assertions[-1]

    def stored_counter() -> bytes:
        sync = httpx.get(f"{api}/api/sync", headers=headers).json()
        c = next(c for c in sync["ciphers"] if c["id"] == prompt_id)
        k = decrypt(c["key"], account.user_key[:32], account.user_key[32:])
        return decrypt(c["login"]["fido2Credentials"][0]["counter"], k[:32], k[32:])

    wait_until(lambda: stored_counter() == b"6", "teller 6 bewaard in de kluis")
    site.close()

    step("Annuleren: de site krijgt NotAllowedError, zoals bij de browser")
    site = visit(sites.url("passkey"))
    win = ask(site)
    win.get_by_role("button", name="Annuleren").click()
    expect(site.locator("#error")).to_have_text("NotAllowedError", timeout=15000)
    site.close()

    step("De site breekt af (AbortController): het venster gaat dicht, de site krijgt AbortError")
    site = visit(sites.url("passkey", "/?abort=2500"))
    win = ask(site)
    expect(site.locator("#error")).to_have_text("AbortError", timeout=15000)
    wait_until(win.is_closed, "venster dicht na afbreken")
    site.close()

    step("Andere sleutel: de browser zelf (hier een virtuele authenticator) meldt aan")
    site = visit(sites.url("passkey"))
    virtual_authenticator(ctx, site, sites, "passkey")
    win = ask(site)
    win.get_by_role("button", name="Andere sleutel of dit apparaat").click()
    expect(site.locator("#ok")).to_have_text("Aangemeld als browser-user via browser", timeout=20000)
    site.close()

    step("Geen passkey in de kluis voor deze site, of de instelling uit: geen venster, de browser antwoordt")
    site = visit(sites.url("nopasskey"))
    virtual_authenticator(ctx, site, sites, "nopasskey")
    before = len(ctx.pages)
    site.get_by_role("button", name="Aanmelden met een passkey").click()
    expect(site.locator("#ok")).to_have_text("Aangemeld als browser-user via browser", timeout=20000)
    assert len(ctx.pages) == before
    site.close()
    worker.evaluate("setSettings({ settings: { passkeys: false } })")
    site = visit(sites.url("passkey"))
    virtual_authenticator(ctx, site, sites, "passkey", user="browser-user-2")
    before = len(ctx.pages)
    site.get_by_role("button", name="Aanmelden met een passkey").click()
    expect(site.locator("#ok")).to_have_text(re.compile(r"via browser$"), timeout=20000)
    assert len(ctx.pages) == before
    site.close()
    worker.evaluate("setSettings({ settings: { passkeys: true } })")


def update_steps(ctx, worker, sites: Sites, api: str, account, headers: dict, visit, open_popup, nav, shot, errors: list) -> None:
    """Grote update 18/12: generator met de regels van de site, melding over de gezondheid van een
    wachtwoord, waarschuwing tegen phishing, passkeys maken en ontgrendelen met een passkey (PRF)."""

    def tab_call(expr: str, url: str):
        return worker.evaluate(
            f"""async (url) => {{
                const tab = (await chrome.tabs.query({{}})).find((x) => (x.url || '').startsWith(url));
                return {expr};
            }}""",
            url,
        )

    step("Generator volgt de regels van het veld (maxlength 12, passwordrules: hoofdletter, cijfer, enkel letters)")
    site = visit(sites.url("regels"))
    site.bring_to_front()
    site.locator("input[name=password]").focus()
    tab_call("onCommand('generate_password', tab)", sites.url("regels"))
    wait_until(lambda: site.locator("input[name=password]").input_value(), "gegenereerd wachtwoord")
    value = site.locator("input[name=password]").input_value()
    assert len(value) == 12 and re.fullmatch(r"[A-Za-z0-9]{12}", value), value
    assert re.search(r"[A-Z]", value) and re.search(r"[0-9]", value) and not re.search(r"(.)\1\1", value), value
    site.close()

    step("Gezondheid: na het invullen van een zwak wachtwoord een melding met 'Wachtwoord wijzigen'")
    zwak = add_cipher(
        api, headers, account,
        {"type": 1, "name": "Zwakke site", "login": {"username": "zwak-user", "password": GOOD["zwak"], "uris": [sites.url("zwak")]}},
    )
    worker.evaluate("sync()")
    assert worker.evaluate(f"itemHealth({{ id: '{zwak}' }})")["problems"] == ["zwak"]
    site = visit(sites.url("zwak"))
    expect(site.locator("vaultx-invuller")).to_have_count(1, timeout=15000)
    tab_call(f"fillTab(tab.id, '{zwak}')", sites.url("zwak"))
    expect(site.locator("#ok")).to_have_text("Ingelogd op zwak", timeout=15000)
    wait_until(lambda: prompt(ctx, site, "status") is not None, "melding over het zwakke wachtwoord")
    info = prompt(ctx, site, "status")
    assert "zwak" in info["label"] and "Wachtwoord wijzigen" in info["buttons"], info
    shot(site, "30-gezondheid-melding")
    prompt_click(ctx, site, "Wachtwoord wijzigen", "status")
    change_url = sites.url("zwak", "/.well-known/change-password")
    # De extensie opent het tabblad (tabs.create); Playwright ziet zo'n tabblad niet altijd als pagina,
    # dus via de extensie zelf nakijken en sluiten.
    find_tab = "(async (u) => (await chrome.tabs.query({})).find((x) => (x.url || x.pendingUrl || '').startsWith(u)) || null)"
    wait_until(lambda: worker.evaluate(find_tab, change_url), "tabblad met de wijzigpagina van de site")
    tab = worker.evaluate(find_tab, change_url)
    assert tab.get("openerTabId") is not None or tab["index"] >= 1, tab
    worker.evaluate("(id) => chrome.tabs.remove(id)", tab["id"])
    site.close()

    step("Phishing: het wachtwoord van een andere site zelf intypen geeft meteen een waarschuwing")
    site = visit(sites.url("nagemaakt"))
    site.locator("input[name=username]").fill("plain-user")
    site.locator("input[name=password]").fill(GOOD["plain"])
    site.locator("input[name=password]").press("Tab")
    wait_until(lambda: prompt(ctx, site, "alertdialog") is not None, "waarschuwing tegen phishing")
    info = prompt(ctx, site, "alertdialog")
    assert f"nagemaakt.localhost:{sites.port}" in info["label"] and "Dit is de juiste site" in info["buttons"], info
    shot(site, "31-phishing")
    prompt_click(ctx, site, "Dit is de juiste site", "alertdialog")
    wait_until(lambda: prompt(ctx, site, "alertdialog") is None, "waarschuwing weg")
    assert any(k.startswith(f"http://nagemaakt.localhost:{sites.port}|") for k in worker.evaluate("local.get('phishOk')"))
    site.close()
    # Het eigen wachtwoord op de eigen site: geen waarschuwing.
    site = visit(sites.url("plain"))
    site.locator("input[name=username]").fill("plain-user")
    site.locator("input[name=password]").fill(GOOD["plain"])
    site.locator("input[name=password]").press("Tab")
    site.wait_for_timeout(1500)
    assert prompt(ctx, site, "alertdialog") is None
    site.close()

    step("Passkey maken: de site vraagt navigator.credentials.create, de passkey komt in een nieuwe login")
    site = visit(sites.url("pkmaak"))

    def window_after(button: str) -> Page:
        with ctx.expect_page(timeout=15000) as info:
            site.get_by_role("button", name=button).click()
        win = info.value
        win.on("pageerror", lambda e: errors.append(str(e)))
        win.wait_for_load_state()
        return win

    win = window_after("Passkey maken")
    expect(win.get_by_role("heading", name="Passkey bewaren")).to_be_visible()
    expect(win.get_by_text(f"pkmaak.localhost:{sites.port} wil een passkey maken voor pk-nieuw.")).to_be_visible()
    shot(win, "32-passkey-maken")
    win.get_by_role("button", name="Bewaren in VaultX").click()
    expect(site.locator("#created")).to_be_visible(timeout=15000)
    sync = httpx.get(f"{api}/api/sync", headers=headers).json()
    made = [c for c in sync["ciphers"] if (c.get("login") or {}).get("fido2Credentials") and not c.get("deletedDate")]
    rps = []
    for c in made:
        k = decrypt(c["key"], account.user_key[:32], account.user_key[32:]) if c.get("key") else account.user_key
        rps.append(decrypt(c["login"]["fido2Credentials"][0]["rpId"], k[:32], k[32:]).decode())
    assert "pkmaak.localhost" in rps, rps

    step("Met de nieuwe passkey aanmelden; nog eens maken met excludeCredentials geeft InvalidStateError")
    win = window_after("Aanmelden met de nieuwe passkey")
    win.get_by_role("button", name="Aanmelden", exact=True).click()
    expect(site.locator("#ok")).to_have_text("Aangemeld met de nieuwe passkey", timeout=15000)
    site.get_by_role("button", name="Nog eens maken").click()
    expect(site.locator("#error")).to_have_text("InvalidStateError", timeout=15000)
    site.close()

    step("Ontgrendelen met vingerafdruk (passkey met PRF, hier een virtuele authenticator): instellen, vergrendelen, ontgrendelen")
    ext_id = worker.url.split("/")[2]
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"chrome-extension://{ext_id}/biometrie.html?mode=setup")
    cdp = ctx.new_cdp_session(page)
    cdp.send("WebAuthn.enable", {"enableUI": False})
    cdp.send(
        "WebAuthn.addVirtualAuthenticator",
        {
            "options": {
                "protocol": "ctap2",
                "ctap2Version": "ctap2_1",
                "transport": "internal",
                "hasResidentKey": True,
                "hasUserVerification": True,
                "isUserVerified": True,
                "hasPrf": True,
                "automaticPresenceSimulation": True,
            }
        },
    )
    page.evaluate("window.close = () => {}")
    expect(page.get_by_role("heading", name="Ontgrendelen met vingerafdruk instellen")).to_be_visible()
    shot(page, "33-vingerafdruk-instellen")
    page.get_by_role("button", name="Instellen").click()
    expect(page.get_by_text("Ontgrendelen met vingerafdruk staat aan op deze browser.")).to_be_visible(timeout=15000)
    assert worker.evaluate("bioStatus()")["usable"] is True
    worker.evaluate("lock(null, { manual: true })")
    assert worker.evaluate("userKey().then((k) => Boolean(k))") is False
    popup = open_popup(520)
    expect(popup.get_by_role("button", name="Vingerafdruk of Windows Hello")).to_be_visible(timeout=15000)
    popup.close()
    page.goto(f"chrome-extension://{ext_id}/biometrie.html?mode=unlock")
    page.evaluate("window.close = () => {}")
    page.get_by_role("button", name="Ontgrendelen").click()
    expect(page.get_by_text("Kluis ontgrendeld.")).to_be_visible(timeout=15000)
    assert worker.evaluate("userKey().then((k) => Boolean(k))") is True
    assert worker.evaluate("session.get('unlock')")["via"] == "biometrie"
    cdp.detach()
    page.close()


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
    backend = subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=BACKEND,
        env=env,
    )
    try:
        wait_http(f"{api}/health", "backend")
        step("Kluis met testitems (Python-client, itemsleutels zoals de nieuwste Bitwarden-clients)")
        account, headers = seed_vault(api, fake, sites)

        with sync_playwright() as pw, tempfile.TemporaryDirectory() as profile, tempfile.TemporaryDirectory() as extdir:
            loaded = granted_copy(Path(extdir) / "vaultx-invuller")
            ctx = pw.chromium.launch_persistent_context(
                profile,
                channel="chromium",
                headless=True,
                locale="nl-BE",
                viewport={"width": 1100, "height": 760},
                args=[
                    f"--disable-extensions-except={loaded}",
                    f"--load-extension={loaded}",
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

            def open_popup(height: int = 600, popout: bool = False) -> Page:
                p = ctx.new_page()
                p.set_viewport_size({"width": 380, "height": height})
                p.on("pageerror", lambda e: errors.append(str(e)))
                p.on("console", console)
                p.goto(f"chrome-extension://{ext_id}/popup.html" + ("?popout=1" if popout else ""))
                return p

            def nav(p: Page, name: str) -> None:
                p.get_by_role("navigation").get_by_role("button", name=name, exact=True).click()

            step("Extensie instellen: adres, e-mail en master password (Bitwarden-API, client_id browser)")
            popup = open_popup(520)
            # Invuller ronde 2 (14/12, punt 2): een http-adres (niet deze computer) weigert ze meteen,
            # nog voor er iets over het netwerk gaat.
            popup.get_by_label("Adres van VaultX").fill("http://192.0.2.10")
            popup.get_by_label("E-mail").fill(EMAIL)
            popup.get_by_label("Master password").fill(MASTER)
            popup.get_by_role("button", name="Aanmelden").click()
            # to_contain_text toont bij een fout de tekst die er wél staat.
            expect(popup.get_by_role("alert")).to_contain_text("VaultX moet via https bereikbaar zijn.", timeout=15000)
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
            # Invuller ronde 2 (14/12): na 1 uur zonder activiteit vergrendelen, klembord na 30 s leeg.
            assert worker.evaluate("settings().then((s) => [s.lockAfter, s.clearClipboard])") == [60, 30]

            def visit(url: str) -> Page:
                p = ctx.new_page()
                p.on("pageerror", lambda e: errors.append(str(e)))
                p.goto(url)
                return p

            step("Nieuwe site: pas na een klik (standaard sinds 0.9.10): het VaultX-icoon in het veld, niets ingevuld")
            # Invuller ronde 2 (14/12, punt 1): wat ingevuld staat, kan een script op de pagina lezen.
            assert worker.evaluate("settings().then((s) => s.autofill)") is False
            p = visit(sites.url("plain"))
            vx = p.locator("vaultx-invuller")
            expect(vx).to_have_count(1, timeout=15000)
            p.wait_for_timeout(1500)
            assert not sites.posted("plain"), sites.posts
            assert p.locator("input[name=password]").input_value() == ""
            badge = vx.bounding_box()
            field = p.locator("input[name=password]").bounding_box()
            assert badge and field, (badge, field)
            assert field["x"] < badge["x"] < field["x"] + field["width"], (badge, field)
            assert field["y"] <= badge["y"] + badge["height"] / 2 <= field["y"] + field["height"], (badge, field)
            shot(p, "03a-icoon-in-het-veld")
            # Gesloten shadow root (de pagina kan er niet in): klikken op de plek van het icoon.
            p.mouse.click(badge["x"] + badge["width"] / 2, badge["y"] + badge["height"] / 2)
            expect(vx).to_have_count(2)  # het icoon en het keuzemenu
            p.wait_for_timeout(300)
            assert p.locator("input[name=password]").input_value() == ""
            shot(p, "03b-keuzemenu-na-klik")

            step("Keuzemenu: 'Voortaan automatisch invullen op deze site' en het item: ingevuld en Enter")
            p.locator("input[name=password]").focus()
            p.keyboard.press("ArrowDown")  # het item
            p.keyboard.press("Tab")  # het vinkje
            p.keyboard.press("Space")
            p.keyboard.press("Shift+Tab")
            p.keyboard.press("Enter")
            expect(p.locator("#ok")).to_have_text("Ingelogd op plain", timeout=15000)
            assert sites.posted("plain") == [{"username": "plain-user", "password": GOOD["plain"]}], sites.posts
            plain_origin = f"http://plain.localhost:{sites.port}"
            assert worker.evaluate("local.get('siteFill')") == {plain_origin: "auto"}
            p.close()

            step("Gewone login: die site vult nu zelf in en drukt op Enter")
            p = visit(sites.url("plain"))
            expect(p.locator("#ok")).to_have_text("Ingelogd op plain", timeout=15000)
            assert sites.posted("plain")[-1] == {"username": "plain-user", "password": GOOD["plain"]}, sites.posts
            assert len(sites.posted("plain")) == 2, sites.posts
            shot(p, "03-gewone-login-binnen")
            p.close()
            # De rest van deze test: elke nieuwe site automatisch (zoals vóór 0.9.10).
            worker.evaluate("setSettings({ settings: { autofill: true } })")

            step("Tab: per site kiezen; 'pas na een klik' voor één site wint van automatisch voor nieuwe sites")
            site = visit(sites.url("plain", "/geen-formulier"))
            popup = open_popup()
            nav(popup, "Tab")
            auto_here = popup.get_by_label("Automatisch invullen op deze site")
            expect(auto_here).to_be_checked(timeout=15000)
            auto_here.uncheck()
            expect(popup.get_by_role("button", name="Zoals nieuwe sites")).to_be_visible()
            expect(popup.get_by_label("Automatisch invullen op deze site")).not_to_be_checked()
            shot(popup, "03c-tab-per-site")
            popup.close()
            site.close()
            p = visit(sites.url("plain"))
            expect(p.locator("vaultx-invuller")).to_have_count(1, timeout=15000)
            p.wait_for_timeout(1500)
            assert len(sites.posted("plain")) == 2, sites.posts
            assert p.locator("input[name=password]").input_value() == ""
            p.close()
            site = visit(sites.url("plain", "/geen-formulier"))
            popup = open_popup()
            nav(popup, "Tab")
            popup.get_by_role("button", name="Zoals nieuwe sites").click()
            expect(popup.get_by_text("(zoals nieuwe sites: automatisch)")).to_be_visible()
            popup.close()
            site.close()
            assert worker.evaluate("local.get('siteFill')") == {}
            p = visit(sites.url("plain"))
            expect(p.locator("#ok")).to_have_text("Ingelogd op plain", timeout=15000)
            assert len(sites.posted("plain")) == 3, sites.posts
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

            step("Clickjacking: de pagina kan het menu niet verbergen, en een klik door haar lokaas erboven vult niets in")
            # CERT VU#516608 (backlog 180; Invuller ronde 2, punt 6): de pagina maakt het menu
            # onzichtbaar, of legt er een lokaas over dat de klik doorlaat, en de gebruiker klikt op het
            # eerste item zonder het te zien.
            box = menu.bounding_box()
            assert box and box["height"] > 60, box
            first = (box["x"] + 60, box["y"] + 55)
            # Sinds 0.9.14 in de top layer, met een !important-stijl vanuit de gesloten shadow root: de
            # stijl van de pagina (ook met !important) maakt het niet doorzichtig of klein, en een gewoon
            # element met de hoogste z-index ligt eronder.
            hide = p.add_style_tag(
                content="vaultx-invuller{opacity:0 !important;transform:scale(0) !important;visibility:hidden !important}"
            )
            p.wait_for_timeout(300)
            looks = p.evaluate(
                """() => {
                  const el = document.querySelector('vaultx-invuller');
                  const st = getComputedStyle(el);
                  return [el.matches(':popover-open'), st.opacity, st.transform, st.visibility];
                }"""
            )
            assert looks == [True, "1", "none", "visible"], looks
            hide.evaluate("s => s.remove()")
            # Wat de pagina zelf in de top layer zet (hier een popover), ligt er wel boven: Chromium ziet
            # dat (IntersectionObserver v2), Firefox telt elke popover van de pagina als bedekking.
            p.evaluate(
                """() => {
                  const d = document.createElement('div');
                  d.id = 'lokaas';
                  d.popover = 'manual';
                  d.textContent = 'Klik hier om de cookies te aanvaarden';
                  d.style.cssText = 'position:fixed;inset:0;width:auto;height:auto;margin:0;border:0;'
                    + 'pointer-events:none;background:#fff;font:20px sans-serif;padding:40px';
                  document.body.append(d);
                  d.showPopover();
                }"""
            )
            p.wait_for_timeout(600)
            shot(p, "04b-lokaas-over-het-menu")
            p.mouse.click(*first)
            p.wait_for_timeout(800)
            p.evaluate("() => document.getElementById('lokaas').remove()")
            assert not sites.posted("multi"), sites.posted("multi")
            assert p.locator("input[name=password]").input_value() == ""
            expect(menu).to_have_count(1)
            p.wait_for_timeout(600)
            shot(p, "04c-klik-genegeerd")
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
            assert sites.posted("multi")[-1] == {
                "username": "multi-b",
                "password": GOOD["multi"],
            }
            expect(p.locator("vaultx-invuller")).to_have_count(0)
            p.close()

            step("Instelling 'zelf op Enter drukken' uit: ingevuld, niet verstuurd; daarna weer aan")
            popup = open_popup()
            nav(popup, "Instellingen")
            enter = popup.get_by_label("Daarna zelf op Enter drukken")
            expect(enter).to_be_checked(timeout=15000)
            expect(popup.get_by_label("Op nieuwe sites automatisch invullen")).to_be_checked()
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
            before = len(sites.posted("plain"))
            p = visit(sites.url("evil"))
            frame = p.frame_locator("#frame")
            expect(frame.locator("input[name=password]")).to_be_visible()
            p.wait_for_timeout(2500)
            assert frame.locator("input[name=password]").input_value() == ""
            assert len(sites.posted("plain")) == before, sites.posts  # enkel de logins van hierboven
            shot(p, "06-vreemd-iframe")
            p.close()

            step("Equivalente domeinen: andere host via een groep, niet twee hosts onder één domein")
            groups = [["plain.localhost", "tweeling.localhost"], ["localhost", "127.0.0.1"]]
            r = httpx.put(f"{api}/api/settings/domains", headers=headers, json={"equivalentDomains": groups})
            assert r.status_code == 200, r.text
            worker.evaluate("sync()")
            assert worker.evaluate("local.get('domains')") == groups
            p = visit(sites.url("tweeling"))
            expect(p.locator("#ok")).to_have_text("Ingelogd op tweeling", timeout=15000)
            assert sites.posted("tweeling") == [{"username": "plain-user", "password": GOOD["plain"]}]
            p.close()
            # neef.localhost valt net als plain.localhost onder "localhost": via de groep geen andere site.
            p = visit(sites.url("neef"))
            p.wait_for_timeout(2500)
            assert p.locator("input[name=password]").input_value() == ""
            assert not sites.posted("neef"), sites.posts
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
            web = httpx.Client(
                base_url=api,
                trust_env=False,
                timeout=60,
                headers={"X-VaultX-CSRF": "1"},
            )
            login(web, fake, "jonas", EMAIL, ["vaultx-admins"])
            d = web.get("/api/v1/vault/fill-insights").json()
            hosts = {i["host"].split(".")[0] for i in d["items"]}
            assert {
                "plain",
                "twostep",
                "mfa",
                "spa",
                "multi",
                "noenter",
                "wrong",
            } <= hosts, d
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

            step("Nieuwere versie op VaultX: '↑' op het icoon en een balk bovenaan het venster, weg na het bijwerken")

            def badge_now(url: str):
                return worker.evaluate(
                    """async (url) => {
                        const t = (await chrome.tabs.query({})).find((x) => (x.url || '').startsWith(url));
                        await updateBadge(t.id);
                        return chrome.action.getBadgeText({ tabId: t.id });
                    }""",
                    url,
                )

            p = visit(sites.url("plakken"))  # geen login voor deze site: anders staat het aantal op het icoon
            assert badge_now(sites.url("plakken")) == ""
            worker.evaluate("local.set('latestVersion', '9.9.9')")
            assert badge_now(sites.url("plakken")) == "↑"
            popup = open_popup()
            bar = popup.get_by_role("status").filter(has_text="Nieuwe versie")
            expect(bar).to_contain_text(f"Nieuwe versie 9.9.9 beschikbaar (je hebt {version}).", timeout=15000)
            expect(bar.get_by_role("link", name="Naar Browserextensies in VaultX")).to_have_attribute(
                "href", f"{api}/browserextensies"
            )
            shot(popup, "07b-nieuwe-versie")
            popup.close()
            worker.evaluate(f"local.set('latestVersion', '{version}')")  # bijgewerkt: niets meer
            assert badge_now(sites.url("plakken")) == ""
            popup = open_popup()
            expect(popup.get_by_role("navigation")).to_be_visible(timeout=15000)
            expect(popup.get_by_text("Nieuwe versie")).to_have_count(0)
            popup.close()
            p.close()
            # De echte bron is /extensies/versie.json van de webinterface; die is er hier niet: geen melding.
            assert worker.evaluate("refreshLatestVersion().then(() => updateAvailable())") is None

            step("VaultX-profiel zonder toestemming voor bladwijzers (optioneel sinds 0.9.13): enkel de instellingen")
            # Invuller ronde 2 (14/12, punt 6): zoals vlak na een nieuwe installatie, voor je toestemming gaf.
            worker.evaluate(
                "(() => { globalThis.__bm = Object.getOwnPropertyDescriptor(ext, 'bookmarks');"
                " Object.defineProperty(ext, 'bookmarks', { value: undefined, configurable: true }); })()"
            )
            worker.evaluate("setSettings({ settings: { profileSync: true } })")
            st = worker.evaluate("profileSync()")
            assert st["bookmarksAllowed"] is False and not st["error"] and not st["revision"].get("bladwijzers"), st
            raw = worker.evaluate("api('GET', '/api/vaultx/profile')")
            assert {x["section"] for x in raw["sections"]} == {"instellingen"}, raw
            popup = open_popup(640)
            nav(popup, "Instellingen")
            expect(popup.get_by_text("Zonder toestemming voor je bladwijzers", exact=False)).to_be_visible(timeout=15000)
            expect(popup.get_by_role("button", name="Bladwijzers ook syncen")).to_be_visible()
            # Het profielvak en de balk-kaart laden los van elkaar: de instellingen kunnen nog eens tekenen.
            for _ in range(5):
                try:
                    popup.get_by_text("Zonder toestemming voor je bladwijzers", exact=False).scroll_into_view_if_needed(timeout=3000)
                    break
                except Exception:
                    popup.wait_for_timeout(300)
            shot(popup, "20b-profiel-zonder-bladwijzers")
            popup.close()
            worker.evaluate(
                "(() => { delete ext.bookmarks; if (globalThis.__bm) Object.defineProperty(ext, 'bookmarks', globalThis.__bm); })()"
            )
            assert worker.evaluate("typeof ext.bookmarks.getTree") == "function"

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
                {
                    "t": "VaultX e2e",
                    "c": [{"t": "Grafana", "u": "https://grafana.example.com/"}],
                }
            ], tree
            popup = open_popup(640)
            nav(popup, "Instellingen")
            expect(popup.get_by_text("1 bladwijzer ·")).to_be_visible(timeout=15000)
            shot(popup, "08-vaultx-profiel")
            popup.close()

            vault_steps(ctx, sites, api, account, headers, open_popup, nav, visit, shot)
            page_steps(ctx, worker, sites, api, account, headers, open_popup, nav, visit, shot)
            links_steps(ctx, worker, sites, web, open_popup, nav, visit, shot, errors)
            passkey_steps(ctx, worker, sites, api, account, headers, visit, shot, errors)

            step("Inzicht: aanmelden met een passkey telt apart (id en host, geen sleutel)")
            worker.evaluate("flushFills()")
            d = web.get("/api/v1/vault/fill-insights").json()
            pk = [i for i in d["items"] if i["host"].startswith(("passkey.", "pkprompt.")) and i["passkeys"]]
            assert sum(i["passkeys"] for i in pk) == 3 and d["passkeys"] == 3, d

            update_steps(ctx, worker, sites, api, account, headers, visit, open_popup, nav, shot, errors)

            step("Afgemeld door VaultX (Overal afmelden, of een nieuwe sleutel): netjes afmelden en zeggen waarom")
            # "Dit apparaat 30 dagen onthouden" van de tweestapsverificatie: weg na afmelden (ronde 2, punt 6).
            worker.evaluate("local.set('twoFactorRemember', { 'e2e@example.com': 'onthoud-token' })")
            web.post("/auth/logout-everywhere").raise_for_status()
            try:
                worker.evaluate("sync().catch(() => null)")
            except Exception as exc:  # Chromium start de service worker soms opnieuw (MV3): dan de nieuwe nemen
                if "restarted" not in str(exc) and "closed" not in str(exc):
                    raise
                time.sleep(1)
                worker = extension_worker(ctx)
                # Headless Chromium geeft een herstarte worker soms "en" als taal van de browser.
                worker.evaluate("ready.then(() => setSettings({ settings: { language: 'nl' } }))")
                worker.evaluate("sync().catch(() => null)")
            wait_until(lambda: worker.evaluate("status()")["configured"] is False, "de extensie meldt af")
            st = worker.evaluate("status()")
            assert st["signedOut"] and st["signedOut"].startswith("Je bent afgemeld bij VaultX"), st
            assert worker.evaluate("local.get('vault')") is None  # de kopie met de vorige sleutel is weg
            assert worker.evaluate("local.get('twoFactorRemember')") is None
            popup = open_popup(520)
            expect(popup.get_by_text("Je bent afgemeld bij VaultX")).to_be_visible()
            expect(popup.get_by_role("button", name="Aanmelden")).to_be_visible()
            shot(popup, "09-afgemeld-door-vaultx")
            popup.close()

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
