"""Waar kan tweestapsverificatie aan? (backlog 225, plugin ``tweestap-mogelijk``, standaard uit).

Zoals het rapport *Inactive two-step login* van Bitwarden: de webkluis toont welke logins zonder
TOTP-sleutel bij een site horen die tweestapsverificatie met een authenticator-app aanbiedt, met een
link naar de handleiding van die site. De lijst komt van 2FA Directory (https://2fa.directory,
MIT-licentie; de webkluis vermeldt de bron, zoals 2FA Directory vraagt):

- VaultX haalt enkel ``v4/totp.json`` op (de TOTP-lijst, zoals 2FA Directory aanraadt), hoogstens eens
  per week en enkel als iemand het overzicht opent of een beheerder *Nu ophalen* kiest. De lijst staat in
  de database: alle nodes tonen dezelfde, en is 2FA Directory onbereikbaar, dan blijft de vorige staan.
  Een mislukte poging wordt een uur onthouden (geen nieuwe poging bij elke pagina).
- De browser haalt de hele lijst bij VaultX en vergelijkt ze zelf met de adressen in de ontgrendelde
  kluis. VaultX ziet dus niet welke sites in je kluis staan; 2FA Directory ziet enkel het IP-adres van
  VaultX.
- Eén node tegelijk haalt op (transactieslot); wie het slot niet krijgt, toont wat er al is.
- Enkel geldige domeinen, en handleidingen met ``https://``, gaan mee naar de browser (de webkluis maakt
  er links van). Een lijst met minder dan 100 sites wordt niet aanvaard (half antwoord of storing).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.i18n import _
from app.models import TwofaDirectory

log = logging.getLogger(__name__)

PLUGIN = "tweestap-mogelijk"
SOURCE = "https://api.2fa.directory/v4/totp.json"
EVERY = timedelta(days=7)
RETRY_AFTER = timedelta(hours=1)
TIMEOUT_SECONDS = 15.0
MAX_BYTES = 8 * 1024 * 1024
MIN_SITES = 100
MAX_DOCS_LENGTH = 500
LOCK = 0x7661_756C_7478_0225  # "vaultx" + backlog 225
USER_AGENT = "VaultX-tweestap-overzicht"
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}

# Tests vervangen dit door een httpx.MockTransport.
TRANSPORT: httpx.AsyncBaseTransport | None = None

_DOMAIN = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")
_UNSAFE = re.compile(r"[\s\"'<>\\]")

Outcome = Literal["vers", "bezig", "opgehaald", "mislukt"]


class DirectoryError(Exception):
    """De lijst kon niet opgehaald of gelezen worden (de tekst komt in ``error``)."""


def _docs(value: object) -> str:
    """Enkel een https-adres met een host: de webkluis maakt er een link van."""
    if not isinstance(value, str) or len(value) > MAX_DOCS_LENGTH:
        return ""
    url = value.strip()
    if _UNSAFE.search(url):
        return ""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return ""
    return url if parts.scheme == "https" and host else ""


def parse(body: bytes) -> dict[str, str]:
    """``v4/totp.json``: per domein de methodes (met ``totp``) en eventueel een handleiding."""
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise DirectoryError(_("not valid JSON")) from exc
    if not isinstance(data, dict):
        raise DirectoryError(_("unexpected format (no object per domain)"))
    sites: dict[str, str] = {}
    for key, entry in data.items():
        domain = str(key).strip().lower().rstrip(".")
        if not _DOMAIN.fullmatch(domain) or not isinstance(entry, dict):
            continue
        methods = entry.get("methods")
        if not isinstance(methods, list) or "totp" not in methods:
            continue
        sites[domain] = _docs(entry.get("documentation"))
    if len(sites) < MIN_SITES:
        raise DirectoryError(_("incomplete list ({value} sites)", value=len(sites)))
    return sites


async def fetch() -> dict[str, str]:
    body = bytearray()
    try:
        async with (
            httpx.AsyncClient(transport=TRANSPORT, timeout=TIMEOUT_SECONDS) as client,
            client.stream("GET", SOURCE, headers=HEADERS) as r,
        ):
            if r.status_code != 200:
                raise DirectoryError(
                    _("2FA Directory answered with {status_code}", status_code=r.status_code)
                )
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise DirectoryError(_("the list is bigger than 8 MB"))
    except httpx.HTTPError as exc:
        raise DirectoryError(
            _("2FA Directory is not reachable ({name__})", name__=exc.__class__.__name__)
        ) from exc
    return parse(bytes(body))


def due(row: TwofaDirectory | None, now: datetime) -> bool:
    """Ouder dan een week (of nooit opgehaald), en de laatste poging is meer dan een uur geleden."""
    if row is None:
        return True
    if row.fetched_at is not None and now - row.fetched_at < EVERY:
        return False
    return row.attempted_at is None or now - row.attempted_at >= RETRY_AFTER


async def refresh(db: AsyncSession, *, force: bool = False) -> tuple[TwofaDirectory | None, Outcome]:
    """Haalt de lijst op als ze aan de beurt is, of altijd met ``force`` (*Nu ophalen*). ``bezig``: een
    andere node haalt ze net op; ``vers``: niets te doen."""
    row = await db.get(TwofaDirectory, SOURCE)
    if not force and not due(row, datetime.now(UTC)):
        return row, "vers"
    if not await db.scalar(select(func.pg_try_advisory_xact_lock(LOCK))):
        return row, "bezig"
    # Onder het slot opnieuw lezen: een andere node kan net klaar zijn.
    row = await db.get(TwofaDirectory, SOURCE, populate_existing=True)
    if not force and not due(row, datetime.now(UTC)):
        await db.commit()  # slot loslaten
        return row, "vers"
    if row is None:
        row = TwofaDirectory(source=SOURCE, sites={}, site_count=0)
        db.add(row)
    outcome: Outcome
    try:
        sites = await fetch()
    except DirectoryError as exc:
        row.attempted_at = datetime.now(UTC)
        row.error = str(exc)[:300]
        outcome = "mislukt"
        log.warning("2FA Directory: list not fetched: %s", row.error)
    else:
        row.sites = sites
        row.site_count = len(sites)
        row.fetched_at = row.attempted_at = datetime.now(UTC)
        row.error = None
        outcome = "opgehaald"
    await db.commit()
    return row, outcome
