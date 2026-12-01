"""Thuisnetwerk of van buitenaf? (SSO stap 4)

Van buitenaf komt VaultX enkel binnen via NPM op een domeinnaam (vaultx.jbogaert.be). Daar vraagt
een wachtwoordlogin altijd een tweede stap; LDAP-login kan alleen op het thuisnetwerk. In de
strenge modus (VAULTX_PASSWORD_LOGIN_LAN_ONLY=true) kan je van buitenaf enkel via Authentik in.

Een request geldt als thuisnetwerk als:

1. het adres een privé-IP of loopback is (bv. https://192.168.115.160), of een naam zonder punt
   of op .lan/.local/.home.arpa/.internal: die zijn van buitenaf niet bereikbaar;
2. of, op een domeinnaam, het echte IP van de client (X-Forwarded-For, enkel achter
   VAULTX_TRUSTED_PROXIES) in VAULTX_LAN_NETWORKS ligt.

Zonder VAULTX_TRUSTED_PROXIES is een domeinnaam altijd "van buitenaf": achter NPM ziet VaultX
anders het IP van NPM, en dat ligt zelf op het LAN.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache

from fastapi import Request

from app.core.config import Settings

LAN_SUFFIXES = (".lan", ".local", ".home.arpa", ".internal", ".localdomain")
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


@lru_cache(maxsize=32)
def _networks(values: tuple[str, ...]) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    return tuple(ipaddress.ip_network(v, strict=False) for v in values)


def _ip(value: str | None) -> IPAddress | None:
    try:
        return ipaddress.ip_address((value or "").strip().strip("[]"))
    except ValueError:
        return None


def _in(ip: IPAddress, values: list[str]) -> bool:
    return any(ip in net for net in _networks(tuple(values)))


def lan_host(host: str | None) -> bool:
    host = (host or "").lower().rstrip(".")
    if not host:
        return False
    ip = _ip(host)
    if ip is not None:
        return ip.is_private or ip.is_loopback or ip.is_link_local
    return "." not in host or host.endswith(LAN_SUFFIXES)


def real_client_ip(request: Request, settings: Settings) -> IPAddress | None:
    """Het IP van de client achter de vertrouwde proxies, of None als dat niet vast te stellen is."""
    if not settings.trusted_proxies:
        return None
    peer = request.client.host if request.client else None
    chain = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    # uvicorn (--proxy-headers) zette de peer al op de laatste hop; die staat dan ook in de keten.
    hops = [*chain, peer] if peer and (not chain or chain[-1] != peer) else chain
    for raw in reversed(hops):
        ip = _ip(raw)
        if ip is None:
            return None
        if ip.is_loopback or _in(ip, settings.trusted_proxies):
            continue
        return ip
    return None


def from_outside(request: Request, settings: Settings) -> bool:
    """True als wachtwoord- en LDAP-login hier geweigerd worden: enkel in de strenge modus
    (VAULTX_PASSWORD_LOGIN_LAN_ONLY=true) en van buitenaf."""
    return settings.password_login_lan_only and is_external(request, settings)


def is_external(request: Request, settings: Settings) -> bool:
    """True als deze request niet van het thuisnetwerk komt."""
    if lan_host(request.url.hostname):
        return False
    # Bewust niet VAULTX_EXTRA_ORIGINS: daar kan ook een publiek adres in staan.
    ip = real_client_ip(request, settings)
    return ip is None or not _in(ip, settings.lan_networks)
