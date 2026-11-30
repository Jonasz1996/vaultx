"""Gelekte wachtwoorden opzoeken via Have I Been Pwned (Pwned Passwords, k-anonimiteit).

De browser berekent de SHA-1 van een wachtwoord en vraagt VaultX enkel de *eerste 5 tekens*.
VaultX haalt bij HIBP de lijst van alle hashes met dat begin op (met opvulling, zodat de grootte
van het antwoord niets verraadt) en geeft die door; de browser zoekt zelf of de rest erin staat.
Noch VaultX noch HIBP ziet dus het wachtwoord of de volledige hash.

Via VaultX in plaats van rechtstreeks: de CSP van VaultX laat enkel 'self' toe, en zo ziet HIBP
het IP-adres van de server in plaats van dat van elke browser. Antwoorden worden een uur onthouden.
"""

from __future__ import annotations

import re
import time

import httpx

from app.core.errors import InvalidOperationError, UpstreamError

API = "https://api.pwnedpasswords.com/range/"
PREFIX_RE = re.compile(r"^[0-9A-F]{5}$")
CACHE_SECONDS = 3600
CACHE_MAX = 2048

# Tests vervangen dit door een httpx.MockTransport.
TRANSPORT: httpx.AsyncBaseTransport | None = None
_cache: dict[str, tuple[float, str]] = {}


def clear_cache() -> None:
    _cache.clear()


async def range_for(prefix: str) -> str:
    prefix = prefix.upper()
    if not PREFIX_RE.fullmatch(prefix):
        raise InvalidOperationError("Geef precies de eerste 5 tekens van een SHA-1-hash (hexadecimaal).")
    now = time.monotonic()
    hit = _cache.get(prefix)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        async with httpx.AsyncClient(transport=TRANSPORT, timeout=10.0) as client:
            r = await client.get(
                API + prefix, headers={"Add-Padding": "true", "User-Agent": "VaultX-password-health"}
            )
    except httpx.HTTPError as exc:
        raise UpstreamError(f"Have I Been Pwned is niet bereikbaar: {exc.__class__.__name__}") from exc
    if r.status_code != 200:
        raise UpstreamError(f"Have I Been Pwned antwoordde met {r.status_code}.")
    body = r.text
    if len(_cache) >= CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    _cache[prefix] = (now, body)
    return body
