"""End-to-end test SSO stap 2: de LDAP-outpost van Authentik, opgezet door VaultX, met echte Authentik.

Wat het doet:

1. In Authentik (met het beheertoken): een serviceaccount met enkel de rechten uit
   docs/ldap-outpost.md, een API-token daarvoor, de groep ``vaultx:<org>`` en gebruiker
   alice (lid) en eve (geen lid).
2. De VaultX-backend start met het token van het serviceaccount. Via de API:
   - dry-run: nog niets gewijzigd in Authentik;
   - opzetten: LDAP-provider, applicatie, bind-account met enkel zoekrecht, bindingen en outpost;
   - het compose-fragment opvragen en (met --docker-network) de outpost-container starten
     zoals de beheerder dat met de hand doet;
   - de testknop: het bind-account bindt en ziet alice; alice bindt met haar wachtwoord,
     eve wordt geweigerd;
   - FR-606: alice logt in VaultX in via LDAP en wordt lid van de organisatie (groepensync);
   - weghalen: provider, applicatie, bind-account en outpost zijn weg in Authentik.

    cd backend && python ../e2e/ldap_outpost_e2e.py --authentik http://localhost:9000 \\
        --authentik-token <beheertoken> --docker-network ak --authentik-internal http://ak-server:9000

Zonder --docker-network stopt de test na het opzetten (geen outpost-container, geen bind).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "e2e"))

import authentik_npm_e2e  # noqa: E402
from authentik_npm_e2e import PASSWORD, Authentik  # noqa: E402
from bitwarden_e2e import free_port, login, step  # noqa: E402

from tests.fake_oidc import FakeOIDCProvider  # noqa: E402

DB = os.environ.get("VAULTX_DATABASE_URL", "postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_test")
CSRF = {"X-VaultX-CSRF": "1"}
CONTAINER = "vaultx-ldap-e2e"
# Rechten van het serviceaccount: exact de lijst uit docs/ldap-outpost.md (bovenop docs/npm.md).
LDAP_PERMISSIONS = [
    "authentik_providers_ldap.view_ldapprovider",
    "authentik_providers_ldap.add_ldapprovider",
    "authentik_providers_ldap.delete_ldapprovider",
    "authentik_outposts.add_outpost",
    "authentik_outposts.delete_outpost",
    "authentik_outposts.view_outpostserviceconnection",
    "authentik_core.view_user",
    "authentik_core.add_user",
    "authentik_core.delete_user",
    "authentik_rbac.view_role",
    "authentik_rbac.add_role",
    "authentik_rbac.change_role",
    "authentik_rbac.delete_role",
    "authentik_rbac.assign_role_permissions",
    "authentik_core.add_token",
    "authentik_core.view_token",
    "authentik_core.view_token_key",
]
authentik_npm_e2e.PERMISSIONS = [*authentik_npm_e2e.PERMISSIONS, *LDAP_PERMISSIONS]


def docker(*args: str, check: bool = True) -> str:
    r = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)  # noqa: S603,S607
    if check and r.returncode:
        raise SystemExit(f"docker {' '.join(args[:2])}: {r.stderr.strip()}")
    return r.stdout


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--authentik", default="http://localhost:9000")
    ap.add_argument("--authentik-token", required=True, help="beheertoken (enkel voor de voorbereiding)")
    ap.add_argument("--docker-network", help="start de outpost-container in dit docker-netwerk")
    ap.add_argument("--authentik-internal", help="Authentik zoals de outpost-container het bereikt")
    ap.add_argument("--ldap-port", type=int, default=3389)
    args = ap.parse_args()
    authentik = args.authentik.rstrip("/")

    slug = f"ldap{int(time.time())}"
    ak = Authentik(authentik, args.authentik_token)
    step("Authentik voorbereiden: serviceaccount met beperkte rechten, groep en gebruikers")
    ak.wait_ready("default-authentication-flow")
    sa_token = ak.service_account_token("vaultx-ldap-e2e")
    member = ak.ensure_group(f"vaultx:{slug}")
    ak.ensure_user(f"alice-{slug}", [member["pk"]])
    ak.ensure_user(f"eve-{slug}", [])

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
        "VAULTX_AUTHENTIK_API_TOKEN": sa_token,
        "VAULTX_AUTHENTIK_PUBLIC_URL": authentik,
    }
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
    backend = subprocess.Popen(  # noqa: S603 - vaste argumenten
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=BACKEND,
        env=env,
    )
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{base}/health", trust_env=False).status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.2)
        else:
            raise SystemExit("backend start niet")

        admin = httpx.Client(base_url=base, trust_env=False, timeout=120, headers=CSRF)
        login(admin, fake, "admin-ldap-e2e", "admin-ldap-e2e@example.com", ["vaultx-admins"])
        org = admin.post("/api/v1/organizations", json={"slug": slug, "name": "LDAP e2e"}).raise_for_status()
        lbase = f"/api/v1/organizations/{org.json()['id']}/ldap"
        state = admin.get(lbase).raise_for_status().json()
        assert state["configured"] and state["setup"] is None, state
        base_dn = state["suggested_base_dn"]
        body = {
            "base_dn": base_dn,
            "access": "organization",
            "ldap_url": f"ldap://127.0.0.1:{args.ldap_port}",
        }

        step("Dry-run: nog niets gewijzigd")
        plan = admin.post(f"{lbase}/preview", json=body).raise_for_status().json()
        for c in plan["checks"]:
            print(f"      [{c['level']}] {c['message']}")
        assert plan["can_apply"], plan
        for s in plan["steps"]:
            print(f"      - {s}")
        assert not [p for p in ak.get("/providers/ldap/") if p["name"].startswith("VaultX LDAP")]

        step("Opzetten: LDAP-provider, applicatie, bind-account met enkel zoekrecht en outpost")
        r = admin.post(lbase, json=body)
        assert r.status_code == 201, r.text
        setup = r.json()
        provider = ak.one("/providers/ldap/", name=setup["provider_name"])
        assert provider and provider["base_dn"] == base_dn, provider
        akapp = ak.one("/core/applications/", slug=setup["application_slug"], superuser_full_list="true")
        assert akapp is not None and akapp["provider"] == provider["pk"], akapp
        outpost = ak.one("/outposts/instances/", name__iexact=setup["outpost_name"]) or next(
            o for o in ak.get("/outposts/instances/") if o["pk"] == setup["outpost_pk"]
        )
        assert outpost["type"] == "ldap" and outpost["providers"] == [provider["pk"]], outpost
        bind_user = ak.one("/core/users/", username=setup["bind_username"])
        assert bind_user and bind_user["type"] == "service_account", bind_user
        print(f"    bind DN {setup['bind_dn']}")

        if not args.docker_network:
            step("Geen --docker-network: outpost-container en bindtest overgeslagen")
        else:
            step("Outpost-container starten met het compose-fragment uit VaultX")
            dep = admin.get(f"{lbase}/deployment").raise_for_status().json()
            compose = dep["compose"]
            assert compose, dep
            token = re.search(r"AUTHENTIK_TOKEN: (\S+)", compose).group(1)
            image = re.search(r"image: (\S+)", compose).group(1)
            print(f"    image {image}")
            docker("rm", "-f", CONTAINER, check=False)
            docker(
                "run", "-d", "--name", CONTAINER, "--network", args.docker_network,
                "-p", f"{args.ldap_port}:3389",
                "-e", f"AUTHENTIK_HOST={args.authentik_internal or authentik}",
                "-e", "AUTHENTIK_INSECURE=true",
                "-e", f"AUTHENTIK_TOKEN={token}",
                image,
            )  # fmt: skip

            step("Testknop: bind-account bindt en ziet alice, alice bindt, eve niet")
            res: dict = {}
            for _ in range(60):
                res = admin.post(f"{lbase}/test", json={}).raise_for_status().json()
                if res["ok"]:
                    break
                time.sleep(3)
            print(f"    {res.get('message')}")
            assert res["ok"], res
            assert f"alice-{slug}" in res["sample_users"] or res["users"] >= 1, res
            res = admin.post(f"{lbase}/test", json={"username": f"alice-{slug}", "password": PASSWORD}).json()
            assert res["user_ok"] is True, res
            res = admin.post(f"{lbase}/test", json={"username": f"eve-{slug}", "password": PASSWORD}).json()
            assert res["user_ok"] is False, res
            res = admin.post(f"{lbase}/test", json={"username": f"alice-{slug}", "password": "fout"}).json()
            assert res["user_ok"] is False, res
            step("FR-606: alice logt in VaultX in via LDAP en komt in de organisatie (groepensync)")
            methods = httpx.get(f"{base}/auth/methods", trust_env=False).json()
            assert methods["ldap"], methods
            alice = httpx.Client(base_url=base, trust_env=False, timeout=60, headers=CSRF)
            r = alice.post("/auth/ldap", json={"login": f"alice-{slug}", "password": PASSWORD})
            assert r.status_code == 200, r.text
            me = alice.get("/api/v1/me").raise_for_status().json()
            assert me["username"] == f"alice-{slug}", me
            assert [m["organization_id"] for m in me["memberships"]] == [org.json()["id"]], me
            r = httpx.post(
                f"{base}/auth/ldap",
                json={"login": f"alice-{slug}", "password": "fout"},
                headers=CSRF,
                trust_env=False,
            )
            assert r.status_code == 401, r.text
            health = admin.get(f"{lbase}/deployment").json()["health"]
            assert health, "de outpost meldt zich bij Authentik"
            print(f"    outpost gezien: {health[0].get('hostname')} versie {health[0].get('version')}")

            step("Systeemstatus: controle ldap bindt en ziet de outpost draaien in Authentik (backlog 189)")
            r = admin.get("/api/v1/system/checks", params={"only": "ldap"})
            assert r.status_code == 200, r.text
            found = [(f["level"], f["message"]) for f in r.json()["findings"] if f["check"] == "ldap"]
            for level, message in found:
                print(f"    {level}: {message}")
            assert not [f for f in found if f[0] in ("fail", "warn")], found
            assert any(lvl == "ok" and "Bind gelukt" in msg for lvl, msg in found), found
            assert any(lvl == "ok" and "draaiende instantie" in msg for lvl, msg in found), found

        step("Weghalen: alles in Authentik opgeruimd")
        r = admin.post(f"{lbase}/remove", json={})
        assert r.status_code == 200 and r.json() is None, r.text
        assert ak.one("/providers/ldap/", name=setup["provider_name"]) is None
        apps = ak.get("/core/applications/", slug=setup["application_slug"], superuser_full_list="true")
        assert not apps, apps
        assert ak.one("/core/users/", username=setup["bind_username"]) is None
        assert not [o for o in ak.get("/outposts/instances/") if o["pk"] == setup["outpost_pk"]]
        step("OK: LDAP-outpost opgezet, getest en opgeruimd door VaultX")
    finally:
        if args.docker_network:
            if sys.exc_info()[0] is not None:
                print(docker("logs", "--tail", "40", CONTAINER, check=False))
            docker("rm", "-f", CONTAINER, check=False)
        backend.terminate()
        try:
            backend.wait(timeout=10)
        except subprocess.TimeoutExpired:
            backend.kill()


if __name__ == "__main__":
    main()
    # Alle stappen zijn geslaagd. Bij het afsluiten van de interpreter crasht soms een C-extensie
    # (segfault, exit 139) nadat "OK" al gemeld is; os._exit slaat die opruimronde over.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
