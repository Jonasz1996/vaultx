"""Backlog 42: CSP-overtredingen komen beperkt en zonder geheimen in de auditlog."""

import json

import pytest
from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import AuditLog
from app.services import csp_reports
from app.services.csp_reports import CspLimiter, CspViolation, parse_reports


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch):
    monkeypatch.setattr(csp_reports, "limiter", CspLimiter(per_hour=3))


CSP = {"content-type": "application/csp-report"}
REPORTS = {"content-type": "application/reports+json"}


def legacy(blocked="https://evil.example/x.js?token=abc", document="https://vaultx.test/#/send/a/b?code=1"):
    return json.dumps(
        {
            "csp-report": {
                "document-uri": document,
                "violated-directive": "script-src-elem 'self'",
                "effective-directive": "script-src-elem",
                "blocked-uri": blocked,
                "disposition": "enforce",
            }
        }
    ).encode()


async def rows() -> list[AuditLog]:
    async with get_sessionmaker()() as db:
        return list(await db.scalars(select(AuditLog).where(AuditLog.action == "security.csp_violation")))


def test_parse_strips_query_and_path():
    [v] = parse_reports(legacy(document="https://vaultx.test/kluis?token=geheim"), "application/csp-report")
    assert v == CspViolation("script-src-elem", "https://evil.example", "/kluis", "enforce")


def test_parse_reporting_api_and_keywords():
    body = [
        {
            "type": "csp-violation",
            "body": {
                "documentURL": "https://v.test/a?x=1",
                "blockedURL": "inline",
                "effectiveDirective": "style-src-attr",
            },
        },
        {"type": "deprecation", "body": {}},
        {
            "type": "csp-violation",
            "body": {
                "documentURL": "https://v.test/b",
                "blockedURL": "data:image/png;base64,AAA",
                "effectiveDirective": "img-src",
            },
        },
    ]
    out = parse_reports(json.dumps(body).encode(), "application/reports+json")
    assert [(v.directive, v.blocked, v.document) for v in out] == [
        ("style-src-attr", "inline", "/a"),
        ("img-src", "data:", "/b"),
    ]


@pytest.mark.parametrize(
    ("raw", "ctype"),
    [
        (b"niet json", "application/csp-report"),
        (legacy(), "text/plain"),
        (b"{}", "application/json"),
        (b"", None),
    ],
)
def test_parse_ignores_garbage(raw, ctype):
    assert parse_reports(raw, ctype) == []


def test_limiter_dedupes_and_caps():
    lim = CspLimiter(per_hour=2, window=100)
    a, b, c = (CspViolation("script-src", f"https://{h}", "/") for h in "abc")
    assert lim.allow(a, 0) and not lim.allow(a, 1)
    assert lim.allow(b, 2) and not lim.allow(c, 3)
    assert lim.dropped == 2
    assert lim.allow(a, 150) and lim.allow(c, 151)


async def test_endpoint_records_limited_audit(make_client):
    c = await make_client()
    r = await c.post("/api/v1/csp-report", content=legacy(), headers=CSP)
    assert r.status_code == 204
    # Zelfde melding nogmaals: niet opnieuw in de audit.
    await c.post("/api/v1/csp-report", content=legacy(), headers=CSP)
    [row] = await rows()
    assert row.actor_type == "anonymous" and row.outcome == "denied" and row.target_id == "/"
    assert row.details == {
        "directive": "script-src-elem",
        "blocked": "https://evil.example",
        "document": "/",
        "disposition": "enforce",
    }
    assert "token" not in json.dumps(row.details) and "code" not in json.dumps(row.details)

    # Een vloed van verschillende meldingen: hoogstens het plafond (3 per uur in deze test).
    for i in range(10):
        await c.post(
            "/api/v1/csp-report",
            content=legacy(blocked=f"https://e{i}.example/x.js"),
            headers=CSP,
        )
    assert len(await rows()) == 3


async def test_endpoint_rejects_large_and_ignores_garbage(make_client):
    c = await make_client()
    r = await c.post("/api/v1/csp-report", content=b"x" * (70 * 1024), headers=CSP)
    assert r.status_code == 413
    r = await c.post("/api/v1/csp-report", content=b"[1,2]", headers=REPORTS)
    assert r.status_code == 204
    assert await rows() == []
