"""Een collectie in Links delen via een geheime link (backlog 226, plugin links-delen)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

# Hoe lang een deellink geldt: een dag tot een jaar, nooit voor altijd.
ShareDays = Literal[1, 7, 30, 90, 365]


class ShareIn(BaseModel):
    collection_id: UUID
    label: str = Field("", max_length=200)
    days: ShareDays = 30
    include_subcollections: bool = False


class ShareOut(BaseModel):
    id: UUID
    collection_id: UUID
    collection_name: str
    label: str
    include_subcollections: bool
    created_at: datetime
    expires_at: datetime
    expired: bool
    open_count: int
    last_opened_at: datetime | None


class ShareCreated(BaseModel):
    share: ShareOut
    # De volledige link, enkel in dit antwoord: VaultX bewaart alleen een hash van het token.
    url: str


class SharedOpenIn(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class SharedLink(BaseModel):
    name: str
    url: str
    description: str
    tags: list[str]
    # Pad van de subcollectie onder de gedeelde collectie ("Docker / Compose"), leeg = de collectie zelf.
    collection: str
    created_at: datetime


class SharedCollection(BaseModel):
    name: str
    description: str
    color: str
    expires_at: datetime
    total: int
    truncated: bool
    links: list[SharedLink]
