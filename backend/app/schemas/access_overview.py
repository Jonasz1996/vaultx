from uuid import UUID

from pydantic import BaseModel


class DoorOut(BaseModel):
    kind: str
    label: str
    authentik_slug: str | None
    everyone: bool
    groups: list[str]
    users: list[str]
    policies: list[str]
    mode: str
    members: list[str]
    uncertain: bool
    note: str | None


class AppAccessOut(BaseModel):
    application_id: UUID
    name: str
    url: str | None
    doors: list[DoorOut]
    access: str
    members: list[str]
    uncertain: bool


class AccessOverviewOut(BaseModel):
    authentik: bool
    error: str | None
    users: list[str]
    apps: list[AppAccessOut]
