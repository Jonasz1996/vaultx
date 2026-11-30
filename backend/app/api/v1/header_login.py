"""Inloggen via een header (N4) op een proxy host die VaultX met Authentik beschermde."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal
from app.api.v1.npm_manage import ManageDep, plan_out
from app.schemas.npm_manage import ManageChangeOut, ManagePlanOut
from app.services.header_login_service import HeaderLoginService

router = APIRouter(
    prefix="/organizations/{org_id}/npm-connections/{conn_id}/hosts/{npm_id}/header-login",
    tags=["npm-beheer"],
)


class HeaderLoginState(BaseModel):
    protected: bool = Field(description="De host heeft de Authentik-bescherming van VaultX")
    enabled: bool = Field(description="De header wordt nu doorgegeven")
    header: str | None = None
    field: str | None = None
    guarded: bool = Field(description="Dezelfde header van buitenaf wordt geweigerd (400)")
    fields: dict[str, str]


class HeaderLoginRequest(BaseModel):
    header: str = Field(min_length=1, max_length=63, examples=["Remote-User", "X-WEBAUTH-USER"])
    field: Literal["username", "email", "name", "uid"] = "username"
    enabled: bool = True


class HeaderLoginApply(HeaderLoginRequest):
    verify: bool = True


@router.get("", response_model=HeaderLoginState, summary="Staat inloggen via een header aan op deze host?")
async def state(org_id: UUID, conn_id: UUID, npm_id: int, p: CurrentPrincipal, svc: ManageDep):
    return await HeaderLoginService(svc).state(p, org_id, conn_id, npm_id)


@router.post("/preview", response_model=ManagePlanOut, summary="Voorbeeld (schrijft niets)")
async def preview(
    org_id: UUID, conn_id: UUID, npm_id: int, req: HeaderLoginRequest, p: CurrentPrincipal, svc: ManageDep
):
    view, _ = await HeaderLoginService(svc).preview(
        p, org_id, conn_id, npm_id, req.header, req.field, req.enabled
    )
    return plan_out(view)


@router.post("/apply", response_model=ManageChangeOut, summary="Uitvoeren met controle en rollback")
async def apply(
    org_id: UUID, conn_id: UUID, npm_id: int, req: HeaderLoginApply, p: CurrentPrincipal, svc: ManageDep
):
    return await HeaderLoginService(svc).apply(
        p, org_id, conn_id, npm_id, req.header, req.field, req.enabled, verify=req.verify
    )
