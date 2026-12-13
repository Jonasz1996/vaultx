"""End-to-end: de blueprint met de rechten van VaultX in echte Authentik (backlog 236).

    cd backend && python ../e2e/authentik_rechten_e2e.py --authentik http://localhost:9000 \\
        --authentik-token <beheertoken>

1. Importeert ``deploy/authentik/vaultx-rechten.yaml`` zoals in docs/toegang.md (Blueprints >
   Import) en kijkt na dat elke rol in Authentik precies de rechten uit het bestand heeft: een naam
   die deze Authentik-versie niet kent, laat de import falen.
2. Maakt een API-token voor het serviceaccount ``vaultx-serviceaccount`` (enkel de rol VaultX) en
   doet daarmee wat VaultX doet: de kaarten op Toegang en de opruimlijst lezen zonder ontbrekende
   rechten, Teams naar Authentik (groep maken, iemand erin en eruit) en SSO-beheer (app aanpassen,
   groep binden en weer los).
3. Een herstellink lukt enkel met de rol "VaultX herstellink" erbij.

Een tweede keer importeren verandert niets aan de groep en het serviceaccount (state: created).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "e2e"))

from authentik_npm_e2e import Authentik  # noqa: E402
from bitwarden_e2e import step  # noqa: E402

BLUEPRINT = ROOT / "deploy" / "authentik" / "vaultx-rechten.yaml"
SA = "vaultx-serviceaccount"
TOKEN_ID = "vaultx-rechten-e2e"
SUFFIX = f"rechten-e2e-{int(time.time())}"


def blueprint_roles() -> dict[str, set[str]]:
    sys.path.insert(0, str(BACKEND / "tests"))
    from test_authentik_rechten import roles

    return {name: set(perms) for name, perms in roles().items()}


def import_blueprint(ak: Authentik) -> None:
    r = ak.c.post(
        "/managed/blueprints/import/",
        files={"file": (BLUEPRINT.name, BLUEPRINT.read_bytes(), "application/x-yaml")},
    )
    r.raise_for_status()
    result = r.json()
    if not result.get("success"):
        for log in result.get("logs") or []:
            print("   ", log.get("log_level"), log.get("event"), log.get("attributes") or "")
        raise SystemExit("De blueprint is niet geïmporteerd (zie de log hierboven)")


def role_rights(ak: Authentik, role_pk: str) -> set[str]:
    out: set[str] = set()
    page = 1
    while True:
        r = ak.c.get("/rbac/permissions/", params={"role": role_pk, "page_size": 100, "page": page})
        data = r.raise_for_status().json()
        out |= {f"{p['app_label']}.{p['codename']}" for p in data["results"]}
        if not data["pagination"].get("next"):
            return out
        page += 1


def sa_token(ak: Authentik) -> tuple[dict, str]:
    user = ak.one("/core/users/", username=SA)
    assert user is not None, "de blueprint maakte geen serviceaccount"
    assert user["type"] == "service_account", user["type"]
    if ak.one("/core/tokens/", identifier=TOKEN_ID) is None:
        body = {"identifier": TOKEN_ID, "intent": "api", "user": user["pk"], "expiring": False}
        ak.c.post("/core/tokens/", json=body).raise_for_status()
    key = ak.c.get(f"/core/tokens/{TOKEN_ID}/view_key/").raise_for_status().json()["key"]
    return user, key


async def as_vaultx(url: str, token: str, member_pk: int) -> None:
    """Wat VaultX met zijn token doet, met enkel de rol VaultX."""
    from app.services import (
        authentik_app_mfa,
        authentik_cleanup,
        authentik_inactive,
        authentik_mfa,
        authentik_reputation,
        authentik_sessions,
        authentik_tokens,
    )
    from app.services.authentik_client import AuthentikClient, AuthentikError

    async with AuthentikClient(url, token) as client:
        for name, collect in (
            ("Tweede factor in Authentik", authentik_mfa.collect),
            ("Tweede factor per app", authentik_app_mfa.collect),
            ("Wie is aangemeld", authentik_sessions.collect),
            ("Tokens die nooit verlopen", authentik_tokens.collect),
            ("Mislukte aanmeldingen", authentik_reputation.collect),
        ):
            result = await collect(client, url)
            assert not result.get("missing_rights") and not result.get("error"), (name, result)
            print(f"    {name}: gelezen zonder ontbrekende rechten")
        # Lang niet aangemeld (backlog 278): de echte velden last_login, type en is_superuser.
        people = await authentik_inactive.read_people(client)
        inactive = authentik_inactive.collect(people, {}, url, datetime.now(UTC))
        assert inactive["checked"] >= 1 and all(p.get("type") for p in people), inactive
        assert all(u["username"] != SA for u in inactive["inactive"]), "serviceaccount in de lijst"
        print(f"    Lang niet aangemeld: {len(inactive['inactive'])} van {inactive['checked']} gelezen")
        cleanup = await authentik_cleanup.collect(client, public_base=url, own=None, active=set(), removed={})
        # Elke lijst die niet te lezen is, wordt een waarschuwing; enkel die over de bewaartijd mag.
        assert not [w for w in cleanup["warnings"] if "bewaart gebeurtenissen" not in w], cleanup["warnings"]
        print("    Opruimen in Authentik: gelezen zonder ontbrekende rechten")

        # Teams naar Authentik en Toegang aanvragen: add_user_to_group, niet change_group.
        group = await client.create_group(f"vaultx:{SUFFIX}")
        await client.add_user_to_group(str(group["pk"]), member_pk)
        found = await client.list_all("/core/groups/", {"name": group["name"], "include_users": "true"})
        assert member_pk in [int(u) for u in found[0]["users"]], found
        await client.remove_user_from_group(str(group["pk"]), member_pk)
        print("    Teams naar Authentik: groep gemaakt, lid erin en eruit")

        # SSO-beheer: adres van een app aanpassen en een groep binden en weer losmaken.
        app = await client.create_application({"name": SUFFIX, "slug": SUFFIX})
        await client.update_application(SUFFIX, {"meta_launch_url": "https://app.example.com/"})
        binding = await client.create_binding(str(app["pk"]), str(group["pk"]), 0)
        await client.delete_binding(str(binding["pk"]))
        await client.delete_application(SUFFIX)
        print("    SSO-beheer: app aangepast, groep gebonden en weer los")

        # Zonder de rol herstellink mag het token geen herstellink maken.
        try:
            await client.recovery_link(member_pk)
        except AuthentikError as exc:
            assert exc.status == 403, (exc.status, exc.message)
        else:
            raise AssertionError("herstellink gelukt met enkel de rol VaultX")
        print("    Herstellink: geweigerd zonder de rol VaultX herstellink")


async def clear_score(url: str, token: str, pk: str) -> None:
    """Score wissen (backlog 237) met het token van het serviceaccount."""
    from app.services.authentik_client import AuthentikClient

    async with AuthentikClient(url, token) as client:
        await client.reputation_score(pk)
        await client.delete_reputation_score(pk)


async def recovery_allowed(url: str, token: str, member_pk: int) -> None:
    from app.services.authentik_client import AuthentikClient, AuthentikError

    async with AuthentikClient(url, token) as client:
        try:
            await client.recovery_link(member_pk)
            print("    Herstellink: gemaakt met de rol VaultX herstellink")
        except AuthentikError as exc:
            # Zonder herstelflow in de brand geeft Authentik 400: het recht is er wel.
            assert exc.status != 403, (exc.status, exc.message)
            print(f"    Herstellink: toegelaten met de rol VaultX herstellink ({exc.status}: geen herstelflow)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--authentik", default="http://localhost:9000")
    ap.add_argument("--authentik-token", required=True, help="beheertoken (enkel voor import en controle)")
    args = ap.parse_args()
    url = args.authentik.rstrip("/")
    ak = Authentik(url, args.authentik_token)
    ak.wait_ready("default-authentication-flow")

    step("Blueprint importeren zoals in docs/toegang.md")
    import_blueprint(ak)
    wanted = blueprint_roles()
    roles = {}
    for name, rights in wanted.items():
        role = ak.one("/rbac/roles/", name=name)
        assert role is not None, f"rol {name} ontbreekt"
        roles[name] = role
        got = role_rights(ak, role["pk"])
        assert got == rights, (name, sorted(rights - got), sorted(got - rights))
        print(f"    rol {name}: precies de {len(rights)} rechten uit het bestand")
    group = ak.one("/core/groups/", name=SA)
    assert group is not None and group["roles"] == [roles["VaultX"]["pk"]], group
    print(f"    groep {SA} met enkel de rol VaultX")

    step("Wat VaultX doet, met het token van het serviceaccount")
    user, token = sa_token(ak)
    assert group["pk"] in user["groups"], user["groups"]
    ak.ensure_user("bob-rechten-e2e", [])
    member = ak.one("/core/users/", username="bob-rechten-e2e")
    assert member is not None
    asyncio.run(as_vaultx(url, token, int(member["pk"])))
    # Een score wissen: de aanmeldingen in de browser eerder in deze job lieten scores achter (+1 per
    # gelukte). De lijst lezen kan enkel met het beheertoken (de reputatie zelf maak je niet via de API).
    scores = ak.get("/policies/reputation/scores/")
    if scores:
        asyncio.run(clear_score(url, token, str(scores[0]["pk"])))
        assert str(scores[0]["pk"]) not in {str(r["pk"]) for r in ak.get("/policies/reputation/scores/")}
        print("    Mislukte aanmeldingen: een score gewist")
    else:
        print("    Mislukte aanmeldingen: geen score om te wissen (geen aanmeldingen in deze job)")

    step("Rol VaultX herstellink erbij, zoals in de docs")
    ak.c.patch(
        f"/core/groups/{group['pk']}/", json={"roles": [roles["VaultX"]["pk"], roles["VaultX herstellink"]["pk"]]}
    ).raise_for_status()
    asyncio.run(recovery_allowed(url, token, int(member["pk"])))

    step("Opnieuw importeren laat de groep en het serviceaccount zoals ze zijn")
    import_blueprint(ak)
    again = ak.one("/core/groups/", name=SA)
    assert again is not None and set(again["roles"]) == {roles["VaultX"]["pk"], roles["VaultX herstellink"]["pk"]}
    print("    de rol die erbij kwam, blijft")

    # Opruimen: groep en app van deze test (de blueprint zelf mag blijven).
    for g in ak.get("/core/groups/", search=SUFFIX):
        ak.c.delete(f"/core/groups/{g['pk']}/")
    print("OK: de rechten van VaultX in Authentik kloppen")


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPStatusError as exc:
        raise SystemExit(f"{exc.request.method} {exc.request.url}: {exc.response.status_code} {exc.response.text[:500]}")
