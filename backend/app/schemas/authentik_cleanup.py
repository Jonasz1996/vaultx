"""Backlog 201: opruimlijst voor Authentik."""

from datetime import datetime

from pydantic import BaseModel, Field


class CleanupReasonOut(BaseModel):
    code: str = Field(description="host_weg | geen_aanmelding | zonder_app")
    message: str
    since: datetime | None = Field(None, description="Host weg sinds, of laatste aanmelding")


class CleanupItemOut(BaseModel):
    type: str = Field(description="application | provider")
    name: str
    slug: str | None = None
    provider_pk: int | None = None
    method_label: str
    reasons: list[CleanupReasonOut]
    link: str | None = Field(None, description="Het object in de beheerinterface van Authentik")


class CleanupCheckedOut(BaseModel):
    applications: int = 0
    with_events: int = Field(0, description="Apps waarvoor aanmeldingen na te kijken zijn (geen LDAP)")


class AuthentikCleanupOut(BaseModel):
    authentik: bool
    error: str | None = None
    items: list[CleanupItemOut] = Field(default_factory=list)
    checked: CleanupCheckedOut = Field(default_factory=CleanupCheckedOut)
    days: int = 90
    retention_days: float | None = Field(None, description="Hoe lang Authentik gebeurtenissen bewaart")
    warnings: list[str] = Field(default_factory=list)
