"""Backlog 42: de browser meldt CSP-overtredingen hier (zonder login)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Response

from app.api.deps import DbSession, MetaDep
from app.services import csp_reports
from app.services.audit import AuditService
from app.services.principal import Actor

log = logging.getLogger(__name__)

router = APIRouter(tags=["security"])


async def _read_capped(request: Request) -> bytes | None:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > csp_reports.MAX_BODY:
            return None
    return bytes(body)


@router.post(
    "/csp-report",
    status_code=204,
    summary="CSP-overtreding melden (de browser doet dit zelf)",
    response_class=Response,
)
async def csp_report(request: Request, db: DbSession, meta: MetaDep) -> Response:
    raw = await _read_capped(request)
    if raw is None:
        return Response(status_code=413)
    violations = csp_reports.parse_reports(raw, request.headers.get("content-type"))
    allowed = [v for v in violations if csp_reports.limiter.allow(v)]
    if allowed:
        audit = AuditService(db)
        actor = Actor.anonymous(meta)
        for v in allowed:
            await audit.record(
                "security.csp_violation",
                actor,
                outcome="denied",
                target_type="page",
                target_id=v.document[:64],
                details=v.details(),
            )
            log.warning("CSP-overtreding: %s blokkeerde %s op %s", v.directive, v.blocked, v.document)
        await db.commit()
    return Response(status_code=204)
