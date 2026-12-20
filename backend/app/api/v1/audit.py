from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import PermissionDeniedError
from app.core.i18n import _
from app.models import AuditCheckpoint
from app.schemas.audit import AuditLogOut, AuditPage, AuditVerifyOut, DashboardOut
from app.services.audit_export import export_csv
from app.services.audit_query import AuditQueryService

router = APIRouter(tags=["audit"])


@router.get("/audit", response_model=AuditPage, summary="Search the audit log (newest first)")
async def search_audit(
    p: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    before_id: Annotated[
        int | None, Query(description="Cursor: give entries with an id smaller than this")
    ] = None,
    organization_id: UUID | None = None,
    instance_only: Annotated[bool, Query(description="Only the instance chain (no organization)")] = False,
    actor_user_id: UUID | None = None,
    action: Annotated[
        str | None, Query(max_length=64, description="Prefix, e.g. 'auth.' or 'membership.'")
    ] = None,
    outcome: Literal["success", "failure", "denied"] | None = None,
    target_id: Annotated[
        str | None, Query(max_length=64, description="E.g. the id of an application")
    ] = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> AuditPage:
    rows = await AuditQueryService(db).search(
        p,
        limit=limit,
        before_id=before_id,
        organization_id=organization_id,
        instance_only=instance_only,
        actor_user_id=actor_user_id,
        action=action,
        outcome=outcome,
        target_id=target_id,
        since=since,
        until=until,
    )
    return AuditPage(
        items=[AuditLogOut.model_validate(r) for r in rows],
        next_before_id=rows[-1].id if len(rows) == limit else None,
    )


@router.get("/audit/verify", response_model=AuditVerifyOut, summary="Verify the hash chain")
async def verify_audit(
    p: CurrentPrincipal, db: DbSession, organization_id: UUID | None = None
) -> AuditVerifyOut:
    result = await AuditQueryService(db).verify(p, organization_id)
    return AuditVerifyOut(
        organization_id=result.organization_id,
        entries_checked=result.entries_checked,
        valid=result.valid,
        broken_at_id=result.broken_at_id,
        reason=result.reason,
        head_hash=result.head_hash,
    )


@router.get("/dashboard", response_model=DashboardOut, summary="Key figures for the dashboard")
async def dashboard(p: CurrentPrincipal, db: DbSession) -> DashboardOut:
    return await AuditQueryService(db).dashboard(p)


@router.get(
    "/audit/export.csv",
    summary="Export the audit log as CSV (same filters and rights as search, max. 100,000 lines)",
    response_class=Response,
)
async def export_audit(
    p: CurrentPrincipal,
    db: DbSession,
    organization_id: UUID | None = None,
    instance_only: bool = False,
    actor_user_id: UUID | None = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
    outcome: Literal["success", "failure", "denied"] | None = None,
    target_id: Annotated[str | None, Query(max_length=64)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Response:
    body, count, truncated = await export_csv(
        AuditQueryService(db),
        p,
        organization_id=organization_id,
        instance_only=instance_only,
        actor_user_id=actor_user_id,
        action=action,
        outcome=outcome,
        target_id=target_id,
        since=since,
        until=until,
    )
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return Response(
        body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="vaultx-audit-{stamp}.csv"',
            "Cache-Control": "no-store",
            "X-VaultX-Rows": str(count),
            "X-VaultX-Truncated": "true" if truncated else "false",
        },
    )


class CheckpointOut(BaseModel):
    chain: str
    last_id: int
    pruned_count: int
    pruned_before: datetime
    updated_at: datetime


class RetentionOut(BaseModel):
    days: int
    checkpoints: list[CheckpointOut]


@router.get(
    "/audit/retention", response_model=RetentionOut, summary="Retention period and cleaned-up entries"
)
async def audit_retention(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> RetentionOut:
    if not p.is_admin:
        raise PermissionDeniedError(_("Instance administrators only"))
    rows = (await db.scalars(select(AuditCheckpoint).order_by(AuditCheckpoint.chain))).all()
    return RetentionOut(
        days=settings.audit_retention_days,
        checkpoints=[CheckpointOut.model_validate(r, from_attributes=True) for r in rows],
    )
