"""Systeemstatus (plugin systeemstatus, backlog 150): de controles van ``doctor`` en de nodes.

``GET /system/checks`` draait dezelfde controles als ``doctor`` en ``GET /api/v1/health/details``,
maar antwoordt altijd 200 (de pagina toont ook een rapport met fouten) en hangt niet af van de
plugin Dashboard-API. ``GET /system/nodes`` geeft de tabel van ``vaultx_nodes``: welke node welke
commit draait en wanneer hij zich laatst meldde.

``GET /system/jobs`` (backlog 279): per achtergrondtaak en per node de laatste ronde
(app/services/job_runs.py).

``GET /system/releases`` (backlog 183): wat er nieuw is sinds de vorige versie die deze VaultX draaide,
met *Gezien* per beheerder (``POST /system/releases/seen``), zie app/services/releases.py.
``GET /system/updates`` (backlog 184, ook plugin updates): staat er op GitHub een nieuwere VaultX?
``GET /system/updates/components`` (backlog 270, idem): welke versie van Authentik en NPM draait, en is er
een nieuwere?

``/system/live-sync/npm`` (backlog 174, ook plugin NPM): de proxy hosts van VaultX waar NPM de
WebSocket-upgrade naar de hub laat vallen, met een voorbeeld en het herstel in één klik via NPM beheren
(app/services/live_sync_fix.py).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app import __version__
from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.api.v1.npm_manage import ManageDep, plan_out
from app.core.build import commit
from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import _
from app.schemas.npm_manage import ManageChangeOut, ManagePlanOut
from app.services import component_updates, job_runs, nodes, releases, updates
from app.services.doctor import parse_only, report, run_checks
from app.services.live_sync_fix import LiveSyncFixService

router = APIRouter(tags=["systeemstatus"])
# Ook met de plugin NPM (app/api/v1/__init__.py): het herstel schrijft via NPM beheren.
live_sync_router = APIRouter(prefix="/system/live-sync", tags=["systeemstatus"])
# Ook met de plugin updates (standaard uit): VaultX vraagt dan GitHub (backlog 184).
updates_router = APIRouter(tags=["systeemstatus"])


@router.get("/system/checks", summary="The doctor checks on this node (instance administrators)")
async def system_checks(
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    request: Request,
    only: Annotated[str | None, Query(max_length=200, description="Comma list of checks")] = None,
) -> dict[str, Any]:
    """Zoals ``doctor --json``: ``node`` is de node die antwoordde (achter het VIP de actieve)."""
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see the checks."))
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
        ldap_factory=getattr(state, "ldap_connection_factory", None),
        only=wanted,
    )
    return report(findings)


@router.get("/system/nodes", summary="Nodes: commit, version and last seen (instance administrators)")
async def system_nodes(p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    """Elke service meldt zich om de 5 minuten (app.services.nodes). ``active`` = gemeld in het
    laatste kwartier; een node die zweeg, blijft tot 7 dagen in de lijst. ``here`` is de node die dit
    antwoord gaf, met de commit van de code op zijn schijf. ``clock_offset_ms``: hoeveel de klok van de
    node bij zijn laatste melding afweek van die van de database (backlog 254)."""
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see the nodes."))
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
        "clock_warn_ms": nodes.CLOCK_WARN_MS,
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
                # Backlog 254: klok tegenover de database bij de laatste melding (+ = voor), in ms.
                "clock_offset_ms": r.clock_offset_ms,
            }
            for r in rows
        ],
    }


@router.get(
    "/system/jobs",
    summary=(
        "Background tasks per node: last round, duration and whether it succeeded (instance administrators)"
    ),
)
async def system_jobs(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    """Backlog 279: per taak de stand (``ok``, ``waiting``, ``late``, ``failing`` of ``off``) en per node de
    laatste ronde. ``stuck``: de taak loopt op deze actieve node niet meer, wel op een andere. Bij een fout
    enkel de soort fout; de tekst staat in de log van de node."""
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see the background tasks."))
    return await job_runs.overview(db, settings)


@router.get(
    "/system/releases",
    summary=(
        "What's new in this version: PRs since the previous version VaultX ran (instance administrators)"
    ),
)
async def system_releases(p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    """Backlog 183: wat deze beheerder nog niet als *Gezien* aanduidde (``unseen``), anders de
    laatste update. Per PR de titel, migratie en *Bij de update* uit ``CHANGELOG.md`` met ``kind``
    doen/weten/niets zoals de preflight. Leeg tot de eerste update na het vertrekpunt (``since``)."""
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see what's new."))
    return await releases.overview(db, p.user.id)


class ReleaseSeenIn(BaseModel):
    release_id: int = Field(ge=1, description="The newest release you saw (latest_id)")


@router.post(
    "/system/releases/seen", status_code=204, summary=("What's new in this version: seen (per administrator)")
)
async def system_releases_seen(body: ReleaseSeenIn, p: CurrentPrincipal, db: DbSession) -> None:
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see what's new."))
    if not await releases.mark_seen(db, p.user.id, body.release_id):
        raise NotFoundError(_("VaultX doesn't know that version."))
    await db.commit()


@updates_router.get(
    "/system/updates",
    summary="Is there a newer VaultX on GitHub? (plugin updates, instance administrators)",
)
async def system_updates(
    p: CurrentPrincipal,
    settings: SettingsDep,
    vernieuwen: Annotated[bool, Query(description="Not from the cache (max. once per minute)")] = False,
) -> dict[str, Any]:
    """Backlog 184: de commit op de branch van GitHub, de PR's uit zijn ``CHANGELOG.md`` die hier nog
    niet draaien (met migratie en *Bij de update*) en de commit voor ClusterForge. ``status``:
    ``nieuwer``, ``actueel`` of ``onbekend`` (GitHub niet bereikbaar: nooit een fout)."""
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see whether there's a newer version."))
    return await updates.check(settings, refresh=vernieuwen)


@updates_router.get(
    "/system/updates/components",
    summary=(
        "Versions of Authentik and NPM, and whether there's a newer one (plugin updates, "
        "instance administrators)"
    ),
)
async def system_component_updates(
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    request: Request,
    vernieuwen: Annotated[bool, Query(description="Not from the cache (max. once per minute)")] = False,
) -> dict[str, Any]:
    """Backlog 270: per onderdeel de versie die draait, de nieuwste (van Authentik zelf, anders de laatste
    release op GitHub) en ``status``: ``nieuwer``, ``actueel``, ``onbekend`` of ``niet ingesteld``. Nooit
    een fout als Authentik, NPM of GitHub niet antwoordt."""
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see whether there's a newer version."))
    state = request.app.state
    return await component_updates.check(
        db,
        settings,
        authentik_factory=getattr(state, "authentik_client_factory", None),
        npm_factory=getattr(state, "npm_client_factory", None),
        refresh=vernieuwen,
    )


class HubHostOut(BaseModel):
    connection_id: UUID
    connection: str
    check: str = Field(description="Name of the doctor check, e.g. 'npm hoofd websockets'")
    npm_id: int
    domains: list[str]
    gap: str = Field(description="Why the upgrade doesn't reach the hub (as in doctor)")
    how: Literal["toggle", "block"] | None = Field(
        description="toggle = turn on Websockets Support, block = the block vaultx:websockets in Advanced"
    )
    write_enabled: bool = Field(description="'VaultX may change' is on for the connection")
    blocked: list[str] = Field(description="Why VaultX can't repair this itself (empty = it can)")


class HubFixApply(BaseModel):
    verify: bool = True


@live_sync_router.get(
    "/npm", response_model=list[HubHostOut], summary="VaultX hosts where NPM drops the websockets"
)
async def hub_hosts(p: CurrentPrincipal, svc: ManageDep):
    return await LiveSyncFixService(svc).hosts(p)


@live_sync_router.post(
    "/npm/{conn_id}/{npm_id}/preview", response_model=ManagePlanOut, summary="Preview of the repair"
)
async def hub_fix_preview(conn_id: UUID, npm_id: int, p: CurrentPrincipal, svc: ManageDep):
    view, _unused = await LiveSyncFixService(svc).preview(p, conn_id, npm_id)
    return plan_out(view)


@live_sync_router.post(
    "/npm/{conn_id}/{npm_id}/apply",
    response_model=ManageChangeOut,
    summary="Run the repair with a check and rollback",
)
async def hub_fix_apply(conn_id: UUID, npm_id: int, req: HubFixApply, p: CurrentPrincipal, svc: ManageDep):
    return await LiveSyncFixService(svc).apply(p, conn_id, npm_id, verify=req.verify)
