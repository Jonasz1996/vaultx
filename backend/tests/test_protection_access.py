"""Backlog 247: de toegang van een met Authentik beschermde host wijzigen, zonder de bescherming weg."""

from sqlalchemy import update

from app.core.db import get_sessionmaker
from app.models import AuthentikProtection
from tests.test_authentik_protect import _apply, _setup, fast_probe  # noqa: F401 - fixture

APP = "vaultx-grafana-domain-be"
ORG_GROUPS = ["vaultx:acme", "vaultx:acme/ops", "vaultx:acme/ops:maintainer", "vaultx:acme:admin"]


def _url(base, host_id):
    return f"{base}/hosts/{host_id}/protection/access"


async def _preview(client, base, host_id, access):
    r = await client.get(_url(base, host_id), params={"access": access})
    assert r.status_code == 200, r.text
    return r.json()


async def _change(client, base, host_id, access):
    r = await client.post_json(_url(base, host_id), {"access": access})
    assert r.status_code == 200, r.text
    return r.json()


def _codes(view):
    return [c["code"] for c in view["checks"]]


async def _protected(admin, fake_npm, fake_authentik):
    fake_authentik.add_group("vaultx:acme")
    fake_authentik.add_group("vaultx:acme:admin")
    org, conn, base, hosts = await _setup(admin, fake_npm, fake_authentik)
    _, change = await _apply(admin, base, hosts[1]["id"])
    assert change["status"] == "applied", change
    assert fake_authentik.bindings_for(APP) == ["vaultx:acme", "vaultx:acme:admin"]
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/teams", {"slug": "ops", "name": "Ops"})
    assert r.status_code == 201, r.text
    fake_authentik.add_group("vaultx:acme/ops")
    fake_authentik.add_group("vaultx:acme/ops:maintainer")
    return org, base, hosts[1]["id"]


async def test_change_access_from_organization_to_team_and_back(admin, fake_npm, fake_authentik):
    org, base, host = await _protected(admin, fake_npm, fake_authentik)

    view = await _preview(admin, base, host, "team:ops")
    assert view["can_apply"], view["checks"]
    assert (view["previous_label"], view["access_label"]) == (
        "leden van organisatie acme",
        "leden van team ops",
    )
    assert view["groups"] == ["vaultx:acme/ops", "vaultx:acme/ops:maintainer"]
    assert view["steps"] == [
        "Authentik: groep 'vaultx:acme/ops' toegang geven tot 'Grafana'.",
        "Authentik: groep 'vaultx:acme/ops:maintainer' toegang geven tot 'Grafana'.",
        "Authentik: de binding van groep 'vaultx:acme' weghalen.",
        "Authentik: de binding van groep 'vaultx:acme:admin' weghalen.",
        "Toegang: van leden van organisatie acme naar leden van team ops.",
    ]
    assert fake_authentik.bindings_for(APP) == ["vaultx:acme", "vaultx:acme:admin"], (
        "een voorbeeld wijzigt niets"
    )

    done = await _change(admin, base, host, "team:ops")
    assert (done["status"], done["message"]) == ("applied", "Toegang gewijzigd.")
    assert fake_authentik.bindings_for(APP) == ["vaultx:acme/ops", "vaultx:acme/ops:maintainer"]
    # Onthouden: nog eens is niets te doen, en weghalen ruimt de nieuwe groepen mee op.
    again = await _preview(admin, base, host, "team:ops")
    assert not again["can_apply"] and "ak_access_same" in _codes(again) and again["previous"] == "team:ops"
    assert (await _change(admin, base, host, "team:ops"))["status"] == "unchanged"
    audit = (await admin.get("/api/v1/audit", params={"action": "npm_host.access"})).json()["items"]
    assert len(audit) == 1  # "niets te wijzigen" komt niet in het auditlog
    details = audit[0]["details"]
    assert (details["van"], details["naar"], details["status"]) == ("organization", "team:ops", "applied")
    assert details["authentik"]["application"] == APP
    assert details["authentik"]["added"] == ["vaultx:acme/ops", "vaultx:acme/ops:maintainer"]
    assert details["authentik"]["removed"] == ["vaultx:acme", "vaultx:acme:admin"]

    # Terug naar de organisatie (dat zijn ook de groepen van haar teams), en dan naar iedereen: geen enkele
    # binding meer, met een waarschuwing.
    assert (await _change(admin, base, host, "organization"))["status"] == "applied"
    assert sorted(fake_authentik.bindings_for(APP)) == ORG_GROUPS
    view = await _preview(admin, base, host, "all")
    assert "ak_access_all" in _codes(view) and view["can_apply"]
    assert (await _change(admin, base, host, "all"))["status"] == "applied"
    assert fake_authentik.bindings_for(APP) == []

    # Wat VaultX niet maakte, blijft: een groep die je zelf in Authentik bond.
    mine = fake_authentik.add_group("eigen-groep")
    fake_authentik.bind(APP, group=mine["pk"])
    view = await _preview(admin, base, host, "team:ops")
    assert "ak_other_bindings" in _codes(view)
    assert (await _change(admin, base, host, "team:ops"))["status"] == "applied"
    assert fake_authentik.bindings_for(APP) == [
        "eigen-groep",
        "vaultx:acme/ops",
        "vaultx:acme/ops:maintainer",
    ]
    view = await _preview(admin, base, host, "all")
    assert "ak_access_all_restricted" in _codes(view) and "ak_access_all" not in _codes(view)
    assert (await _change(admin, base, host, "all"))["status"] == "applied"
    assert fake_authentik.bindings_for(APP) == ["eigen-groep"]

    # Weghalen ruimt de applicatie op, met wat er nog aan bindingen hing.
    _, change = await _apply(admin, base, host, "unprotect")
    assert change["status"] == "applied" and not fake_authentik.applications


async def test_failure_puts_everything_back(admin, fake_npm, fake_authentik):
    org, base, host = await _protected(admin, fake_npm, fake_authentik)
    # De eerste nieuwe binding lukt, de tweede niet: de eerste gaat weer weg, de oude blijven.
    fake_authentik.binding_create_errors = [None, "Authentik weigert"]
    done = await _change(admin, base, host, "team:ops")
    assert done["status"] == "rolled_back", done
    assert "Authentik weigert" in done["message"] and "Alles staat terug" in done["message"]
    assert fake_authentik.bindings_for(APP) == ["vaultx:acme", "vaultx:acme:admin"]
    assert (await _preview(admin, base, host, "organization"))["previous"] == "organization"
    audit = (await admin.get("/api/v1/audit", params={"action": "npm_host.access"})).json()["items"][0]
    assert (audit["outcome"], audit["details"]["status"]) == ("failure", "rolled_back")
    assert audit["details"]["authentik"]["undone"]

    # Zonder leesrecht op de bindingen: VaultX zegt welk recht ontbreekt en wijzigt niets.
    denied = (403, {"detail": "You do not have permission to perform this action."})
    fake_authentik.fail["GET /policies/bindings/"] = denied
    view = await _preview(admin, base, host, "team:ops")
    assert "ak_access_rights" in _codes(view) and not view["can_apply"]
    done = await _change(admin, base, host, "team:ops")
    assert done["status"] == "refused" and "authentik_policies.view_policybinding" in done["message"]
    del fake_authentik.fail["GET /policies/bindings/"]

    # Wel lezen en aanmaken, niet weghalen: de nieuwe binding blijft hangen. VaultX zegt het en ziet ze nog
    # als de zijne, zodat nalezen (dezelfde toegang nog eens) ze weghaalt zodra het recht er is.
    assert (await _change(admin, base, host, "team:ops"))["status"] == "applied"
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/teams", {"slug": "web", "name": "Web"})
    assert r.status_code == 201, r.text
    fake_authentik.add_group("vaultx:acme/web")
    fake_authentik.fail["DELETE /policies/bindings/"] = denied
    done = await _change(admin, base, host, "team:web")
    assert done["status"] == "rollback_failed", done
    assert "delete_policybinding" in done["message"] and "'vaultx:acme/web'" in done["message"]
    team_ops = ["vaultx:acme/ops", "vaultx:acme/ops:maintainer"]
    assert sorted(fake_authentik.bindings_for(APP)) == [*team_ops, "vaultx:acme/web"]
    audit = (await admin.get("/api/v1/audit", params={"action": "npm_host.access"})).json()["items"][0]
    assert audit["details"]["authentik"]["left"] == ["vaultx:acme/web"]
    del fake_authentik.fail["DELETE /policies/bindings/"]
    view = (await admin.get(_url(base, host))).json()
    assert view["access"] == "team:ops" and "ak_access_repair" in _codes(view)
    assert view["steps"][0] == "Authentik: de binding van groep 'vaultx:acme/web' weghalen."
    assert (await _change(admin, base, host, "team:ops"))["status"] == "applied"
    assert sorted(fake_authentik.bindings_for(APP)) == team_ops


async def test_repair_refusals_and_rights(admin, make_client, fake_npm, fake_authentik):
    org, base, host = await _protected(admin, fake_npm, fake_authentik)
    # Iemand haalde in Authentik een binding van VaultX weg, en de teams kregen intussen een groep: dezelfde
    # toegang zet het recht.
    admin_group = next(g for g in fake_authentik.groups if g["name"] == "vaultx:acme:admin")
    fake_authentik.bindings = [b for b in fake_authentik.bindings if b.get("group") != admin_group["pk"]]
    # Zonder keuze leest het voorbeeld de huidige toegang na (zo opent het scherm).
    r = await admin.get(_url(base, host))
    assert r.status_code == 200, r.text
    view = r.json()
    assert (view["previous"], view["access"]) == ("organization", "organization")
    assert "ak_access_repair" in _codes(view) and view["can_apply"]
    assert "Authentik: groep 'vaultx:acme:admin' toegang geven tot 'Grafana'." in view["steps"]
    assert not any("weghalen" in step for step in view["steps"])
    assert (await _change(admin, base, host, "organization"))["status"] == "applied"
    assert sorted(fake_authentik.bindings_for(APP)) == ORG_GROUPS

    # Een team zonder groep in Authentik, of een onbekend team: geweigerd, niets gewijzigd.
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/teams", {"slug": "web", "name": "Web"})
    assert r.status_code == 201, r.text
    assert "ak_no_group" in _codes(await _preview(admin, base, host, "team:web"))
    done = await _change(admin, base, host, "team:web")
    assert done["status"] == "refused" and "vaultx:acme/web" in done["message"]
    assert "ak_team_unknown" in _codes(await _preview(admin, base, host, "team:bestaat-niet"))
    assert (await admin.get(_url(base, host), params={"access": "iedereen"})).status_code == 422

    # Een applicatie die VaultX niet zelf aanmaakte: in Authentik zelf wijzigen.
    async with get_sessionmaker()() as db:
        await db.execute(update(AuthentikProtection).values(application_created=False))
        await db.commit()
    assert "ak_access_not_owned" in _codes(await _preview(admin, base, host, "team:ops"))
    async with get_sessionmaker()() as db:
        await db.execute(update(AuthentikProtection).values(application_created=True))
        await db.commit()
    # Weg in Authentik: opnieuw beschermen.
    del fake_authentik.applications[APP]
    assert "ak_app_missing" in _codes(await _preview(admin, base, host, "team:ops"))

    # Enkel wie de organisatie beheert; een host zonder bescherming van VaultX kan niet.
    member = await make_client()
    await member.login("bob", groups=["vaultx:acme"])
    assert (await member.get(_url(base, host), params={"access": "all"})).status_code == 403
    hosts = {h["npm_id"]: h for h in (await admin.get(f"{base}/hosts")).json()}
    r = await admin.get(_url(base, hosts[2]["id"]), params={"access": "all"})
    assert r.status_code == 422 and "niet met Authentik" in r.text
