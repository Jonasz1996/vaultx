"""Schrijven weigeren op een node met oudere code dan het databaseschema (backlog 28).

Tijdens een rolling update van ClusterForge migreert de eerste nieuwe node de database; de andere
nodes draaien dan nog even de oude code op het nieuwe schema. Lezen gaat meestal goed, maar
schrijven kan halverwege mislukken (bv. een nieuwe verplichte kolom die de oude code niet kent).
Zo'n node geeft voor wijzigingen een duidelijke 503 met `Retry-After`; de client probeert het even
later opnieuw, als de node bijgewerkt is.

Inloggen en tokens verversen (`/identity`, `/auth`) en de live-meldingen blijven werken: een
mislukte refresh zou de Bitwarden-apps afmelden, en die paden raken enkel stabiele tabellen.
"""

from __future__ import annotations

import json
import time

from sqlalchemy import text
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.db import get_sessionmaker
from app.core.i18n import _
from app.services.doctor import migration_state

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
EXEMPT = ("/health", "/identity/", "/auth/", "/notifications/")
CACHE_SECONDS = 15.0
RETRY_AFTER = 30


class SchemaState:
    def __init__(self) -> None:
        self.state: str | None = None
        self.checked = 0.0

    def reset(self) -> None:
        self.state = None
        self.checked = 0.0

    async def get(self) -> str:
        now = time.monotonic()
        if self.state is None or now - self.checked > CACHE_SECONDS:
            try:
                async with get_sessionmaker()() as db:
                    rows = (await db.execute(text("SELECT version_num FROM alembic_version"))).all()
                self.state = migration_state({r[0] for r in rows})
            except Exception:  # noqa: BLE001 - database weg: de gewone foutafhandeling doet de rest
                self.state = "unknown"
            self.checked = now
        return self.state


SCHEMA = SchemaState()


class SchemaGuardMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method") not in WRITE_METHODS
            or scope.get("path", "").startswith(EXEMPT)
            or await SCHEMA.get() != "ahead"
        ):
            await self.app(scope, receive, send)
            return
        message = _("VaultX is being updated. Try again in half a minute.")
        # Zowel het formaat van de Bitwarden-clients (message) als dat van de VaultX-API (detail).
        body = json.dumps(
            {"error": "updating", "message": message, "detail": message, "object": "error"}
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 503,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"retry-after", str(RETRY_AFTER).encode()),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
