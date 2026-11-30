"""Authentik-gebeurtenissen voor het dashboard (N5)."""

from datetime import datetime

from pydantic import BaseModel, Field


class EventCountOut(BaseModel):
    key: str = Field(description="Gebruikersnaam (mislukte logins) of naam van de app")
    count: int
    last: datetime | None = None
    others: list[str] = Field(default_factory=list, description="IP-adressen, of gebruikers per app")


class EventRowOut(BaseModel):
    created: datetime
    kind: str = Field(description="login_failed | denied | suspicious")
    user: str
    app: str | None = None
    ip: str | None = None
    message: str


class AuthentikEventsOut(BaseModel):
    hours: int
    since: datetime
    error: str | None = None
    truncated: bool = False
    failed_by_user: list[EventCountOut]
    denied_by_app: list[EventCountOut]
    opened_by_app: list[EventCountOut]
    recent: list[EventRowOut]
