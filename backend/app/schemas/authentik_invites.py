"""Backlog 261: iemand uitnodigen via Authentik (plugin uitnodigen)."""

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.i18n import _

# Genoeg om een tikfout te vangen; Authentik controleert het adres in het formulier zelf.
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class InviteIn(BaseModel):
    team_id: UUID | None = None
    days: int = Field(7, description="How long the invitation is valid: 1, 3, 7, 14 or 30 days")
    # Vult het formulier in Authentik vooraf in; de persoon kan het nog aanpassen.
    email: str = Field("", max_length=254)
    name: str = Field("", max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip()
        if v and not EMAIL.match(v):
            raise ValueError(_("Not a valid email address"))
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return " ".join(v.split())


class InviteCreated(BaseModel):
    name: str
    group: str
    expires: datetime
    link: str = Field(description="Only in this answer: VaultX never stores, logs or reports the link")


class OpenInvite(BaseModel):
    name: str
    email: str = ""
    person: str = ""
    expires: datetime | None = None
    expired: bool = False
    created_by: str = ""


class InviteStatus(BaseModel):
    authentik: bool
    flow: bool
    flow_slug: str
    group: str
    group_exists: bool
    invites: list[OpenInvite]
    days: list[int]
    error: str | None = None
