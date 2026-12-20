"""Backlog 278: actieve Authentik-gebruikers die zich al lang niet meer aanmeldden."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class InactiveAccountOut(BaseModel):
    id: UUID
    label: str
    active: bool = Field(description="The VaultX account is active")


class InactiveUserOut(BaseModel):
    pk: int
    username: str
    name: str
    is_superuser: bool
    last_login: datetime | None = Field(
        None, description="Last sign-in according to Authentik; empty = never"
    )
    days: int | None = Field(None, description="Days since that sign-in")
    default_admin: bool = Field(
        description=("The authentik Default Admin (akadmin): often deliberately unused")
    )
    vaultx: InactiveAccountOut | None = Field(None, description="The VaultX account of this Authentik user")
    link: str | None = Field(None, description="The user in the Authentik admin interface")


class AuthentikInactiveOut(BaseModel):
    authentik: bool = Field(description="The Authentik API is set up and answered")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rights the Authentik token is missing"
    )
    checked: int = Field(0, description="Active users (without service accounts)")
    days: int = Field(90, description="This long without a sign-in counts as not signed in for a long time")
    inactive: list[InactiveUserOut] = Field(
        default_factory=list,
        description="Administrators first, then whoever never signed in, then the oldest sign-in",
    )
    never: int = Field(0, description="How many of them never signed in")
    truncated: bool = Field(False, description="More than 500: only the first 500 in the list")
