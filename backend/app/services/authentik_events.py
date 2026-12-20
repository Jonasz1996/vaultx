"""Authentik-gebeurtenissen op het dashboard (N5): mislukte logins en geweigerde toegang.

VaultX leest de events-API van Authentik live (niets in de eigen database) en telt per
gebruiker en per app:

- `login_failed`: een mislukte login (verkeerd wachtwoord, MFA, onbekende gebruiker);
- `policy_execution` met `passing: false`: een policy weigerde iemand. Authentik schrijft dat
  enkel voor policies met *Execution logging* aan; een groeps- of gebruikersbinding zonder policy
  logt Authentik niet;
- `suspicious_request`: Authentik vond een verzoek verdacht (bv. een vervalste token);
- `authorize_application`: iemand opende een app (ter vergelijking: wie kwam er wel in).

Per soort leest VaultX de laatste MAX_PER_ACTION events. Zijn dat er meer in het gekozen venster,
dan staat `truncated` op true.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import _
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.npm_client import parse_npm_time
from app.services.principal import Principal

MAX_PER_ACTION = 200
ACTIONS = ("login_failed", "policy_execution", "suspicious_request", "authorize_application")
ANONYMOUS = {"", "AnonymousUser"}


@dataclass(slots=True)
class Count:
    key: str
    count: int = 0
    last: datetime | None = None
    others: set[str] = field(default_factory=set)  # ip's (per gebruiker) of gebruikers (per app)

    def add(self, when: datetime, other: str | None) -> None:
        self.count += 1
        if self.last is None or when > self.last:
            self.last = when
        if other:
            self.others.add(other)

    def out(self) -> dict[str, Any]:
        return {"key": self.key, "count": self.count, "last": self.last, "others": sorted(self.others)[:10]}


@dataclass(slots=True)
class EventRow:
    created: datetime
    kind: str
    user: str
    app: str | None
    ip: str | None
    message: str


def _user(ev: dict[str, Any]) -> str:
    ctx = ev.get("context") or {}
    user = ev.get("user") or {}
    name = str(user.get("username") or "")
    if name in ANONYMOUS:  # mislukte login: Authentik zet de ingetikte naam in de context
        name = str(ctx.get("username") or (ctx.get("http_request") or {}).get("user") or "")
    return name or _("unknown")


def _app(ev: dict[str, Any]) -> str | None:
    ctx = ev.get("context") or {}
    for obj in (
        ctx.get("authorized_application"),
        ((ctx.get("request") or {}).get("obj")),
        ((ctx.get("request") or {}).get("context") or {}).get("application"),
    ):
        if (
            isinstance(obj, dict)
            and obj.get("name")
            and obj.get("model_name", "application") == "application"
        ):
            return str(obj["name"])
    return None


def _denied(ev: dict[str, Any]) -> bool:
    result = (ev.get("context") or {}).get("result") or {}
    return result.get("passing") is False


def _message(ev: dict[str, Any], kind: str) -> str:
    ctx = ev.get("context") or {}
    if kind == "login_failed":
        stage = (ctx.get("stage") or {}).get("name")
        return _("Failed login{value}", value=_(" (stage {stage})", stage=stage) if stage else "")
    if kind == "denied":
        policy = (ctx.get("binding") or {}).get("policy") or {}
        msgs = ((ctx.get("result") or {}).get("messages")) or []
        why = "; ".join(str(m) for m in msgs)[:200]
        name = policy.get("name") if isinstance(policy, dict) else None
        return (
            _("Access denied")
            + (_(" by policy {name}", name=name) if name else "")
            + (f": {why}" if why else "")
        )
    return str(ctx.get("message") or _("Suspicious request"))[:200]


def summarize(events_by_action: dict[str, list[dict[str, Any]]], since: datetime) -> dict[str, Any]:
    failed: dict[str, Count] = {}
    denied: dict[str, Count] = {}
    opened: dict[str, Count] = {}
    recent: list[EventRow] = []
    truncated = False
    for action, events in events_by_action.items():
        in_window = []
        for ev in events:
            when = parse_npm_time(ev.get("created"))
            if when is None or when < since:
                continue
            in_window.append((when, ev))
        if len(events) >= MAX_PER_ACTION and len(in_window) == len(events):
            truncated = True
        for when, ev in in_window:
            user, app, ip = _user(ev), _app(ev), ev.get("client_ip")
            if action == "login_failed":
                failed.setdefault(user, Count(user)).add(when, ip)
                recent.append(EventRow(when, "login_failed", user, app, ip, _message(ev, "login_failed")))
            elif action == "policy_execution":
                if not _denied(ev):
                    continue
                denied.setdefault(app or _("unknown app"), Count(app or _("unknown app"))).add(when, user)
                recent.append(EventRow(when, "denied", user, app, ip, _message(ev, "denied")))
            elif action == "suspicious_request":
                recent.append(EventRow(when, "suspicious", user, app, ip, _message(ev, "suspicious")))
            elif action == "authorize_application" and app:
                opened.setdefault(app, Count(app)).add(when, user)

    def ranked(d: dict[str, Count]) -> list[dict[str, Any]]:
        return [c.out() for c in sorted(d.values(), key=lambda c: (-c.count, c.key))][:20]

    recent.sort(key=lambda r: r.created, reverse=True)
    return {
        "failed_by_user": ranked(failed),
        "denied_by_app": ranked(denied),
        "opened_by_app": ranked(opened),
        "recent": [_row(r) for r in recent[:30]],
        "truncated": truncated,
    }


def _row(r: EventRow) -> dict[str, Any]:
    return {
        "created": r.created,
        "kind": r.kind,
        "user": r.user,
        "app": r.app,
        "ip": r.ip,
        "message": r.message,
    }


class AuthentikEventService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        authentik_factory: Callable[[], AuthentikClient] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.authentik_factory = authentik_factory or self._default
        self.audit = AuditService(db)

    def _default(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    async def summary(self, p: Principal, hours: int) -> dict[str, Any]:
        if not p.is_admin:
            raise await self.audit.deny("authentik_events.view", p.actor)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        since = datetime.now(UTC) - timedelta(hours=hours)
        base: dict[str, Any] = {"hours": hours, "since": since, "error": None}
        empty = {
            "failed_by_user": [],
            "denied_by_app": [],
            "opened_by_app": [],
            "recent": [],
            "truncated": False,
        }
        if not self.settings.authentik_api_enabled:
            return (
                base | empty | {"error": _("The Authentik API is not set up (Integrations > Authentik API).")}
            )
        try:
            async with self.authentik_factory() as client:
                found = {a: await client.recent_events(a, MAX_PER_ACTION) for a in ACTIONS}
        except AuthentikError as exc:
            return base | empty | {"error": exc.message}
        return base | summarize(found, since)
