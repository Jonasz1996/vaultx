"""Een notitie publiceren via een geheime link (backlog 263, plugin notities-publiceren).

``/me/notes/publications`` is voor de eigenaar (ingelogd, webinterface); ``/gepubliceerd`` is de publieke
kant, zonder login: wie de link heeft, stuurt het token in de body (nooit in het adres, dus niet in een
access log).
"""

from uuid import UUID

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.api.v1.link_shares import NOINDEX
from app.schemas.note_publish import (
    PublicationCreated,
    PublicationOut,
    PublishCreate,
    PublishedNote,
    PublishedOpenIn,
    PublishIn,
)
from app.services.note_publish import NotePublisher

# Vóór de router van Notities ingeladen: anders vangt /me/notes/{note_id} ook /me/notes/publications op.
router = APIRouter(prefix="/me/notes/publications", tags=["notes"])
public_router = APIRouter(prefix="/gepubliceerd", tags=["notes"])


@router.get("", response_model=list[PublicationOut], summary="My published notes")
async def list_publications(p: CurrentPrincipal, db: DbSession) -> list[PublicationOut]:
    return await NotePublisher(db).list(p)


@router.post(
    "",
    response_model=PublicationCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Publish a note (you only see the link now)",
)
async def publish(
    body: PublishCreate, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> PublicationCreated:
    pub, url = await NotePublisher(db).create(p, body, settings.public_url)
    return PublicationCreated(publication=pub, url=url)


@router.put("/{publication_id}", response_model=PublicationOut, summary="Update (same link)")
async def update_publication(
    publication_id: UUID, body: PublishIn, p: CurrentPrincipal, db: DbSession
) -> PublicationOut:
    return await NotePublisher(db).update(p, publication_id, body)


@router.post(
    "/{publication_id}/link",
    response_model=PublicationCreated,
    summary="New link (the old one stops working)",
)
async def new_link(
    publication_id: UUID, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> PublicationCreated:
    pub, url = await NotePublisher(db).new_link(p, publication_id, settings.public_url)
    return PublicationCreated(publication=pub, url=url)


@router.delete("/{publication_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Unpublish")
async def unpublish(publication_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await NotePublisher(db).unpublish(p, publication_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@public_router.post(
    "", response_model=PublishedNote, summary="Open a published note (without login, token in the body)"
)
async def open_published(body: PublishedOpenIn, response: Response, db: DbSession) -> PublishedNote:
    response.headers.update(NOINDEX)
    return await NotePublisher(db).open(body.token)
