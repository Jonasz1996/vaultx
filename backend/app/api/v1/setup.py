"""Punt 7 (30/11): de catalogus in één stap vullen vanuit Nginx Proxy Manager."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.catalog import SyncResultOut
from app.services.npm_setup import connect_npm, setup_status

router = APIRouter(prefix="/setup", tags=["setup"])


class SetupStatusOut(BaseModel):
    organizations: int
    npm_connections: int
    applications: int
    # Enkel een instantiebeheerder kan de snelle koppeling gebruiken.
    can_setup: bool


class NpmQuickSetup(BaseModel):
    base_url: str = Field(max_length=2048, examples=["http://192.168.1.5:81"])
    identity: str = Field(min_length=1, max_length=320, description="E-mail address of the NPM account")
    secret: str = Field(min_length=1, max_length=1024, description="Password; never returned")
    verify_tls: bool = True
    organization_id: UUID | None = Field(
        None, description="Empty = the first organization, or create one ('Home', or 'Thuis' in Dutch)"
    )


class NpmQuickSetupOut(BaseModel):
    organization_id: UUID
    organization_created: bool
    organization_name: str = Field("", description="Name of the organization VaultX chose or created")
    connection_id: UUID
    sync: SyncResultOut


@router.get(
    "/status",
    response_model=SetupStatusOut,
    summary=("Is there already an organization, NPM connection, app?"),
)
async def status(p: CurrentPrincipal, db: DbSession) -> SetupStatusOut:
    s = await setup_status(db)
    return SetupStatusOut(
        organizations=s.organizations,
        npm_connections=s.npm_connections,
        applications=s.applications,
        can_setup=p.is_admin,
    )


@router.post(
    "/npm",
    response_model=NpmQuickSetupOut,
    status_code=201,
    summary="Connect NPM and fill the catalog right away",
    responses={422: {"description": "NPM doesn't accept the details; nothing was saved"}},
)
async def quick_npm(
    body: NpmQuickSetup, p: CurrentPrincipal, db: DbSession, settings: SettingsDep, request: Request
) -> NpmQuickSetupOut:
    r = await connect_npm(
        db,
        settings,
        p,
        base_url=body.base_url,
        identity=body.identity,
        secret=body.secret,
        verify_tls=body.verify_tls,
        organization_id=body.organization_id,
        factory=getattr(request.app.state, "npm_client_factory", None),
    )
    return NpmQuickSetupOut(
        organization_id=r.organization_id,
        organization_created=r.organization_created,
        organization_name=r.organization_name,
        connection_id=r.connection_id,
        sync=SyncResultOut(**{f: getattr(r.sync, f) for f in SyncResultOut.model_fields}),
    )
