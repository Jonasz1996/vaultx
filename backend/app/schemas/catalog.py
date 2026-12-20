import re
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.i18n import _
from app.schemas.common import ORMModel
from app.services.npm_protect import normalize_outpost_url
from app.services.npm_publish import THEME_URL_RE, valid_theme_template

AuthMethodLiteral = Literal["forward_auth", "oidc", "saml", "header", "access_list", "app", "none", "unknown"]
# protected: aanmelding via Authentik (forward auth, OIDC, SAML, headers)
# restricted: wel een drempel, maar niet via Authentik (access list, eigen login)
# unprotected: bewust open · unknown: nog niet bepaald
# offline: host uitgeschakeld of nginx-fout · removed: host niet meer in NPM
AppStatusLiteral = Literal["protected", "restricted", "unprotected", "unknown", "offline", "removed"]


def _check_url(value: str | None) -> str | None:
    if value is None:
        return value
    value = value.strip()
    if not value:
        return None
    if not value.startswith(("http://", "https://")):
        raise ValueError(_("URL must start with http:// or https://"))
    return value


PROBE_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.:-]{0,253}[A-Za-z0-9])?$")


def _check_outpost(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return normalize_outpost_url(value)


def _check_outpost_pk(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    try:
        return str(UUID(value.strip()))
    except ValueError as exc:
        raise ValueError(_("Invalid outpost (expected the UUID of the outpost in Authentik)")) from exc


def _check_probe_host(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip().strip("[]")
    if not PROBE_HOST_RE.fullmatch(value):
        raise ValueError(_("Give only a host name or IP address, without http:// or port"))
    return value


def _check_theme_template(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not valid_theme_template(value):
        raise ValueError(
            _(
                "Give an http(s) URL, with {app} for the name of the app, e.g. "
                "https://css.example.be/{app}.css"
            )
        )
    return value


def _check_theme_url(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not THEME_URL_RE.fullmatch(value):
        raise ValueError(_("The CSS theme must be a plain http(s) URL, without spaces or quotes"))
    return value


class Warning_(BaseModel):
    code: str
    message: str


# ---------------------------------------------------------------- NPM-koppelingen


class NpmConnectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    base_url: str = Field(
        max_length=2048, description="Admin URL of NPM, e.g. http://npm.lan:81", examples=["http://npm:81"]
    )
    identity: str = Field(min_length=1, max_length=320, description="E-mail address of the NPM account")
    secret: str = Field(min_length=1, max_length=1024, description="Password; never returned")
    verify_tls: bool = True
    enabled: bool = True
    write_enabled: bool = Field(
        False, description="VaultX may set Authentik protection (account: Proxy Hosts = Manage)"
    )
    authentik_outpost_url: str | None = Field(
        None,
        max_length=2048,
        description="How nginx in NPM reaches the Authentik outpost",
        examples=["http://authentik-server:9000"],
    )
    probe_host: str | None = Field(
        None,
        max_length=255,
        description="Address where VaultX checks the proxy hosts; empty = host of base_url",
    )
    probe_http_port: int = Field(80, ge=1, le=65535)
    probe_https_port: int = Field(443, ge=1, le=65535)
    authentik_outpost_pk: str | None = Field(
        None,
        max_length=64,
        description="Outpost in Authentik where VaultX puts providers itself; empty = create nothing",
    )
    theme_css_template: str | None = Field(
        None,
        max_length=2048,
        description="Default CSS theme when publishing; {app} becomes the name of the app",
        examples=["https://css.example.be/{app}.css"],
    )

    _url = field_validator("base_url")(_check_url)
    _theme = field_validator("theme_css_template")(_check_theme_template)
    _outpost = field_validator("authentik_outpost_url")(_check_outpost)
    _outpost_pk = field_validator("authentik_outpost_pk")(_check_outpost_pk)
    _probe = field_validator("probe_host")(_check_probe_host)


class NpmConnectionUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    base_url: str | None = Field(None, max_length=2048)
    identity: str | None = Field(None, min_length=1, max_length=320)
    secret: str | None = Field(None, min_length=1, max_length=1024)
    verify_tls: bool | None = None
    enabled: bool | None = None
    write_enabled: bool | None = None
    # Lege string = wissen.
    authentik_outpost_url: str | None = Field(None, max_length=2048)
    probe_host: str | None = Field(None, max_length=255)
    probe_http_port: int | None = Field(None, ge=1, le=65535)
    probe_https_port: int | None = Field(None, ge=1, le=65535)
    authentik_outpost_pk: str | None = Field(None, max_length=64)
    theme_css_template: str | None = Field(None, max_length=2048)

    _url = field_validator("base_url")(_check_url)

    @field_validator("theme_css_template")
    @classmethod
    def _theme(cls, v: str | None) -> str | None:
        return v if v == "" else _check_theme_template(v)

    @field_validator("authentik_outpost_pk")
    @classmethod
    def _outpost_pk(cls, v: str | None) -> str | None:
        return v if v == "" else _check_outpost_pk(v)

    @field_validator("authentik_outpost_url")
    @classmethod
    def _outpost(cls, v: str | None) -> str | None:
        return v if v == "" else _check_outpost(v)

    @field_validator("probe_host")
    @classmethod
    def _probe(cls, v: str | None) -> str | None:
        return v if v == "" else _check_probe_host(v)


class NpmConnectionOut(ORMModel):
    id: UUID
    organization_id: UUID
    name: str
    base_url: str
    identity: str
    verify_tls: bool
    enabled: bool
    npm_version: str | None
    last_sync_at: datetime | None
    last_sync_status: Literal["ok", "error"] | None
    last_sync_error: str | None
    write_enabled: bool
    authentik_outpost_url: str | None
    probe_host: str | None
    probe_http_port: int
    probe_https_port: int
    authentik_outpost_pk: str | None
    theme_css_template: str | None = None
    created_at: datetime
    updated_at: datetime
    host_count: int = 0


class SyncResultOut(BaseModel):
    connection_id: UUID
    npm_version: str | None
    hosts_total: int
    hosts_new: int
    hosts_updated: int
    hosts_removed: int
    applications_created: int
    applications_updated: int


class ApplicationRef(ORMModel):
    id: UUID
    name: str


class DiscoveredHostOut(ORMModel):
    id: UUID
    connection_id: UUID
    npm_id: int
    domain_names: list[str]
    forward_scheme: str
    forward_host: str
    forward_port: int
    enabled: bool
    nginx_online: bool
    ssl: bool
    ssl_forced: bool
    access_list: str | None
    forward_auth: bool
    detected_app_type: str | None
    detected_auth: AuthMethodLiteral
    labels: dict[str, str]
    warnings: list[Warning_]
    vaultx_managed: bool
    vaultx_published: bool = False
    ignored: bool
    first_seen_at: datetime
    last_seen_at: datetime
    removed_at: datetime | None
    application: ApplicationRef | None


class DiscoveredHostUpdate(BaseModel):
    ignored: bool


# ---------------------------------------------------------------- schrijven naar NPM (fase 3)

ProtectionAction = Literal["protect", "unprotect"]
# Wie de applicatie na de Authentik-aanmelding mag openen (fase 4).
ACCESS_PATTERN = r"^(all|organization|team:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)$"


class CheckOut(BaseModel):
    code: str
    level: Literal["block", "warn", "info"]
    message: str


class HostConfigOut(BaseModel):
    """De velden die VaultX in NPM wijzigt, zoals NPM ze kent."""

    advanced_config: str = ""
    locations: list[dict[str, Any]] = Field(default_factory=list)


class ProtectionPlanOut(BaseModel):
    action: ProtectionAction
    npm_id: int
    domain: str
    modified_on: str | None = Field(
        description="Send along when running: that way VaultX refuses if the host changed in the meantime"
    )
    can_apply: bool
    checks: list[CheckOut]
    steps: list[str]
    before: HostConfigOut
    after: HostConfigOut
    probe_url: str | None = Field(description="Where VaultX reaches the host afterwards")
    authentik: dict[str, Any] | None = Field(
        None, description="Phase 4: what VaultX creates or cleans up in Authentik; null = nothing"
    )


class ProtectionApply(BaseModel):
    action: ProtectionAction
    expected_modified_on: str | None = None
    verify: bool = Field(True, description="Reach the host before and after; restore on an error")
    access: str = Field(
        "organization",
        pattern=ACCESS_PATTERN,
        description="Access to the Authentik application: all, organization or team:<slug>",
    )


class ProtectionAccessIn(BaseModel):
    """Backlog 247: de toegang van een beschermde host wijzigen."""

    access: str = Field(
        pattern=ACCESS_PATTERN,
        description="New access to the Authentik application: all, organization or team:<slug>",
    )


class ProtectionAccessOut(BaseModel):
    domain: str
    previous: str = Field(description="The access now (all, organization or team:<slug>)")
    previous_label: str
    access: str
    access_label: str
    can_apply: bool = Field(description="There's something to change and nothing blocks it")
    checks: list[CheckOut]
    steps: list[str]
    groups: list[str] = Field(description="The Authentik groups for the new access")
    status: Literal["applied", "unchanged", "rolled_back", "rollback_failed", "refused"] | None = Field(
        None, description="After running: what happened; null for a preview"
    )
    message: str | None = None


class NpmChangeOut(ORMModel):
    id: UUID
    connection_id: UUID
    host_id: UUID | None
    object_type: str = "proxy_host"
    npm_id: int
    domain: str
    action: Literal[
        "protect",
        "unprotect",
        "publish",
        "unpublish",
        "create",
        "update",
        "delete",
        "enable",
        "disable",
        "renew",
        "upload",
    ]
    status: Literal["running", "applied", "rolled_back", "rollback_failed", "refused", "interrupted"]
    verified: bool
    actor_label: str | None
    message: str | None
    nginx_error: str | None
    before: dict[str, Any]
    after: dict[str, Any] | None
    probe_before: dict[str, Any] | None
    probe_after: dict[str, Any] | None
    authentik: dict[str, Any] | None
    created_at: datetime
    finished_at: datetime | None


# ---------------------------------------------------------------- app publiceren (fase 6)

PUBLISH_DOMAIN_RE = r"^[A-Za-z0-9.-]{1,253}$"


class PublishRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255, description="Name in the catalog and in Authentik")
    domain: str = Field(pattern=PUBLISH_DOMAIN_RE, description="One domain name, e.g. app.example.be")
    forward_scheme: Literal["http", "https"] = "http"
    forward_host: str = Field(min_length=1, max_length=255, description="Host name or IP of the app")
    forward_port: int = Field(ge=1, le=65535)
    certificate_id: int = Field(0, ge=0, description="Certificate in NPM; 0 = none (http only)")
    letsencrypt: bool = Field(
        False,
        description=("Have a new Let's Encrypt certificate requested through NPM (then certificate_id 0)"),
    )
    ssl_forced: bool = Field(True, description="With certificate: redirect http to https, and HSTS")
    websockets: bool = True
    block_exploits: bool = True
    security_headers: bool = Field(True, description="X-Frame-Options, nosniff, Referrer-Policy, CSP ...")
    theme_css_url: str | None = Field(
        None, max_length=2048, description="CSS theme that goes into every page"
    )
    description: str | None = Field(None, max_length=200)
    protect: bool = Field(True, description="Protect with Authentik (forward auth)")
    access: str = Field(
        "organization",
        pattern=ACCESS_PATTERN,
        description="Access to the Authentik application: all, organization or team:<slug>",
    )

    _theme = field_validator("theme_css_url")(_check_theme_url)


class PublishApply(PublishRequest):
    verify: bool = Field(True, description="Reach the host afterwards; roll everything back on an error")


class CertificateOut(BaseModel):
    id: int
    nice_name: str | None = None
    provider: str | None = None
    domain_names: list[str] = Field(default_factory=list)
    expires_on: str | None = None


class PublishPlanOut(BaseModel):
    domain: str
    can_apply: bool
    checks: list[CheckOut]
    steps: list[str]
    host: dict[str, Any] = Field(description="The host as VaultX creates it in NPM")
    certificate: CertificateOut | None = None
    probe_url: str | None = None
    authentik: dict[str, Any] | None = None


class UnpublishPlanOut(BaseModel):
    domain: str
    npm_id: int
    can_apply: bool
    checks: list[CheckOut]
    steps: list[str]
    before: dict[str, Any]
    authentik: dict[str, Any] | None = None


# ---------------------------------------------------------------- catalogus


class ApplicationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    app_type: str | None = Field(None, max_length=64)
    url: str | None = Field(None, max_length=2048)
    description: str | None = Field(None, max_length=4000)
    auth_method: AuthMethodLiteral = "unknown"
    tags: list[str] = Field(default_factory=list, max_length=20)

    _url = field_validator("url")(_check_url)


class ApplicationUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    app_type: str | None = Field(None, max_length=64)
    url: str | None = Field(None, max_length=2048)
    description: str | None = Field(None, max_length=4000)
    auth_method: AuthMethodLiteral | None = None
    tags: list[str] | None = Field(None, max_length=20)
    auto_update: bool | None = Field(
        None,
        description="Sync may update name, type, URL and sign-in; turns off on manual change.",
    )

    _url = field_validator("url")(_check_url)


class ApplicationHostOut(ORMModel):
    id: UUID
    connection_id: UUID
    npm_id: int | None = None
    vaultx_managed: bool = False
    connection_name: str
    domain_names: list[str]
    forward: str
    enabled: bool
    nginx_online: bool
    ssl: bool
    forward_auth: bool
    warnings: list[Warning_]
    removed_at: datetime | None
    check_at: datetime | None = None
    check_ok: bool | None = None
    check_message: str | None = None
    check_failing_since: datetime | None = None
    cert_name: str | None = None
    cert_expires_at: datetime | None = None


class ApplicationOut(BaseModel):
    id: UUID
    organization_id: UUID
    name: str
    app_type: str | None
    url: str | None
    description: str | None
    auth_method: AuthMethodLiteral
    status: AppStatusLiteral
    tags: list[str]
    source: Literal["npm", "manual"]
    auto_update: bool
    hosts: list[ApplicationHostOut]
    warning_count: int
    auto_login: bool = Field(False, description="Phase 5: automatic login through Authentik set up")
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------- Authentik (fase 4)


class AuthentikOutpostOut(BaseModel):
    pk: str
    name: str
    managed: str | None = None
    authentik_host: str | None = None
    provider_count: int = 0


class AuthentikOutpostsOut(BaseModel):
    configured: bool = Field(description="Is the Authentik API set up on the VaultX server?")
    api_url: str
    outposts: list[AuthentikOutpostOut] = Field(default_factory=list)
    error: str | None = None
