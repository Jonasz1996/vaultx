"""Backlog 150: Systeemstatus (plugin systeemstatus): de controles van doctor en de nodes."""

from __future__ import annotations

from datetime import timedelta

from app.services import nodes
from tests.test_nodes import A, B, _beat


async def _plugin(admin, on: bool | None):
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"systeemstatus": on}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text


async def test_nodes_table_marks_the_odd_commit(admin):
    await _beat("vaultx-1", A)
    await _beat("vaultx-2", A)
    await _beat("vaultx-3", B)
    await _beat("vaultx-oud", A, ago=nodes.ACTIVE + timedelta(minutes=5))
    r = await admin.get("/api/v1/system/nodes")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["here"]["name"] == nodes.node_name()
    assert body["heartbeat_seconds"] == 300 and body["active_minutes"] == 15
    assert body["mixed"] is True
    rows = {n["name"]: n for n in body["nodes"]}
    assert list(rows) == ["vaultx-1", "vaultx-2", "vaultx-3", "vaultx-oud"]
    assert rows["vaultx-1"]["commit_short"] == "aaaaaaa" and rows["vaultx-1"]["active"] is True
    assert rows["vaultx-3"]["odd_commit"] is True and rows["vaultx-1"]["odd_commit"] is False
    # Een node die zweeg, staat er nog bij, maar niet als actief en nooit als afwijkend.
    assert rows["vaultx-oud"]["active"] is False and rows["vaultx-oud"]["odd_commit"] is False


async def test_checks_always_answer_with_the_report(admin):
    await _beat("vaultx-1", A)
    r = await admin.get("/api/v1/system/checks", params={"only": "nodes"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["node"] and body["version"]
    checks = {f["check"] for f in body["findings"]}
    assert "nodes" in checks
    assert set(body["counts"]) == {"ok", "warn", "fail", "info"}
    r = await admin.get("/api/v1/system/checks", params={"only": "bestaat-niet"})
    assert r.status_code == 422


async def test_only_admins_and_plugin_off_gives_404(admin, make_client):
    user = await make_client()
    await user.login("jonas")
    assert (await user.get("/api/v1/system/nodes")).status_code == 403
    assert (await user.get("/api/v1/system/checks")).status_code == 403

    await _plugin(admin, False)
    assert (await admin.get("/api/v1/system/nodes")).status_code == 404
    assert (await admin.get("/api/v1/system/checks")).status_code == 404
    await _plugin(admin, None)
    assert (await admin.get("/api/v1/system/nodes")).status_code == 200
