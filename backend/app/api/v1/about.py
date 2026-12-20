"""Over & updates (plugin ``over-updates``, docs/over-updates.md): versie, releases op GitHub,
wie bijwerkt, en de zelfupdate (enkel een verzoek; de helper doet het werk als root).

Alles enkel voor instantiebeheerders. ``GET /about/releases`` vraagt GitHub pas als de beheerder op
*Controleren* klikt (``?vernieuwen=true``); zonder dat enkel wat al onthouden is.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app import __version__
from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.build import commit
from app.core.errors import InvalidOperationError, PermissionDeniedError
from app.core.i18n import _
from app.services import about, nodes
from app.services.audit import AuditService

router = APIRouter(prefix="/about", tags=["over-updates"])


def _admin(p: Any) -> None:
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see About & updates."))


@router.get("", summary="Version, links and who updates this installation")
async def about_overview(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    _admin(p)
    state = await nodes.state(db)
    sha = commit()
    return {
        "version": __version__,
        "commit": sha,
        "commit_short": sha[:7] if sha else None,
        "build_date": about.build_date(),
        "node": nodes.node_name(),
        "links": about.links(settings),
        "management": about.management(settings, len(state.active)),
        "selfupdate": about.status(settings),
        "pending": about.pending(settings),
    }


@router.get("/releases", summary="Releases on GitHub compared to the version here")
async def about_releases(
    p: CurrentPrincipal,
    settings: SettingsDep,
    vernieuwen: Annotated[bool, Query(description="Ask GitHub now (at most once per minute)")] = False,
) -> dict[str, Any]:
    _admin(p)
    if not vernieuwen:
        cached = about._cache.get(about.repo(settings) or "")
        if cached is None:
            return {"status": "niet-gecontroleerd", "repo": about.repo(settings), "running": __version__}
        return {**cached[1], "cached": True}
    return await about.releases(settings, refresh=True)


class SelfUpdateIn(BaseModel):
    tag: str = Field(min_length=1, max_length=100, description="Release tag, e.g. v1.2.3")


@router.post("/selfupdate", summary="Start a self-update to a release (only without ClusterForge)")
async def start_selfupdate(
    req: SelfUpdateIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    _admin(p)
    state = await nodes.state(db)
    mgmt = about.management(settings, len(state.active))
    if not mgmt["selfupdate"]:
        await AuditService(db).record(
            "system.selfupdate",
            p.actor,
            outcome="denied",
            details={"tag": req.tag[:100], "mode": mgmt["mode"]},
        )
        await db.commit()
        raise InvalidOperationError(
            _("No self-update here: {label}. {how}", label=mgmt["label"], how=mgmt["how"])
        )
    about.request(settings, req.tag)
    await AuditService(db).record(
        "system.selfupdate", p.actor, details={"tag": req.tag, "from": __version__, "commit": commit()}
    )
    await db.commit()
    return {"requested": req.tag, "selfupdate": about.status(settings), "pending": about.pending(settings)}


@router.get("/selfupdate", summary="State of the self-update")
async def selfupdate_status(p: CurrentPrincipal, settings: SettingsDep) -> dict[str, Any]:
    _admin(p)
    return {"selfupdate": about.status(settings), "pending": about.pending(settings), "version": __version__}
