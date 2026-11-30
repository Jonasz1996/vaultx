"""SSO stap 6: automatische controle van de LDAP-outpost en de waarschuwing op het dashboard."""

from __future__ import annotations

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine
from app.services.ldap_monitor import check_due_outposts
from tests.test_ldap_outpost import _setup


async def _backdate() -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text("UPDATE ldap_setups SET last_check_at = now() - interval '1 hour'"))


async def _health(admin) -> list[dict]:
    items = (await admin.get("/api/v1/audit")).json()["items"]
    return [e for e in items if e["action"] == "ldap.health"]


async def test_monitor_warns_on_dashboard_and_clears(admin, fake_authentik, fake_ldap):
    org, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    settings = get_settings()

    assert await check_due_outposts(settings, fake_ldap.factory) == 1
    setup = (await admin.get(base)).json()["setup"]
    assert setup["last_check_ok"] is True and setup["failing_since"] is None
    assert not await _health(admin), "een eerste geslaagde controle is geen nieuws"
    assert await check_due_outposts(settings, fake_ldap.factory) == 0, "nog niet aan de beurt"
    assert (await admin.get("/api/v1/dashboard")).json()["warnings"] == []

    fake_ldap.up = False
    await _backdate()
    assert await check_due_outposts(settings, fake_ldap.factory) == 1
    setup = (await admin.get(base)).json()["setup"]
    assert setup["last_check_ok"] is False and setup["failing_since"], setup
    [warning] = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert warning["kind"] == "ldap_outpost" and "Thuis" in warning["message"]
    assert warning["link"] == f"/sso?organization_id={org['id']}"
    [event] = await _health(admin)
    assert event["outcome"] == "failure"

    # Blijft het plat, dan komt er niets bij in de auditlog en blijft "sinds" staan.
    await _backdate()
    await check_due_outposts(settings, fake_ldap.factory)
    again = (await admin.get(base)).json()["setup"]
    assert again["failing_since"] == setup["failing_since"] and len(await _health(admin)) == 1

    # De knop "Bind testen" telt ook als controle.
    fake_ldap.up = True
    r = await admin.post_json(f"{base}/test", {})
    assert r.status_code == 200 and r.json()["ok"], r.text
    setup = (await admin.get(base)).json()["setup"]
    assert setup["last_check_ok"] is True and setup["failing_since"] is None
    assert (await admin.get("/api/v1/dashboard")).json()["warnings"] == []
    assert [e["outcome"] for e in await _health(admin)] == ["success", "failure"]


async def test_monitor_skips_outpost_without_address(admin, fake_authentik, fake_ldap):
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    r = await admin.patch_json(base, {"ldap_url": None, "verify_tls": True})
    assert r.status_code == 200, r.text
    assert await check_due_outposts(get_settings(), fake_ldap.factory) == 0
