"""Backlog 237: mislukte aanmeldingen per IP-adres en gebruikersnaam (reputatiescores in Authentik)."""

from datetime import datetime

from pydantic import BaseModel, Field


class ReputationOut(BaseModel):
    pk: str
    identifier: str = Field(description="De gebruikersnaam die iemand intypte (ook een die niet bestaat)")
    ip: str
    score: int = Field(description="-1 per mislukte aanmelding, +1 per gelukte (standaard tussen -5 en 5)")
    updated: datetime | None = None
    place: str = Field("", description="Stad en land volgens de GeoIP van Authentik, als die er is")
    network: str = Field("", description="Provider (ASN) volgens Authentik, als die er is")


class AuthentikReputationOut(BaseModel):
    authentik: bool = Field(description="De Authentik-API is ingesteld en antwoordde")
    error: str | None = None
    missing_rights: list[str] = Field(default_factory=list)
    items: list[ReputationOut] = Field(default_factory=list, description="Negatieve scores, de laagste eerst")
    ips: int = Field(0, description="Verschillende IP-adressen in items")
    identifiers: int = Field(0, description="Verschillende gebruikersnamen in items")
    truncated: bool = False
    link: str | None = Field(None, description="De lijst in de beheerinterface van Authentik")
