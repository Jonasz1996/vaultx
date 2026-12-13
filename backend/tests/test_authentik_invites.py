"""Backlog 261: iemand uitnodigen via Authentik (plugin uitnodigen)."""

from __future__ import annotations

from pathlib import Path

import yaml

from app.services.authentik_invites import FLOW_SLUG, GROUPS_KEY, blueprint
from tests.test_link_archive import _plugins

ROOT = Path(__file__).resolve().parents[2]


async def _setup(admin, make_client, fake_authentik):
    await _plugins(admin, uitnodigen=True)
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    team = (
        await admin.post_json(
            f"/api/v1/organizations/{org['id']}/teams", {"slug": "beheer", "name": "Beheer"}
        )
    ).json()
    return org, team


def _secrets(fake_authentik) -> set[str]:
    return {pk for pk in fake_authentik.invitations}


async def test_flow_group_create_list_and_revoke(admin, make_client, fake_authentik):
    org, team = await _setup(admin, make_client, fake_authentik)
    base = f"/api/v1/organizations/{org['id']}/authentik-invites"

    # Zonder flow in Authentik: uitleg met de blueprint, en maken lukt niet.
    st = (await admin.get(base, params={"team_id": team["id"]})).json()
    assert st["authentik"] and not st["flow"] and st["group"] == "vaultx:thuis/beheer"
    assert "blueprint" in st["error"]
    r = await admin.post_json(base, {"team_id": team["id"]})
    assert r.status_code == 422 and FLOW_SLUG in r.json()["detail"]

    # De flow staat er, de groep nog niet.
    fake_authentik.add_flow(FLOW_SLUG, "enrollment")
    st = (await admin.get(base, params={"team_id": team["id"]})).json()
    assert st["flow"] and not st["group_exists"] and st["error"] is None and st["invites"] == []
    r = await admin.post_json(base, {"team_id": team["id"]})
    assert r.status_code == 422 and "Groep in Authentik" in r.json()["detail"]

    fake_authentik.add_group("vaultx:thuis")
    fake_authentik.add_group("vaultx:thuis/beheer")
    assert (await admin.post_json(base, {"team_id": team["id"], "days": 5})).status_code == 422
    assert (await admin.post_json(base, {"team_id": team["id"], "email": "geen-adres"})).status_code == 422
    r = await admin.post_json(
        base, {"team_id": team["id"], "days": 3, "email": "an@example.com", "name": "  An   Peeters "}
    )
    assert r.status_code == 201, r.text
    made = r.json()
    (token,) = _secrets(fake_authentik)
    # Het publieke adres van Authentik (hier dat van de OIDC-issuer), niet het adres van de API.
    assert made["link"].startswith("http://127.0.0.1:")
    assert made["link"].endswith(f"/if/flow/{FLOW_SLUG}/?itoken={token}")
    assert made["group"] == "vaultx:thuis/beheer" and made["name"].startswith("vaultx-thuis-beheer-")
    inv = fake_authentik.invitations[token]
    assert inv["single_use"] and inv["flow"] == fake_authentik.flows[FLOW_SLUG]
    assert inv["fixed_data"] == {
        GROUPS_KEY: ["vaultx:thuis/beheer"],
        "email": "an@example.com",
        "name": "An Peeters",
    }

    # Een uitnodiging voor de organisatie zelf staat niet bij het team.
    r = await admin.post_json(base, {"days": 1})
    assert r.status_code == 201, r.text
    assert fake_authentik.invitations[r.json()["link"].rsplit("=", 1)[1]]["fixed_data"] == {
        GROUPS_KEY: ["vaultx:thuis"]
    }

    st = (await admin.get(base, params={"team_id": team["id"]})).json()
    assert [(i["name"], i["email"], i["person"], i["expired"]) for i in st["invites"]] == [
        (made["name"], "an@example.com", "An Peeters", False)
    ]
    # Nergens het token: niet in de lijst, niet in de auditlog.
    assert token not in str(st)
    audit = (await admin.get("/api/v1/audit", params={"action": "authentik_invite."})).json()["items"]
    assert audit and all(token not in str(a) and "itoken" not in str(a) for a in audit)
    created = [a["details"] for a in audit if a["action"] == "authentik_invite.create"]
    assert {(d["groep"], d["dagen"], d.get("email")) for d in created} == {
        ("vaultx:thuis/beheer", 3, "an@example.com"),
        ("vaultx:thuis", 1, None),
    }

    # Intrekken op naam; een uitnodiging van een ander team kan je zo niet intrekken.
    org_invite = next(
        i for i in fake_authentik.invitations.values() if i["fixed_data"][GROUPS_KEY] == ["vaultx:thuis"]
    )
    in_team = f"?team_id={team['id']}"
    assert (await admin.delete_(f"{base}/{org_invite['name']}{in_team}")).status_code == 404
    r = await admin.delete_(f"{base}/{made['name']}{in_team}")
    assert r.status_code == 204, r.text
    assert token not in fake_authentik.invitations
    assert (await admin.delete_(f"{base}/{made['name']}{in_team}")).status_code == 404
    assert (await admin.delete_(f"{base}/niet-van-vaultx{in_team}")).status_code == 404
    audit = (await admin.get("/api/v1/audit", params={"action": "authentik_invite."})).json()["items"]
    actions = [a["action"] for a in audit]
    assert "authentik_invite.revoke" in actions


async def test_only_managers_and_plugin_off(admin, make_client, fake_authentik):
    org, team = await _setup(admin, make_client, fake_authentik)
    fake_authentik.add_flow(FLOW_SLUG, "enrollment")
    fake_authentik.add_group("vaultx:thuis/beheer")
    base = f"/api/v1/organizations/{org['id']}/authentik-invites"
    member = await make_client()
    await member.login("eva", groups=["vaultx:thuis/beheer"])
    assert (await member.get(base, params={"team_id": team["id"]})).status_code == 403
    assert (await member.post_json(base, {"team_id": team["id"]})).status_code == 403
    assert fake_authentik.invitations == {}
    denied = (await admin.get("/api/v1/audit", params={"outcome": "denied"})).json()["items"]
    assert {"authentik_invite.view", "authentik_invite.create"} <= {a["action"] for a in denied}

    # Het token mag geen uitnodigingen maken: zeg welke rol ontbreekt.
    fake_authentik.forbidden.add("POST /stages/invitation/invitations/")
    r = await admin.post_json(base, {"team_id": team["id"]})
    assert r.status_code == 422 and "VaultX uitnodigen" in r.json()["detail"]

    await _plugins(admin, uitnodigen=False)
    assert (await admin.get(base, params={"team_id": team["id"]})).status_code == 404
    assert (await admin.get("/api/v1/authentik-invites/blueprint")).status_code == 404


async def test_blueprint_in_repo_and_download(admin):
    assert (ROOT / "deploy" / "authentik" / "vaultx-uitnodiging.yaml").read_text() == blueprint("en"), (
        "python -m app.cli authentik-invite-blueprint --write"
    )

    class Loader(yaml.SafeLoader):
        pass

    Loader.add_multi_constructor("!", lambda loader, suffix, node: (suffix, loader.construct_scalar(node)))
    for lang in ("en", "nl"):
        bp = yaml.load(blueprint(lang), Loader=Loader)  # noqa: S506 - eigen SafeLoader
        models = [e["model"] for e in bp["entries"]]
        assert models.count("authentik_stages_prompt.prompt") == 5
        flow = bp["entries"][0]
        assert flow["identifiers"] == {"slug": FLOW_SLUG} and flow["attrs"]["designation"] == "enrollment"
        assert flow["attrs"]["authentication"] == "require_unauthenticated"
        stage = next(e for e in bp["entries"] if e["model"] == "authentik_stages_invitation.invitationstage")
        assert stage["attrs"]["continue_flow_without_invitation"] is False
        prompts = next(e for e in bp["entries"] if e["model"] == "authentik_stages_prompt.promptstage")
        assert prompts["attrs"]["validation_policies"] == []  # geen regels voor de sterkte van het wachtwoord
        policy = next(
            e for e in bp["entries"] if e["model"] == "authentik_policies_expression.expressionpolicy"
        )
        assert f'"{GROUPS_KEY}"' in policy["attrs"]["expression"]
        write = [
            e
            for e in bp["entries"]
            if e["model"] == "authentik_flows.flowstagebinding"
            and e["identifiers"]["stage"] == ("KeyOf", "write")
        ]
        assert write[0]["attrs"] == {"evaluate_on_plan": False, "re_evaluate_policies": True}
    assert "label: Gebruikersnaam" in blueprint("nl") and "label: Username" in blueprint("en")

    await _plugins(admin, uitnodigen=True)
    r = await admin.get("/api/v1/authentik-invites/blueprint", params={"lang": "nl"})
    assert r.status_code == 200 and r.text == blueprint("nl")
    assert r.headers["content-disposition"].startswith("attachment")
