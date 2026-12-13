"""Standaardheaders op elk antwoord van de backend (backlog 135), zoals Vaultwarden.

- ``Cache-Control: no-store``: API-antwoorden (kluisdata, auditlog, gebruikers, tokens) komen nooit
  in de cache van de browser of van een proxy. Een route die zelf een ``Cache-Control`` zet
  (websitepictogrammen, bestanden van notities die nooit wijzigen), houdt die.
- ``X-Content-Type-Options: nosniff``: de browser raadt geen ander type dan het opgegeven.
- ``Permissions-Policy`` (security-bundel 13/12): camera, microfoon, locatie, betalen, USB en de
  andere krachtige functies die VaultX nooit gebruikt, staan uit, ook voor wat VaultX zelf als
  pagina toont (bv. een pdf of de viewer van media-sync).

De statische frontend komt van nginx (``deploy/debian/nginx-vaultx.conf``) en heeft daar zijn
eigen headers, met dezelfde ``PERMISSIONS_POLICY`` (tests/test_security_headers.py houdt ze gelijk).
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Enkel functies die elke Chromium-browser kent: een onbekende naam geeft een fout in de console.
# WebAuthn (passkeys), het klembord en volledig scherm blijven op hun standaard ('self').
PERMISSIONS_POLICY = (
    "accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), magnetometer=(), "
    "microphone=(), midi=(), payment=(), usb=()"
)

DEFAULTS: tuple[tuple[bytes, bytes], ...] = (
    (b"cache-control", b"no-store"),
    (b"x-content-type-options", b"nosniff"),
    (b"permissions-policy", PERMISSIONS_POLICY.encode()),
)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                present = {bytes(name).lower() for name, _ in headers}
                headers.extend(h for h in DEFAULTS if h[0] not in present)
            await send(message)

        await self.app(scope, receive, send_with_headers)
