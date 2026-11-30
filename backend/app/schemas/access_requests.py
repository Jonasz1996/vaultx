"""Toegang aanvragen en tijdelijke toegang (F4)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class AccessRequestCreate(BaseModel):
    application_id: UUID
    reason: str | None = Field(None, max_length=500)


class AccessRequestDecision(BaseModel):
    approve: bool
    group: str | None = Field(None, description="Authentik-groep die aan de app gebonden is")
    days: int | None = Field(None, ge=1, le=365, description="Leeg: zonder einddatum")


class AccessRequestOut(BaseModel):
    id: UUID
    organization_id: UUID
    application_id: UUID
    application_name: str
    user_id: UUID
    user_label: str
    reason: str | None
    status: str
    group_name: str | None
    expires_at: datetime | None
    decided_by: str | None
    decided_at: datetime | None
    ended_at: datetime | None
    message: str | None
    created_at: datetime


class OrgAccessRequestsOut(BaseModel):
    requests: list[AccessRequestOut]
    groups: dict[str, list[str]] = Field(description="Per app-id: groepen om bij goedkeuren uit te kiezen")
    error: str | None = None
