"""Waar kan tweestapsverificatie aan? (backlog 225, plugin ``tweestap-mogelijk``)."""

from datetime import datetime

from pydantic import BaseModel, Field

# 2FA Directory vraagt de bron te vermelden waar gebruikers de gegevens zien.
ATTRIBUTION = "Data sourced from 2FA Directory by 2factorauth"


class TwofaDirectoryOut(BaseModel):
    source: str = Field(description="Address of the list (2FA Directory, TOTP only)")
    fetched_at: datetime | None = Field(None, description="Last successful fetch (null = never yet)")
    attempted_at: datetime | None = None
    error: str | None = Field(None, description="Why the last attempt failed (the previous list stays)")
    count: int = 0
    sites: dict[str, str] = Field(
        default_factory=dict, description="Domain -> guide (https) or empty; the browser compares itself"
    )
    attribution: str = ATTRIBUTION
    outcome: str | None = Field(
        None,
        description=(
            "Only with Fetch now: opgehaald (fetched), mislukt (failed) or bezig "
            "(another node is already fetching)"
        ),
    )
