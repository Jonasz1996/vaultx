"""Onderhoudspagina voor een proxy host (backlog 259): 503 met Retry-After en je eigen tekst."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal
from app.api.v1.npm_manage import ManageDep, plan_out
from app.schemas.npm_manage import ManageChangeOut, ManagePlanOut
from app.services.npm_maintenance import MAX_TEXT, MAX_TITLE
from app.services.npm_maintenance_service import MaintenanceService

router = APIRouter(
    prefix="/organizations/{org_id}/npm-connections/{conn_id}/hosts/{npm_id}/maintenance",
    tags=["npm-beheer"],
)


class MaintenanceDuration(BaseModel):
    seconds: int
    label: str


class MaintenanceState(BaseModel):
    active: bool = Field(description="The host now shows the VaultX maintenance page")
    title: str | None = None
    text: str | None = None
    retry_after: int | None = Field(None, description="Retry-After in seconds")
    lan: bool = Field(description="Your LAN gets through to the app")
    lang: str | None = None
    vaultx_self: bool = Field(description="This is VaultX itself: no maintenance page possible")
    durations: list[MaintenanceDuration]
    lan_networks: list[str] = Field(description="VAULTX_LAN_NETWORKS")
    lan_possible: bool = Field(description="nginx can recognize at least one of those networks")
    lan_skipped: list[str] = Field(description="Networks nginx can't recognize at server level")
    max_title: int
    max_text: int


class MaintenanceRequest(BaseModel):
    enabled: bool = True
    title: str = Field("", max_length=MAX_TITLE, examples=["We are doing maintenance"])
    text: str = Field("", max_length=MAX_TEXT)
    retry_after: Literal[900, 3600, 14400, 86400] = 3600
    lan: bool = False


class MaintenanceApply(MaintenanceRequest):
    verify: bool = True


@router.get("", response_model=MaintenanceState, summary="Is the maintenance page on this host?")
async def state(org_id: UUID, conn_id: UUID, npm_id: int, p: CurrentPrincipal, svc: ManageDep):
    return await MaintenanceService(svc).state(p, org_id, conn_id, npm_id)


@router.post("/preview", response_model=ManagePlanOut, summary="Preview (writes nothing)")
async def preview(
    org_id: UUID, conn_id: UUID, npm_id: int, req: MaintenanceRequest, p: CurrentPrincipal, svc: ManageDep
):
    view = await MaintenanceService(svc).preview(p, org_id, conn_id, npm_id, req.model_dump())
    return plan_out(view)


@router.post("/apply", response_model=ManageChangeOut, summary="Run with a check and rollback")
async def apply(
    org_id: UUID, conn_id: UUID, npm_id: int, req: MaintenanceApply, p: CurrentPrincipal, svc: ManageDep
):
    body = req.model_dump(exclude={"verify"})
    return await MaintenanceService(svc).apply(p, org_id, conn_id, npm_id, body, verify=req.verify)
