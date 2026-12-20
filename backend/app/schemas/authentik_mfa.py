"""Backlog 200: actieve Authentik-gebruikers zonder tweede factor. Backlog 228: per app."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class MfaUserOut(BaseModel):
    pk: int
    username: str
    name: str
    is_superuser: bool
    last_login: datetime | None = None
    recovery_only: bool = Field(description="Only has recovery codes (doesn't count as a second factor)")
    unconfirmed: bool = Field(description="Has a device whose enrollment wasn't finished")
    link: str | None = Field(None, description="The user in the Authentik admin interface")


class AuthentikMfaOut(BaseModel):
    authentik: bool = Field(description="The Authentik API is set up and answered")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rights the Authentik token is missing to check this"
    )
    checked: int = Field(0, description="Active users (without service accounts)")
    with_mfa: int = 0
    without: list[MfaUserOut] = Field(default_factory=list, description="Administrators first")
    kinds: dict[str, int] = Field(
        default_factory=dict, description=("Per kind of second factor: how many people")
    )
    truncated: bool = Field(False, description="More than 500 users: only the first 500 checked")


# ------------------------------------------------------------ backlog 228: per app

Verdict = Literal["none", "optional", "conditional", "required", "unknown"]


class FlowMfaOut(BaseModel):
    slug: str
    name: str
    verdict: Verdict = Field(
        description=(
            "none: a password is enough; optional: only whoever has a device; conditional: a "
            "policy on the MFA stage decides; required: mandatory; unknown: can't be "
            "determined"
        )
    )
    classes: list[str] = Field(default_factory=list, description="Kinds of devices the MFA stage accepts")


class DefaultFlowOut(FlowMfaOut):
    fallback: bool = Field(
        False,
        description=(
            "The brand has no authentication flow: Authentik takes the first authentication flow by slug"
        ),
    )


class WeakestFlowOut(FlowMfaOut):
    apps: list[str] = Field(
        default_factory=list, description=("Apps that use this authentication flow themselves")
    )


class AppMfaOut(BaseModel):
    slug: str
    name: str
    kind: str = Field(description="oauth2, proxy, saml, ldap, radius, rac, ...")
    kind_label: str
    flow: str | None = Field(
        None, description=("Slug of the authentication flow (LDAP/RADIUS: the bind flow)")
    )
    own_flow: bool = Field(
        False, description="The provider has its own authentication flow (not the brand's)"
    )
    verdict: Verdict
    every_visit: bool = Field(
        False, description="The authorization flow asks for the second factor on every access"
    )
    classes: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    link: str | None = Field(None, description="The application in the Authentik admin interface")


class AuthentikAppMfaOut(BaseModel):
    authentik: bool = Field(description="The Authentik API is set up and answered")
    error: str | None = None
    missing_rights: list[str] = Field(
        default_factory=list, description="Rights the Authentik token is missing to check this"
    )
    default_flow: DefaultFlowOut | None = Field(None, description="The brand's authentication flow")
    weakest_flow: WeakestFlowOut | None = Field(
        None, description="An app's authentication flow that asks less than the brand's"
    )
    apps: list[AppMfaOut] = Field(default_factory=list, description="Where a password is enough first")
    counts: dict[str, int] = Field(default_factory=dict, description="Number of apps per outcome")
