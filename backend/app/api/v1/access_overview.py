"""Toegangsoverzicht "wie kan waar in" per organisatie (N3). Enkel lezen."""

from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.access_overview import AccessOverviewOut
from app.services.access_overview import AccessOverviewService

router = APIRouter(prefix="/organizations/{org_id}/access-overview", tags=["access"])


@router.get("", response_model=AccessOverviewOut, summary="Wie kan in welke app, volgens Authentik en NPM")
async def access_overview(
    org_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> AccessOverviewOut:
    svc = AccessOverviewService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    out = await svc.overview(p, org_id)
    return AccessOverviewOut(
        authentik=out["authentik"],
        error=out["error"],
        users=out["users"],
        apps=[asdict(a) for a in out["apps"]],
    )
