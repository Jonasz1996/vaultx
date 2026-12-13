"""Een notitie publiceren via een geheime link (backlog 263, plugin notities-publiceren)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

# Hoe lang een gepubliceerde notitie leesbaar is: een dag tot een jaar, nooit voor altijd.
PublishDays = Literal[1, 7, 30, 90, 365]

# De leesbare versie (HTML, met de afbeeldingen als data:-adres erin) blijft onder de 1 MB die nginx
# standaard toelaat, ook met de JSON eromheen.
MAX_HTML_BYTES = 800_000


class PublishIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    html: str = Field(min_length=1, max_length=MAX_HTML_BYTES)
    days: PublishDays = 90


class PublishCreate(PublishIn):
    note_id: UUID


class PublicationOut(BaseModel):
    id: UUID
    note_id: UUID
    title: str
    size: int
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    expired: bool
    open_count: int
    last_opened_at: datetime | None


class PublicationCreated(BaseModel):
    publication: PublicationOut
    # De volledige link, enkel in dit antwoord: VaultX bewaart alleen een hash van het token.
    url: str


class PublishedOpenIn(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class PublishedNote(BaseModel):
    title: str
    html: str
    updated_at: datetime
    expires_at: datetime
