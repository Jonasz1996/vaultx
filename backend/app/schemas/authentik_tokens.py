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
    kind: str = Field(description='"API-token" of "app-wachtwoord"')
    owner: TokenOwnerOut
    own: bool = Field(description="Van de gebruiker achter het Authentik-token van VaultX")
    never: bool = Field(description="Verloopt nooit")
    expires: datetime | None = None
    days_left: int | None = None
    link: str | None = Field(None, description="De eigenaar in de beheerinterface van Authentik")


class AuthentikTokensOut(BaseModel):
    authentik: bool = Field(description="De Authentik-API is ingesteld en antwoordde")
    error: str | None = None
    missing_rights: list[str] = Field(default_factory=list)
    hint: str | None = Field(
        None, description="Enkel tokens van het token zelf: misschien mist het leesrecht"
    )
    items: list[AuthentikTokenOut] = Field(default_factory=list, description="Nooit eerst, dan het verst weg")
    checked: int = Field(
        0, description="Geldige API-tokens en app-wachtwoorden (zonder die van Authentik zelf)"
    )
    never: int = 0
    far: int = Field(0, description="Verlopen pas na meer dan far_days dagen")
    far_days: int = 365
    truncated: bool = False
