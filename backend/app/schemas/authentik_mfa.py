"""Backlog 200: actieve Authentik-gebruikers zonder tweede factor."""

from datetime import datetime

from pydantic import BaseModel, Field


class MfaUserOut(BaseModel):
    pk: int
    username: str
    name: str
    is_superuser: bool
    last_login: datetime | None = None
    recovery_only: bool = Field(description="Heeft enkel herstelcodes (telt niet als tweede factor)")
    unconfirmed: bool = Field(description="Heeft een toestel waarvan de inschrijving niet afgemaakt is")
    link: str | None = Field(None, description="De gebruiker in de beheerinterface van Authentik")


class AuthentikMfaOut(BaseModel):
    authentik: bool = Field(description="De Authentik-API is ingesteld en antwoordde")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rechten die het Authentik-token mist om dit na te kijken"
    )
    checked: int = Field(0, description="Actieve gebruikers (zonder serviceaccounts)")
    with_mfa: int = 0
    without: list[MfaUserOut] = Field(default_factory=list, description="Beheerders eerst")
    kinds: dict[str, int] = Field(default_factory=dict, description="Per soort tweede factor: hoeveel mensen")
    truncated: bool = Field(False, description="Meer dan 500 gebruikers: enkel de eerste 500 nagekeken")
