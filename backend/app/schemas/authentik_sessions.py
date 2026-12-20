"""Backlog 212: actieve sessies in Authentik bekijken en afmelden."""

from datetime import datetime

from pydantic import BaseModel, Field


class AuthentikSessionOut(BaseModel):
    uuid: str
    last_ip: str | None = None
    place: str | None = Field(None, description="City and country, if Authentik has GeoIP")
    network: str | None = Field(None, description="The network (ASN), if Authentik knows it")
    browser: str | None = Field(None, description='E.g. "Firefox 133"')
    os: str | None = Field(None, description='E.g. "Windows 10"')
    device: str | None = Field(None, description='E.g. "iPhone"; empty for a normal computer')
    user_agent: str = ""
    last_used: datetime | None = None
    expires: datetime | None = None


class AuthentikSessionUserOut(BaseModel):
    pk: int
    username: str
    name: str
    is_superuser: bool
    link: str | None = Field(None, description="The user in the Authentik admin interface")
    sessions: list[AuthentikSessionOut] = Field(description="Last used first")


class AuthentikSessionsOut(BaseModel):
    authentik: bool = Field(description="The Authentik API is set up and answered")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rights the Authentik token is missing to read the sessions"
    )
    users: list[AuthentikSessionUserOut] = Field(default_factory=list, description="By username")
    total: int = Field(0, description="Number of sessions")
    truncated: bool = Field(False, description="More than 2000 sessions: only the first 2000")
    hint: str | None = Field(
        None,
        description="Only sessions of the token itself (or none): the token may be missing the read right",
    )


class SessionsEnded(BaseModel):
    ended: int = Field(
        description=("This many sessions were ended (a session that was already gone doesn't count)")
    )


class VaultxUserLoggedOut(BaseModel):
    """Backlog 269: een VaultX-gebruiker overal afmelden in Authentik."""

    ended: int = Field(description="This many sessions were ended")
    accounts: list[str] = Field(description="The Authentik users that were signed out")
    skipped: list[str] = Field(description="Skipped: the authentik Default Admin (never signed out)")
    not_found: int = Field(
        description="Identities without an Authentik user (e.g. deleted in Authentik in the meantime)"
    )
