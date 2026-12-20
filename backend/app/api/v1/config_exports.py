"""Export van de NPM- en Authentik-config (N1): lijst, nu maken, en downloaden als JSON."""

import json
from uuid import UUID

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import NotFoundError
from app.core.i18n import _
from app.models import ConfigExport
from app.schemas.config_export import ConfigExportListOut, ConfigExportOut
from app.services.audit import AuditService
from app.services.config_export import ConfigExportService
from app.services.principal import Principal

router = APIRouter(prefix="/config-exports", tags=["config-export"])


async def _admin(p: Principal, db, action: str) -> None:
    if not p.is_admin:
        raise await AuditService(db).deny(f"config_export.{action}", p.actor)


def _out(row: ConfigExport) -> ConfigExportOut:
    return ConfigExportOut(
        id=row.id,
        trigger=row.trigger,
        status=row.status,
        created_at=row.created_at,
        finished_at=row.finished_at,
        summary=row.summary or {},
        errors=row.errors or [],
    )


@router.get("", response_model=ConfigExportListOut, summary="Exports of the NPM and Authentik config")
async def list_exports(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> ConfigExportListOut:
    await _admin(p, db, "list")
    rows = (
        await db.scalars(
            select(ConfigExport).order_by(ConfigExport.created_at.desc()).limit(settings.config_export_keep)
        )
    ).all()
    return ConfigExportListOut(
        items=[_out(r) for r in rows],
        enabled=settings.config_export_enabled,
        hour=settings.config_export_hour,
        keep=settings.config_export_keep,
    )


@router.post(
    "",
    response_model=ConfigExportOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an export now",
)
async def create_export(
    request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> ConfigExportOut:
    await _admin(p, db, "create")
    state = request.app.state
    svc = ConfigExportService(
        db,
        settings,
        getattr(state, "npm_client_factory", None),
        getattr(state, "authentik_client_factory", None),
    )
    row = await svc.create("manual")
    await AuditService(db).record(
        "config_export.create",
        p.actor,
        outcome="success" if row.status == "ok" else "failure",
        target_type="config_export",
        target_id=row.id,
        details={"status": row.status, "errors": len(row.errors or [])},
    )
    await db.commit()
    return _out(row)


@router.get("/{export_id}/download", summary="An export as a JSON file")
async def download_export(export_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await _admin(p, db, "download")
    row = await db.get(ConfigExport, export_id)
    if row is None:
        raise NotFoundError(_("Export not found"))
    await AuditService(db).record(
        "config_export.download", p.actor, target_type="config_export", target_id=row.id
    )
    await db.commit()
    stamp = row.created_at.strftime("%Y%m%d-%H%M")
    return Response(
        json.dumps(row.data, indent=2, ensure_ascii=False, default=str),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="vaultx-config-{stamp}.json"'},
    )
