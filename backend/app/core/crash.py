"""Crashrapporten van de server (plugin ``crashrapporten``): een exception die geen enkele handler
opving (een 500), komt met pad, methode en request-ID in ``crash_reports``. Daarna gaat ze gewoon
verder naar Starlette, die de 500 geeft en logt. Het bewaren zelf mag nooit iets breken."""

from __future__ import annotations

import logging

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.context import current_request_id

log = logging.getLogger(__name__)


class CrashReportMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except Exception as exc:
            await _store(scope, exc)
            raise


async def _store(scope: Scope, exc: Exception) -> None:
    try:
        from app import plugins
        from app.core.db import get_sessionmaker
        from app.services import crash_reports
        from app.services.nodes import node_name

        if not plugins.is_enabled("crashrapporten"):
            return
        headers = dict(scope.get("headers") or [])
        async with get_sessionmaker()() as db:
            await crash_reports.record(
                db,
                source="server",
                kind=type(exc).__name__,
                message=str(exc),
                stack=crash_reports.server_stack(exc),
                path=scope.get("path"),
                method=scope.get("method"),
                request_id=current_request_id.get(),
                node=node_name(),
                user_agent=headers.get(b"user-agent", b"").decode("latin-1")[:300] or None,
            )
    except Exception:  # noqa: BLE001 - een crashrapport mag de 500 zelf niet vervangen
        log.warning("crashrapport niet bewaard", exc_info=True)
