"""Toegangsoverzicht "wie kan waar in" per organisatie (N3). Enkel lezen."""

from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.access_overview import AccessOverviewOut, MyAppsOut
from app.services.access_overview import AccessOverviewService, MyAppsService

router = APIRouter(prefix="/organizations/{org_id}/access-overview", tags=["access"])


@router.get(
    "",
    response_model=AccessOverviewOut,
    summary=("Who can get into which app, according to Authentik and NPM"),
)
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


my_router = APIRouter(prefix="/me/apps", tags=["access"])


@my_router.get(
    "",
    response_model=MyAppsOut,
    summary=("My apps: where Authentik lets me in, and apps with their own login"),
)
async def my_apps(request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> MyAppsOut:
    svc = MyAppsService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    out = await svc.my_apps(p)
    return MyAppsOut(
        authentik=out["authentik"],
        error=out["error"],
        linked=out["linked"],
        apps=[asdict(a) for a in out["apps"]],
        requestable=out["requestable"],
    )
