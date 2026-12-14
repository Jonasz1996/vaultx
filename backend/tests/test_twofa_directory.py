"""Waar kan tweestapsverificatie aan? (backlog 225, plugin tweestap-mogelijk, standaard uit)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, text, update

from app.core.db import get_sessionmaker
from app.models import AuditLog, TwofaDirectory
from app.services import twofa_directory
from tests.test_link_archive import _plugins

SITES = "/api/v1/tweestap/sites"


def _directory(n: int = 120, **extra: object) -> dict[str, object]:
    sites: dict[str, object] = {
        f"site{i}.example": {"methods": ["sms", "totp"], "documentation": f"https://site{i}.example/2fa"}
        for i in range(n)
    }
    sites.update(extra)
    return sites


@pytest.fixture
def source(monkeypatch):
    """Een nep-2FA Directory: antwoordt met ``state["body"]`` (of gooit die fout) en telt de aanvragen."""
    state: dict[str, object] = {"body": _directory(), "status": 200, "calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] = int(state["calls"]) + 1  # type: ignore[call-overload]
        assert str(request.url) == twofa_directory.SOURCE
        assert request.headers["user-agent"] == twofa_directory.USER_AGENT
        body = state["body"]
        if isinstance(body, Exception):
            raise body
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        return httpx.Response(int(state["status"]), content=content)  # type: ignore[call-overload]

    monkeypatch.setattr(twofa_directory, "TRANSPORT", httpx.MockTransport(handler))
    return state


async def _set(**values: object) -> None:
    async with get_sessionmaker()() as db:
        await db.execute(update(TwofaDirectory).values(**values))
        await db.commit()


async def _week_later() -> None:
    """De lijst (en de laatste poging) is 8 dagen oud."""
    old = datetime.now(UTC) - timedelta(days=8)
    await _set(fetched_at=old, attempted_at=old)


async def _audit() -> list[AuditLog]:
    async with get_sessionmaker()() as db:
        query = select(AuditLog).where(AuditLog.action == "tweestap.vernieuwen").order_by(AuditLog.id)
        return list((await db.scalars(query)).all())


async def test_off_by_default(admin, source):
    assert (await admin.get(SITES)).status_code == 404
    assert source["calls"] == 0


async def test_list_fetched_once_shared_and_cached_in_the_browser(admin, make_client, source):
    await _plugins(admin, tweestap_mogelijk=True)
    user = await make_client()
    assert (await user.login("lid")).status_code == 303

    r = await user.get(SITES)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 120 and body["error"] is None and body["fetched_at"]
    assert body["sites"]["site7.example"] == "https://site7.example/2fa"
    assert body["attribution"] == "Data sourced from 2FA Directory by 2factorauth"
    assert r.headers["cache-control"] == "private, no-cache, no-transform"
    assert r.headers["content-encoding"] == "gzip"  # ±2000 sites in het echt
    tag = r.headers["etag"]

    # Hoogstens eens per week: de tweede vraag (ook van een andere gebruiker) haalt niets op.
    again = await admin.get(SITES)
    assert again.status_code == 200 and again.json()["count"] == 120
    assert source["calls"] == 1
    same = await user.get(SITES, headers={"If-None-Match": tag})
    assert same.status_code == 304 and same.content == b""
    assert same.headers["cache-control"] == "private, no-cache, no-transform"

    # Een week later haalt de volgende vraag een nieuwe lijst; de ETag verandert mee.
    await _week_later()
    source["body"] = _directory(130)
    newer = await user.get(SITES, headers={"If-None-Match": tag})
    assert newer.status_code == 200 and newer.json()["count"] == 130
    assert source["calls"] == 2


async def test_only_valid_domains_totp_and_https_manuals(admin, source):
    source["body"] = _directory(
        **{
            "UPPER.Example.": {"methods": ["totp"]},
            "evil.example": {"methods": ["totp"], "documentation": "javascript:alert(1)"},
            "plain.example": {"methods": ["totp"], "documentation": "http://plain.example/2fa"},
            "quote.example": {"methods": ["totp"], "documentation": 'https://quote.example/"><script>'},
            "sms-only.example": {"methods": ["sms"], "documentation": "https://sms-only.example"},
            "geen methodes.example": {"documentation": "https://x.example"},
            "localhost": {"methods": ["totp"]},
            "-bad-.example": {"methods": ["totp"]},
            "list.example": ["totp"],
        }
    )
    await _plugins(admin, tweestap_mogelijk=True)
    sites = (await admin.get(SITES)).json()["sites"]
    assert sites["upper.example"] == ""
    assert sites["evil.example"] == "" and sites["plain.example"] == "" and sites["quote.example"] == ""
    for gone in ("sms-only.example", "geen methodes.example", "localhost", "-bad-.example", "list.example"):
        assert gone not in sites
    assert len(sites) == 124


async def test_failure_keeps_the_previous_list_and_waits_an_hour(admin, source):
    await _plugins(admin, tweestap_mogelijk=True)
    assert (await admin.get(SITES)).json()["count"] == 120

    await _week_later()
    source["status"] = 503
    body = (await admin.get(SITES)).json()
    assert body["count"] == 120 and body["sites"]["site1.example"]
    assert body["error"] == "2FA Directory antwoordde met 503" and body["attempted_at"]
    # Niet bij elke pagina opnieuw proberen.
    await admin.get(SITES)
    assert source["calls"] == 2

    await _set(attempted_at=datetime.now(UTC) - timedelta(hours=2))
    source["body"] = httpx.ConnectError("geen internet")
    assert (await admin.get(SITES)).json()["error"] == "2FA Directory is niet bereikbaar (ConnectError)"

    await _set(attempted_at=datetime.now(UTC) - timedelta(hours=2))
    source["body"], source["status"] = _directory(140), 200
    body = (await admin.get(SITES)).json()
    assert body["count"] == 140 and body["error"] is None
    assert source["calls"] == 4


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (_directory(99), "onvolledige lijst (99 sites)"),
        (b"<html>Cloudflare</html>", "geen geldige JSON"),
        ([["Site", {"domain": "site.example"}]], "onverwacht formaat (geen object per domein)"),
    ],
)
async def test_a_bad_answer_is_never_accepted(admin, source, answer, error):
    source["body"] = answer
    await _plugins(admin, tweestap_mogelijk=True)
    body = (await admin.get(SITES)).json()
    assert body["error"] == error
    assert body["count"] == 0 and body["sites"] == {} and body["fetched_at"] is None


async def test_too_big(admin, source, monkeypatch):
    monkeypatch.setattr(twofa_directory, "MAX_BYTES", 1000)
    await _plugins(admin, tweestap_mogelijk=True)
    assert (await admin.get(SITES)).json()["error"] == "de lijst is groter dan 8 MB"


async def test_refresh_now_for_admins_audited(admin, make_client, source):
    await _plugins(admin, tweestap_mogelijk=True)
    user = await make_client()
    assert (await user.login("lid")).status_code == 303
    r = await user.request("POST", "/api/v1/tweestap/vernieuwen", headers=user.mutating_headers())
    assert r.status_code == 403
    assert source["calls"] == 0

    r = await admin.request("POST", "/api/v1/tweestap/vernieuwen", headers=admin.mutating_headers())
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "opgehaald" and r.json()["count"] == 120
    # Ook als de lijst nog vers is.
    source["status"] = 500
    r = await admin.request("POST", "/api/v1/tweestap/vernieuwen", headers=admin.mutating_headers())
    assert r.json()["outcome"] == "mislukt" and r.json()["count"] == 120
    assert source["calls"] == 2

    rows = await _audit()
    seen = [(a.outcome, a.details.get("sites")) for a in rows]
    assert seen == [("denied", None), ("success", 120), ("failure", 120)]
    assert rows[2].details["fout"] == "2FA Directory antwoordde met 500"


async def test_one_node_at_a_time(admin, source):
    await _plugins(admin, tweestap_mogelijk=True)
    async with get_sessionmaker()() as other:
        # Een andere node haalt de lijst net op (houdt het slot).
        await other.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": twofa_directory.LOCK})
        r = await admin.request("POST", "/api/v1/tweestap/vernieuwen", headers=admin.mutating_headers())
        assert r.status_code == 409 and "andere node" in r.json()["detail"]
        body = (await admin.get(SITES)).json()
        assert body["count"] == 0 and body["fetched_at"] is None
        await other.rollback()
    assert source["calls"] == 0
    assert (await admin.get(SITES)).json()["count"] == 120
