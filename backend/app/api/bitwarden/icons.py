"""/icons/{domein}/icon.png: websitepictogrammen naast de items in de Bitwarden-apps."""

from __future__ import annotations

import struct
import time
import zlib
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession, SettingsDep
from app.core.config import Settings
from app.models import Application, DiscoveredHost
from app.services.authentik_icons import IconFor
from app.services.icons import IconCache, normalize_domain

router = APIRouter(prefix="/icons", tags=["bitwarden-icons"])

ICON_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
}
KNOWN_TTL = 60.0


def _fallback_png(size: int = 32) -> bytes:
    """Een grijs bolletje op een doorzichtige achtergrond, als PNG (zonder afbeeldingsbibliotheek)."""
    rows = []
    r = size / 2
    for y in range(size):
        row = bytearray([0])  # filter: none
        for x in range(size):
            inside = (x + 0.5 - r) ** 2 + (y + 0.5 - r) ** 2 <= (r - 2) ** 2
            row += bytes((148, 163, 184, 255)) if inside else bytes((0, 0, 0, 0))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
        + chunk(b"IEND", b"")
    )


FALLBACK_PNG = _fallback_png()


def _fallback() -> Response:
    """Geen pictogram: een neutraal bolletje in plaats van een 404, zodat de apps iets tonen."""
    return Response(
        FALLBACK_PNG,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600", "X-VaultX-Icon": "fallback", **ICON_HEADERS},
    )


async def known_domains(request: Request, db: AsyncSession) -> dict[str, tuple[str, ...]]:
    """Domeinen van je eigen apps (NPM-hosts en catalogus): die mogen een privé-adres hebben. Per
    domein ook de interne adressen om eerst te proberen (forward host uit NPM, catalogus-URL)."""
    state = request.app.state
    cached = getattr(state, "icon_known_domains", None)
    if cached is not None and cached[0] > time.monotonic():
        return cached[1]
    domains: dict[str, list[str]] = {}
    rows = await db.execute(
        select(
            DiscoveredHost.domain_names,
            DiscoveredHost.forward_scheme,
            DiscoveredHost.forward_host,
            DiscoveredHost.forward_port,
        ).where(DiscoveredHost.removed_at.is_(None))
    )
    for names, scheme, host, port in rows:
        upstream = f"{scheme or 'http'}://{host}:{port}/" if host and port else None
        for n in names or []:
            ups = domains.setdefault(str(n).lower(), [])
            if upstream and upstream not in ups:
                ups.append(upstream)
    for url in await db.scalars(select(Application.url).where(Application.url.is_not(None))):
        parts = urlsplit(url or "")
        host = (parts.hostname or "").lower()
        if not host:
            continue
        ups = domains.setdefault(host, [])
        # Een catalogus-URL met een eigen poort (bv. Proxmox op :8006) of over http: ook proberen.
        if parts.scheme in ("http", "https") and (parts.port or parts.scheme == "http"):
            base = f"{parts.scheme}://{parts.netloc}/"
            if base not in ups:
                ups.insert(0, base)
    result = {d: tuple(u) for d, u in domains.items()}
    state.icon_known_domains = (time.monotonic() + KNOWN_TTL, result)
    return result


def _cache(request: Request) -> IconCache:
    state = request.app.state
    if not hasattr(state, "icon_cache"):
        fetcher = getattr(state, "icon_fetcher", None)  # tests: nep-fetcher
        state.icon_cache = IconCache(fetcher) if fetcher else IconCache()
    return state.icon_cache


@router.get("/{domain}/icon.png", summary="Pictogram van een website (voor de Bitwarden-apps)")
async def icon(domain: str, request: Request, db: DbSession, settings: SettingsDep) -> Response:
    name = normalize_domain(domain)
    if not settings.vault_enabled or not settings.vault_icons:
        return Response(status_code=404, headers={"Cache-Control": "public, max-age=86400"})
    if name is None:  # bv. een IP-adres: niets ophalen, wel het neutrale bolletje
        return _fallback()
    known = await known_domains(request, db)
    found = await _cache(request).get(name, lambda host: host.lower() in known, known.get(name, ()))
    if found is None:
        return _fallback()
    return Response(
        found.data,
        media_type=found.content_type,
        headers={"Cache-Control": "public, max-age=604800", **ICON_HEADERS},
    )


def icon_resolver(request: Request, db: AsyncSession, settings: Settings) -> IconFor:
    """Voor Authentik (backlog 268): het publieke adres van het pictogram van een domein, enkel als VaultX
    er echt een vond (niet het neutrale bolletje) en VaultX een https-adres heeft."""

    async def resolve(domain: str) -> str | None:
        base = settings.public_url.rstrip("/")
        if not (settings.vault_enabled and settings.vault_icons) or not base.startswith("https://"):
            return None
        name = normalize_domain(domain)
        if name is None:
            return None
        known = await known_domains(request, db)
        found = await _cache(request).get(name, lambda host: host.lower() in known, known.get(name, ()))
        return f"{base}/icons/{name}/icon.png" if found else None

    return resolve
