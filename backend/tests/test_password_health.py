"""Wachtwoordgezondheid: HIBP-opzoeking via VaultX met k-anonimiteit (enkel 5 tekens van de hash)."""

from __future__ import annotations

import httpx
import pytest

from app.services import hibp

SUFFIXES = "1E4C9B93F3F0682250B6CF8331B7EE68FD8:3861493\r\n0000000000000000000000000000000000:0\r\n"


@pytest.fixture
def fake_hibp(monkeypatch):
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=SUFFIXES)

    monkeypatch.setattr(hibp, "TRANSPORT", httpx.MockTransport(handle))
    hibp.clear_cache()
    yield seen
    hibp.clear_cache()


async def test_only_prefix_leaves_and_answer_is_cached(admin, fake_hibp):
    r = await admin.get("/api/v1/password-health/pwned/5baa6")
    assert r.status_code == 200, r.text
    assert "1E4C9B93F3F0682250B6CF8331B7EE68FD8:3861493" in r.text
    [req] = fake_hibp
    assert str(req.url) == "https://api.pwnedpasswords.com/range/5BAA6"
    assert req.headers["add-padding"] == "true"
    assert (await admin.get("/api/v1/password-health/pwned/5BAA6")).status_code == 200
    assert len(fake_hibp) == 1, "tweede keer uit de cache"


@pytest.mark.parametrize("bad", ["5baa", "5baa61", "zzzzz", "5baa6%2F"])
async def test_rejects_anything_but_five_hex(admin, fake_hibp, bad):
    r = await admin.get(f"/api/v1/password-health/pwned/{bad}")
    assert r.status_code in (307, 404, 422), r.text
    assert not fake_hibp


async def test_needs_login(make_client, fake_hibp):
    anon = await make_client()
    assert (await anon.get("/api/v1/password-health/pwned/5BAA6")).status_code == 401
    assert not fake_hibp


async def test_upstream_error(admin, monkeypatch):
    monkeypatch.setattr(hibp, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(503)))
    hibp.clear_cache()
    r = await admin.get("/api/v1/password-health/pwned/ABCDE")
    assert r.status_code == 503 and r.json()["error"] == "leakcheck_unreachable", r.text
    assert r.json()["detail"].startswith("Lekcheck niet bereikbaar") and "HTTP 503" in r.json()["detail"]


async def test_unreachable_fails_fast_and_stops_the_daily_check(admin, monkeypatch):
    """Webcheck 13/12: een node zonder internet gaf een kale 502 en elke vraag wachtte opnieuw. Nu
    "lekcheck niet bereikbaar", twee minuten onthouden: geen nieuwe pogingen en geen vanzelf-controle."""
    calls: list[httpx.Request] = []

    def down(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectError("geen route", request=request)

    monkeypatch.setattr(hibp, "TRANSPORT", httpx.MockTransport(down))
    hibp.clear_cache()
    for prefix in ("ABCDE", "12345"):
        r = await admin.get(f"/api/v1/password-health/pwned/{prefix}")
        assert r.status_code == 503 and r.json()["error"] == "leakcheck_unreachable", r.text
        assert "(ConnectError)" in r.json()["detail"]
    assert len(calls) == 1, "de tweede vraag faalt meteen, zonder HIBP opnieuw te proberen"
    state = (await admin.get("/api/v1/password-health/leaks")).json()
    assert state["unreachable"] == "ConnectError" and state["due"] is False

    # Na de wachttijd probeert VaultX opnieuw; lukt het, dan is alles weer normaal.
    monkeypatch.setattr(hibp, "DOWN_SECONDS", 0.0)
    monkeypatch.setattr(hibp, "TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(200, text="0018A:3")))
    r = await admin.get("/api/v1/password-health/pwned/ABCDE")
    assert r.status_code == 200 and r.text == "0018A:3"
    state = (await admin.get("/api/v1/password-health/leaks")).json()
    assert state["unreachable"] is None and state["due"] is True
