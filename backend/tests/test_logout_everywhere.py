"""Backlog 14: back-channel logout met verplichte jti tegen hergebruik, en "Overal afmelden"."""

from __future__ import annotations

import time

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import AuditLog, UserSession
from tests.test_device_unlock import BASE as UNLOCK
from tests.test_device_unlock import register
from tests.test_device_unlock import setup as unlock_setup
from tests.test_vault import token


async def _sid() -> str:
    async with get_sessionmaker()() as db:
        return (
            await db.scalars(select(UserSession.oidc_sid).order_by(UserSession.created_at.desc()))
        ).first()


async def test_logout_token_needs_jti_and_is_single_use(make_client, fake_oidc):
    c = await make_client()
    await c.login("ivy")
    other = await make_client()
    url = "/auth/backchannel-logout"

    # Zonder jti: geweigerd, de sessie blijft.
    sid = await _sid()
    r = await other.post(url, data={"logout_token": fake_oidc.logout_token(sid=sid, jti=None)})
    assert r.status_code == 400 and "jti" in r.text
    # Te oud (zonder exp) of verlopen (met exp): geweigerd.
    old = int(time.time()) - 3600
    r = await other.post(url, data={"logout_token": fake_oidc.logout_token(sid=sid, iat=old)})
    assert r.status_code == 400 and "te oud" in r.text
    r = await other.post(url, data={"logout_token": fake_oidc.logout_token(sid=sid, exp=old)})
    assert r.status_code == 400
    assert (await c.get("/api/v1/me")).status_code == 200

    # Geldig: één keer. Hetzelfde token opnieuw insturen: 400.
    tok = fake_oidc.logout_token(sid=sid, exp=int(time.time()) + 120)
    assert (await other.post(url, data={"logout_token": tok})).status_code == 200
    assert (await c.get("/api/v1/me")).status_code == 401
    r = await other.post(url, data={"logout_token": tok})
    assert r.status_code == 400 and "al gebruikt" in r.text


async def test_logout_everywhere(make_client):
    c, account = await unlock_setup(make_client)
    # Twee Bitwarden-apparaten, een ontgrendelapparaat en een tweede browsersessie.
    t1 = await token(c, account.email, account.password_hash, "dev-1")
    t2 = await token(c, account.email, account.password_hash, "dev-2")
    h1 = {"Authorization": f"Bearer {t1.json()['access_token']}"}
    assert (await c.get("/api/sync", headers=h1)).status_code == 200
    r, _ = await register(c, account)
    uid = r.json()["id"]
    second = await make_client()
    await second.login("jonas")
    assert (await second.get("/api/v1/me")).status_code == 200

    # Zonder CSRF-header of zonder sessie: niets.
    assert (await c.post("/auth/logout-everywhere")).status_code == 403
    assert (await (await make_client()).post_json("/auth/logout-everywhere", {})).status_code == 401

    r = await c.post_json("/auth/logout-everywhere", {})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["sessions"] == 2 and out["devices"] == 2 and out["unlock_devices"] == 1
    assert out["redirect_url"]

    assert (await c.get("/api/v1/me")).status_code == 401
    assert (await second.get("/api/v1/me")).status_code == 401
    assert (await c.get("/api/sync", headers=h1)).status_code == 401
    r = await c.post(
        "/identity/connect/token",
        data={"grant_type": "refresh_token", "refresh_token": t2.json()["refresh_token"], "client_id": "cli"},
    )
    assert r.status_code == 400

    # Opnieuw inloggen werkt; het ontgrendelapparaat is ingetrokken.
    await c.login("jonas")
    assert (await c.get(f"{UNLOCK}/{uid}")).json()["active"] is False
    assert (await token(c, account.email, account.password_hash, "dev-3")).status_code == 200
    async with get_sessionmaker()() as db:
        row = (await db.scalars(select(AuditLog).where(AuditLog.action == "auth.logout_everywhere"))).one()
        assert row.details == {"sessions": 2, "devices": 2, "unlock_devices": 1}
