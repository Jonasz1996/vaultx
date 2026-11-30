"""Punt 6 (30/11): elke nieuwe API-sleutel verloopt; oude en ongebruikte sleutels vallen op."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import update

from app.core.db import get_sessionmaker
from app.models import ApiKey
from app.models.base import utcnow
from app.services.doctor import OK, WARN


async def _doctor_keys(fake_npm, fake_authentik):
    from tests.test_doctor import _checks

    _, found = await _checks(fake_npm, fake_authentik)
    return [f for f in found if f.check == "api-sleutels"]


async def test_expiry_is_mandatory_and_old_keys_are_flagged(admin, fake_npm, fake_authentik):
    # Zonder keuze: 90 dagen. "Nooit" bestaat niet meer, en meer dan een jaar ook niet.
    r = await admin.post_json("/api/v1/me/api-keys", {"name": "Dashboard"})
    assert r.status_code == 201, r.text
    key = r.json()["key"]
    days = (key["expires_at"][:10], (utcnow() + timedelta(days=90)).date().isoformat())
    assert days[0] == days[1] and key["warnings"] == []
    for bad in (None, 0, 366):
        r = await admin.post_json("/api/v1/me/api-keys", {"name": "x", "expires_in_days": bad})
        assert r.status_code == 422, bad
    assert [f.level for f in await _doctor_keys(fake_npm, fake_authentik)] == [OK]

    # Een oude sleutel van vóór deze regel: geen vervaldatum, drie weken oud, nooit gebruikt.
    old = (await admin.post_json("/api/v1/me/api-keys", {"name": "Oud", "expires_in_days": 30})).json()
    async with get_sessionmaker()() as db:
        await db.execute(
            update(ApiKey)
            .where(ApiKey.id == old["key"]["id"])
            .values(expires_at=None, created_at=utcnow() - timedelta(days=21))
        )
        await db.commit()
    keys = {k["name"]: k for k in (await admin.get("/api/v1/me/api-keys")).json()}
    assert keys["Oud"]["warnings"] == ["geen vervaldatum", "nooit gebruikt"]
    assert keys["Dashboard"]["warnings"] == []
    # Hij werkt nog: intrekken doe je zelf.
    r = await admin.get("/api/v1/stats", headers={"Authorization": f"Bearer {old['token']}"})
    assert r.status_code == 200
    keys = {k["name"]: k for k in (await admin.get("/api/v1/me/api-keys")).json()}
    assert keys["Oud"]["warnings"] == ["geen vervaldatum"]

    # Lang niet gebruikt en verlopen.
    async with get_sessionmaker()() as db:
        await db.execute(
            update(ApiKey)
            .where(ApiKey.id == old["key"]["id"])
            .values(expires_at=utcnow() - timedelta(days=1), last_used_at=utcnow() - timedelta(days=120))
        )
        await db.commit()
    keys = {k["name"]: k for k in (await admin.get("/api/v1/me/api-keys")).json()}
    assert keys["Oud"]["warnings"] == ["verlopen", "120 dagen niet gebruikt"]

    found = await _doctor_keys(fake_npm, fake_authentik)
    assert (
        [f.level for f in found] == [WARN]
        and "Oud" in found[0].message
        and old["token"] not in found[0].message
    )

    # Ingetrokken: geen melding meer.
    await admin.delete_(f"/api/v1/me/api-keys/{old['key']['id']}")
    assert [f.level for f in await _doctor_keys(fake_npm, fake_authentik)] == [OK]
