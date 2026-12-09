"""Backlog 227: een herstellink van Authentik voor een gebruiker (Toegang, instantiebeheerders)."""

from datetime import datetime

from pydantic import BaseModel


class RecoveryStatus(BaseModel):
    authentik: bool
    error: str | None
    # Slug van de herstelflow van de brand die Authentik kiest voor VaultX; leeg = geen herstelflow.
    flow: str | None
    domain: str | None


class RecoveryUser(BaseModel):
    pk: int
    username: str
    name: str
    email: str
    is_superuser: bool
    last_login: datetime | None
    link: str | None


class RecoveryLink(BaseModel):
    username: str
    # Enkel in dit antwoord: VaultX bewaart of logt de link nooit.
    link: str
