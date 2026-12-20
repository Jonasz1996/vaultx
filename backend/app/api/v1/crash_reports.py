"""Crashrapporten (plugin ``crashrapporten``, docs/crashrapporten.md).

Beheerders zien, exporteren en wissen ze op Beheer > Over & updates. ``POST /crash-reports/client``
is voor de browser van elke aangemelde gebruiker: een fout die de webinterface niet opving. Hoogstens
``CLIENT_PER_HOUR`` per gebruiker per uur (per node, in het geheugen).
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app import __version__
from app.api.deps import CurrentPrincipal, DbSession
from app.core.build import commit
from app.core.errors import PermissionDeniedError, TooManyAttemptsError
from app.core.i18n import _
from app.services import crash_reports
from app.services.audit import AuditService
from app.services.nodes import node_name

router = APIRouter(prefix="/crash-reports", tags=["crashrapporten"])

CLIENT_PER_HOUR = 30
_recent: dict[str, deque[float]] = defaultdict(deque)


def _admin(p: Any) -> None:
    if not p.is_admin:
        raise PermissionDeniedError(_("Only instance administrators see crash reports."))


@router.get("", summary="Crash reports, newest first (instance administrators)")
async def list_reports(p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    _admin(p)
    return {
        "reports": await crash_reports.overview(db),
        "version": __version__,
        "commit": commit(),
        "node": node_name(),
        "max": crash_reports.MAX_ROWS,
    }


@router.delete("", summary="Delete all crash reports")
async def clear_reports(p: CurrentPrincipal, db: DbSession) -> dict[str, int]:
    _admin(p)
    n = await crash_reports.clear(db)
    await AuditService(db).record("system.crash_reports.clear", p.actor, details={"deleted": n})
    await db.commit()
    return {"deleted": n}


@router.delete("/{report_id}", summary="Delete one crash report")
async def delete_report(report_id: int, p: CurrentPrincipal, db: DbSession) -> dict[str, int]:
    _admin(p)
    return {"deleted": await crash_reports.clear(db, report_id)}


class ClientError(BaseModel):
    kind: str = Field("error", max_length=120)
    message: str = Field("", max_length=4000)
    stack: str = Field("", max_length=20000)
    path: str | None = Field(None, max_length=1000)
    version: str | None = Field(None, max_length=32)


@router.post("/client", summary="A browser error the web interface did not catch")
async def client_error(
    req: ClientError, request: Request, p: CurrentPrincipal, db: DbSession
) -> dict[str, bool]:
    key = str(p.user.id)
    now = time.monotonic()
    q = _recent[key]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= CLIENT_PER_HOUR:
        raise TooManyAttemptsError(
            _("Too many crash reports from this browser; try again later."), retry_after=600
        )
    q.append(now)
    await crash_reports.record(
        db,
        source="browser",
        kind=req.kind,
        message=req.message,
        stack=req.stack,
        path=req.path,
        node=node_name(),
        user_agent=request.headers.get("user-agent"),
        version=req.version,
    )
    return {"ok": True}
