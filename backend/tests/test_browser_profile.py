"""VaultX-profiel (plugin vaultx-profiel): versleutelde bladwijzers en instellingen per gebruiker."""

from __future__ import annotations

from app import plugins
from app.core.config import get_settings
from tests.test_vault import bearer, enroll

BLOB = "2.aXY=|Y3Q=|bWFj"


async def test_profile_versions_conflict_and_prune(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    bw = await bearer(c, account)

    r = await c.get("/api/vaultx/profile", headers=bw)
    assert r.status_code == 200, r.text
    assert r.json()["sections"] == [] and r.json()["max_bytes"] > 0

    # Enkel versleutelde inhoud, enkel gekende onderdelen, enkel met een kluistoken.
    plain = {"data": '{"bar": []}xxxxxx', "base_revision": 0}
    r = await c.put("/api/vaultx/profile/bladwijzers", json=plain, headers=bw)
    assert r.status_code == 400
    r = await c.put("/api/vaultx/profile/geschiedenis", json={"data": BLOB, "base_revision": 0}, headers=bw)
    assert r.status_code == 404
    anon = await make_client()
    assert (await anon.get("/api/vaultx/profile")).status_code == 401

    r = await c.put("/api/vaultx/profile/bladwijzers", json={"data": BLOB, "base_revision": 0}, headers=bw)
    assert r.status_code == 200, r.text
    assert r.json()["revision"] == 1 and "data" not in r.json()
    # Een tweede browser die nog op 0 bouwt, krijgt 409 en moet eerst ophalen.
    r = await c.put("/api/vaultx/profile/bladwijzers", json={"data": BLOB, "base_revision": 0}, headers=bw)
    assert r.status_code == 409
    r = await c.put("/api/vaultx/profile/instellingen", json={"data": BLOB, "base_revision": 0}, headers=bw)
    assert r.status_code == 200

    cur = (await c.get("/api/vaultx/profile", headers=bw)).json()["sections"]
    assert [(s["section"], s["revision"], s["data"]) for s in cur] == [
        ("bladwijzers", 1, BLOB),
        ("instellingen", 1, BLOB),
    ]
    assert cur[0]["device"]

    # Iemand anders ziet niets van jonas.
    other_c = await make_client()
    other = await bearer(other_c, await enroll(other_c, "ander"))
    assert (await other_c.get("/api/vaultx/profile", headers=other)).json()["sections"] == []

    # Enkel de laatste profile_keep versies blijven.
    settings = get_settings()
    old_keep = settings.profile_keep
    settings.profile_keep = 3
    try:
        for base in range(1, 6):
            r = await c.put(
                "/api/vaultx/profile/bladwijzers", json={"data": BLOB, "base_revision": base}, headers=bw
            )
            assert r.status_code == 200, r.text
    finally:
        settings.profile_keep = old_keep
    versions = (await c.get("/api/vaultx/profile/bladwijzers/versions", headers=bw)).json()["versions"]
    assert [v["revision"] for v in versions] == [6, 5, 4]
    r = await c.get("/api/vaultx/profile/bladwijzers/versions/5", headers=bw)
    assert r.status_code == 200 and r.json()["data"] == BLOB
    assert (await c.get("/api/vaultx/profile/bladwijzers/versions/1", headers=bw)).status_code == 404

    # Te groot: geweigerd.
    old_max = settings.profile_max_kb
    settings.profile_max_kb = 16
    try:
        big = "2." + "A" * 20000 + "|Y3Q=|bWFj"
        r = await c.put("/api/vaultx/profile/bladwijzers", json={"data": big, "base_revision": 6}, headers=bw)
        assert r.status_code == 400
    finally:
        settings.profile_max_kb = old_max


async def test_profile_plugin_off_is_404(make_client):
    c = await make_client()
    bw = await bearer(c, await enroll(c, "jonas"))
    settings = get_settings()
    old = settings.plugins_disabled
    try:
        settings.plugins_disabled = ["vaultx-profiel"]
        assert not plugins.is_enabled("vaultx-profiel", settings)
        assert (await c.get("/api/vaultx/profile", headers=bw)).status_code == 404
    finally:
        settings.plugins_disabled = old
