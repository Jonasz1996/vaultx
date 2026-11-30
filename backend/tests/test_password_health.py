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
    assert (await admin.get("/api/v1/password-health/pwned/ABCDE")).status_code == 502
