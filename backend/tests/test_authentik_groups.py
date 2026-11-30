"""F1: teams en organisaties naar Authentik-groepen schrijven."""

from __future__ import annotations


async def _setup(admin, make_client, fake_authentik):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    team = (
        await admin.post_json(
            f"/api/v1/organizations/{org['id']}/teams", {"slug": "beheer", "name": "Beheer"}
        )
    ).json()
    users = {}
    for sub in ("jonas", "eva"):
        c = await make_client()
        await c.login(sub)
        users[sub] = (await c.get("/api/v1/me")).json()["id"]
    for sub in ("jonas", "eva"):
        r = await admin.post_json(
            f"/api/v1/organizations/{org['id']}/members", {"user_id": users[sub], "role": "member"}
        )
        assert r.status_code == 201, r.text
        r = await admin.post_json(
            f"/api/v1/organizations/{org['id']}/teams/{team['id']}/members",
            {"user_id": users[sub], "role": "member"},
        )
        assert r.status_code == 201, r.text
    # Authentik: jonas via de gehashte uid, eva bestaat er niet; gast zit er enkel in Authentik.
    fake_authentik.add_person("jonas.bogaert", uid="jonas")
    gast = fake_authentik.add_person("gast")
    return org, team, gast


async def test_create_group_with_parent_then_sync(admin, make_client, fake_authentik):
    org, team, gast = await _setup(admin, make_client, fake_authentik)
    base = f"/api/v1/organizations/{org['id']}/authentik-group"
    plan = (await admin.get(f"{base}?team_id={team['id']}")).json()
    assert (
        plan["name"] == "vaultx:thuis/beheer" and not plan["exists"] and plan["parent_name"] == "vaultx:thuis"
    )
    assert [p["username"] for p in plan["add"]] == ["jonas.bogaert"]
    assert [p["reason"] for p in plan["unmapped"]] == ["geen Authentik-gebruiker gevonden"]

    r = await admin.post_json(f"{base}/create", {"team_id": team["id"]})
    assert r.status_code == 200, r.text
    parent = fake_authentik.group("vaultx:thuis")
    child = fake_authentik.group("vaultx:thuis/beheer")
    assert parent and child and child["parent"] == parent["pk"], "teamgroep onder de organisatiegroep"
    assert (await admin.post_json(f"{base}/create", {"team_id": team["id"]})).status_code == 422

    # Iemand die enkel in Authentik in de groep zit, blijft er zonder vinkje in.
    child["users"].append(gast)
    r = await admin.post_json(f"{base}/sync", {"team_id": team["id"]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert [p["username"] for p in out["in_sync"]] == ["jonas.bogaert"] and out["add"] == []
    assert [p["authentik_pk"] for p in out["only_in_authentik"]] == [gast]
    assert gast in child["users"]

    out = (await admin.post_json(f"{base}/sync", {"team_id": team["id"], "remove": [gast]})).json()
    assert out["only_in_authentik"] == [] and gast not in child["users"]
    actions = [e["action"] for e in (await admin.get("/api/v1/audit")).json()["items"]]
    assert "authentik_group.create" in actions and "authentik_group.sync" in actions


async def test_sync_needs_group_and_managers_only(admin, make_client, fake_authentik):
    org, team, _ = await _setup(admin, make_client, fake_authentik)
    base = f"/api/v1/organizations/{org['id']}/authentik-group"
    assert (await admin.post_json(f"{base}/sync", {"team_id": team["id"]})).status_code == 422
    user = await make_client()
    await user.login("jonas")
    assert (await user.get(f"{base}?team_id={team['id']}")).status_code in (403, 404)


async def test_authentik_down_shows_error(admin, make_client, fake_authentik):
    org, team, _ = await _setup(admin, make_client, fake_authentik)
    fake_authentik.down = True
    plan = (await admin.get(f"/api/v1/organizations/{org['id']}/authentik-group?team_id={team['id']}")).json()
    assert plan["error"] and not plan["exists"]


async def test_organization_group(admin, make_client, fake_authentik):
    org, _, _ = await _setup(admin, make_client, fake_authentik)
    base = f"/api/v1/organizations/{org['id']}/authentik-group"
    plan = (await admin.get(base)).json()
    assert plan["scope"] == "organization" and plan["name"] == "vaultx:thuis" and plan["parent_name"] is None
    await admin.post_json(f"{base}/create", {})
    out = (await admin.post_json(f"{base}/sync", {})).json()
    assert [p["username"] for p in out["in_sync"]] == ["jonas.bogaert"]
    assert fake_authentik.group("vaultx:thuis")["parent"] is None
