"""SSO per app terugdraaien: eerst een dry-run, dan de Authentik- of NPM-kant weg en status lokaal."""

from __future__ import annotations

from tests.test_sso_migration import _breakglass, _codes, _manual_app, _npm_setup, _org, _vault


async def test_rollback_oidc_removes_provider(admin, fake_authentik):
    org = await _org(admin, fake_authentik)
    base = await _manual_app(admin, org, "Proxmox", "https://pve.jbogaert.be", "proxmox")
    account, h = await _vault(admin)
    await _breakglass(admin, base, account, h)
    assert _codes((await admin.post_json(f"{base}/rollback/preview", {})).json()) == {"not_sso": "block"}
    r = await admin.post_json(f"{base}/apply", {"redirect_uris": ["https://pve.jbogaert.be"]})
    assert r.status_code == 200, r.text
    assert fake_authentik.oauth2()

    plan = (await admin.post_json(f"{base}/rollback/preview", {})).json()
    assert plan["can_apply"] and any("weghalen" in s for s in plan["steps"]), plan
    assert fake_authentik.oauth2(), "dry-run wijzigt niets"

    # Lokaal uitgezet: eerst de lokale login in de app weer aanzetten.
    await admin.post_json(f"{base}/status", {"status": "local_disabled"})
    assert _codes((await admin.post_json(f"{base}/rollback/preview", {})).json()) == {
        "local_disabled": "block"
    }
    assert (await admin.post_json(f"{base}/rollback", {})).status_code == 422
    await admin.post_json(f"{base}/status", {"status": "sso_active"})

    r = await admin.post_json(f"{base}/rollback", {})
    assert r.status_code == 200, r.text
    m = r.json()["migration"]
    assert m["status"] == "local" and m["current_method"] == "local" and not m["auto_login"]
    assert not fake_authentik.oauth2()
    assert m["breakglass"]["present"], "het break-glass account blijft"
    actions = [e["action"] for e in (await admin.get("/api/v1/audit")).json()["items"]]
    assert "sso_migration.rollback" in actions

    # En opnieuw omzetten kan gewoon.
    plan = (await admin.post_json(f"{base}/preview", {"redirect_uris": ["https://pve.jbogaert.be"]})).json()
    assert plan["can_apply"], plan


async def test_rollback_forward_auth_through_npm(admin, fake_npm, fake_authentik):
    base = await _npm_setup(admin, fake_npm, fake_authentik, ["status.domain.be"])
    account, h = await _vault(admin)
    await _breakglass(admin, base, account, h)
    plan = (await admin.post_json(f"{base}/preview", {})).json()
    r = await admin.post_json(f"{base}/apply", {"expected_modified_on": plan["modified_on"]})
    assert r.status_code == 200 and len(fake_npm.puts) == 1

    plan = (await admin.post_json(f"{base}/rollback/preview", {})).json()
    assert plan["can_apply"] and plan["host"]["domain"] == "status.domain.be", plan
    assert len(fake_npm.puts) == 1, "dry-run wijzigt niets"
    r = await admin.post_json(f"{base}/rollback", {})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["change_status"] == "applied" and len(fake_npm.puts) == 2
    assert out["migration"]["status"] == "local" and out["migration"]["current_method"] == "local"
