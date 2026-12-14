"""Over & updates (plugin ``over-updates``, docs/over-updates.md).

- **Over**: versie, commit en builddatum van deze node, de link naar de documentatie en de knoppen
  *Sponsor on GitHub* en *Buy me a coffee* (standaard de links van het project, instelbaar in
  Integraties; een lege env-variabele verbergt een knop).
- **Releases**: enkel als een beheerder op *Controleren* klikt vraagt VaultX aan GitHub welke
  releases er zijn (``GET /repos/<eigenaar>/<repo>/releases``), zonder token, versie of gebruikers
  mee te sturen. Een uur onthouden; GitHub plat of traag = ``onbekend``, nooit een fout.
- **Wie werkt bij**: ClusterForge (``VAULTX_MANAGED_BY=clusterforge`` of ``cf-vaultx.service``), een
  andere uitrol, Docker, meerdere nodes, of de zelfupdate van deze node. Enkel in het laatste geval
  is er een knop.
- **Zelfupdate**: VaultX draait als gebruiker ``vaultx`` en kan zelf geen code, pakketten of database
  als root aanpassen. Het schrijft enkel een verzoek (de release-tag) in
  ``VAULTX_SELFUPDATE_REQUEST_DIR``; de helper ``deploy/debian/selfupdate.sh`` (root, gestart door
  ``vaultx-selfupdate.path``) controleert de tag, maakt een back-up, werkt bij, kijkt of VaultX
  gezond opkomt en zet anders alles terug. Zijn stand staat in ``VAULTX_SELFUPDATE_STATE_DIR``
  (``helper.json`` = de helper is ingericht, ``status.json`` = de laatste of lopende update).
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from app import __version__
from app.core.build import ROOT
from app.core.config import Settings
from app.core.errors import InvalidOperationError

TIMEOUT = 5.0
CACHE = timedelta(hours=1)
MIN_REFRESH = timedelta(minutes=1)
MAX_RELEASES = 10
MAX_NOTES = 64 * 1024
TRANSPORT: httpx.AsyncBaseTransport | None = None
"""Enkel voor tests (MockTransport)."""

# Bestanden die verraden dat ClusterForge deze node beheert (ook zonder VAULTX_MANAGED_BY).
CLUSTERFORGE_MARKERS: tuple[str, ...] = (
    "/etc/systemd/system/cf-vaultx.service",
    "/lib/systemd/system/cf-vaultx.service",
)
DOCKER_MARKERS: tuple[str, ...] = ("/.dockerenv", "/run/.containerenv")

TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_REPO = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")

_cache: dict[str, tuple[datetime, dict[str, Any]]] = {}


def forget() -> None:
    _cache.clear()


# --- Versie ----------------------------------------------------------------------------------


@lru_cache(maxsize=1)
def build_date() -> str | None:
    """``VAULTX_BUILD_DATE`` (bv. gezet door de Docker-build), anders wanneer de webinterface gebouwd
    werd (``frontend/dist/index.html``). Onbekend = None."""
    env = os.environ.get("VAULTX_BUILD_DATE", "").strip()
    if env:
        return env[:40]
    try:
        stamp = (ROOT / "frontend" / "dist" / "index.html").stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(stamp, UTC).isoformat(timespec="seconds")


def parse_version(text: str | None) -> tuple[int, int, int, int, str] | None:
    """``v1.2.3`` / ``1.2.3-rc.1`` -> sorteerbaar. Een pre-release komt vóór de gewone versie."""
    if not text:
        return None
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?", text.strip())
    if not m:
        return None
    pre = m.group(4) or ""
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, pre)


# --- Instellingen ----------------------------------------------------------------------------


def repo(settings: Settings) -> str | None:
    """``eigenaar/repo`` uit VAULTX_RELEASES_URL (of Integraties), anders VAULTX_UPDATES_REPO."""
    raw = (settings.releases_url or "").strip()
    if not raw:
        return settings.updates_repo if _REPO.match(settings.updates_repo or "") else None
    parts = urlsplit(raw if "://" in raw else f"https://github.com/{raw}")
    if parts.scheme != "https" or parts.netloc.lower() not in ("github.com", "www.github.com"):
        return None
    path = parts.path.strip("/").removesuffix(".git")
    segs = path.split("/")
    if len(segs) >= 2 and _REPO.match(f"{segs[0]}/{segs[1]}"):
        return f"{segs[0]}/{segs[1]}"
    return None


def _safe_url(raw: str | None) -> str | None:
    if not raw:
        return None
    parts = urlsplit(raw.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return raw.strip()


def links(settings: Settings) -> dict[str, str | None]:
    r = repo(settings)
    docs = _safe_url(settings.docs_url) or (f"https://github.com/{r}/tree/main/docs" if r else None)
    return {
        "repo": f"https://github.com/{r}" if r else None,
        "releases": f"https://github.com/{r}/releases" if r else None,
        "docs": docs,
        "sponsor": _safe_url(settings.sponsor_url),
        "coffee": _safe_url(settings.coffee_url),
    }


# --- Wie werkt bij -----------------------------------------------------------------------------


def _exists(paths: tuple[str, ...]) -> bool:
    return any(Path(p).exists() for p in paths)


def helper(settings: Settings) -> dict[str, Any] | None:
    """``helper.json`` van de zelfupdate-helper (root), of None als die niet ingericht is."""
    data = _read_json(Path(settings.selfupdate_state_dir) / "helper.json")
    return data if isinstance(data, dict) else None


def _read_json(path: Path) -> Any:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def management(settings: Settings, active_nodes: int) -> dict[str, Any]:
    """Wie deze installatie bijwerkt en of de knop *Nu bijwerken* er mag zijn."""
    managed = (settings.managed_by or "").strip()
    url = _safe_url(settings.managed_url)
    if managed.lower() == "clusterforge" or (not managed and _exists(CLUSTERFORGE_MARKERS)):
        return {
            "mode": "clusterforge",
            "label": "Beheerd door ClusterForge",
            "how": "Bijwerken via ClusterForge > cluster > Wijzigen > Versie van VaultX > toepassen. "
            "ClusterForge maakt de back-up, draait de migraties onder een lock en werkt node per node bij.",
            "url": url,
            "selfupdate": False,
        }
    if managed:
        return {
            "mode": "extern",
            "label": f"Beheerd door {managed[:64]}",
            "how": "Deze installatie wordt bijgewerkt door je eigen uitrol (VAULTX_MANAGED_BY).",
            "url": url,
            "selfupdate": False,
        }
    if _exists(DOCKER_MARKERS):
        return {
            "mode": "docker",
            "label": "Docker",
            "how": "Bijwerken met een nieuwe image: zet de versie in docker-compose.yml en doe "
            "docker compose pull && docker compose up -d (de migraties lopen bij het starten).",
            "url": url,
            "selfupdate": False,
        }
    if active_nodes > 1:
        return {
            "mode": "cluster",
            "label": f"Cluster met {active_nodes} nodes",
            "how": "Met meer dan één node werkt VaultX zichzelf niet bij: werk node per node bij met je "
            "eigen uitrol, of gebruik ClusterForge.",
            "url": url,
            "selfupdate": False,
        }
    h = helper(settings)
    if h is None:
        return {
            "mode": "niet-ingericht",
            "label": "Zelfupdate nog niet ingericht",
            "how": "Draai één keer als root: /opt/vaultx/deploy/debian/update.sh. Dat zet de "
            "zelfupdate-helper klaar; daarna kan het met één klik vanaf deze pagina.",
            "url": url,
            "selfupdate": False,
        }
    return {
        "mode": "zelfupdate",
        "label": "Zelfupdate",
        "how": "Eén klik: eerst een back-up (database + config), dan de update, en automatisch terug "
        "naar deze versie als VaultX niet gezond opkomt.",
        "url": url,
        "selfupdate": True,
        "origin": h.get("origin") if isinstance(h.get("origin"), str) else None,
        "helper_version": h.get("version") if isinstance(h.get("version"), (str, int)) else None,
    }


# --- Releases op GitHub ----------------------------------------------------------------------


def _why(r: httpx.Response) -> str:
    if r.status_code in (403, 429) and r.headers.get("x-ratelimit-remaining") == "0":
        return "GitHub laat even geen vragen meer toe (60 per uur zonder token); probeer het later opnieuw."
    if r.status_code == 404:
        return "Die repo bestaat niet op GitHub, of is niet publiek."
    return f"GitHub antwoordde {r.status_code}."


async def releases(
    settings: Settings, *, refresh: bool = False, now: datetime | None = None
) -> dict[str, Any]:
    """De releases op GitHub tegenover de versie die hier draait (uit de cache als die jong is)."""
    now = now or datetime.now(UTC)
    r = repo(settings)
    out: dict[str, Any] = {
        "repo": r,
        "checked_at": now,
        "running": __version__,
        "status": "onbekend",
        "message": None,
        "latest": None,
        "releases": [],
        "target": None,
        "cached": False,
    }
    if r is None:
        return {
            **out,
            "message": "Geen geldige GitHub-repo ingesteld "
            "(Integraties > Over & updates > Releases op GitHub).",
        }
    hit = _cache.get(r)
    if hit is not None and now - hit[0] < (MIN_REFRESH if refresh else CACHE):
        return {**hit[1], "cached": True}
    result = await _fetch(r, settings.updates_branch, now, out)
    _cache[r] = (now, result)
    return result


async def _commit(client: httpx.AsyncClient, r: str, ref: str) -> str | None:
    resp = await client.get(f"https://api.github.com/repos/{r}/commits/{ref}")
    if resp.status_code != 200:
        return None
    sha = str(resp.json().get("sha") or "")
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None


async def _fetch(r: str, branch: str, now: datetime, out: dict[str, Any]) -> dict[str, Any]:
    """Releases ophalen, plus het doel voor een update: de nieuwste release (tag, commit, branch), of
    zonder releases de nieuwste commit van de branch (``VAULTX_UPDATES_BRANCH``)."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "VaultX"}
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, transport=TRANSPORT, headers=headers, follow_redirects=True
        ) as client:
            resp = await client.get(
                f"https://api.github.com/repos/{r}/releases", params={"per_page": str(MAX_RELEASES)}
            )
            if resp.status_code != 200:
                return {**out, "message": _why(resp)}
            data = resp.json()
            if not isinstance(data, list):
                return {**out, "message": "GitHub gaf geen lijst van releases terug."}
            result = _summarise(r, data, out)
            latest = result.get("latest")
            ref = latest["tag"] if latest else branch
            sha = await _commit(client, r, ref)
            result["target"] = {
                "tag": latest["tag"] if latest else None,
                "branch": (latest or {}).get("branch") or branch,
                "commit": sha,
                "commit_short": sha[:7] if sha else None,
                "url": f"https://github.com/{r}/commit/{sha}" if sha else None,
            }
            return result
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        return {**out, "message": f"GitHub niet bereikbaar ({type(exc).__name__}); niets mis met VaultX."}


def _summarise(r: str, data: list[Any], out: dict[str, Any]) -> dict[str, Any]:
    here = parse_version(__version__)
    rows: list[dict[str, Any]] = []
    for rel in data[:MAX_RELEASES]:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "")
        if not TAG.match(tag):
            continue
        ver = parse_version(tag)
        rows.append(
            {
                "tag": tag,
                "name": str(rel.get("name") or tag)[:200],
                "published_at": rel.get("published_at"),
                "prerelease": bool(rel.get("prerelease")),
                "url": f"https://github.com/{r}/releases/tag/{tag}",
                "notes": str(rel.get("body") or "")[:MAX_NOTES],
                "branch": str(rel.get("target_commitish") or "")[:100] or None,
                "newer": bool(ver and here and ver > here),
            }
        )
    stable = [x for x in rows if not x["prerelease"] and parse_version(x["tag"])]
    stable.sort(key=lambda x: parse_version(x["tag"]) or (0, 0, 0, 0, ""), reverse=True)
    latest = stable[0] if stable else None
    if latest is None:
        return {
            **out,
            "releases": rows,
            "status": "geen-releases",
            "message": "Er staan (nog) geen releases met een versienummer op GitHub.",
        }
    return {
        **out,
        "releases": rows,
        "latest": latest,
        "status": "nieuwer" if latest["newer"] else "actueel",
    }


# --- Zelfupdate ------------------------------------------------------------------------------


def status(settings: Settings) -> dict[str, Any] | None:
    """De laatste of lopende zelfupdate (``status.json`` van de helper), of None."""
    data = _read_json(Path(settings.selfupdate_state_dir) / "status.json")
    if not isinstance(data, dict):
        return None
    keep = ("state", "step", "from", "to", "started_at", "finished_at", "message", "backup", "log")
    out = {k: data.get(k) for k in keep if isinstance(data.get(k), (str, int, type(None)))}
    if isinstance(out.get("log"), str):
        out["log"] = out["log"][-8000:]
    return out


def pending(settings: Settings) -> str | None:
    """De tag van een verzoek dat de helper nog niet oppikte."""
    path = Path(settings.selfupdate_request_dir) / "request"
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return path.read_text(encoding="utf-8")[:120].strip() or None
    except OSError:
        return None


def request(settings: Settings, tag: str) -> None:
    """Schrijf het verzoek voor de helper. Enkel de tag: wat ermee gebeurt beslist de helper (root),
    die enkel tags van zijn eigen git-origin aanvaardt die nieuwer zijn dan wat er draait."""
    if not TAG.match(tag) or parse_version(tag) is None:
        raise InvalidOperationError("Enkel een release-tag met een versienummer, bv. v1.2.3.")
    st = status(settings)
    if st and st.get("state") == "bezig":
        raise InvalidOperationError("Er loopt al een update.")
    if pending(settings):
        raise InvalidOperationError("Er staat al een update klaar; de helper pikt ze zo op.")
    folder = Path(settings.selfupdate_request_dir)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".request-{os.getpid()}"
        tmp.write_text(f"{tag}\n", encoding="utf-8")
        os.replace(tmp, folder / "request")
    except OSError as exc:
        raise InvalidOperationError(
            f"Kan het verzoek niet schrijven in {folder} ({type(exc).__name__}). Draai één keer "
            "/opt/vaultx/deploy/debian/update.sh als root: die richt de zelfupdate in."
        ) from exc
