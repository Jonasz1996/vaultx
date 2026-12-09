"""Kapotte links vinden (backlog 215, plugin links-controle): een link nu opnieuw nakijken, en hoeveel
van mijn links kapot zijn."""

from uuid import UUID

from fastapi import APIRouter, Request

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.links import _links_out
from app.schemas.links import LinkCheckSummary, LinkOut
from app.services.link_check import LinkChecker

# Vóór de router van Links ingeladen: anders vangt /links/{link_id} ook /links/controle op.
router = APIRouter(prefix="/links/controle", tags=["links"])


def _svc(request: Request, db: DbSession) -> LinkChecker:
    return LinkChecker(db, getattr(request.app.state, "link_prober", None))  # tests: nep-prober


@router.get("", response_model=LinkCheckSummary, summary="Hoeveel van mijn links kapot zijn")
async def summary(request: Request, p: CurrentPrincipal, db: DbSession) -> LinkCheckSummary:
    return LinkCheckSummary(**await _svc(request, db).summary(p))


@router.post("/{link_id}", response_model=LinkOut, summary="Een link nu opnieuw nakijken (antwoordt ze nog?)")
async def check_now(link_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession) -> LinkOut:
    return (await _links_out(db, [await _svc(request, db).check_now(p, link_id)]))[0]
