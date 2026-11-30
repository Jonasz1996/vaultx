"""`python -m app.cli doctor`: database, migraties, instellingen, Authentik en NPM in één overzicht."""

from __future__ import annotations

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.services.authentik_client import AuthentikClient
from app.services.doctor import FAIL, OK, WARN, exit_code, migration_heads, render, run_checks
from app.services.npm_client import NPMClient
from tests.conftest import AUTHENTIK_TOKEN


async def _checks(fake_npm, fake_authentik, **kw):
    def ak() -> AuthentikClient:
        return AuthentikClient("http://authentik.test", AUTHENTIK_TOKEN, transport=fake_authentik.transport)

    def npm(conn) -> NPMClient:
        return NPMClient(conn.base_url, verify_tls=conn.verify_tls, transport=fake_npm.transport)

    async with get_sessionmaker()() as db:
        found = await run_checks(db, get_settings(), authentik_factory=ak, npm_factory=npm, **kw)
    return {f.check: f for f in found}, found


async def test_doctor_all_ok_then_failures(admin, fake_npm, fake_authentik):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    assert r.status_code == 201, r.text

    by, found = await _checks(fake_npm, fake_authentik)
    assert by["database"].level == OK and by["migraties"].level == OK
    assert by["authentik"].level == OK and "outpost" in by["authentik"].message
    assert by["npm NPM"].level == OK
    assert by["instellingen"].level in (OK, WARN)  # testinstellingen (http) geven een waarschuwing
    assert exit_code(found) == 0
    assert "npm-secret" not in render(found) and AUTHENTIK_TOKEN not in render(found)

    # NPM plat en een verkeerd wachtwoord: fout per koppeling, exitcode 1.
    fake_npm.down = True
    by, found = await _checks(fake_npm, fake_authentik)
    assert by["npm NPM"].level == FAIL and exit_code(found) == 1
    fake_npm.down = False
    fake_npm.secret = "ander"
    by, _ = await _checks(fake_npm, fake_authentik)
    assert by["npm NPM"].level == FAIL

    # Schema achter op de code.
    by, found = await _checks(fake_npm, fake_authentik, heads={"9999"})
    assert by["migraties"].level == FAIL and "alembic upgrade head" in by["migraties"].message


async def test_doctor_secret_key_mismatch_and_heads(admin, fake_npm, fake_authentik):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    async with get_sessionmaker()() as db:
        await db.execute(text("UPDATE npm_connections SET secret_ciphertext = 'kapot'::bytea"))
        await db.commit()
    by, _ = await _checks(fake_npm, fake_authentik)
    assert by["npm NPM"].level == FAIL and "VAULTX_SECRET_KEY" in by["npm NPM"].message

    assert len(migration_heads()) == 1, "precies één head in de migratieketen"
