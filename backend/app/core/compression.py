"""Gzip voor de grote JSON-antwoorden aan de Bitwarden-clients (sync en itemlijsten).

Een volle kluis is snel een paar megabyte JSON; de clients sturen `Accept-Encoding: gzip` mee.
Enkel deze paden: geen BREACH-achtige risico's op pagina's die invoer van buitenaf weerspiegelen,
en geen dubbel werk op bijlagen (die zijn versleuteld en dus niet te comprimeren).
"""

from __future__ import annotations

from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

GZIP_PATHS = ("/api/sync", "/api/ciphers", "/api/v1/me/vault/emergency/")


class VaultGZipMiddleware:
    def __init__(self, app: ASGIApp, minimum_size: int = 1024) -> None:
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size, compresslevel=6)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if path == "/api/sync" or (path.startswith(GZIP_PATHS) and "/attachment" not in path):
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)
