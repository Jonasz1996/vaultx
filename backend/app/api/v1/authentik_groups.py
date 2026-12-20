"""Teams en organisaties naar Authentik-groepen schrijven (F1)."""

from dataclasses import asdict
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.services.authentik_groups import AuthentikGroupService, GroupPlan

router = APIRouter(prefix="/organizations/{org_id}/authentik-group", tags=["authentik"])


class PersonOut(BaseModel):
    label: str
    user_id: str | None
    authentik_pk: int | None
    username: str | None
    reason: str | None


class GroupPlanOut(BaseModel):
    scope: str
    name: str
    exists: bool
    group_pk: str | None
    parent_name: str | None
    parent_pk: str | None
    add: list[PersonOut]
    only_in_authentik: list[PersonOut]
    in_sync: list[PersonOut]
    unmapped: list[PersonOut]
    error: str | None


class ScopeIn(BaseModel):
    team_id: UUID | None = None


class SyncIn(ScopeIn):
    # Authentik-pk's van mensen die enkel in Authentik in de groep zitten en eruit mogen.
    remove: list[int] = Field(default_factory=list, max_length=500)


def _svc(request: Request, db: DbSession, settings: SettingsDep) -> AuthentikGroupService:
    return AuthentikGroupService(db, settings, getattr(request.app.state, "authentik_client_factory", None))


def _out(plan: GroupPlan) -> dict[str, Any]:
    return asdict(plan)


@router.get(
    "", response_model=GroupPlanOut, summary=("Group in Authentik: does it exist, and who should be in it")
)
async def plan(
    org_id: UUID,
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    team_id: UUID | None = None,
) -> Any:
    return _out(await _svc(request, db, settings).plan(p, org_id, team_id))


@router.post("/create", response_model=GroupPlanOut, summary="Create a group in Authentik")
async def create(
    org_id: UUID, req: ScopeIn, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Any:
    return _out(await _svc(request, db, settings).create(p, org_id, req.team_id))


@router.post("/sync", response_model=GroupPlanOut, summary="Push members to the Authentik group")
async def sync(
    org_id: UUID, req: SyncIn, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Any:
    return _out(await _svc(request, db, settings).sync(p, org_id, req.team_id, remove=req.remove))
