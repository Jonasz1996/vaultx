"""Gzip voor de grote JSON-antwoorden aan de Bitwarden-clients (sync en itemlijsten) en de lijst van
notities (webinterface en VaultX Sync voor Obsidian, backlog 218: 5000 notities zijn zo'n 13 MB).

Een volle kluis is snel een paar megabyte JSON; de clients sturen `Accept-Encoding: gzip` mee.
Enkel deze paden (BREACH, pentest 14/12): hun inhoud is end-to-end versleuteld, dus via de lengte van
een gecomprimeerd antwoord valt hoogstens versleutelde tekst te raden. Een antwoord met een geheim in
klare tekst (tokens, herstel- en koppelcodes, API-sleutels) comprimeert VaultX nooit, en met
``no-transform`` (app/core/headers.py) doet een proxy ervoor het ook niet. Geen dubbel werk op
bijlagen (die zijn versleuteld en dus niet te comprimeren).
"""

from __future__ import annotations

from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

GZIP_PATHS = ("/api/sync", "/api/ciphers", "/api/v1/me/vault/emergency/")
# Enkel de lijsten zelf, niet de bijlagen eronder.
GZIP_EXACT = ("/api/sync", "/api/v1/me/notes", "/api/v1/me/notes/changes", "/api/v1/tweestap/sites")


class VaultGZipMiddleware:
    def __init__(self, app: ASGIApp, minimum_size: int = 1024) -> None:
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size, compresslevel=6)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if path in GZIP_EXACT or (path.startswith(GZIP_PATHS) and "/attachment" not in path):
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)
