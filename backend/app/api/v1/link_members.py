"""Collecties van Links delen met gebruikers en teams (backlog 260, plugin links-samenwerken)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.links import ArchiveKind, archive_response
from app.models import Link
from app.schemas.link_members import (
    CandidateOut,
    MemberIn,
    MemberOut,
    MemberRoleIn,
    SharedCollectionOut,
    SharedLinkIn,
    SharedLinkOut,
    SharedLinkPage,
    SharedLinkUpdate,
)
from app.services.link_members import LinkMembersService

router = APIRouter(prefix="/links", tags=["links"])


def _link_out(link: Link) -> SharedLinkOut:
    return SharedLinkOut(
        id=link.id,
        url=link.url,
        name=link.name,
        description=link.description,
        collection_id=link.collection_id,
        tags=[t.name for t in link.tags],
        archives=[
            {"kind": a.kind, "media_type": a.media_type, "size": a.size, "created_at": a.created_at}
            for a in link.archives
        ],
        created_at=link.created_at,
        updated_at=link.updated_at,
    )


@router.get("/sharing", summary="Leden per eigen collectie en hoeveel collecties met jou gedeeld zijn")
async def sharing(p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    return await LinkMembersService(db).sharing(p)


@router.get(
    "/collections/{collection_id}/members",
    response_model=list[MemberOut],
    summary="Met wie deze collectie gedeeld is (enkel de eigenaar)",
)
async def list_members(collection_id: UUID, p: CurrentPrincipal, db: DbSession):
    return await LinkMembersService(db).members(p, collection_id)


@router.get(
    "/collections/{collection_id}/members/candidates",
    response_model=list[CandidateOut],
    summary="Gebruikers en teams van je organisaties om mee te delen",
)
async def candidates(
    collection_id: UUID, p: CurrentPrincipal, db: DbSession, q: str = Query("", max_length=100)
):
    return await LinkMembersService(db).candidates(p, collection_id, q)


@router.post(
    "/collections/{collection_id}/members",
    response_model=MemberOut,
    status_code=status.HTTP_201_CREATED,
    summary="Delen met een gebruiker of een team",
)
async def add_member(collection_id: UUID, body: MemberIn, p: CurrentPrincipal, db: DbSession):
    return await LinkMembersService(db).add(p, collection_id, body)


@router.patch(
    "/collections/{collection_id}/members/{member_id}",
    response_model=MemberOut,
    summary="Bekijken of Bewerken",
)
async def set_role(
    collection_id: UUID, member_id: UUID, body: MemberRoleIn, p: CurrentPrincipal, db: DbSession
):
    return await LinkMembersService(db).set_role(p, collection_id, member_id, body.role)


@router.delete(
    "/collections/{collection_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Niet meer delen (de eigenaar), of jezelf weghalen",
)
async def remove_member(collection_id: UUID, member_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await LinkMembersService(db).remove(p, collection_id, member_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/shared", response_model=list[SharedCollectionOut], summary="Collecties die met jou gedeeld zijn"
)
async def shared_collections(p: CurrentPrincipal, db: DbSession):
    return await LinkMembersService(db).shared_collections(p)


@router.get(
    "/shared/{collection_id}/links",
    response_model=SharedLinkPage,
    summary="De links van een collectie die met jou gedeeld is",
)
async def shared_links(
    collection_id: UUID,
    p: CurrentPrincipal,
    db: DbSession,
    q: str = Query("", max_length=200),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> SharedLinkPage:
    items, total, role = await LinkMembersService(db).links(p, collection_id, q=q, limit=limit, offset=offset)
    return SharedLinkPage(items=[_link_out(i) for i in items], total=total, offset=offset, role=role)


@router.post(
    "/shared/{collection_id}/links",
    response_model=SharedLinkOut,
    status_code=status.HTTP_201_CREATED,
    summary="Een link toevoegen aan een gedeelde collectie (Bewerken)",
)
async def shared_create(collection_id: UUID, body: SharedLinkIn, p: CurrentPrincipal, db: DbSession):
    return _link_out(await LinkMembersService(db).create(p, collection_id, body))


@router.patch(
    "/shared/links/{link_id}",
    response_model=SharedLinkOut,
    summary="Een link in een gedeelde collectie wijzigen (Bewerken)",
)
async def shared_update(link_id: UUID, body: SharedLinkUpdate, p: CurrentPrincipal, db: DbSession):
    return _link_out(await LinkMembersService(db).update(p, link_id, body))


@router.delete(
    "/shared/links/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Een link uit een gedeelde collectie verwijderen (Bewerken)",
)
async def shared_delete(link_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await LinkMembersService(db).delete(p, link_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/shared/links/{link_id}/archives/{kind}",
    summary="Een bewaarde kopie of bestand van een gedeelde link",
    response_class=Response,
)
async def shared_archive(
    link_id: UUID, kind: ArchiveKind, p: CurrentPrincipal, db: DbSession, download: bool = False
) -> Response:
    link, a = await LinkMembersService(db).archive(p, link_id, kind)
    return archive_response(link, a, kind, download)
