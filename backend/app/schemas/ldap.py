"""Schema's voor de LDAP-outpost (SSO stap 2)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.catalog import ACCESS_PATTERN, CheckOut


class LdapSetupOut(BaseModel):
    id: UUID
    base_dn: str
    ldap_url: str | None
    verify_tls: bool
    access: str
    groups: list[str]
    provider_name: str | None
    application_slug: str | None
    outpost_pk: str | None
    outpost_name: str | None
    service_connection: str | None
    bind_username: str | None
    bind_dn: str | None
    last_test_at: datetime | None
    last_test_ok: bool | None
    last_test_message: str | None
    last_check_at: datetime | None = None
    last_check_ok: bool | None = None
    last_check_message: str | None = None
    failing_since: datetime | None = None
    cleanup_error: str | None
    created_at: datetime


class ServiceConnectionOut(BaseModel):
    pk: str
    name: str
    component: str | None = None


class LdapStateOut(BaseModel):
    configured: bool
    authentik_url: str
    suggested_base_dn: str
    setup: LdapSetupOut | None
    service_connections: list[ServiceConnectionOut]
    error: str | None = None


class LdapIn(BaseModel):
    base_dn: str = Field(min_length=3, max_length=255)
    access: str = Field("organization", pattern=ACCESS_PATTERN)
    ldap_url: str | None = Field(None, max_length=2048, description="ldap://host:389 of ldaps://host:636")
    verify_tls: bool = True
    service_connection: str | None = Field(None, max_length=64, description="Leeg = zelf uitrollen")


class LdapPlanOut(BaseModel):
    base_dn: str
    access: str
    can_apply: bool
    checks: list[CheckOut]
    steps: list[str]
    groups: list[str]
    provider_name: str
    outpost_name: str
    bind_username: str


class LdapUpdateIn(BaseModel):
    ldap_url: str | None = Field(None, max_length=2048)
    verify_tls: bool = True


class LdapTestIn(BaseModel):
    username: str | None = Field(
        None, max_length=255, description="Optioneel: ook deze gebruiker laten binden"
    )
    password: str | None = Field(None, max_length=1024)


class LdapTestOut(BaseModel):
    ok: bool
    message: str
    users: int
    groups: int
    sample_users: list[str]
    sample_groups: list[str]
    user_ok: bool | None
    user_message: str | None


class OutpostHealthOut(BaseModel):
    hostname: str | None = None
    version: str | None = None
    last_seen: str | None = None


class LdapDeploymentOut(BaseModel):
    service_connection: str | None
    health: list[OutpostHealthOut]
    compose: str | None = Field(
        description="docker compose-fragment met het outpost-token (handmatig uitrollen)"
    )


class LdapConfigOut(BaseModel):
    ldap_url: str | None
    base_dn: str
    bind_dn: str | None
    bind_password: str
    users_dn: str
    groups_dn: str
    text: str
