"""Netwerkwissel-assistent (N2): forward-adressen in NPM naar een nieuw subnet."""

from dataclasses import asdict
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.services.network_change import NetworkChangeService
from app.services.npm_manage import NpmManageService

router = APIRouter(
    prefix="/organizations/{org_id}/npm-connections/{conn_id}/network-change", tags=["npm-beheer"]
)


class NetworkIn(BaseModel):
    old: str = Field(min_length=7, max_length=43, description="Oud subnet, bv. 192.168.0.0/24")
    new: str = Field(min_length=7, max_length=43, description="Nieuw subnet, bv. 192.168.10.0/24")


class NetworkItem(BaseModel):
    kind: Literal["proxy_host", "stream", "redirection_host"]
    npm_id: int = Field(ge=1)
    modified_on: str | None = None


class NetworkApplyIn(NetworkIn):
    items: list[NetworkItem] = Field(min_length=1, max_length=500)
    verify: bool = True


class MoveOut(BaseModel):
    kind: str
    npm_id: int
    label: str
    modified_on: str | None
    changes: list[dict[str, str]]


class HintOut(BaseModel):
    where: str
    message: str


class NetworkScanOut(BaseModel):
    old: str
    new: str
    moves: list[MoveOut]
    hints: list[HintOut]


class NetworkResultOut(BaseModel):
    kind: str
    npm_id: int
    label: str
    status: str
    message: str | None = None
    change_id: str | None = None


def _service(request: Request, db: DbSession, settings: SettingsDep) -> NetworkChangeService:
    state = request.app.state
    manage = NpmManageService(
        db,
        settings,
        getattr(state, "npm_client_factory", None),
        getattr(state, "npm_prober", None),
        settle_seconds=getattr(state, "npm_probe_settle", None),
    )
    return NetworkChangeService(manage, getattr(state, "authentik_client_factory", None))


@router.post("/preview", response_model=NetworkScanOut, summary="Wat er moet veranderen (schrijft niets)")
async def preview(
    org_id: UUID,
    conn_id: UUID,
    req: NetworkIn,
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
) -> Any:
    scan = await _service(request, db, settings).scan(p, org_id, conn_id, req.old, req.new)
    return {
        "old": scan.old,
        "new": scan.new,
        "moves": [{k: v for k, v in asdict(m).items() if k != "data"} for m in scan.moves],
        "hints": [asdict(h) for h in scan.hints],
    }


@router.post(
    "/apply",
    response_model=list[NetworkResultOut],
    summary="Gekozen wijzigingen uitvoeren, één host tegelijk",
)
async def apply(
    org_id: UUID,
    conn_id: UUID,
    req: NetworkApplyIn,
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
) -> Any:
    svc = _service(request, db, settings)
    items = [i.model_dump() for i in req.items]
    return await svc.apply(p, org_id, conn_id, req.old, req.new, items, verify=req.verify)
