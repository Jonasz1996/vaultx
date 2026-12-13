"""Backlog 212: actieve sessies in Authentik bekijken en afmelden."""

from datetime import datetime

from pydantic import BaseModel, Field


class AuthentikSessionOut(BaseModel):
    uuid: str
    last_ip: str | None = None
    place: str | None = Field(None, description="Stad en land, als Authentik GeoIP heeft")
    network: str | None = Field(None, description="Het netwerk (ASN), als Authentik dat kent")
    browser: str | None = Field(None, description='Bv. "Firefox 133"')
    os: str | None = Field(None, description='Bv. "Windows 10"')
    device: str | None = Field(None, description='Bv. "iPhone"; leeg voor een gewone computer')
    user_agent: str = ""
    last_used: datetime | None = None
    expires: datetime | None = None


class AuthentikSessionUserOut(BaseModel):
    pk: int
    username: str
    name: str
    is_superuser: bool
    link: str | None = Field(None, description="De gebruiker in de beheerinterface van Authentik")
    sessions: list[AuthentikSessionOut] = Field(description="Laatst gebruikt eerst")


class AuthentikSessionsOut(BaseModel):
    authentik: bool = Field(description="De Authentik-API is ingesteld en antwoordde")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rechten die het Authentik-token mist om de sessies te lezen"
    )
    users: list[AuthentikSessionUserOut] = Field(default_factory=list, description="Op gebruikersnaam")
    total: int = Field(0, description="Aantal sessies")
    truncated: bool = Field(False, description="Meer dan 2000 sessies: enkel de eerste 2000")
    hint: str | None = Field(
        None,
        description="Enkel sessies van het token zelf (of geen): misschien mist het token het leesrecht",
    )


class SessionsEnded(BaseModel):
    ended: int = Field(description="Zoveel sessies zijn beëindigd (een sessie die al weg was, telt niet)")


class VaultxUserLoggedOut(BaseModel):
    """Backlog 269: een VaultX-gebruiker overal afmelden in Authentik."""

    ended: int = Field(description="Zoveel sessies zijn beëindigd")
    accounts: list[str] = Field(description="De Authentik-gebruikers die afgemeld zijn")
    skipped: list[str] = Field(description="Overgeslagen: de authentik Default Admin (nooit afgemeld)")
    not_found: int = Field(
        description="Identiteiten zonder Authentik-gebruiker (bv. intussen verwijderd in Authentik)"
    )
