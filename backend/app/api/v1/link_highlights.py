"""Markeringen in de leesbare kopie van Links (backlog 240, plugin links-markeringen)."""

from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentPrincipal, DbSession
from app.schemas.link_highlights import (
    HighlightColor,
    HighlightIn,
    HighlightOut,
    HighlightPage,
    HighlightPatch,
)
from app.services.link_highlights import LinkHighlights

# Vóór de router van Links ingeladen: anders vangt /links/{link_id} ook /links/markeringen op.
router = APIRouter(prefix="/links/markeringen", tags=["links"])


@router.get("", response_model=HighlightPage, summary="All highlights, newest first (search)")
async def search_highlights(
    p: CurrentPrincipal,
    db: DbSession,
    q: str | None = Query(None, max_length=500, description="Every word: in the text, the note or the link"),
    color: HighlightColor | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> HighlightPage:
    items, total = await LinkHighlights(db).search(p, q=q, color=color, limit=limit, offset=offset)
    return HighlightPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/link/{link_id}", response_model=list[HighlightOut], summary="The highlights of one link")
async def link_highlights(link_id: UUID, p: CurrentPrincipal, db: DbSession) -> list[HighlightOut]:
    return await LinkHighlights(db).for_link(p, link_id)


@router.post(
    "/link/{link_id}",
    response_model=HighlightOut,
    status_code=status.HTTP_201_CREATED,
    summary="Highlight a piece of text in the readable copy",
)
async def create_highlight(
    link_id: UUID, body: HighlightIn, p: CurrentPrincipal, db: DbSession
) -> HighlightOut:
    return await LinkHighlights(db).create(p, link_id, body)


@router.patch("/{highlight_id}", response_model=HighlightOut, summary="Color or note of a highlight")
async def update_highlight(
    highlight_id: UUID, body: HighlightPatch, p: CurrentPrincipal, db: DbSession
) -> HighlightOut:
    return await LinkHighlights(db).update(p, highlight_id, body)


@router.delete("/{highlight_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a highlight")
async def delete_highlight(highlight_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await LinkHighlights(db).delete(p, highlight_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
