"""Systeemstatus (plugin systeemstatus, backlog 150): de controles van ``doctor`` en de nodes.

``GET /system/checks`` draait dezelfde controles als ``doctor`` en ``GET /api/v1/health/details``,
maar antwoordt altijd 200 (de pagina toont ook een rapport met fouten) en hangt niet af van de
plugin Dashboard-API. ``GET /system/nodes`` geeft de tabel van ``vaultx_nodes``: welke node welke
commit draait en wanneer hij zich laatst meldde.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from app import __version__
from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.build import commit
from app.core.errors import InvalidOperationError, PermissionDeniedError
from app.services import nodes
from app.services.doctor import parse_only, report, run_checks

router = APIRouter(tags=["systeemstatus"])


@router.get("/system/checks", summary="De controles van doctor op deze node (instantiebeheerders)")
async def system_checks(
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    request: Request,
    only: Annotated[str | None, Query(max_length=200, description="Komma-lijst van controles")] = None,
) -> dict[str, Any]:
    """Zoals ``doctor --json``: ``node`` is de node die antwoordde (achter het VIP de actieve)."""
    if not p.is_admin:
        raise PermissionDeniedError("Enkel instantiebeheerders zien de controles.")
    try:
        wanted = parse_only(only)
    except ValueError as exc:
        raise InvalidOperationError(str(exc)) from exc
    state = request.app.state
    findings = await run_checks(
        db,
        settings,
        authentik_factory=getattr(state, "authentik_client_factory", None),
        npm_factory=getattr(state, "npm_client_factory", None),
        only=wanted,
    )
    return report(findings)


@router.get("/system/nodes", summary="Nodes: commit, versie en laatst gezien (instantiebeheerders)")
async def system_nodes(p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    """Elke service meldt zich om de 5 minuten (app.services.nodes). ``active`` = gemeld in het
    laatste kwartier; een node die zweeg, blijft tot 7 dagen in de lijst. ``here`` is de node die dit
    antwoord gaf, met de commit van de code op zijn schijf."""
    if not p.is_admin:
        raise PermissionDeniedError("Enkel instantiebeheerders zien de nodes.")
    now = datetime.now(UTC)
    st = await nodes.state(db, now)
    active = {r.name for r in st.active}
    rows = sorted([*st.active, *st.stale], key=lambda r: r.name)
    # De meest gedraaide commit onder de actieve nodes: een andere commit valt op in de tabel.
    main = max(st.commits.items(), key=lambda kv: len(kv[1]))[0] if st.commits else None
    disk = commit()
    return {
        "here": {
            "name": nodes.node_name(),
            "commit": disk,
            "commit_short": nodes.short(disk),
            "version": __version__,
        },
        "heartbeat_seconds": nodes.HEARTBEAT,
        "active_minutes": int(nodes.ACTIVE.total_seconds() // 60),
        "mixed": st.mixed,
        "nodes": [
            {
                "name": r.name,
                "commit": r.commit_sha,
                "commit_short": nodes.short(r.commit_sha),
                "version": r.version,
                "started_at": r.started_at,
                "last_seen_at": r.last_seen_at,
                "active": r.name in active,
                "odd_commit": r.name in active and st.mixed and r.commit_sha != main,
            }
            for r in rows
        ],
    }
