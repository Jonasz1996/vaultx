"""Backlog 278: actieve Authentik-gebruikers zonder aanmelding in 90 dagen (enkel lezen, enkel beheerders)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import UserIdentity


def _ago(days: int) -> str:
    """Zoals Authentik ``last_login`` geeft."""
    return (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


async def _user_id(c) -> str:
    r = await c.get("/api/v1/me")
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def test_inactive_users_admins_first_with_vaultx_account(admin, make_client, fake_authentik):
    ak = fake_authentik
    pk = {n: ak.add_person(n) for n in ("jonas", "akadmin", "oudbeheer", "bob", "dave", "frank", "weg")}
    pk["carol"] = ak.add_person("carol", uid="hash-carol")
    ak.users[pk["jonas"]].update(is_superuser=True, last_login=_ago(2))
    ak.users[pk["akadmin"]].update(name="authentik Default Admin", is_superuser=True)
    ak.users[pk["oudbeheer"]].update(is_superuser=True, last_login=_ago(200))
    ak.users[pk["bob"]].update(name="Bob", last_login=_ago(100))
    ak.users[pk["carol"]]["last_login"] = _ago(30)
    ak.users[pk["frank"]]["last_login"] = _ago(95)
    ak.users[pk["weg"]].update(is_active=False, last_login=_ago(400))
    ak.users[1001] = {
        "pk": 1001,
        "username": "ak-outpost-ldap",
        "type": "internal_service_account",
        "is_active": True,
    }

    bob = await make_client()
    await bob.login("bob")
    carol = await make_client()
    await carol.login("hash-carol")  # subject = de uid, zoals standaard bij Authentik
    # Bob koppelde ook frank aan zijn account; een identiteit van een andere Authentik telt niet.
    bob_id = await _user_id(bob)
    async with get_sessionmaker()() as s:
        s.add(UserIdentity(user_id=UUID(bob_id), issuer=get_settings().oidc_issuer, subject="frank"))
        s.add(
            UserIdentity(
                user_id=UUID(bob_id), issuer="https://ander.example.com/application/o/x/", subject="dave"
            )
        )
        await s.commit()

    r = await admin.get("/api/v1/authentik-inactive")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["authentik"] and data["error"] is None and data["missing_rights"] == []
    # Actief en geen serviceaccount: jonas, akadmin, oudbeheer, bob, dave, frank, carol.
    assert data["checked"] == 7 and data["days"] == 90 and data["never"] == 2 and not data["truncated"]
    # Beheerders eerst (nooit, dan de oudste), dan wie nooit aanmeldde, dan de oudste aanmelding.
    assert [u["username"] for u in data["inactive"]] == ["akadmin", "oudbeheer", "dave", "bob", "frank"]
    akadmin, oudbeheer, dave, b, frank = data["inactive"]
    assert akadmin["default_admin"] and akadmin["is_superuser"] and akadmin["last_login"] is None
    assert akadmin["days"] is None and akadmin["vaultx"] is None
    assert akadmin["link"].endswith(f"/if/admin/#/identity/users/{pk['akadmin']}")
    assert oudbeheer["days"] == 200 and not oudbeheer["default_admin"]
    assert dave["vaultx"] is None and dave["last_login"] is None
    assert b["days"] == 100 and b["name"] == "Bob"
    assert b["vaultx"] == {"id": bob_id, "label": "Bob", "active": True}
    assert frank["vaultx"]["id"] == bob_id and frank["days"] == 95

    # Een gewone gebruiker ziet dit niet; er verandert niets in Authentik.
    assert (await bob.get("/api/v1/authentik-inactive")).status_code == 403
    assert not [x for x in ak.requests if x.method != "GET"]


async def test_missing_right_and_authentik_down(admin, fake_authentik):
    ak = fake_authentik
    ak.add_person("bob")
    ak.forbidden = {"GET /core/users/"}
    data = (await admin.get("/api/v1/authentik-inactive")).json()
    assert data["missing_rights"] == ["authentik_core.view_user"] and data["inactive"] == []
    assert "authentik_core.view_user" in data["error"]

    ak.forbidden = set()
    ak.down = True
    data = (await admin.get("/api/v1/authentik-inactive")).json()
    assert not data["authentik"] and "niet bereikbaar" in data["error"]
