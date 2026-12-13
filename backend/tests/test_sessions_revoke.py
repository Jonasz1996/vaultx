"""Backlog 275: één sessie afmelden, en alle andere (je huidige sessie blijft)."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import AuditLog


async def _person(make_client, sub: str, n: int):
    clients = []
    for _ in range(n):
        c = await make_client()
        assert (await c.login(sub)).status_code == 303
        clients.append(c)
    me = (await clients[0].get("/api/v1/me")).json()
    return clients, me["id"]


async def _audit(action: str) -> list[dict]:
    async with get_sessionmaker()() as db:
        rows = await db.scalars(select(AuditLog).where(AuditLog.action == action))
        return [r.details or {} for r in rows]


async def test_revoke_one_session(make_client):
    (a, b), me = await _person(make_client, "jonas", 2)
    sessions = (await a.get("/api/v1/me/sessions")).json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    other = next(s for s in sessions if not s["current"])

    r = await a.delete_(f"/api/v1/users/{me}/sessions/{other['id']}")
    assert r.status_code == 200, r.text
    assert r.json() == {"revoked": 1}
    # De andere browser is afgemeld, deze niet.
    assert (await b.get("/api/v1/me")).status_code == 401
    assert (await a.get("/api/v1/me")).status_code == 200
    assert [s["current"] for s in (await a.get("/api/v1/me/sessions")).json()] == [True]
    # Een tweede keer: niets meer te doen.
    again = await a.delete_(f"/api/v1/users/{me}/sessions/{other['id']}")
    assert again.status_code == 200 and again.json() == {"revoked": 0}
    assert await _audit("session.revoked") == [{"via": "oidc", "current": False}]


async def test_revoke_all_other_sessions_keeps_the_current_one(make_client):
    (a, b, c), me = await _person(make_client, "jonas", 3)
    r = await a.post(f"/api/v1/users/{me}/sessions/revoke?keep_current=true", headers=a.mutating_headers())
    assert r.status_code == 200, r.text
    assert r.json() == {"revoked": 2}
    assert (await a.get("/api/v1/me")).status_code == 200
    for other in (b, c):
        assert (await other.get("/api/v1/me")).status_code == 401
    assert await _audit("session.revoked_all") == [{"count": 2, "others_only": True}]


async def test_only_yourself_or_an_admin(admin, make_client):
    (j1, j2), jonas = await _person(make_client, "jonas", 2)
    (bob,), _ = await _person(make_client, "bob", 1)
    target = (await j1.get("/api/v1/me/sessions")).json()[0]["id"]

    assert (await bob.delete_(f"/api/v1/users/{jonas}/sessions/{target}")).status_code == 403
    # Een sessie van iemand anders langs je eigen pad, of een onbekende: niet gevonden.
    bob_id = (await bob.get("/api/v1/me")).json()["id"]
    assert (await bob.delete_(f"/api/v1/users/{bob_id}/sessions/{target}")).status_code == 404
    assert (await j1.delete_(f"/api/v1/users/{jonas}/sessions/{uuid.uuid4()}")).status_code == 404

    # Een beheerder kan het wel; keep_current geldt enkel voor je eigen sessies.
    r = await admin.post(
        f"/api/v1/users/{jonas}/sessions/revoke?keep_current=true", headers=admin.mutating_headers()
    )
    assert r.status_code == 200 and r.json() == {"revoked": 2}
    assert (await j1.get("/api/v1/me")).status_code == 401
    assert (await j2.get("/api/v1/me")).status_code == 401
    assert (await admin.get("/api/v1/me")).status_code == 200
