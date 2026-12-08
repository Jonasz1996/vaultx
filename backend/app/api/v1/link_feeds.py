"""RSS-feeds in Links (backlog 193, plugin links-rss): volgen, wijzigen, niet meer volgen, nu ophalen."""

from uuid import UUID

from fastapi import APIRouter, Request, Response, status

from app.api.deps import CurrentPrincipal, DbSession
from app.models import LinkFeed
from app.schemas.links import FeedCreated, FeedIn, FeedOut, FeedUpdate
from app.services.link_feeds import LinkFeeds, next_check

# Vóór de router van Links ingeladen: anders vangt /links/{link_id} ook /links/feeds op.
router = APIRouter(prefix="/links/feeds", tags=["links"])


def _svc(request: Request, db: DbSession) -> LinkFeeds:
    return LinkFeeds(db, getattr(request.app.state, "feed_fetcher", None))  # tests: nep-fetcher


def _out(feed: LinkFeed) -> FeedOut:
    return FeedOut.model_validate(feed).model_copy(update={"next_check_at": next_check(feed)})


@router.get("", response_model=list[FeedOut], summary="Mijn RSS-feeds")
async def list_feeds(request: Request, p: CurrentPrincipal, db: DbSession) -> list[FeedOut]:
    return [_out(f) for f in await _svc(request, db).list(p)]


@router.post(
    "",
    response_model=FeedCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Feed volgen in een collectie (meteen de 5 nieuwste items)",
)
async def create_feed(body: FeedIn, request: Request, p: CurrentPrincipal, db: DbSession) -> FeedCreated:
    feed, added = await _svc(request, db).subscribe(p, body)
    return FeedCreated(feed=_out(feed), added=added)


@router.patch("/{feed_id}", response_model=FeedOut, summary="Naam of collectie van een feed wijzigen")
async def update_feed(
    feed_id: UUID, body: FeedUpdate, request: Request, p: CurrentPrincipal, db: DbSession
) -> FeedOut:
    return _out(await _svc(request, db).update(p, feed_id, body))


@router.delete(
    "/{feed_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Feed niet meer volgen (de links blijven)"
)
async def delete_feed(feed_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession) -> Response:
    await _svc(request, db).delete(p, feed_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{feed_id}/refresh", response_model=FeedOut, summary="Feed nu ophalen")
async def refresh_feed(feed_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession) -> FeedOut:
    return _out(await _svc(request, db).refresh_now(p, feed_id))
