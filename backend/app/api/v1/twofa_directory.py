"""Waar kan tweestapsverificatie aan? (backlog 225, plugin ``tweestap-mogelijk``, standaard uit).

De webkluis haalt de hele lijst van 2FA Directory hier op en vergelijkt ze in de browser met de
ontgrendelde kluis: VaultX krijgt nooit te zien welke sites in een kluis staan. Zie
app.services.twofa_directory."""

import hashlib

from fastapi import APIRouter, Request, Response

from app.api.deps import CurrentPrincipal, DbSession
from app.api.etag import NOT_MODIFIED, etag_matches, not_modified
from app.core.errors import ConflictError
from app.core.i18n import _
from app.models import TwofaDirectory
from app.schemas.twofa_directory import TwofaDirectoryOut
from app.services import twofa_directory
from app.services.audit import AuditService

router = APIRouter(prefix="/tweestap", tags=["kluis"])

# De lijst wijzigt hoogstens eens per week: de browser mag ze bewaren, maar vraagt telkens of ze nog
# klopt (304 zonder inhoud).
CACHE = "private, no-cache"


def _out(row: TwofaDirectory | None, outcome: str | None = None) -> TwofaDirectoryOut:
    if row is None:
        return TwofaDirectoryOut(source=twofa_directory.SOURCE, outcome=outcome)
    return TwofaDirectoryOut(
        source=row.source,
        fetched_at=row.fetched_at,
        attempted_at=row.attempted_at,
        error=row.error,
        count=row.site_count,
        sites=row.sites,
        outcome=outcome,
    )


def _tag(row: TwofaDirectory | None) -> str:
    if row is None:
        return 'W/"tweestap-leeg"'
    stamp = f"{row.fetched_at}|{row.attempted_at}|{row.error}|{row.site_count}"
    return 'W/"tweestap-' + hashlib.sha256(stamp.encode()).hexdigest()[:24] + '"'


@router.get(
    "/sites",
    response_model=TwofaDirectoryOut,
    summary="Sites with two-step login (TOTP) according to 2FA Directory",
    description=(
        "The whole list; the browser compares it with the vault itself. If it's older than a "
        "week, VaultX fetches a new one first. With ETag: send it along in If-None-Match and "
        "you get 304."
    ),
    responses=NOT_MODIFIED,
)
async def sites(request: Request, response: Response, p: CurrentPrincipal, db: DbSession):
    row, _unused = await twofa_directory.refresh(db)
    tag = _tag(row)
    if etag_matches(request, tag):
        return not_modified(tag, CACHE)
    response.headers["ETag"] = tag
    response.headers["Cache-Control"] = CACHE
    return _out(row)


@router.post(
    "/vernieuwen",
    response_model=TwofaDirectoryOut,
    summary="Fetch the list from 2FA Directory now (administrators)",
)
async def refresh_now(p: CurrentPrincipal, db: DbSession) -> TwofaDirectoryOut:
    if not p.is_admin:
        raise await AuditService(db).deny(
            "tweestap.vernieuwen", p.actor, message=_("Only instance administrators fetch the list again.")
        )
    row, outcome = await twofa_directory.refresh(db, force=True)
    if outcome == "bezig":
        raise ConflictError(_("Another node is fetching the list right now. Try again in a moment."))
    await AuditService(db).record(
        "tweestap.vernieuwen",
        p.actor,
        outcome="success" if outcome == "opgehaald" else "failure",
        details={"sites": row.site_count if row else 0, "fout": row.error if row else None},
    )
    await db.commit()
    return _out(row, outcome)
