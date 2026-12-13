"""Pictogrammen van apps in Authentik (backlog 268).

VaultX kent het pictogram van je eigen apps al: ``/icons/<domein>/icon.png`` haalt het op bij de app
zelf, via het adres waar NPM naartoe doorstuurt (``icons.py``). Een app die VaultX in Authentik aanmaakt
(beschermen met Authentik, automatische login), krijgt dat pictogram mee; op *SSO* zet **Pictogrammen uit
VaultX…** het voor bestaande apps zonder pictogram. Een pictogram dat al in Authentik staat, laat VaultX
altijd staan.

Authentik toont het pictogram vanaf het adres van VaultX (``VAULTX_PUBLIC_URL``, enkel over https: de
pagina's van Authentik draaien over https). Enkel als VaultX er echt een vond, niet het neutrale bolletje:
anders houdt Authentik zijn eigen letter.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.services.authentik_client import AuthentikClient

log = logging.getLogger(__name__)

# domein -> publiek adres van het pictogram, of None (geen pictogram, of geen https-adres voor VaultX).
IconFor = Callable[[str], Awaitable[str | None]]


def has_icon(app: dict[str, Any]) -> bool:
    return bool(app.get("meta_icon"))


def display_url(app: dict[str, Any], authentik_base: str) -> str | None:
    """Het pictogram om naast de app te tonen: een volledig adres, of een pad op Authentik."""
    values = [v for v in (app.get("meta_icon_url"), app.get("meta_icon")) if isinstance(v, str) and v]
    for v in values:
        if v.startswith(("https://", "http://")):
            return v
    for v in values:
        if v.startswith("/") and authentik_base:
            return authentik_base.rstrip("/") + v
    return None


async def set_icon_best_effort(
    client: AuthentikClient, slug: str, domain: str | None, icon_for: IconFor | None
) -> str | None:
    """Na het aanmaken van een app: het pictogram zetten als VaultX er een heeft. Nooit een fout: een
    pictogram is het niet waard om een bescherming of login te laten mislukken."""
    if icon_for is None or not domain:
        return None
    try:
        url = await icon_for(domain)
        if url:
            await client.set_application_icon(slug, url)
        return url
    except Exception as exc:  # noqa: BLE001 - zie hierboven
        log.info("Pictogram voor Authentik-app %s niet gezet: %s", slug, type(exc).__name__)
        return None
