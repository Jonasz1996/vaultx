"""Backlog 213: API-tokens en app-wachtwoorden in Authentik die nooit verlopen (Toegang, enkel lezen)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4


def _iso(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat().replace("+00:00", "Z")


def _token(
    identifier: str, user: dict[str, Any], *, intent: str = "api", days: float | None = None, **extra: Any
) -> dict[str, Any]:
    """Een token zoals /core/tokens/ het geeft; ``days=None`` = verloopt nooit."""
    return {
        "pk": str(uuid4()),
        "managed": None,
        "identifier": identifier,
        "intent": intent,
        "user": user["pk"],
        "user_obj": user,
        "description": "",
        "expires": _iso(days if days is not None else 0.02),
        "expiring": days is not None,
        **extra,
    }


def _authentik_with_tokens(ak) -> dict[str, dict[str, Any]]:
    people = {
        name: {"pk": pk, "username": name, "name": name.capitalize(), "is_active": True}
        for pk, name in ((1, "jonas"), (2, "bob"), (3, "carol"), (4, "dave"))
    }
    people["bob"]["is_active"] = False
    outpost = {"pk": 90, "username": "ak-outpost-1", "name": "Outpost", "is_active": True}
    me = {"pk": ak.me["pk"], "username": ak.me["username"], "name": "", "is_active": True}
    ak.token_list = [
        # Van Authentik zelf (outpost): hoort zo, staat er niet in.
        _token("ak-outpost-1-api", outpost, managed="goauthentik.io/outpost/ak-outpost-1-api"),
        _token("jonas-script", people["jonas"], description="Back-up script"),
        _token("bob-mail", people["bob"], intent="app_password"),
        _token("carol-ver", people["carol"], days=400),
        _token("dave-ok", people["dave"], days=30),
        _token("dave-oud", people["dave"], days=-1),
        _token("vaultx-api", me),
        # Herstel- en verificatietokens horen bij flows, niet bij deze lijst.
        _token("herstel", people["dave"], intent="recovery"),
    ]
    return people


async def test_tokens_that_never_expire(admin, make_client, fake_authentik):
    _authentik_with_tokens(fake_authentik)
    r = await admin.get("/api/v1/authentik-tokens")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["authentik"] and d["error"] is None and d["missing_rights"] == [] and d["hint"] is None
    # Nooit eerst (op gebruikersnaam), dan het verst weg; outpost, verlopen en herstel staan er niet in.
    assert [i["identifier"] for i in d["items"]] == ["bob-mail", "jonas-script", "vaultx-api", "carol-ver"]
    assert (d["checked"], d["never"], d["far"], d["far_days"]) == (5, 3, 1, 365)
    bob, jonas, own, carol = d["items"]
    assert bob["kind"] == "app-wachtwoord" and bob["never"] and not bob["owner"]["is_active"]
    assert bob["expires"] is None and bob["days_left"] is None
    assert jonas["kind"] == "API-token" and jonas["description"] == "Back-up script" and not jonas["own"]
    assert jonas["link"].endswith("/if/admin/#/identity/users/1")
    assert own["own"] and own["owner"]["username"] == "vaultx-api"
    assert not carol["never"] and 398 <= carol["days_left"] <= 400
    # Nooit een sleutel: VaultX vraagt geen view_key op.
    assert not any(r.url.path.endswith("/view_key/") for r in fake_authentik.requests)

    # Een gewone gebruiker ziet dit niet (geweigerd in de auditlog).
    member = await make_client()
    await member.login("bob")
    assert (await member.get("/api/v1/authentik-tokens")).status_code == 403
    r = await admin.get("/api/v1/audit", params={"action": "authentik_tokens.view", "limit": 5})
    assert [x["outcome"] for x in r.json()["items"]] == ["denied"]


async def test_only_own_tokens_missing_right_or_down(admin, fake_authentik):
    ak = fake_authentik
    _authentik_with_tokens(ak)
    # Zonder view_token geeft Authentik stil enkel de tokens van het token zelf: een opmerking erbij.
    ak.own_only = {"/core/tokens/"}
    d = (await admin.get("/api/v1/authentik-tokens")).json()
    assert [i["identifier"] for i in d["items"]] == ["vaultx-api"]
    assert "authentik_core.view_token" in d["hint"] and "zonder foutmelding" in d["hint"]
    # Een superuser-token ziet alles: geen opmerking.
    ak.me["is_superuser"] = True
    assert (await admin.get("/api/v1/authentik-tokens")).json()["hint"] is None
    ak.me["is_superuser"] = False
    ak.own_only = set()
    # Enkel tokens van gewone gebruikers die netjes verlopen: lege lijst, geen opmerking.
    ak.token_list = [t for t in ak.token_list if t["identifier"] in ("ak-outpost-1-api", "dave-ok")]
    d = (await admin.get("/api/v1/authentik-tokens")).json()
    assert d["items"] == [] and d["checked"] == 1 and d["hint"] is None

    # Een 403 (oudere versies): het recht dat ontbreekt.
    ak.forbidden = {"GET /core/tokens/"}
    d = (await admin.get("/api/v1/authentik-tokens")).json()
    assert d["missing_rights"] == ["authentik_core.view_token"] and d["items"] == []
    ak.forbidden = set()

    ak.down = True
    d = (await admin.get("/api/v1/authentik-tokens")).json()
    assert not d["authentik"] and "niet bereikbaar" in d["error"]
