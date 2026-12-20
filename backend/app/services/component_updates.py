"""Backlog 270: welke versie van Authentik en Nginx Proxy Manager draait, en is er een nieuwere?
(plugin ``updates``, standaard uit, op *Systeemstatus* naast VaultX zelf)

- **Authentik** zegt het zelf: ``GET /api/v3/admin/version/`` geeft de versie die draait en, als Authentik
  zelf naar updates kijkt (standaard; uit met ``AUTHENTIK_DISABLE_UPDATE_CHECK``), de nieuwste. Weet
  Authentik de nieuwste niet, dan kijkt VaultX naar de laatste release op GitHub (``goauthentik/authentik``).
- **Nginx Proxy Manager**: per NPM-koppeling ``GET /api/`` (zonder aanmelden) voor de versie die draait; de
  nieuwste is de laatste release op GitHub (``NginxProxyManager/nginx-proxy-manager``).

VaultX werkt ze niet bij: dat doe je waar ze draaien, na de release-notes. Net als bij VaultX zelf
(:mod:`app.services.updates`): enkel als een beheerder kijkt, een uur onthouden per node, *Opnieuw kijken*
hoogstens één keer per minuut, GitHub of een onderdeel plat = *onbekend*, nooit een fout. Naar GitHub gaat
enkel een GET zonder token, versie of gebruikers; voorlopige versies (``releases/latest`` slaat ze over)
tellen niet.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import N_, _
from app.models import NpmConnection
from app.services import updates
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.npm import ClientFactory, default_client_factory
from app.services.npm_client import NPMError

AUTHENTIK_REPO = "goauthentik/authentik"
NPM_REPO = "NginxProxyManager/nginx-proxy-manager"
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")
HOW = N_("VaultX doesn't update this: you do that where it runs, after the release notes.")

_cache: dict[str, tuple[datetime, dict[str, Any]]] = {}

Latest = Callable[[str], Awaitable[tuple[str | None, str | None]]]


def forget() -> None:
    _cache.clear()


def clean(v: Any) -> str | None:
    """'version/2026.8.3' of 'v2.12.6' -> '2026.8.3' / '2.12.6'; None zonder versienummer vooraan."""
    m = re.match(r"^\s*(?:version/|v)?(\d+(?:\.\d+){0,3}(?:[-+.][0-9A-Za-z.-]+)?)\s*$", str(v or ""))
    return m.group(1) if m else None


def parse_version(v: str | None) -> tuple[int, ...] | None:
    """'2026.8.3' -> (2026, 8, 3); '2.12' -> (2, 12, 0). Een achtervoegsel (-rc1) telt niet mee."""
    m = re.match(r"^(\d+(?:\.\d+){0,3})", clean(v) or "")
    if not m:
        return None
    parts = tuple(int(x) for x in m.group(1).split("."))
    return parts + (0,) * (3 - len(parts))


def status(running: str | None, latest: str | None) -> str:
    r, n = parse_version(running), parse_version(latest)
    if r is None or n is None:
        return "onbekend"
    return "nieuwer" if n > r else "actueel"


def authentik_notes(version: str) -> str:
    """De release-notes van een Authentik-versie (per jaar.maand, met wat je bij de update moet doen)."""
    major_minor = ".".join(version.split(".")[:2])
    return f"https://docs.goauthentik.io/releases/{major_minor}"


def npm_notes(version: str) -> str:
    return f"https://github.com/{NPM_REPO}/releases/tag/v{version}"


def _row(key: str, name: str, connection: str | None = None) -> dict[str, Any]:
    return {
        "key": key,
        "name": name,
        "connection": connection,
        "running": None,
        "latest": None,
        "status": "onbekend",
        "source": None,
        "message": None,
        "url": None,
    }


def _finish(row: dict[str, Any], latest: str | None, why: str | None, notes: Callable[[str], str]) -> None:
    row["latest"] = latest
    row["status"] = status(row["running"], latest)
    if latest is None and why:
        row["message"] = why
    if row["status"] == "nieuwer" and latest:
        row["url"] = notes(latest)


async def check(
    db: AsyncSession,
    settings: Settings,
    *,
    authentik_factory: Callable[[], AuthentikClient] | None = None,
    npm_factory: ClientFactory | None = None,
    refresh: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Het antwoord voor Systeemstatus, uit de cache als het jong genoeg is."""
    now = now or datetime.now(UTC)
    hit = _cache.get("components")
    if hit is not None and now - hit[0] < (updates.MIN_REFRESH if refresh else updates.CACHE):
        await db.commit()
        return {**hit[1], "cached": True}
    conns = list(
        (
            await db.scalars(
                select(NpmConnection).where(NpmConnection.enabled.is_(True)).order_by(NpmConnection.name)
            )
        ).all()
    )
    await db.commit()  # geen open transactie tijdens het netwerkverkeer
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "VaultX"}
    async with httpx.AsyncClient(
        timeout=updates.TIMEOUT, transport=updates.TRANSPORT, headers=headers, follow_redirects=True
    ) as gh:
        asked: dict[str, tuple[str | None, str | None]] = {}

        async def latest(repo: str) -> tuple[str | None, str | None]:
            if repo not in asked:
                asked[repo] = await _latest_release(gh, repo)
            return asked[repo]

        rows = [await _authentik(settings, authentik_factory or _ak_factory(settings), latest)]
        rows += await _npm(conns, npm_factory or default_client_factory(settings), latest)
    result = {"checked_at": now, "components": rows, "how": _(HOW)}
    _cache["components"] = (now, result)
    return {**result, "cached": False}


async def _latest_release(gh: httpx.AsyncClient, repo: str) -> tuple[str | None, str | None]:
    """(versie, waarom niet) van de laatste release op GitHub."""
    try:
        r = await gh.get(f"https://api.github.com/repos/{repo}/releases/latest")
        if r.status_code == 404:
            return None, _("No release found on GitHub ({repo}).", repo=repo)
        if r.status_code != 200:
            return None, _("Newest version on GitHub ({repo}): {value}", repo=repo, value=updates.why(r))
        version = clean(r.json().get("tag_name"))
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        return None, _(
            "GitHub not reachable ({name__}); nothing wrong with VaultX.", name__=type(exc).__name__
        )
    if version is None:
        return None, _("GitHub returned no version for {repo}.", repo=repo)
    return version, None


def _ak_factory(settings: Settings) -> Callable[[], AuthentikClient]:
    token = settings.authentik_api_token

    def make() -> AuthentikClient:
        return AuthentikClient(
            settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=settings.authentik_verify_tls,
            timeout=settings.authentik_http_timeout_seconds,
        )

    return make


async def _authentik(settings: Settings, factory: Callable[[], AuthentikClient], latest: Latest) -> dict:
    row = _row("authentik", "Authentik")
    if not settings.authentik_api_enabled:
        return row | {"status": "niet ingesteld", "message": _(NOT_SET)}
    try:
        async with factory() as client:
            info = await client.version_info()
    except AuthentikError as exc:
        return row | {"message": f"Authentik: {exc.message}"}
    row["running"] = clean(info.get("version_current"))
    if row["running"] is None:
        return row | {"message": _("Authentik returned no version.")}
    newest = clean(info.get("version_latest")) if info.get("version_latest_valid") is True else None
    if newest is not None:
        row["source"] = "authentik"
        _finish(row, newest, None, authentik_notes)
        return row
    newest, why = await latest(AUTHENTIK_REPO)
    row["source"] = "github" if newest else None
    _finish(row, newest, why, authentik_notes)
    return row


async def _npm(conns: list[NpmConnection], factory: ClientFactory, latest: Latest) -> list[dict]:
    rows = []
    for conn in conns:
        row = _row(f"npm:{conn.id}", "Nginx Proxy Manager", conn.name)
        try:
            async with factory(conn) as client:
                row["running"] = await client.version()
        except NPMError as exc:
            rows.append(row | {"message": f"NPM: {exc.message}"})
            continue
        if row["running"] is None:
            rows.append(row | {"message": _("NPM returned no version on /api/.")})
            continue
        newest, why = await latest(NPM_REPO)
        row["source"] = "github" if newest else None
        _finish(row, newest, why, npm_notes)
        rows.append(row)
    return rows
