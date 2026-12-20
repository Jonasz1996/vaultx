"""Backlog 237: mislukte aanmeldingen per IP-adres en gebruikersnaam (reputatiescores in Authentik)."""

from datetime import datetime

from pydantic import BaseModel, Field


class ReputationOut(BaseModel):
    pk: str
    identifier: str = Field(description="The username someone typed (also one that doesn't exist)")
    ip: str
    score: int = Field(description="-1 per failed sign-in, +1 per successful one (default between -5 and 5)")
    updated: datetime | None = None
    place: str = Field("", description="City and country according to Authentik's GeoIP, if available")
    network: str = Field("", description="Provider (ASN) according to Authentik, if available")


class AuthentikReputationOut(BaseModel):
    authentik: bool = Field(description="The Authentik API is set up and answered")
    error: str | None = None
    missing_rights: list[str] = Field(default_factory=list)
    items: list[ReputationOut] = Field(default_factory=list, description="Negative scores, lowest first")
    ips: int = Field(0, description="Different IP addresses in items")
    identifiers: int = Field(0, description="Different usernames in items")
    truncated: bool = False
    link: str | None = Field(None, description="The list in the Authentik admin interface")
