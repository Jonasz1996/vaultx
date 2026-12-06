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
    owner_id: UUID | None = Field(description="Gebruiker in wiens kluis het item staat")
    present: bool = Field(description="Staat het kluisitem nog in de kluis (niet verwijderd)?")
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
    kind: str | None = Field(description="Herkende app (bv. proxmox, opnsense)")
    kind_label: str | None = Field(None, description="Naam van de herkende app (bv. Proxmox VE)")
    capabilities: list[str] = Field(default_factory=list, description="Wat de app kent: OIDC, SAML, LDAP, …")
    current_method: CurrentLiteral
    current_label: str
    current_detail: str
    recommended_method: MethodLiteral
    recommended_reason: str
    target_method: MethodLiteral
    target_overridden: bool
    status: StatusLiteral
    last: bool = Field(description="Gaat als laatste (OPNsense)")
    stale: bool = Field(False, description="Verouderd: geen van de proxy hosts staat nog in NPM")
    upgrade_pending: bool = Field(False, description="Forward-auth staat er al; doel is native OIDC/LDAP")
    double_login: list[str] = Field(
        default_factory=list,
        description="Hosts met forward-auth terwijl de app zelf via Authentik aanmeldt (dubbele login)",
    )
    cluster: list[SsoClusterNodeOut] = Field(
        default_factory=list, description="Andere nodes van hetzelfde Proxmox-cluster"
    )
    cluster_of: UUID | None = Field(None, description="Deze app is een node van het cluster van die app")
    stale_since: datetime | None = Field(None, description="Sinds wanneer de laatste host uit NPM weg is")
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
    stale: int = Field(0, description="Aantal verouderde apps (niet meegeteld in counts)")
    items: list[SsoMigrationOut]


class SsoTargetIn(BaseModel):
    target_method: MethodLiteral | None = Field(None, description="Leeg = de aanbevolen methode")
    notes: str | None = Field(None, max_length=2000)


class BreakglassIn(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    cipher_id: UUID = Field(description="Id van het kluisitem dat de browser net aanmaakte")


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
