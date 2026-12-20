"""Toegang aanvragen (gebruiker) en goedkeuren, weigeren of intrekken (beheerder) (F4)."""

from uuid import UUID

from fastapi import APIRouter, Request, status

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.models import AccessRequest
from app.schemas.access_requests import (
    AccessRequestCreate,
    AccessRequestDecision,
    AccessRequestOut,
    OrgAccessRequestsOut,
)
from app.services.access_requests import AccessRequestService

router = APIRouter(tags=["access"])


def _svc(request: Request, db, settings) -> AccessRequestService:  # type: ignore[no-untyped-def]
    return AccessRequestService(db, settings, getattr(request.app.state, "authentik_client_factory", None))


def _out(r: AccessRequest) -> AccessRequestOut:
    u = r.user
    return AccessRequestOut(
        id=r.id,
        organization_id=r.organization_id,
        application_id=r.application_id,
        application_name=r.application.name,
        user_id=r.user_id,
        user_label=u.display_name or u.username or u.email or str(u.id),
        reason=r.reason,
        status=r.status,
        group_name=r.group_name,
        expires_at=r.expires_at,
        decided_by=r.decided_by,
        decided_at=r.decided_at,
        ended_at=r.ended_at,
        message=r.message,
        created_at=r.created_at,
    )


@router.get("/me/access-requests", response_model=list[AccessRequestOut], summary="My access requests")
async def mine(request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep):
    return [_out(r) for r in await _svc(request, db, settings).mine(p)]


@router.post(
    "/me/access-requests",
    response_model=AccessRequestOut,
    status_code=status.HTTP_201_CREATED,
    summary="Request access to an app",
)
async def create(
    data: AccessRequestCreate, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
):
    return _out(await _svc(request, db, settings).create(p, data.application_id, data.reason))


@router.get(
    "/organizations/{org_id}/access-requests",
    response_model=OrgAccessRequestsOut,
    summary="Open requests and running access (administrators)",
)
async def for_org(org_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep):
    out = await _svc(request, db, settings).for_org(p, org_id)
    return OrgAccessRequestsOut(
        requests=[_out(r) for r in out["requests"]],
        groups={str(k): [g.name for g in v] for k, v in out["groups"].items()},
        error=out["error"],
    )


@router.post(
    "/organizations/{org_id}/access-requests/{req_id}/decide",
    response_model=AccessRequestOut,
    summary="Approve (put in an Authentik group) or deny",
)
async def decide(
    org_id: UUID,
    req_id: UUID,
    data: AccessRequestDecision,
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
):
    r = await _svc(request, db, settings).decide(
        p, org_id, req_id, approve=data.approve, group=data.group, days=data.days
    )
    return _out(r)


@router.post(
    "/organizations/{org_id}/access-requests/{req_id}/revoke",
    response_model=AccessRequestOut,
    summary="Revoke access now (remove from the group)",
)
async def revoke(
    org_id: UUID, req_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
):
    return _out(await _svc(request, db, settings).revoke(p, org_id, req_id))
