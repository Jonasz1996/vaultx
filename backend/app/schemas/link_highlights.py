"""Markeringen in de leesbare kopie van Links (backlog 240, plugin links-markeringen)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

# De kleuren van de markeerstift, zoals in Linkwarden (geel is de standaard).
HighlightColor = Literal["geel", "groen", "blauw", "roze"]
MAX_TEXT = 5000
MAX_NOTE = 5000
CONTEXT = 64


class HighlightIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT, description="The highlighted piece of text")
    prefix: str = Field("", max_length=CONTEXT, description="What comes right before it (to find it again)")
    suffix: str = Field("", max_length=CONTEXT, description="What comes right after it")
    start: int = Field(0, ge=0, le=50_000_000, description="Where it starts in the text of the copy")
    color: HighlightColor = "geel"
    note: str = Field("", max_length=MAX_NOTE)


class HighlightPatch(BaseModel):
    color: HighlightColor | None = None
    note: str | None = Field(None, max_length=MAX_NOTE)


class HighlightOut(BaseModel):
    id: UUID
    link_id: UUID
    color: HighlightColor
    text: str
    prefix: str
    suffix: str
    start: int
    note: str
    created_at: datetime
    updated_at: datetime


class HighlightFound(HighlightOut):
    """Een markering in het overzicht (zoeken in alle markeringen), met de link erbij."""

    link_name: str
    link_url: str
    # Heeft de link nog een leesbare kopie? Anders kan je de markering enkel nog in de lijst lezen.
    link_has_copy: bool


class HighlightPage(BaseModel):
    items: list[HighlightFound]
    total: int
    limit: int
    offset: int
