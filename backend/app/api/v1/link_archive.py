"""Leesbare kopie in Links (backlog 205, plugin links-archief): bewaren, verwijderen en de keuze om
nieuwe links automatisch te bewaren."""

from uuid import UUID

from fastapi import APIRouter, Request, Response, status

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.links import _links_out
from app.schemas.links import ArchiveRetried, ArchiveSettingsIn, ArchiveSettingsOut, LinkOut
from app.services.link_archive import LinkArchiver

# Vóór de router van Links ingeladen: anders vangt /links/{link_id} ook /links/archief op.
router = APIRouter(prefix="/links/archief", tags=["links"])


def _svc(request: Request, db: DbSession) -> LinkArchiver:
    state = request.app.state  # tests: nep-fetchers
    return LinkArchiver(db, getattr(state, "page_fetcher", None), getattr(state, "preview_fetcher", None))


@router.get("/instellingen", response_model=ArchiveSettingsOut, summary="Nieuwe links automatisch bewaren?")
async def get_settings(request: Request, p: CurrentPrincipal, db: DbSession) -> ArchiveSettingsOut:
    return ArchiveSettingsOut(**await _svc(request, db).settings(p))


@router.put("/instellingen", response_model=ArchiveSettingsOut, summary="Nieuwe links automatisch bewaren")
async def put_settings(
    body: ArchiveSettingsIn, request: Request, p: CurrentPrincipal, db: DbSession
) -> ArchiveSettingsOut:
    return ArchiveSettingsOut(**await _svc(request, db).set_auto(p, body.auto))


@router.post(
    "/opnieuw", response_model=ArchiveRetried, summary="Links waarbij bewaren niet lukte, opnieuw proberen"
)
async def retry_failed(request: Request, p: CurrentPrincipal, db: DbSession) -> ArchiveRetried:
    return ArchiveRetried(aantal=await _svc(request, db).retry_failed(p))


@router.post(
    "/{link_id}",
    response_model=LinkOut,
    summary="Leesbare kopie bewaren (of vernieuwen): VaultX haalt de pagina nu op",
)
async def save_copy(link_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession) -> LinkOut:
    return (await _links_out(db, [await _svc(request, db).save_now(p, link_id)]))[0]


@router.delete(
    "/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Leesbare kopie verwijderen (ook de tekst om in te zoeken)",
)
async def delete_copy(link_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession) -> Response:
    await _svc(request, db).remove(p, link_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
