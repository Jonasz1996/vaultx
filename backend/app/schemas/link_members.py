"""Collecties van Links delen met gebruikers en teams (backlog 260, plugin links-samenwerken)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.i18n import _
from app.schemas.links import MAX_TAGS, MAX_URL, _check_url, _clean_tags

MemberRole = Literal["view", "edit"]


class MemberIn(BaseModel):
    user_id: UUID | None = None
    team_id: UUID | None = None
    role: MemberRole = "view"

    @model_validator(mode="after")
    def _one(self) -> "MemberIn":
        if (self.user_id is None) == (self.team_id is None):
            raise ValueError(_("Give a user or a team"))
        return self


class MemberRoleIn(BaseModel):
    role: MemberRole


class MemberOut(BaseModel):
    id: UUID
    kind: Literal["user", "team"]
    user_id: UUID | None = None
    team_id: UUID | None = None
    label: str = Field(description="Name of the user or the team")
    detail: str = Field("", description="Email of the user, or the organization of the team")
    role: MemberRole
    created_at: datetime


class CandidateOut(BaseModel):
    kind: Literal["user", "team"]
    id: UUID
    label: str
    detail: str = ""


class SharedCollectionOut(BaseModel):
    id: UUID
    # Leeg als de bovenliggende collectie niet gedeeld is (dan staat deze bovenaan onder Gedeeld met mij).
    parent_id: UUID | None
    name: str
    description: str
    color: str
    role: MemberRole
    owner: str = Field(description="Name of the owner")
    # Verplaatsen kan enkel tussen collecties van dezelfde eigenaar.
    owner_id: UUID
    link_count: int = 0
    # Je eigen lidmaatschap van deze collectie (om jezelf weg te halen); leeg als je ze via een team of een
    # bovenliggende collectie ziet.
    member_id: UUID | None = None


class SharedArchive(BaseModel):
    kind: str
    media_type: str
    size: int
    created_at: datetime


class SharedLinkOut(BaseModel):
    """Een link in een collectie die met je gedeeld werd: zonder wat van de eigenaar zelf is (vastgezet,
    leeslijst, markeringen, de tekst van de pagina)."""

    id: UUID
    url: str
    name: str
    description: str
    collection_id: UUID | None
    tags: list[str]
    archives: list[SharedArchive]
    created_at: datetime
    updated_at: datetime


class SharedLinkPage(BaseModel):
    items: list[SharedLinkOut]
    total: int
    offset: int
    role: MemberRole


class SharedLinkIn(BaseModel):
    url: str = Field(min_length=1, max_length=MAX_URL)
    name: str = Field("", max_length=2000)
    description: str = Field("", max_length=20_000)
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        return _check_url(v)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return _clean_tags(v)


class SharedLinkUpdate(BaseModel):
    url: str | None = Field(None, min_length=1, max_length=MAX_URL)
    name: str | None = Field(None, max_length=2000)
    description: str | None = Field(None, max_length=20_000)
    tags: list[str] | None = Field(None, max_length=MAX_TAGS)
    # Verplaatsen kan enkel binnen wat met je gedeeld werd (met Bewerken), bij dezelfde eigenaar.
    collection_id: UUID | None = None

    @field_validator("url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return None if v is None else _check_url(v)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_tags(v)
