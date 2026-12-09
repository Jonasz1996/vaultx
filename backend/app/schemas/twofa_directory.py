"""Waar kan tweestapsverificatie aan? (backlog 225, plugin ``tweestap-mogelijk``)."""

from datetime import datetime

from pydantic import BaseModel, Field

# 2FA Directory vraagt de bron te vermelden waar gebruikers de gegevens zien.
ATTRIBUTION = "Data sourced from 2FA Directory by 2factorauth"


class TwofaDirectoryOut(BaseModel):
    source: str = Field(description="Adres van de lijst (2FA Directory, enkel TOTP)")
    fetched_at: datetime | None = Field(None, description="Laatste geslaagde ophaling (null = nog nooit)")
    attempted_at: datetime | None = None
    error: str | None = Field(None, description="Waarom de laatste poging mislukte (de vorige lijst blijft)")
    count: int = 0
    sites: dict[str, str] = Field(
        default_factory=dict, description="Domein -> handleiding (https) of leeg; de browser vergelijkt zelf"
    )
    attribution: str = ATTRIBUTION
    outcome: str | None = Field(
        None, description="Enkel bij Nu ophalen: opgehaald, mislukt of bezig (een andere node haalt al op)"
    )
