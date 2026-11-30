"""F5: bereikbaarheid en Authentik-bescherming per proxy host, met waarschuwingen op het dashboard."""

from __future__ import annotations

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine
from app.services.app_monitor import check_due_hosts
from tests.test_sso_migration import _breakglass, _npm_setup, _vault


async def _backdate() -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text("UPDATE npm_hosts SET check_at = now() - interval '1 hour'"))


async def _warnings(admin) -> list[dict]:
    return (await admin.get("/api/v1/dashboard")).json()["warnings"]


async def _health(admin) -> list[str]:
    items = (await admin.get("/api/v1/audit")).json()["items"]
    return [e["outcome"] for e in items if e["action"] == "app.health"]


async def test_down_warns_after_two_checks_and_clears(admin, fake_npm, fake_authentik):
    await _npm_setup(admin, fake_npm, fake_authentik, ["status.domain.be"])
    settings = get_settings()
    assert await check_due_hosts(settings, fake_npm.probe) == 1
    assert await check_due_hosts(settings, fake_npm.probe) == 0, "nog niet aan de beurt"
    assert await _warnings(admin) == [] and await _health(admin) == []

    fake_npm.probe_down = True
    await _backdate()
    await check_due_hosts(settings, fake_npm.probe)
    assert await _warnings(admin) == [], "één mislukte controle is nog geen alarm"
    await _backdate()
    await check_due_hosts(settings, fake_npm.probe)
    [w] = await _warnings(admin)
    assert w["kind"] == "host_down" and w["message"].startswith("status.domain.be: niet bereikbaar"), w
    assert w["link"].startswith("/catalog/")

    fake_npm.probe_down = False
    await _backdate()
    await check_due_hosts(settings, fake_npm.probe)
    assert await _warnings(admin) == []
    assert await _health(admin) == ["success", "failure"]


async def test_5xx_is_an_error(admin, fake_npm, fake_authentik):
    await _npm_setup(admin, fake_npm, fake_authentik, ["status.domain.be"])
    fake_npm.unreachable_upstreams.add("kuma")
    for _ in range(2):
        await _backdate()
        await check_due_hosts(get_settings(), fake_npm.probe)
    [w] = await _warnings(admin)
    assert w["kind"] == "host_error" and "502" in w["message"], w


async def test_protection_broken_then_drifted(admin, fake_npm, fake_authentik):
    base = await _npm_setup(admin, fake_npm, fake_authentik, ["status.domain.be"])
    account, h = await _vault(admin)
    await _breakglass(admin, base, account, h)
    plan = (await admin.post_json(f"{base}/preview", {})).json()
    r = await admin.post_json(f"{base}/apply", {"expected_modified_on": plan["modified_on"]})
    assert r.status_code == 200, r.text
    settings = get_settings()
    await _backdate()
    await check_due_hosts(settings, fake_npm.probe)
    assert await _warnings(admin) == [], "beschermd en doorgestuurd naar Authentik"

    # Iemand haalt de forward-auth weg in NPM: de eerstvolgende controle ziet het meteen.
    fake_npm.hosts[0]["advanced_config"] = ""
    fake_npm.hosts[0]["locations"] = []
    await _backdate()
    await check_due_hosts(settings, fake_npm.probe)
    [w] = await _warnings(admin)
    assert w["kind"] == "host_unprotected" and "Authentik-bescherming werkt niet" in w["message"], w

    # Na de volgende NPM-sync: gedrift (en niet twee keer dezelfde host).
    org_id = w["organization_id"]
    [conn] = (await admin.get(f"/api/v1/organizations/{org_id}/npm-connections")).json()
    r = await admin.post_json(f"/api/v1/organizations/{org_id}/npm-connections/{conn['id']}/sync", {})
    assert r.status_code == 200, r.text
    [w] = await _warnings(admin)
    assert w["kind"] == "host_drift" and "niet meer in NPM" in w["message"], w

    # Bewust open laten: SSO terugdraaien legt dat vast en de waarschuwing verdwijnt.
    plan = (await admin.post_json(f"{base}/rollback/preview", {})).json()
    assert plan["can_apply"] and plan["host"] is None, plan
    r = await admin.post_json(f"{base}/rollback", {})
    assert r.status_code == 200, r.text
    assert await _warnings(admin) == []
