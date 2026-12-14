"""Webcheck 13/12 (bug 4): een gekoppeld Authentik-account telt overal als "via Authentik".

Jonas meldt aan met een lokaal VaultX-account waaraan zijn Authentik-account gekoppeld is (#128,
gebruikersmenu > Authentik-accounts). Dat staat in ``user_identities``, niet in ``users.oidc_subject``.
Mijn apps zei daardoor "Je VaultX-account hangt niet aan een Authentik-gebruiker" en toonde enkel de
apps voor iedereen; ook een toegangsaanvraag goedkeuren en de teamgroepen zagen hem niet.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import User, UserIdentity
from tests.test_access_overview import _setup as overview_setup
from tests.test_access_requests import _members
from tests.test_authentik_groups import _setup as groups_setup


async def _make_local_with_link(client, subject: str | None) -> str:
    """Het account wordt lokaal (geen eigen OIDC-identiteit), met ``subject`` als gekoppeld account."""
    uid = (await client.get("/api/v1/me")).json()["id"]
    async with get_sessionmaker()() as s:
        user = await s.get(User, UUID(uid))
        assert user is not None
        user.oidc_issuer = user.oidc_subject = None
        await s.execute(delete(UserIdentity).where(UserIdentity.user_id == user.id))
        if subject:
            # Ook een identiteit van een andere Authentik: telt niet.
            s.add(UserIdentity(user_id=user.id, issuer="https://ander.example.com/o/x/", subject="gast"))
            s.add(UserIdentity(user_id=user.id, issuer=get_settings().oidc_issuer, subject=subject))
        await s.commit()
    return uid


async def test_my_apps_sees_the_linked_authentik_account(admin, make_client, fake_npm, fake_authentik):
    await overview_setup(admin, fake_npm, fake_authentik)
    for u in fake_authentik.users.values():
        u["uid"] = u["username"]
    jonas = await make_client()
    await jonas.login("lokaal-jonas", groups=["vaultx:thuis"])

    await _make_local_with_link(jonas, None)
    out = (await jonas.get("/api/v1/me/apps")).json()
    assert out["authentik"] and not out["linked"]
    assert {a["domain"] for a in out["apps"]} == {"wiki.domain.be", "status.domain.be"}, "enkel voor iedereen"

    await _make_local_with_link(jonas, "jonas")
    out = (await jonas.get("/api/v1/me/apps")).json()
    assert out["linked"], out
    apps = {a["domain"]: a["login"] for a in out["apps"]}
    assert apps["pve.domain.be"] == "authentik", "jonas zit in admins"
    assert out["requestable"] == []


async def test_access_request_for_a_linked_account(admin, make_client, fake_npm, fake_authentik):
    base = await overview_setup(admin, fake_npm, fake_authentik)
    org_id = base.split("/")[4]
    for u in fake_authentik.users.values():
        u["uid"] = u["username"]
    eva = await make_client()
    await eva.login("lokaal-eva", groups=["vaultx:thuis"])
    await _make_local_with_link(eva, "gast")  # haar Authentik-account heet gast: geen toegang tot pve
    [pve] = (await eva.get("/api/v1/me/apps")).json()["requestable"]
    r = await eva.post_json("/api/v1/me/access-requests", {"application_id": pve["application_id"]})
    assert r.status_code == 201, r.text
    url = f"/api/v1/organizations/{org_id}/access-requests"
    [req] = (await admin.get(url)).json()["requests"]
    r = await admin.post_json(f"{url}/{req['id']}/decide", {"approve": True, "group": "admins"})
    assert r.status_code == 200, r.text
    assert "gast" in await _members(fake_authentik, "admins"), "het gekoppelde account komt in de groep"


async def test_team_group_plan_uses_the_linked_account(admin, make_client, fake_authentik):
    org, team, _ = await groups_setup(admin, make_client, fake_authentik)
    # eva bestond niet in Authentik; nu is haar VaultX-account lokaal met een gekoppeld account.
    fake_authentik.add_person("eva.peeters", uid="eva-in-authentik")
    users = {u["email"].split("@")[0]: u for u in (await admin.get("/api/v1/users")).json()["items"]}
    eva_id = users["eva"]["id"]
    async with get_sessionmaker()() as s:
        user = await s.get(User, UUID(eva_id))
        assert user is not None
        user.oidc_issuer = user.oidc_subject = None
        s.add(UserIdentity(user_id=user.id, issuer=get_settings().oidc_issuer, subject="eva-in-authentik"))
        await s.commit()
    plan = (await admin.get(f"/api/v1/organizations/{org['id']}/authentik-group?team_id={team['id']}")).json()
    assert sorted(p["username"] for p in plan["add"]) == ["eva.peeters", "jonas.bogaert"], plan
    assert plan["unmapped"] == []
