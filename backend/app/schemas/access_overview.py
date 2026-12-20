from uuid import UUID

from pydantic import BaseModel, Field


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


class MyAppOut(BaseModel):
    application_id: UUID
    organization_id: UUID
    organization_name: str
    name: str
    url: str | None
    domain: str | None
    login: str = Field(description="authentik | ldap | own | unknown")
    note: str


class MyAppsOut(BaseModel):
    authentik: bool
    error: str | None
    linked: bool = Field(description="VaultX found your Authentik user (through your OIDC login)")
    apps: list[MyAppOut]
    requestable: list["RequestableOut"] = Field(
        default_factory=list, description="Apps where you can request access"
    )


class RequestableOut(BaseModel):
    application_id: UUID
    organization_name: str
    name: str
    pending: bool


MyAppsOut.model_rebuild()
