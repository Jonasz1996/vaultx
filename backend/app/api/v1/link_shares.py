"""Een collectie in Links delen via een geheime link (backlog 226, plugin links-delen).

``/links/shares`` is voor de eigenaar (ingelogd); ``/gedeeld`` is de publieke kant, zonder login: wie
de link heeft, stuurt het token in de body (nooit in het adres, dus niet in een access log).
"""

from uuid import UUID

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.link_shares import ShareCreated, SharedCollection, SharedOpenIn, ShareIn, ShareOut
from app.services.link_shares import LinkShares

# Vóór de router van Links ingeladen: anders vangt /links/{link_id} ook /links/shares op.
router = APIRouter(prefix="/links/shares", tags=["links"])
public_router = APIRouter(prefix="/gedeeld", tags=["links"])

# Zoekmachines (en archiefsites) slaan dit nooit op, ook niet als iemand de link ergens plakt.
NOINDEX = {
    "X-Robots-Tag": "noindex, nofollow, noarchive, nosnippet",
    "Referrer-Policy": "no-referrer",
}


@router.get("", response_model=list[ShareOut], summary="My share links (optionally of one collection)")
async def list_shares(
    p: CurrentPrincipal, db: DbSession, collection_id: UUID | None = None
) -> list[ShareOut]:
    return await LinkShares(db).list(p, collection_id)


@router.post(
    "",
    response_model=ShareCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create a secret link for a collection (you only see the link now)",
)
async def create_share(
    body: ShareIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> ShareCreated:
    share, url = await LinkShares(db).create(p, body, settings.public_url)
    return ShareCreated(share=share, url=url)


@router.delete("/{share_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke share link")
async def revoke_share(share_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await LinkShares(db).revoke(p, share_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@public_router.post(
    "",
    response_model=SharedCollection,
    summary=("Open a shared collection (without login, token in the body)"),
)
async def open_shared(body: SharedOpenIn, response: Response, db: DbSession) -> SharedCollection:
    response.headers.update(NOINDEX)
    return await LinkShares(db).open(body.token)
