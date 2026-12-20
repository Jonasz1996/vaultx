"""Backlog 213: tokens in Authentik die nooit verlopen."""

from datetime import datetime

from pydantic import BaseModel, Field


class TokenOwnerOut(BaseModel):
    pk: int | None = None
    username: str
    name: str = ""
    is_active: bool = True


class AuthentikTokenOut(BaseModel):
    identifier: str
    description: str = ""
    intent: str = Field(description="api of app_password")
    kind: str = Field(description='"API token" or "app password"')
    owner: TokenOwnerOut
    own: bool = Field(description="Of the user behind the VaultX Authentik token")
    never: bool = Field(description="Never expires")
    expires: datetime | None = None
    days_left: int | None = None
    link: str | None = Field(None, description="The owner in the Authentik admin interface")


class AuthentikTokensOut(BaseModel):
    authentik: bool = Field(description="The Authentik API is set up and answered")
    error: str | None = None
    missing_rights: list[str] = Field(default_factory=list)
    hint: str | None = Field(
        None, description="Only tokens of the token itself: it may be missing the read right"
    )
    items: list[AuthentikTokenOut] = Field(
        default_factory=list, description="Never first, then furthest away"
    )
    checked: int = Field(0, description="Valid API tokens and app passwords (without Authentik's own)")
    never: int = 0
    far: int = Field(0, description="Only expire after more than far_days days")
    far_days: int = 365
    truncated: bool = False
