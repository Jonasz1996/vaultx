"""F4: toegang aanvragen, goedkeuren in een Authentik-groep, en tijdelijke toegang die afloopt."""

from __future__ import annotations

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine
from app.services.access_requests import expire_due
from app.services.authentik_client import AuthentikClient
from tests.conftest import AUTHENTIK_TOKEN
from tests.test_access_overview import _setup


async def _members(fake_authentik, name: str) -> set[str]:
    g = fake_authentik.group(name)
    return {fake_authentik.users[u]["username"] for u in g["users"]}


async def test_request_approve_expire(admin, make_client, fake_npm, fake_authentik):
    base = await _setup(admin, fake_npm, fake_authentik)
    org_id = base.split("/")[4]
    for u in fake_authentik.users.values():
        u["uid"] = u["username"]
    gast = await make_client()
    await gast.login("gast", groups=["vaultx:thuis"])

    # pve laat gast niet binnen: aanvragen kan.
    mine = (await gast.get("/api/v1/me/apps")).json()
    [pve] = mine["requestable"]
    assert pve["name"] and not pve["pending"]
    r = await gast.post_json(
        "/api/v1/me/access-requests", {"application_id": pve["application_id"], "reason": "nodig"}
    )
    assert r.status_code == 201, r.text
    again = await gast.post_json("/api/v1/me/access-requests", {"application_id": pve["application_id"]})
    assert again.status_code == 409
    assert (await gast.get("/api/v1/me/apps")).json()["requestable"][0]["pending"]

    # Het dashboard van de beheerder meldt het; gast mag zelf niet beslissen.
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    [waiting] = [w for w in warnings if w["kind"] == "access_request"]
    # Rechtstreeks naar de kaart met aanvragen op Toegang (backlog 241).
    assert waiting["link"] == f"/toegang?organization_id={org_id}#aanvragen"
    url = f"/api/v1/organizations/{org_id}/access-requests"
    assert (await gast.get(url)).status_code == 403
    out = (await admin.get(url)).json()
    [req] = out["requests"]
    assert out["groups"][pve["application_id"]] == ["admins"]

    # Een groep die niet aan de app hangt: geweigerd. Met admins voor 7 dagen: gast zit erin.
    bad = await admin.post_json(f"{url}/{req['id']}/decide", {"approve": True, "group": "oudste"})
    assert bad.status_code == 422
    r = await admin.post_json(f"{url}/{req['id']}/decide", {"approve": True, "group": "admins", "days": 7})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved" and r.json()["expires_at"]
    assert "gast" in await _members(fake_authentik, "admins")
    assert {a["domain"] for a in (await gast.get("/api/v1/me/apps")).json()["apps"]} >= {"pve.domain.be"}

    # Einddatum voorbij: de planner haalt gast er weer uit.
    async with get_engine().begin() as conn:
        await conn.execute(text("UPDATE access_requests SET expires_at = now() - interval '1 minute'"))

    def factory():
        return AuthentikClient("http://authentik.test", AUTHENTIK_TOKEN, transport=fake_authentik.transport)

    assert await expire_due(get_settings(), factory) == 1
    assert "gast" not in await _members(fake_authentik, "admins")
    assert "jonas" in await _members(fake_authentik, "admins"), "de anderen blijven"
    [done] = (await gast.get("/api/v1/me/access-requests")).json()
    assert done["status"] == "expired" and done["ended_at"]
    assert await expire_due(get_settings(), factory) == 0

    audit = (await admin.get("/api/v1/audit")).json()["items"]
    assert {"access_request.create", "access_request.approve", "access_request.expire"} <= {
        e["action"] for e in audit
    }


async def test_deny_revoke_and_existing_member(admin, make_client, fake_npm, fake_authentik):
    base = await _setup(admin, fake_npm, fake_authentik)
    org_id = base.split("/")[4]
    url = f"/api/v1/organizations/{org_id}/access-requests"
    for u in fake_authentik.users.values():
        u["uid"] = u["username"]
    gast = await make_client()
    await gast.login("gast", groups=["vaultx:thuis"])
    app_id = (await gast.get("/api/v1/me/apps")).json()["requestable"][0]["application_id"]

    await gast.post_json("/api/v1/me/access-requests", {"application_id": app_id})
    [req] = (await admin.get(url)).json()["requests"]
    r = await admin.post_json(f"{url}/{req['id']}/decide", {"approve": False})
    assert r.json()["status"] == "denied" and "gast" not in await _members(fake_authentik, "admins")

    # Zonder einddatum, daarna met de hand intrekken.
    await gast.post_json("/api/v1/me/access-requests", {"application_id": app_id})
    [req] = (await admin.get(url)).json()["requests"]
    await admin.post_json(f"{url}/{req['id']}/decide", {"approve": True, "group": "admins"})
    assert "gast" in await _members(fake_authentik, "admins")
    r = await admin.post_json(f"{url}/{req['id']}/revoke", {})
    assert r.json()["status"] == "revoked" and "gast" not in await _members(fake_authentik, "admins")

    # Zat de gebruiker al in de groep, dan haalt intrekken hem er niet uit.
    gast_pk = next(pk for pk, u in fake_authentik.users.items() if u["username"] == "gast")
    await gast.post_json("/api/v1/me/access-requests", {"application_id": app_id})
    [req] = (await admin.get(url)).json()["requests"]
    fake_authentik.group("admins")["users"].append(gast_pk)
    await admin.post_json(f"{url}/{req['id']}/decide", {"approve": True, "group": "admins"})
    await admin.post_json(f"{url}/{req['id']}/revoke", {})
    assert "gast" in await _members(fake_authentik, "admins")


async def test_approve_refused_when_user_left_the_organization(admin, make_client, fake_npm, fake_authentik):
    base = await _setup(admin, fake_npm, fake_authentik)
    org_id = base.split("/")[4]
    url = f"/api/v1/organizations/{org_id}/access-requests"
    gast = await make_client()
    await gast.login("gast", groups=["vaultx:thuis"])
    app_id = (await gast.get("/api/v1/me/apps")).json()["requestable"][0]["application_id"]
    await gast.post_json("/api/v1/me/access-requests", {"application_id": app_id})
    async with get_engine().begin() as conn:
        await conn.execute(
            text("DELETE FROM memberships WHERE user_id = (SELECT id FROM users WHERE username = 'gast')")
        )
    [req] = (await admin.get(url)).json()["requests"]
    r = await admin.post_json(f"{url}/{req['id']}/decide", {"approve": True, "group": "admins"})
    assert r.status_code == 422 and "niet (meer) actief" in r.json()["detail"]
    assert "gast" not in await _members(fake_authentik, "admins")
