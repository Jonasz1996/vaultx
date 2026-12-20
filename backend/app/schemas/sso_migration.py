"""Schema's voor de SSO-migratie per app."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.catalog import ACCESS_PATTERN, CheckOut

MethodLiteral = Literal["oidc", "ldap", "forward_auth", "keep_local"]
CurrentLiteral = Literal["local", "oidc", "ldap", "forward_auth"]
StatusLiteral = Literal["local", "sso_active", "local_disabled"]


class BreakglassOut(BaseModel):
    username: str | None
    suggested_username: str
    hint: str
    cipher_id: UUID | None
    owner_id: UUID | None = Field(description="User in whose vault the item is")
    present: bool = Field(description="Is the vault item still in the vault (not deleted)?")
    set_at: datetime | None
    tested_at: datetime | None


class SsoClusterNodeOut(BaseModel):
    application_id: UUID
    name: str
    url: str | None = None


class SsoMigrationOut(BaseModel):
    application_id: UUID
    organization_id: UUID
    name: str
    url: str | None
    kind: str | None = Field(description="Recognized app (e.g. proxmox, opnsense)")
    kind_label: str | None = Field(None, description="Name of the recognized app (e.g. Proxmox VE)")
    capabilities: list[str] = Field(
        default_factory=list, description=("What the app supports: OIDC, SAML, LDAP, …")
    )
    current_method: CurrentLiteral
    current_label: str
    current_detail: str
    recommended_method: MethodLiteral
    recommended_reason: str
    target_method: MethodLiteral
    target_overridden: bool
    status: StatusLiteral
    last: bool = Field(description="Goes last (OPNsense)")
    stale: bool = Field(False, description="Outdated: none of the proxy hosts is in NPM any more")
    upgrade_pending: bool = Field(
        False, description=("Forward auth is already there; target is native OIDC/LDAP")
    )
    double_login: list[str] = Field(
        default_factory=list,
        description="Hosts with forward auth while the app itself signs in through Authentik (double login)",
    )
    cluster: list[SsoClusterNodeOut] = Field(
        default_factory=list, description="Other nodes of the same Proxmox cluster"
    )
    cluster_of: UUID | None = Field(None, description="This app is a node of that app's cluster")
    stale_since: datetime | None = Field(None, description="Since when the last host is gone from NPM")
    hosts: list[str]
    auto_login: bool
    suggested_redirect_uris: list[str]
    app_steps: list[str]
    disable_local: str
    warnings: list[str]
    breakglass: BreakglassOut
    can_migrate: bool
    blockers: list[CheckOut]
    applied_method: str | None
    applied_at: datetime | None
    status_changed_at: datetime | None
    notes: str | None


class SsoCountsOut(BaseModel):
    local: int
    sso_active: int
    local_disabled: int


class SsoOverviewOut(BaseModel):
    authentik_configured: bool
    authentik_url: str
    counts: SsoCountsOut
    stale: int = Field(0, description="Number of outdated apps (not counted in counts)")
    items: list[SsoMigrationOut]


class SsoTargetIn(BaseModel):
    target_method: MethodLiteral | None = Field(None, description="Empty = the recommended method")
    notes: str | None = Field(None, max_length=2000)


class BreakglassIn(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    cipher_id: UUID = Field(description="Id of the vault item the browser just created")


class SsoStatusIn(BaseModel):
    status: StatusLiteral


class SsoRequestIn(BaseModel):
    redirect_uris: list[Annotated[str, Field(max_length=2048)]] = Field(default_factory=list, max_length=10)
    access: str = Field("organization", pattern=ACCESS_PATTERN)
    app_url: str | None = Field(None, max_length=2048)
    expected_modified_on: str | None = Field(None, max_length=64)


class SsoPlanOut(BaseModel):
    method: MethodLiteral
    can_apply: bool
    checks: list[CheckOut]
    steps: list[str]
    app_steps: list[str]
    groups: list[str]
    redirect_uris: list[str]
    app_url: str | None
    host: dict[str, str] | None
    modified_on: str | None


class SsoApplyOut(BaseModel):
    method: MethodLiteral
    provider: str | None = None
    application: str | None = None
    change_id: str | None = None
    change_status: str | None = None
    message: str | None = None
    migration: SsoMigrationOut
