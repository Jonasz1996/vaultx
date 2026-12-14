"""Standaardheaders op elk antwoord van de backend (backlog 135), zoals Vaultwarden.

- ``Cache-Control: no-store, no-transform``: API-antwoorden (kluisdata, auditlog, gebruikers, tokens)
  komen nooit in de cache van de browser of van een proxy, en een proxy ervoor (bv. Cloudflare)
  comprimeert ze niet (BREACH, pentest 14/12: geen compressie op antwoorden met geheimen zoals
  tokens, herstel- en koppelcodes). Een route die zelf een ``Cache-Control`` zet, houdt die; is die
  niet ``public`` (bv. ``no-store`` op een antwoord met een code), dan komt ``no-transform`` erbij.
  Enkel de end-to-end versleutelde lijsten comprimeert VaultX zelf (``app/core/compression.py``).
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

NO_TRANSFORM = b"no-transform"
CACHE_CONTROL = b"no-store, " + NO_TRANSFORM

DEFAULTS: tuple[tuple[bytes, bytes], ...] = (
    (b"cache-control", CACHE_CONTROL),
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
                for i, (name, value) in enumerate(headers):
                    if bytes(name).lower() == b"cache-control":
                        headers[i] = (name, _no_transform(bytes(value)))
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _no_transform(value: bytes) -> bytes:
    """``no-transform`` erbij, behalve bij een publiek, cachebaar antwoord (pictogrammen, vaste bestanden):
    daar staat geen geheim in en mag een proxy het gerust comprimeren."""
    directives = {d.strip().lower() for d in value.split(b",")}
    if NO_TRANSFORM in directives or b"public" in directives:
        return value
    return value + b", " + NO_TRANSFORM
