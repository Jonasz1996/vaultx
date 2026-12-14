from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel
from app.schemas.vault import SecurityKeyOut


class UserOut(ORMModel):
    id: UUID
    email: str | None
    email_verified: bool
    username: str | None
    display_name: str | None
    is_admin: bool
    # Beheerdersrechten in VaultX toegekend (los van een Authentik-beheerdersgroep).
    admin_granted: bool
    is_active: bool
    idp_groups: list[str]
    last_login_at: datetime | None
    created_at: datetime
    has_password: bool
    has_authentik: bool
    # Taal van de webinterface; None = de standaardtaal van de installatie.
    locale: str | None = None


class UserSummary(ORMModel):
    id: UUID
    email: str | None
    username: str | None
    display_name: str | None
    is_active: bool


class UserListItem(ORMModel):
    """Beheerders zien alle velden; organisatiebeheerders enkel de samenvatting."""

    id: UUID
    email: str | None
    username: str | None
    display_name: str | None
    is_active: bool
    email_verified: bool | None = None
    is_admin: bool | None = None
    idp_groups: list[str] | None = None
    last_login_at: datetime | None = None
    created_at: datetime | None = None
    has_password: bool | None = None
    has_authentik: bool | None = None


USERNAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._@+-]{1,149}$"
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class UserUpdate(BaseModel):
    is_active: bool | None = None
    # Beheerdersrechten toekennen of intrekken in VaultX (een Authentik-groep blijft gelden).
    is_admin: bool | None = None
    # Enkel voor gewone accounts; bij Authentik-accounts komen deze uit Authentik.
    username: str | None = Field(None, pattern=USERNAME_PATTERN)
    email: str | None = Field(None, max_length=320, pattern=EMAIL_PATTERN)
    display_name: str | None = Field(None, max_length=255)


class UserCreate(BaseModel):
    """Gewoon account met een VaultX-wachtwoord, zonder Authentik."""

    username: str = Field(pattern=USERNAME_PATTERN)
    email: str = Field(max_length=320, pattern=EMAIL_PATTERN)
    display_name: str | None = Field(None, max_length=255)
    password: str = Field(max_length=1024)
    is_admin: bool = False


class PasswordSet(BaseModel):
    password: str = Field(max_length=1024)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)


class MembershipBrief(BaseModel):
    id: UUID
    organization_id: UUID
    organization_slug: str
    organization_name: str
    team_id: UUID | None
    team_slug: str | None
    team_name: str | None
    role: str
    source: str


class UserDetail(UserOut):
    oidc_issuer: str | None
    oidc_subject: str | None
    password_changed_at: datetime | None = None
    locked_until: datetime | None = None
    memberships: list[MembershipBrief] = []
    linked_identities: int = Field(0, description="Gekoppelde Authentik-identiteiten (naast de eigen)")


class SessionOut(ORMModel):
    id: UUID
    ip_address: str | None
    user_agent: str | None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    auth_method: str
    current: bool = False


class MeOut(UserOut):
    memberships: list[MembershipBrief]
    auth_method: str
    # Standaardtaal van de installatie (geldt als locale leeg is).
    default_locale: str = "en"
    # Een tweede stap na het VaultX-wachtwoord (authenticator-app of beveiligingssleutel). Zonder
    # vraagt de webinterface een beheerder met een wachtwoord om er een in te stellen (Jonas 14/12).
    login_second_factor: bool = False


class LoginKeyStatus(BaseModel):
    """Beveiligingssleutels als tweede stap na het VaultX-wachtwoord."""

    available: bool
    rp_id: str | None = None
    has_password: bool
    keys: list[SecurityKeyOut] = []
    # Authenticator-app (TOTP): werkt ook op het LAN-IP, waar sleutels niet kunnen.
    totp: bool = False


class LoginKeyStart(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


class LoginKeyRemove(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
    security_key: dict[str, Any] | None = None
    recovery_code: str | None = Field(default=None, max_length=64)
    code: str | None = Field(default=None, max_length=16, description="Code uit de authenticator-app")


class LoginTotpStarted(BaseModel):
    secret: str
    uri: str


class LoginTotpConfirm(BaseModel):
    code: str = Field(min_length=6, max_length=16)


class LoginTotpConfirmed(BaseModel):
    recovery_code: str | None = None


class LoginTotpRemove(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
    code: str | None = Field(default=None, max_length=16)
    recovery_code: str | None = Field(default=None, max_length=64)
