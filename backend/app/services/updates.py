"""Is er een nieuwere VaultX? (backlog 184, plugin ``updates``, standaard uit)

Enkel als een instantiebeheerder *Systeemstatus* opent, vraagt VaultX aan GitHub welke commit er op
de branch staat (``VAULTX_UPDATES_REPO`` en ``VAULTX_UPDATES_BRANCH``, standaard ``main`` van de
publieke repo) en leest de ``CHANGELOG.md`` van die commit: welke PR's er bij komen tegenover de code
die hier draait, met migraties en *Bij de update*, en de commit om in ClusterForge te zetten.

Een uur onthouden per node; *Opnieuw kijken* vraagt het meteen opnieuw, hoogstens één keer per
minuut. GitHub plat, traag (5 s) of de limiet van 60 vragen per uur zonder token op: status
``onbekend``, nooit een fout. VaultX stuurt niets mee: twee GET's zonder versie, gebruikers of token.
De CHANGELOG.md van GitHub is enkel tekst (:func:`app.services.preflight.parse_changelog`).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app import __version__
from app.core.build import commit
from app.core.config import Settings
from app.core.i18n import _
from app.services import preflight, releases

TIMEOUT = 5.0
CACHE = timedelta(hours=1)
MIN_REFRESH = timedelta(minutes=1)
MAX_CHANGELOG = 2 * 1024 * 1024
TRANSPORT: httpx.AsyncBaseTransport | None = None
"""Enkel voor tests (MockTransport)."""

_cache: dict[str, tuple[datetime, dict[str, Any]]] = {}


def forget() -> None:
    _cache.clear()


def _short(sha: str | None) -> str | None:
    return sha[:7] if sha else None


def why(r: httpx.Response) -> str:
    if r.status_code in (403, 429) and r.headers.get("x-ratelimit-remaining") == "0":
        return _(
            "GitHub isn't accepting requests for a while (60 per hour without a token); try again later."
        )
    if r.status_code == 404:
        return _("That repo or branch doesn't exist (any more) on GitHub, or isn't public.")
    return _("GitHub answered {status_code}.", status_code=r.status_code)


async def check(settings: Settings, *, refresh: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """Het antwoord voor Systeemstatus, uit de cache als het jong genoeg is."""
    now = now or datetime.now(UTC)
    key = f"{settings.updates_repo}@{settings.updates_branch}"
    hit = _cache.get(key)
    if hit is not None and now - hit[0] < (MIN_REFRESH if refresh else CACHE):
        return {**hit[1], "cached": True}
    result = await _fetch(settings.updates_repo, settings.updates_branch, now)
    _cache[key] = (now, result)
    return {**result, "cached": False}


async def _fetch(repo: str, branch: str, now: datetime) -> dict[str, Any]:
    running = commit()
    here = {int(r["pr"]) for r in releases.running_changelog()}
    web = f"https://github.com/{repo}"
    out: dict[str, Any] = {
        "repo": repo,
        "branch": branch,
        "checked_at": now,
        "running": {"commit": running, "commit_short": _short(running), "version": __version__},
        "latest": None,
        "status": "onbekend",
        "message": None,
        "items": [],
        "counts": {"prs": 0, "doen": 0, "weten": 0, "migrations": 0},
    }
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "VaultX"}
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, transport=TRANSPORT, headers=headers, follow_redirects=True
        ) as client:
            r = await client.get(f"https://api.github.com/repos/{repo}/commits/{branch}")
            if r.status_code != 200:
                return {**out, "message": why(r)}
            data = r.json()
            sha = str(data["sha"])
            if not re.fullmatch(r"[0-9a-f]{40}", sha):
                return {**out, "message": _("GitHub returned no commit.")}
            out["latest"] = {
                "commit": sha,
                "commit_short": sha[:7],
                "date": data.get("commit", {}).get("committer", {}).get("date"),
                "url": f"{web}/commit/{sha}",
            }
            if running and sha.startswith(running):
                return {**out, "status": "actueel"}
            r = await client.get(f"https://raw.githubusercontent.com/{repo}/{sha}/CHANGELOG.md")
            if r.status_code != 200:
                return {
                    **out,
                    "message": _("The CHANGELOG.md of {value}: {value2}", value=sha[:7], value2=why(r)),
                }
            if len(r.content) > MAX_CHANGELOG:
                return {**out, "message": _("The CHANGELOG.md on GitHub is too big to read.")}
            rows = preflight.parse_changelog(r.text)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        return {
            **out,
            "message": _(
                "GitHub not reachable ({name__}); nothing wrong with VaultX.", name__=type(exc).__name__
            ),
        }
    by_pr = {int(row["pr"]): row for row in rows}
    items = [releases.item(pr, by_pr, web) for pr in by_pr if pr not in here]
    if not items:
        # Andere commit, maar niets nieuws in CHANGELOG.md (bv. hier draait een eigen branch).
        out["message"] = _("GitHub has {value}, but without PRs that don't run here yet.", value=sha[:7])
    return {
        **out,
        "status": "nieuwer" if items else "actueel",
        "items": items,
        "counts": {
            "prs": len(items),
            "doen": sum(1 for i in items if i["kind"] == "doen"),
            "weten": sum(1 for i in items if i["kind"] == "weten"),
            "migrations": sum(1 for i in items if i["migration"] and i["migration"].lower() != "geen"),
        },
    }
