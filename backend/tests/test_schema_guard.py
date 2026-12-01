"""Backlog 28: een node met oudere code dan het schema weigert schrijven tijdens een rolling update."""

from __future__ import annotations

from sqlalchemy import text

from app.core.db import get_sessionmaker
from app.core.schema_guard import SCHEMA
from tests.test_vault_orgs import _person


async def _set_extra_revision(present: bool) -> None:
    async with get_sessionmaker()() as db:
        if present:
            await db.execute(text("INSERT INTO alembic_version (version_num) VALUES ('9999_nieuwer')"))
        else:
            await db.execute(text("DELETE FROM alembic_version WHERE version_num = '9999_nieuwer'"))
        await db.commit()
    SCHEMA.reset()


async def test_writes_refused_while_schema_is_ahead(make_client):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    await _set_extra_revision(True)
    try:
        # Lezen gaat door, schrijven niet: 503 met Retry-After, in beide foutformaten.
        assert (await jonas.get("/api/sync", headers=bw)).status_code == 200
        assert (await jonas.get("/api/v1/me")).status_code == 200
        r = await jonas.post("/api/folders", json={"name": "2.a|b|c"}, headers=bw)
        assert r.status_code == 503 and r.headers["retry-after"] == "30"
        assert "bijgewerkt" in r.json()["message"]
        r = await jonas.post_json("/api/v1/notes", {"title": "x"})
        assert r.status_code == 503 and "bijgewerkt" in r.json()["detail"]
        # Gezondheid, inloggen en tokens verversen blijven werken.
        assert (await jonas.get("/health/ready")).status_code == 200
        r = await jonas.post(
            "/identity/connect/token", data={"grant_type": "refresh_token", "refresh_token": "x"}
        )
        assert r.status_code == 400
    finally:
        await _set_extra_revision(False)
    r = await jonas.post("/api/folders", json={"name": "2.a|b|c"}, headers=bw)
    assert r.status_code == 200
