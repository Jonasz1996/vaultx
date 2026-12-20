"""RSS-feeds in Links (backlog 193, plugin links-rss): volgen, wijzigen, niet meer volgen, nu ophalen.
Backlog 272: als OPML importeren en exporteren."""

from uuid import UUID

from fastapi import APIRouter, Request, Response, status

from app.api.deps import CurrentPrincipal, DbSession
from app.models import LinkFeed
from app.schemas.links import FeedCreated, FeedIn, FeedOut, FeedUpdate, OpmlImportIn, OpmlImportOut
from app.services.link_feeds import LinkFeeds, next_check
from app.services.link_opml import LinkOpml

# Vóór de router van Links ingeladen: anders vangt /links/{link_id} ook /links/feeds op.
router = APIRouter(prefix="/links/feeds", tags=["links"])


def _svc(request: Request, db: DbSession) -> LinkFeeds:
    return LinkFeeds(db, getattr(request.app.state, "feed_fetcher", None))  # tests: nep-fetcher


def _out(feed: LinkFeed) -> FeedOut:
    return FeedOut.model_validate(feed).model_copy(update={"next_check_at": next_check(feed)})


@router.get("", response_model=list[FeedOut], summary="My RSS feeds")
async def list_feeds(request: Request, p: CurrentPrincipal, db: DbSession) -> list[FeedOut]:
    return [_out(f) for f in await _svc(request, db).list(p)]


@router.get(
    "/opml",
    summary="All my feeds as an OPML file (a folder per collection)",
    response_class=Response,
    responses={200: {"content": {"text/x-opml": {}}}},
)
async def export_opml(p: CurrentPrincipal, db: DbSession) -> Response:
    text, _ = await LinkOpml(db).export(p)
    return Response(
        content=text,
        media_type="text/x-opml; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="vaultx-feeds.opml"'},
    )


@router.post(
    "/opml",
    response_model=OpmlImportOut,
    summary="Follow feeds from an OPML file (folders as subcollections; fetched within 5 minutes)",
)
async def import_opml(body: OpmlImportIn, p: CurrentPrincipal, db: DbSession) -> OpmlImportOut:
    return OpmlImportOut(**await LinkOpml(db).import_(p, body.opml, body.collection_id, folders=body.folders))


@router.post(
    "",
    response_model=FeedCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Follow a feed in a collection (the 5 newest items right away)",
)
async def create_feed(body: FeedIn, request: Request, p: CurrentPrincipal, db: DbSession) -> FeedCreated:
    feed, added = await _svc(request, db).subscribe(p, body)
    return FeedCreated(feed=_out(feed), added=added)


@router.patch("/{feed_id}", response_model=FeedOut, summary="Change the name or collection of a feed")
async def update_feed(
    feed_id: UUID, body: FeedUpdate, request: Request, p: CurrentPrincipal, db: DbSession
) -> FeedOut:
    return _out(await _svc(request, db).update(p, feed_id, body))


@router.delete(
    "/{feed_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Stop following a feed (the links stay)"
)
async def delete_feed(feed_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession) -> Response:
    await _svc(request, db).delete(p, feed_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{feed_id}/refresh", response_model=FeedOut, summary="Fetch the feed now")
async def refresh_feed(feed_id: UUID, request: Request, p: CurrentPrincipal, db: DbSession) -> FeedOut:
    return _out(await _svc(request, db).refresh_now(p, feed_id))
