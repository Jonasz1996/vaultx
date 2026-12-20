"""Crashrapporten (plugin crashrapporten): server- en browserfouten, samengeteld, zonder geheimen."""

from __future__ import annotations

import pytest
from fastapi import APIRouter

from app.services import crash_reports


async def _plugin(admin, on: bool) -> None:
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"crashrapporten": on}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text


def test_scrub_removes_secrets_and_personal_data():
    text = (
        "login jonas@example.com failed with Bearer abc.def.ghi token=s3cr3t "
        "key 2.AAAAAAAAAAAAAAAA|BBBBBBBBBBBBBBBB|CCCCCCCCCCCCCCCC "
        "sha 0123456789abcdef0123456789abcdef0123 url https://user:pw@host.lan/x?code=123&state=9 "
        "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefgh"
    )
    out = crash_reports.scrub(text)
    for secret in (
        "jonas@example.com",
        "abc.def.ghi",
        "s3cr3t",
        "AAAAAAAAAAAAAAAA",
        "0123456789abcdef0123",
        "pw@",
        "code=123",
        "eyJhbGci",
    ):
        assert secret not in out, (secret, out)
    assert "login" in out and "failed" in out and "https://[weg]@host.lan/x?[weg]" in out
    assert len(crash_reports.scrub("ab " * 2000)) == crash_reports.MAX_MESSAGE


def test_clean_path_drops_query_and_ids():
    p = crash_reports.clean_path("/api/v1/me/notes/7f1c2d3e-1111-2222-3333-444455556666/files/12345?x=1#y")
    assert p == "/api/v1/me/notes/:id/files/:id"


async def test_off_by_default_and_admins_only(admin, make_client):
    assert (await admin.get("/api/v1/crash-reports")).status_code == 404
    await _plugin(admin, True)
    r = await admin.get("/api/v1/crash-reports")
    assert r.status_code == 200, r.text
    assert r.json()["reports"] == []
    user = await make_client()
    await user.login("jonas")
    assert (await user.get("/api/v1/crash-reports")).status_code == 403


async def test_browser_errors_count_together_and_can_be_cleared(admin, make_client):
    await _plugin(admin, True)
    user = await make_client()
    await user.login("jonas")
    body = {
        "kind": "TypeError",
        "message": "x is undefined for jonas@example.com",
        "stack": "TypeError: x is undefined\n    at render (Notes.tsx:12:3)\n    at main.tsx:4:1",
        "path": "/notes?n=abc",
        "version": "0.9.5",
    }
    for line in (12, 13):
        b = {**body, "stack": body["stack"].replace("12:3", f"{line}:3")}
        r = await user.request(
            "POST", "/api/v1/crash-reports/client", json=b, headers=user.mutating_headers()
        )
        assert r.status_code == 200, r.text
    reports = (await admin.get("/api/v1/crash-reports")).json()["reports"]
    assert len(reports) == 1
    rep = reports[0]
    assert rep["count"] == 2 and rep["source"] == "browser" and rep["path"] == "/notes"
    assert "jonas@example.com" not in rep["message"]
    r = await admin.request("DELETE", "/api/v1/crash-reports", headers=admin.mutating_headers())
    assert r.json() == {"deleted": 1}
    assert (await admin.get("/api/v1/crash-reports")).json()["reports"] == []


async def test_browser_reports_are_rate_limited(admin, make_client, monkeypatch):
    await _plugin(admin, True)
    from app.api.v1 import crash_reports as api

    monkeypatch.setattr(api, "CLIENT_PER_HOUR", 2)
    api._recent.clear()
    user = await make_client()
    await user.login("jonas")
    codes = []
    for i in range(3):
        r = await user.request(
            "POST",
            "/api/v1/crash-reports/client",
            json={"message": f"m{i}", "stack": f"s{i}"},
            headers=user.mutating_headers(),
        )
        codes.append(r.status_code)
    assert codes == [200, 200, 429]
    api._recent.clear()


@pytest.fixture
def boom_route(app):
    """Een route die een onverwachte fout geeft (enkel voor deze test)."""
    router = APIRouter()

    @router.get("/api/v1/__crash_test")
    async def boom() -> None:
        raise ValueError("kapot voor jonas@example.com")

    app.include_router(router)
    yield
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") != "/api/v1/__crash_test"]


async def test_server_500_is_recorded_only_when_on(admin, boom_route):
    with pytest.raises(ValueError):
        await admin.get("/api/v1/__crash_test")
    await _plugin(admin, True)
    assert (await admin.get("/api/v1/crash-reports")).json()["reports"] == []
    with pytest.raises(ValueError):
        await admin.get("/api/v1/__crash_test")
    reports = (await admin.get("/api/v1/crash-reports")).json()["reports"]
    assert len(reports) == 1
    rep = reports[0]
    assert rep["source"] == "server" and rep["kind"] == "ValueError" and rep["method"] == "GET"
    assert rep["path"] == "/api/v1/__crash_test" and "jonas@example.com" not in rep["message"]
    assert "boom" in rep["stack"] and rep["request_id"]
