"""Backlog 278: actieve Authentik-gebruikers die zich al lang niet meer aanmeldden."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class InactiveAccountOut(BaseModel):
    id: UUID
    label: str
    active: bool = Field(description="Het VaultX-account is actief")


class InactiveUserOut(BaseModel):
    pk: int
    username: str
    name: str
    is_superuser: bool
    last_login: datetime | None = Field(
        None, description="Laatste aanmelding volgens Authentik; leeg = nooit"
    )
    days: int | None = Field(None, description="Dagen sinds die aanmelding")
    default_admin: bool = Field(description="De authentik Default Admin (akadmin): vaak bewust ongebruikt")
    vaultx: InactiveAccountOut | None = Field(
        None, description="Het VaultX-account bij deze Authentik-gebruiker"
    )
    link: str | None = Field(None, description="De gebruiker in de beheerinterface van Authentik")


class AuthentikInactiveOut(BaseModel):
    authentik: bool = Field(description="De Authentik-API is ingesteld en antwoordde")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rechten die het Authentik-token mist"
    )
    checked: int = Field(0, description="Actieve gebruikers (zonder serviceaccounts)")
    days: int = Field(90, description="Zo lang zonder aanmelding telt als lang niet aangemeld")
    inactive: list[InactiveUserOut] = Field(
        default_factory=list,
        description="Beheerders eerst, dan wie nooit aanmeldde, dan de oudste aanmelding",
    )
    never: int = Field(0, description="Hoeveel daarvan nog nooit aanmeldden")
    truncated: bool = Field(False, description="Meer dan 500: enkel de eerste 500 in de lijst")
