"""N5: mislukte logins en geweigerde toegang uit de events-API van Authentik."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any


def _ago(**kw) -> str:
    return (datetime.now(UTC) - timedelta(**kw)).isoformat().replace("+00:00", "Z")


def _ev(
    action: str, created: str, *, user: str = "AnonymousUser", ip: str = "10.0.0.5", **ctx
) -> dict[str, Any]:
    return {
        "pk": f"{action}-{created}",
        "action": action,
        "created": created,
        "user": {"pk": 1, "username": user},
        "client_ip": ip,
        "context": ctx,
    }


APP = {"pk": "a1", "app": "authentik_core", "model_name": "application", "name": "Grafana"}


def _events() -> list[dict[str, Any]]:
    return [
        _ev("login_failed", _ago(minutes=5), username="jonas", stage={"name": "default-password"}),
        _ev("login_failed", _ago(hours=2), username="jonas", ip="203.0.113.9"),
        _ev("login_failed", _ago(hours=3), username="admin"),
        _ev("login_failed", _ago(days=3), username="oud"),  # buiten het venster
        _ev(
            "policy_execution",
            _ago(minutes=10),
            user="bob",
            result={"passing": False, "messages": ["Niet in de groep"]},
            request={"obj": APP},
            binding={"policy": {"name": "enkel-beheer"}},
        ),
        _ev(
            "policy_execution", _ago(minutes=11), user="jonas", result={"passing": True}, request={"obj": APP}
        ),
        _ev("authorize_application", _ago(minutes=20), user="jonas", authorized_application=APP),
        _ev("authorize_application", _ago(minutes=21), user="bob", authorized_application=APP),
        _ev("suspicious_request", _ago(hours=1), message="Invalid token"),
    ]


async def test_events_summary_for_admins(admin, make_client, fake_authentik):
    fake_authentik.events = _events()
    r = await admin.get("/api/v1/authentik-events")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["error"] is None and not data["truncated"]
    [jonas, other] = data["failed_by_user"]
    assert jonas["key"] == "jonas" and jonas["count"] == 2
    assert jonas["others"] == ["10.0.0.5", "203.0.113.9"]
    assert other["key"] == "admin"
    [denied] = data["denied_by_app"]
    assert denied == {**denied, "key": "Grafana", "count": 1, "others": ["bob"]}
    [opened] = data["opened_by_app"]
    assert opened["count"] == 2 and opened["others"] == ["bob", "jonas"]
    kinds = [e["kind"] for e in data["recent"]]
    assert kinds == ["login_failed", "denied", "suspicious", "login_failed", "login_failed"]
    assert (
        "enkel-beheer" in data["recent"][1]["message"] and "Niet in de groep" in data["recent"][1]["message"]
    )

    # Een week terug: ook de oude mislukte login.
    week = (await admin.get("/api/v1/authentik-events", params={"hours": 168})).json()
    assert {c["key"] for c in week["failed_by_user"]} == {"jonas", "admin", "oud"}

    member = await make_client()
    await member.login("bob")
    assert (await member.get("/api/v1/authentik-events")).status_code == 403


async def test_events_truncated_and_authentik_down(admin, fake_authentik, monkeypatch):
    from app.services import authentik_events

    monkeypatch.setattr(authentik_events, "MAX_PER_ACTION", 3)
    fake_authentik.events = [_ev("login_failed", _ago(minutes=i), username=f"u{i}") for i in range(5)]
    data = (await admin.get("/api/v1/authentik-events")).json()
    assert data["truncated"] and sum(c["count"] for c in data["failed_by_user"]) == 3

    fake_authentik.down = True
    data = (await admin.get("/api/v1/authentik-events")).json()
    assert data["error"] and data["failed_by_user"] == []
