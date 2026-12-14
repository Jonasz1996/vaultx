"""Backlog 21: metrics in Prometheus-formaat, enkel met een sleutel van een instantiebeheerder."""

from __future__ import annotations

import re

from app.core.db import get_sessionmaker
from app.models import LdapSetup
from tests.test_vault_orgs import _person

LINE = re.compile(r'^[a-z_]+(\{[a-z_]+="(?:[^"\\]|\\.)*"(,[a-z_]+="(?:[^"\\]|\\.)*")*\})? -?[0-9.e+]+$')


def _parse(body: str) -> dict[str, float]:
    out = {}
    for line in body.splitlines():
        if line.startswith("#"):
            assert line.startswith(("# HELP ", "# TYPE ")), line
            continue
        assert LINE.match(line), line
        name, value = line.rsplit(" ", 1)
        out[name] = float(value)
    return out


async def test_metrics(admin, make_client):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": 'NPM "kelder"',
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    async with get_sessionmaker()() as db:
        db.add(
            LdapSetup(
                organization_id=org["id"], base_dn="dc=thuis", access="organization", last_check_ok=False
            )
        )
        await db.commit()
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    await jonas.post(
        "/api/ciphers", json={"type": 2, "name": "2.a|b|c", "secureNote": {"type": 0}}, headers=bw
    )
    await jonas.get("/api/sync", headers=bw)
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "Prometheus"})).json()["token"]

    bot = await make_client()
    assert (await bot.get("/api/v1/metrics")).status_code == 401
    r = await bot.get("/api/v1/metrics", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert r.headers["cache-control"] == "no-store, no-transform"
    m = _parse(r.text)
    assert m["vaultx_migrations_ok"] == 1
    assert m['vaultx_users{state="total"}'] >= 2
    assert m["vaultx_vault_accounts"] == 1
    assert m['vaultx_vault_items{owner="personal"}'] == 1
    assert m['vaultx_npm_sync_ok{connection="NPM \\"kelder\\""}'] == 0
    assert m['vaultx_ldap_outpost_ok{organization="thuis"}'] == 0
    assert m['vaultx_request_duration_seconds_count{endpoint="sync"}'] >= 1
    assert m['vaultx_http_requests_total{status="2xx"}'] >= 1
    assert "npm-secret" not in r.text and "jonas@example.com" not in r.text

    # Een gewone gebruiker krijgt niets te zien, ook niet met een eigen sleutel.
    user = await make_client()
    await user.login("bob")
    assert (await user.get("/api/v1/metrics")).status_code == 403
