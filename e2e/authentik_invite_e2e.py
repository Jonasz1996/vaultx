"""End-to-end: iemand uitnodigen via Authentik (backlog 261, plugin uitnodigen), tegen echte Authentik.

    cd backend && python ../e2e/authentik_invite_e2e.py --authentik http://localhost:9000 \\
        --authentik-token <beheertoken> [--screenshots map]

1. Importeert ``deploy/authentik/vaultx-uitnodiging.yaml`` (de inschrijvingsflow) zoals in
   docs/teams-authentik.md. Het token van VaultX is een serviceaccount met enkel de rechten van de rol
   "VaultX uitnodigen" uit ``deploy/authentik/vaultx-rechten.yaml``.
2. De VaultX-backend (nep-OIDC voor de aanmelding van de beheerder): plugin aan, organisatie en team. De
   kaart zegt dat de groep van het team ontbreekt en weigert dan een uitnodiging; met de groep erbij maakt
   VaultX een uitnodiging met e-mail en naam. Het token van de link staat in geen lijst en geen auditregel.
3. Chromium opent de link: het formulier van Authentik heeft e-mail en naam al ingevuld. Na het
   inschrijven bestaat de gebruiker in Authentik, in de groep van het team, en is de uitnodiging weg
   (één keer te gebruiken). Dezelfde link een tweede keer: Authentik weigert.
4. Een tweede uitnodiging intrekken: weg in Authentik. De blueprint uit VaultX (Nederlandse teksten)
   importeert ook.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "e2e"))

from authentik_npm_e2e import Authentik  # noqa: E402
from bitwarden_e2e import free_port, login, step  # noqa: E402

from tests.fake_oidc import FakeOIDCProvider  # noqa: E402

DB = os.environ.get("VAULTX_DATABASE_URL", "postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_test")
FLOW = ROOT / "deploy" / "authentik" / "vaultx-uitnodiging.yaml"
CSRF = {"X-VaultX-CSRF": "1"}
PASSWORD = "invite-e2e-Wachtwoord-123"
STAMP = int(time.time())
SLUG = f"uitnodiging-e2e-{STAMP}"
NEWCOMER = f"kim-uitnodiging-{STAMP}"
EMAIL = f"kim-{STAMP}@example.com"

# Alle tekst van de pagina, ook in de shadow DOM van de webcomponenten van Authentik.
PAGE_TEXT = """() => {
  const walk = (n) => {
    let t = "";
    for (const c of n.childNodes) {
      if (c.nodeType === 3) t += c.textContent + " ";
      else if (c.nodeType === 1) { t += walk(c); if (c.shadowRoot) t += walk(c.shadowRoot); }
    }
    return t;
  };
  return walk(document.body);
}"""


def import_blueprint(ak: Authentik, name: str, content: bytes) -> None:
    r = ak.c.post("/managed/blueprints/import/", files={"file": (name, content, "application/x-yaml")})
    r.raise_for_status()
    result = r.json()
    if not result.get("success"):
        for log in result.get("logs") or []:
            print("   ", log.get("log_level"), log.get("event"), log.get("attributes") or "")
        raise SystemExit(f"{name} is niet geïmporteerd (zie de log hierboven)")


def invite_role_rights() -> list[str]:
    sys.path.insert(0, str(BACKEND / "tests"))
    from test_authentik_rechten import roles

    return sorted(roles()["VaultX uitnodigen"])


def start_backend(authentik: str, token: str) -> tuple[subprocess.Popen, str, FakeOIDCProvider]:
    fake = FakeOIDCProvider()
    fake.start()
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "e2e-secret-key-e2e-secret-key-0123456789",
        "VAULTX_PUBLIC_URL": base,
        "VAULTX_OIDC_ISSUER": fake.issuer,
        "VAULTX_OIDC_AUTO_CREATE": "true",
        "VAULTX_OIDC_NEW_ACCOUNTS": "true",
        "VAULTX_OIDC_CLIENT_ID": fake.client_id,
        "VAULTX_OIDC_CLIENT_SECRET": fake.client_secret,
        "VAULTX_COOKIE_SECURE": "false",
        "VAULTX_NPM_SYNC_INTERVAL_MINUTES": "0",
        "VAULTX_LOG_LEVEL": "WARNING",
        "VAULTX_AUTHENTIK_API_URL": authentik,
        "VAULTX_AUTHENTIK_API_TOKEN": token,
        # De link wijst naar Authentik zelf, niet naar de nep-OIDC van de aanmelding.
        "VAULTX_AUTHENTIK_PUBLIC_URL": authentik,
    }
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
    backend = subprocess.Popen(  # noqa: S603 - vaste argumenten
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=BACKEND,
        env=env,
    )
    for _ in range(100):
        try:
            if httpx.get(f"{base}/health", trust_env=False).status_code == 200:
                return backend, base, fake
        except httpx.TransportError:
            time.sleep(0.2)
    backend.terminate()
    raise SystemExit("backend start niet")


def sign_up(link: str, shots: Path | None) -> None:
    """De nieuwe persoon opent de link en maakt een account; dezelfde link werkt daarna niet meer."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context().new_page()
        page.goto(link)
        try:
            page.wait_for_selector("input[name=username]", timeout=60000)
        except Exception:
            print("    formulier niet gevonden op", page.url, page.evaluate(PAGE_TEXT)[:500])
            if shots:
                page.screenshot(path=str(shots / "fout.png"))
            raise
        # Vooraf ingevuld uit de uitnodiging (vaste gegevens); de persoon kan ze nog aanpassen.
        assert page.input_value("input[name=email]") == EMAIL, page.input_value("input[name=email]")
        assert page.input_value("input[name=name]") == "Kim Uitnodiging", page.input_value("input[name=name]")
        print("    formulier van Authentik met e-mail en naam ingevuld")
        if shots:
            page.screenshot(path=str(shots / "uitnodiging-formulier.png"))
        page.fill("input[name=username]", NEWCOMER)
        page.fill("input[name=password]", PASSWORD)
        page.fill("input[name=password_repeat]", PASSWORD)
        page.get_by_role("button", name="Continue").click()
        try:
            page.wait_for_url("**/if/user/**", timeout=60000)
        except Exception:
            print("    niet aangemeld na het inschrijven:", page.url, page.evaluate(PAGE_TEXT)[:500])
            if shots:
                page.screenshot(path=str(shots / "fout.png"))
            raise
        print(f"    {NEWCOMER}: ingeschreven en aangemeld in Authentik")
        if shots:
            page.screenshot(path=str(shots / "uitnodiging-aangemeld.png"))
        page.context.close()

        again = browser.new_context().new_page()
        again.goto(link)
        again.wait_for_function(
            f"() => /invalid invite|invite not found|ongeldige uitnodiging/i.test(({PAGE_TEXT})())",
            timeout=60000,
        )
        assert again.locator("input[name=username]").count() == 0
        print("    dezelfde link een tweede keer: Authentik weigert")
        if shots:
            again.screenshot(path=str(shots / "uitnodiging-gebruikt.png"))
        browser.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--authentik", default="http://localhost:9000")
    ap.add_argument("--authentik-token", required=True, help="beheertoken (enkel voor de voorbereiding en controle)")
    ap.add_argument("--screenshots", type=Path)
    args = ap.parse_args()
    url = args.authentik.rstrip("/")
    shots = args.screenshots
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    ak = Authentik(url, args.authentik_token)
    ak.wait_ready("default-authentication-flow")

    step("Blueprint met de inschrijvingsflow importeren zoals in docs/teams-authentik.md")
    import_blueprint(ak, FLOW.name, FLOW.read_bytes())
    flow = ak.one("/flows/instances/", slug="vaultx-uitnodiging")
    assert flow is not None and flow["designation"] == "enrollment", flow
    print("    flow vaultx-uitnodiging staat in Authentik")
    sa_token = ak.service_account_token("vaultx-uitnodiging-e2e", invite_role_rights())
    print("    serviceaccount met enkel de rechten van de rol VaultX uitnodigen")

    backend, base, _fake = start_backend(url, sa_token)
    try:
        step("VaultX: plugin aan, organisatie en team, de kaart zonder groep")
        admin = httpx.Client(base_url=base, trust_env=False, timeout=120, headers=CSRF)
        login(admin, _fake, "admin-uitnodiging-e2e", "admin-uitnodiging-e2e@example.com", ["vaultx-admins"])
        admin.put("/api/v1/plugins", json={"changes": {"uitnodigen": True}}).raise_for_status()
        org = admin.post("/api/v1/organizations", json={"slug": SLUG, "name": "Uitnodiging e2e"})
        org_id = org.raise_for_status().json()["id"]
        team = admin.post(f"/api/v1/organizations/{org_id}/teams", json={"slug": "ops", "name": "Ops"})
        team_id = team.raise_for_status().json()["id"]
        invites = f"/api/v1/organizations/{org_id}/authentik-invites"
        group_name = f"vaultx:{SLUG}/ops"
        status = admin.get(invites, params={"team_id": team_id}).raise_for_status().json()
        assert status["authentik"] and status["flow"] and status["error"] is None, status
        assert status["group"] == group_name and not status["group_exists"], status
        r = admin.post(invites, json={"team_id": team_id, "days": 1})
        assert r.status_code == 422 and "bestaat nog niet" in r.text, (r.status_code, r.text)
        print("    groep ontbreekt: VaultX zegt het en maakt geen uitnodiging")

        step("Uitnodiging maken: de link staat enkel in het antwoord")
        group = ak.ensure_group(group_name)
        body = {"team_id": team_id, "days": 1, "email": EMAIL, "name": "  Kim   Uitnodiging "}
        made = admin.post(invites, json=body).raise_for_status().json()
        prefix = f"{url}/if/flow/vaultx-uitnodiging/?itoken="
        assert made["link"].startswith(prefix) and made["group"] == group_name, made
        token = made["link"][len(prefix) :]
        stored = ak.one("/stages/invitation/invitations/", name=made["name"])
        assert stored is not None and stored["pk"] == token and stored["single_use"], stored
        assert stored["fixed_data"] == {"vaultx_groups": [group_name], "email": EMAIL, "name": "Kim Uitnodiging"}, (
            stored["fixed_data"]
        )
        status = admin.get(invites, params={"team_id": team_id}).raise_for_status().json()
        assert status["group_exists"] and [i["name"] for i in status["invites"]] == [made["name"]], status
        assert status["invites"][0]["email"] == EMAIL and token not in json.dumps(status), status
        audit = admin.get("/api/v1/audit", params={"action": "authentik_invite.", "limit": 20}).json()["items"]
        assert [a["action"] for a in audit] == ["authentik_invite.create"], audit
        assert token not in json.dumps(audit), audit
        print(f"    {made['name']}: één keer te gebruiken, in de lijst en de auditlog zonder token")

        step("Inschrijven met de link in Chromium")
        sign_up(made["link"], shots)
        user = ak.one("/core/users/", username=NEWCOMER)
        assert user is not None and user["email"] == EMAIL and user["name"] == "Kim Uitnodiging", user
        assert group["pk"] in user["groups"], (group["pk"], user["groups"])
        assert user["is_active"] and user["type"] == "internal", user
        assert ak.one("/stages/invitation/invitations/", name=made["name"]) is None
        status = admin.get(invites, params={"team_id": team_id}).raise_for_status().json()
        assert status["invites"] == [], status
        print(f"    {NEWCOMER} staat in Authentik in {group_name}; de uitnodiging is weg")

        step("Een uitnodiging intrekken, en de blueprint uit VaultX importeren")
        second = admin.post(invites, json={"team_id": team_id, "days": 30}).raise_for_status().json()
        assert ak.one("/stages/invitation/invitations/", name=second["name"]) is not None
        r = admin.delete(f"{invites}/{second['name']}", params={"team_id": team_id})
        assert r.status_code == 204, (r.status_code, r.text)
        assert ak.one("/stages/invitation/invitations/", name=second["name"]) is None
        r = admin.delete(f"{invites}/{second['name']}", params={"team_id": team_id})
        assert r.status_code == 404, (r.status_code, r.text)
        audit = admin.get("/api/v1/audit", params={"action": "authentik_invite.", "limit": 20}).json()["items"]
        assert sorted(a["action"] for a in audit) == sorted(
            ["authentik_invite.create", "authentik_invite.create", "authentik_invite.revoke"]
        ), audit
        print("    ingetrokken: weg in Authentik, een tweede keer intrekken geeft 404")
        nl = admin.get("/api/v1/authentik-invites/blueprint", params={"lang": "nl"}).raise_for_status()
        assert "title: Maak je account" in nl.text and "label: Wachtwoord" in nl.text, nl.text[:300]
        import_blueprint(ak, "vaultx-uitnodiging.yaml", nl.content)
        print("    blueprint met Nederlandse teksten uit VaultX: geïmporteerd")
        # Terug naar het bestand uit de repo (Engels), zoals de docs het beschrijven.
        import_blueprint(ak, FLOW.name, FLOW.read_bytes())
    finally:
        backend.terminate()
        backend.wait(timeout=30)

    # Opruimen: de gebruiker en de groep van deze test (de flow mag blijven).
    for u in ak.get("/core/users/", username=NEWCOMER):
        ak.c.delete(f"/core/users/{u['pk']}/")
    for g in ak.get("/core/groups/", search=SLUG):
        ak.c.delete(f"/core/groups/{g['pk']}/")
    print("OK: uitnodigen via Authentik werkt")


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPStatusError as exc:
        raise SystemExit(f"{exc.request.method} {exc.request.url}: {exc.response.status_code} {exc.response.text[:500]}")
