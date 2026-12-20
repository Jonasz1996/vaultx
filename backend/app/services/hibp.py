"""Gelekte wachtwoorden opzoeken via Have I Been Pwned (Pwned Passwords, k-anonimiteit).

De browser berekent de SHA-1 van een wachtwoord en vraagt VaultX enkel de *eerste 5 tekens*.
VaultX haalt bij HIBP de lijst van alle hashes met dat begin op (met opvulling, zodat de grootte
van het antwoord niets verraadt) en geeft die door; de browser zoekt zelf of de rest erin staat.
Noch VaultX noch HIBP ziet dus het wachtwoord of de volledige hash.

Via VaultX in plaats van rechtstreeks: de CSP van VaultX laat enkel 'self' toe, en zo ziet HIBP
het IP-adres van de server in plaats van dat van elke browser. Antwoorden worden een uur onthouden.

Webcheck 13/12: kan een node api.pwnedpasswords.com niet bereiken (geen internet, firewall), dan gaf
dit een kale 502 en wachtte elke volgende vraag opnieuw 10 s. Nu is dat een duidelijke fout
(``leakcheck_unreachable``, 503: "lekcheck niet bereikbaar") en onthoudt VaultX het twee minuten:
zolang faalt elke vraag meteen, en de webkluis controleert dan niet vanzelf (``unreachable()``).
"""

from __future__ import annotations

import re
import time

import httpx

from app.core.errors import InvalidOperationError, UpstreamError
from app.core.i18n import _


class LeakcheckUnreachable(UpstreamError):
    """VaultX bereikt Have I Been Pwned niet: niets mis met de kluis, de lekcheck kan nu gewoon niet."""

    status_code = 503
    code = "leakcheck_unreachable"


API = "https://api.pwnedpasswords.com/range/"
PREFIX_RE = re.compile(r"^[0-9A-F]{5}$")
CACHE_SECONDS = 3600
CACHE_MAX = 2048
# Zo lang na een mislukte vraag faalt elke volgende meteen (geen 10 s wachten per wachtwoord).
DOWN_SECONDS = 120.0

# Tests vervangen dit door een httpx.MockTransport.
TRANSPORT: httpx.AsyncBaseTransport | None = None
_cache: dict[str, tuple[float, str]] = {}
# (sinds, reden) van de laatste mislukte vraag.
_down: tuple[float, str] | None = None


def clear_cache() -> None:
    global _down
    _cache.clear()
    _down = None


def unreachable() -> str | None:
    """De reden als HIBP de laatste DOWN_SECONDS niet te bereiken was, anders None."""
    if _down is not None and time.monotonic() - _down[0] < DOWN_SECONDS:
        return _down[1]
    return None


def _unreachable(reason: str) -> LeakcheckUnreachable:
    global _down
    _down = (time.monotonic(), reason)
    return LeakcheckUnreachable(_message(reason))


def _message(reason: str) -> str:
    return _(
        (
            "Leak check not reachable: VaultX can't reach Have I Been Pwned (api.pwnedpasswords.com) "
            "({reason}). Let the nodes reach that address, or turn off the leak check at Settings > "
            "Integrations."
        ),
        reason=reason,
    )


async def range_for(prefix: str) -> str:
    prefix = prefix.upper()
    if not PREFIX_RE.fullmatch(prefix):
        raise InvalidOperationError(_("Give exactly the first 5 characters of a SHA-1 hash (hexadecimal)."))
    now = time.monotonic()
    hit = _cache.get(prefix)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    if (reason := unreachable()) is not None:
        raise LeakcheckUnreachable(_message(reason))
    try:
        async with httpx.AsyncClient(transport=TRANSPORT, timeout=10.0) as client:
            r = await client.get(
                API + prefix, headers={"Add-Padding": "true", "User-Agent": "VaultX-password-health"}
            )
    except httpx.HTTPError as exc:
        raise _unreachable(exc.__class__.__name__) from exc
    if r.status_code != 200:
        raise _unreachable(f"HTTP {r.status_code}")
    body = r.text
    if len(_cache) >= CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    _cache[prefix] = (now, body)
    return body
