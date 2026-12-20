"""LDAP-outpost van Authentik opzetten vanuit VaultX (SSO stap 2).

Authentik blijft de enige gebruikersdirectory. Apps die geen OIDC kennen (OPNsense, TrueNAS)
binden op de LDAP-outpost van Authentik: hun LDAP-account is dan hetzelfde als het SSO-account.
VaultX maakt in Authentik aan:

1. een LDAP-provider "VaultX LDAP" (bind- en zoekmodus cached, MFA via wachtwoord;code);
2. een applicatie met groepsbindingen (wie mag binden) plus een binding voor het bind-account;
3. een serviceaccount als bind-account. Zijn app-wachtwoord is het bindwachtwoord; het krijgt
   enkel het recht om de directory van deze provider te doorzoeken, niets anders;
4. een LDAP-outpost met die provider. Met een service connection (Docker/Kubernetes) rolt
   Authentik hem zelf uit, anders toont VaultX een docker compose-fragment met het token.

Faalt een stap, dan draait VaultX terug wat het al aanmaakte. De testknop bindt als het
bind-account op de outpost en telt gebruikers en groepen; optioneel test hij ook een gewone
gebruiker (zoals OPNsense dat doet).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deadline import TestTimeout, within
from app.core.errors import (
    ConflictError,
    InvalidOperationError,
    NotFoundError,
    TooManyAttemptsError,
    UpstreamError,
)
from app.core.i18n import _
from app.core.security import open_secret, seal_secret
from app.models import LdapSetup
from app.repositories import OrganizationRepository, TeamRepository
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.authentik_protect import ACCESS_RE, access_groups, access_label
from app.services.ldap_monitor import apply_check
from app.services.ldap_probe import (
    ConnectionFactory,
    LdapResult,
    bind_test,
    default_connection,
    valid_ldap_url,
)
from app.services.login_attempts import LDAP_TEST, LDAP_TEST_LIMIT, LDAP_TEST_WINDOW
from app.services.npm_protect import Check
from app.services.principal import Principal

PROVIDER_NAME = "VaultX LDAP"
OUTPOST_NAME = "VaultX LDAP-outpost"
SEARCH_PERMISSION = "authentik_providers_ldap.search_full_directory"
LDAP_MODEL = "authentik_providers_ldap.ldapprovider"
NAME_ATTEMPTS = 5
DN_RE = re.compile(r"^(?:[a-zA-Z]+=[^,=]+)(?:,[a-zA-Z]+=[^,=]+)*$")

AuthentikFactory = Callable[[], AuthentikClient]


def suggested_base_dn(authentik_url: str) -> str:
    """authentik.example.com -> dc=example,dc=com (domein zonder de eerste label)."""
    host = urlsplit(authentik_url).hostname or ""
    labels = [x for x in host.split(".") if x]
    if len(labels) >= 3:
        labels = labels[1:]
    if len(labels) < 2 or all(x.isdigit() for x in labels):
        return "dc=ldap,dc=goauthentik,dc=io"
    return ",".join(f"dc={x}" for x in labels)


def slug_for(org_slug: str) -> str:
    return ("vaultx-ldap-" + re.sub(r"[^a-z0-9]+", "-", org_slug.lower())).strip("-")[:50]


def bind_username(org_slug: str) -> str:
    return ("vaultx-ldap-bind-" + re.sub(r"[^a-z0-9]+", "-", org_slug.lower())).strip("-")[:120]


def numbered(base: str, attempt: int) -> str:
    return base if attempt == 0 else f"{base} ({attempt + 1})"


def compose_snippet(authentik_url: str, token: str, version: str | None) -> str:
    tag = version or _("<version of your Authentik>")
    return _(
        (
            "# Authentik LDAP outpost, next to your Authentik or on a host on the LAN.\nservices:\n  "
            "authentik-ldap:\n    image: ghcr.io/goauthentik/ldap:{tag}\n    restart: unless-stopped\n    "
            'ports:\n      - "389:3389"\n      - "636:6636"\n    environment:\n      AUTHENTIK_HOST: '
            '{authentik_url}\n      AUTHENTIK_INSECURE: "false"\n      AUTHENTIK_TOKEN: {token}\n'
        ),
        tag=tag,
        authentik_url=authentik_url,
        token=token,
    )


def app_settings(setup: LdapSetup, password: str, host: str) -> str:
    """De instellingen voor OPNsense en TrueNAS, als tekst om te kopiëren."""
    url = setup.ldap_url or _("ldaps://<host-of-the-outpost>:636")
    parts = urlsplit(url)
    port = parts.port or (636 if parts.scheme == "ldaps" else 389)
    transport = "SSL - Encrypted" if parts.scheme == "ldaps" else "TCP - Standard"
    base = setup.base_dn
    lines = [
        _("# LDAP through Authentik (VaultX). Users and groups come from Authentik."),
        f"Server:            {url}",
        f"Base DN:           {base}",
        f"Bind DN:           {setup.bind_dn}",
        _("Bind password:     {password}", password=password),
        _("Users:             ou=users,{base}  (name attribute: cn, filter: (objectClass=user))", base=base),
        _(
            "Groups:            ou=groups,{base} (name attribute: cn, membership: member / memberOf)",
            base=base,
        ),
        _("MFA: whoever has TOTP signs in with password;123456 (code after a semicolon)."),
        "",
        "# OPNsense: System > Access > Servers > Add",
        "Type: LDAP",
        f"Hostname or IP address: {parts.hostname or host}",
        f"Port value: {port}",
        f"Transport: {transport}",
        "Protocol version: 3",
        _("Bind credentials: {bind_dn} / bind password above", bind_dn=setup.bind_dn),
        "Search scope: Entire Subtree",
        f"Base DN: {base}",
        f"Authentication containers: ou=users,{base}",
        "User naming attribute: cn",
        _("Read properties: on. Synchronize groups: on."),
        "",
        "# TrueNAS: Credentials > Directory Services > LDAP",
        f"Hostname: {parts.hostname or host}",
        f"Base DN: {base}",
        f"Bind DN: {setup.bind_dn}",
        _("Bind Password: bind password above"),
        f"Encryption Mode: {'ON' if parts.scheme == 'ldaps' else 'OFF'}",
    ]
    return "\n".join(lines) + "\n"


@dataclass(slots=True)
class LdapRequest:
    base_dn: str
    access: str = "organization"
    ldap_url: str | None = None
    verify_tls: bool = True
    service_connection: str | None = None


@dataclass(slots=True)
class LdapPlan:
    base_dn: str
    access: str
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    groups: list[dict[str, Any]] = field(default_factory=list)
    flows: dict[str, str] = field(default_factory=dict)
    provider_name: str = PROVIDER_NAME
    outpost_name: str = OUTPOST_NAME
    slug: str = ""
    bind_username: str = ""
    service_connections: list[dict[str, Any]] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))


class LdapOutpostService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        authentik_factory: AuthentikFactory | None = None,
        ldap_factory: ConnectionFactory | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.orgs = OrganizationRepository(db)
        self.audit = AuditService(db)
        self.authentik_factory = authentik_factory or self._default_authentik
        self.ldap_factory = ldap_factory or default_connection

    def _default_authentik(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    def _context(self, setup_id: UUID) -> str:
        return f"ldap-bind:{setup_id}"

    # ------------------------------------------------------------ laden

    async def _org(self, p: Principal, org_id: UUID, action: str):
        org = await self.orgs.get(org_id)
        if org is None or not p.can_view_org(org_id):
            raise NotFoundError(_("Organization not found"))
        if not p.can_manage_org(org_id):
            raise await self.audit.deny(
                f"ldap.{action}",
                p.actor,
                organization_id=org_id,
                target_type="organization",
                target_id=org_id,
            )
        return org

    async def setup_for(self, org_id: UUID) -> LdapSetup | None:
        return await self.db.scalar(select(LdapSetup).where(LdapSetup.organization_id == org_id))

    def bind_password(self, setup: LdapSetup) -> str:
        try:
            return open_secret(
                self.settings.secret_key.get_secret_value(),
                setup.bind_secret_ciphertext,
                self._context(setup.id),
            )
        except Exception as exc:  # InvalidTag, ValueError
            raise UpstreamError(
                _(
                    "The bind password can't be decrypted (was VAULTX_SECRET_KEY changed?). Remove the "
                    "LDAP outpost and set it up again."
                )
            ) from exc

    async def state(self, p: Principal, org_id: UUID) -> dict[str, Any]:
        await self._org(p, org_id, "view")
        setup = await self.setup_for(org_id)
        out: dict[str, Any] = {
            "configured": self.settings.authentik_api_enabled,
            "authentik_url": self.settings.authentik_public_base,
            "suggested_base_dn": suggested_base_dn(self.settings.authentik_public_base),
            "setup": self._setup_out(setup) if setup else None,
            "service_connections": [],
        }
        if self.settings.authentik_api_enabled and setup is None:
            try:
                async with self.authentik_factory() as client:
                    out["service_connections"] = [
                        {
                            "pk": str(c["pk"]),
                            "name": c.get("name") or str(c["pk"]),
                            "component": c.get("component"),
                        }
                        for c in await client.service_connections()
                    ]
            except AuthentikError as exc:
                out["error"] = exc.message
        return out

    @staticmethod
    def _setup_out(s: LdapSetup) -> dict[str, Any]:
        return {
            "id": s.id,
            "base_dn": s.base_dn,
            "ldap_url": s.ldap_url,
            "verify_tls": s.verify_tls,
            "access": s.access,
            "groups": s.groups or [],
            "provider_name": s.provider_name,
            "application_slug": s.application_slug,
            "outpost_pk": s.outpost_pk,
            "outpost_name": s.outpost_name,
            "service_connection": s.service_connection,
            "bind_username": s.bind_username,
            "bind_dn": s.bind_dn,
            "last_test_at": s.last_test_at,
            "last_test_ok": s.last_test_ok,
            "last_test_message": s.last_test_message,
            "last_check_at": s.last_check_at,
            "last_check_ok": s.last_check_ok,
            "last_check_message": s.last_check_message,
            "failing_since": s.failing_since,
            "cleanup_error": s.cleanup_error,
            "created_at": s.created_at,
        }

    # ------------------------------------------------------------ voorbeeld

    async def _plan(self, client: AuthentikClient, org, req: LdapRequest) -> LdapPlan:
        base_dn = req.base_dn.strip()
        plan = LdapPlan(base_dn=base_dn, access=req.access)
        plan.slug = slug_for(org.slug)
        plan.bind_username = bind_username(org.slug)
        if not DN_RE.fullmatch(base_dn):
            plan.block("ldap_base_dn", _("Invalid base DN, e.g. dc=example,dc=com."))
        if not ACCESS_RE.fullmatch(req.access):
            plan.block("ak_access_invalid", _("Invalid choice for the access."))
        if req.ldap_url and not valid_ldap_url(req.ldap_url):
            plan.block(
                "ldap_url", _("The outpost address must be ldap://host[:port] or ldaps://host[:port].")
            )
        if plan.blocked:
            return plan
        if req.ldap_url and urlsplit(req.ldap_url).scheme == "ldap":
            plan.warn(
                "ldap_plain",
                _(
                    "ldap:// sends passwords unencrypted over the network. Use ldaps:// (port 636) if "
                    "the traffic doesn't stay on a trusted LAN only."
                ),
            )
        for key, slug in (
            ("bind", self.settings.authentik_ldap_bind_flow),
            ("invalidation", self.settings.authentik_invalidation_flow),
        ):
            pk = await client.flow_pk(slug)
            if pk is None and key == "bind":
                plan.block(
                    "ak_flow_missing",
                    _(
                        (
                            "Flow '{slug}' doesn't exist in Authentik. Set VAULTX_AUTHENTIK_LDAP_BIND_FLOW "
                            "to your authentication flow."
                        ),
                        slug=slug,
                    ),
                )
            plan.flows[key] = pk or ""

        teams = await TeamRepository(self.db).list_for_org(org.id)
        if req.access == "all":
            plan.warn(
                "ak_access_all",
                _(
                    "Everyone with an Authentik account can bind through LDAP. Choose the organization "
                    "or a team."
                ),
            )
        else:
            if req.access.startswith("team:") and req.access.split(":", 1)[1] not in {t.slug for t in teams}:
                plan.block("ak_team_unknown", _("That team doesn't exist in this organization."))
                return plan
            prefix = self.settings.oidc_group_prefix
            plan.groups = access_groups(
                await client.groups(f"{prefix}{org.slug}"), prefix, org.slug, req.access
            )
            if not plan.groups:
                plan.block(
                    "ak_no_group",
                    _(
                        (
                            "No Authentik group found for {value}. Create that group in Authentik, or "
                            "choose 'all Authentik users'."
                        ),
                        value=access_label(req.access, org.slug),
                    ),
                )

        names = {x.get("name") for x in await client.ldap_providers(PROVIDER_NAME)}
        attempt = 0
        while numbered(PROVIDER_NAME, attempt) in names and attempt < NAME_ATTEMPTS:
            attempt += 1
        plan.provider_name = numbered(PROVIDER_NAME, attempt)
        outposts = {o.get("name") for o in await client.ldap_outposts()}
        attempt = 0
        while numbered(OUTPOST_NAME, attempt) in outposts and attempt < NAME_ATTEMPTS:
            attempt += 1
        plan.outpost_name = numbered(OUTPOST_NAME, attempt)
        if await client.users(plan.bind_username):
            plan.block(
                "ldap_bind_user_exists",
                _(
                    (
                        "An Authentik user '{bind_username}' already exists. Delete it in Authentik or "
                        "remove the previous LDAP setup."
                    ),
                    bind_username=plan.bind_username,
                ),
            )
        plan.service_connections = [
            {"pk": str(c["pk"]), "name": c.get("name") or str(c["pk"])}
            for c in await client.service_connections()
        ]
        if req.service_connection and req.service_connection not in {
            c["pk"] for c in plan.service_connections
        }:
            plan.block(
                "ldap_service_connection", _("That service connection doesn't exist (any more) in Authentik.")
            )

        plan.steps = [
            _(
                (
                    "Authentik: LDAP provider '{provider_name}' with base DN {base_dn} (bind and search in "
                    "cached mode, MFA with password;code)."
                ),
                provider_name=plan.provider_name,
                base_dn=base_dn,
            ),
            _(
                "Authentik: application '{provider_name}' ({slug}); binding is only allowed for ",
                provider_name=plan.provider_name,
                slug=plan.slug,
            )
            + (
                ", ".join(f"'{g['name']}'" for g in plan.groups)
                if plan.groups
                else _("for all Authentik users")
            )
            + _(" and the bind account."),
            _(
                (
                    "Authentik: service account '{bind_username}' as bind account. It may only search the "
                    "directory of this provider; no admin rights."
                ),
                bind_username=plan.bind_username,
            ),
            _(
                "Authentik: outpost '{outpost_name}' (type LDAP) with this provider.",
                outpost_name=plan.outpost_name,
            )
            + (
                _(" Authentik rolls it out itself through the chosen service connection.")
                if req.service_connection
                else _(" You roll it out yourself with the docker compose snippet VaultX shows afterwards.")
            ),
            _("Then: with 'Test bind' VaultX checks that the bind account sees users and groups."),
        ]
        return plan

    async def preview(self, p: Principal, org_id: UUID, req: LdapRequest) -> LdapPlan:
        org = await self._org(p, org_id, "setup")
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_("The Authentik API is not set up on the VaultX server"))
        existing = await self.setup_for(org_id)
        await self.db.commit()
        try:
            async with self.authentik_factory() as client:
                plan = await self._plan(client, org, req)
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        if existing is not None:
            plan.block("ldap_exists", _("The LDAP outpost is already set up. Remove it first to start over."))
        return plan

    # ------------------------------------------------------------ toepassen

    async def apply(self, p: Principal, org_id: UUID, req: LdapRequest) -> LdapSetup:
        plan = await self.preview(p, org_id, req)
        if plan.blocked:
            raise InvalidOperationError(" ".join(c.message for c in plan.checks if c.level == "block"))
        actor = p.actor
        user_id = p.user.id
        state: dict[str, Any] = {}
        try:
            async with self.authentik_factory() as client:
                try:
                    await self._create(client, plan, req, state)
                except AuthentikError as exc:
                    errors = await self._undo(client, state)
                    message = f"Authentik: {exc.message}"
                    message += (
                        _(" Rolling back in Authentik did not fully succeed: ") + "; ".join(errors)
                        if errors
                        else _(" VaultX rolled back what it created in Authentik.")
                    )
                    await self.audit.record(
                        "ldap.setup",
                        actor,
                        outcome="failure",
                        organization_id=org_id,
                        target_type="organization",
                        target_id=org_id,
                        details={"error": message[:500]},
                    )
                    await self.db.commit()
                    raise UpstreamError(message) from exc
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc

        setup = LdapSetup(
            organization_id=org_id,
            base_dn=plan.base_dn,
            ldap_url=(req.ldap_url or "").strip() or None,
            verify_tls=req.verify_tls,
            access=req.access,
            groups=[g["name"] for g in plan.groups],
            provider_pk=state["provider_pk"],
            provider_name=state["provider_name"],
            application_slug=state["slug"],
            outpost_pk=state["outpost_pk"],
            outpost_name=state["outpost_name"],
            service_connection=req.service_connection or None,
            bind_user_pk=state["user_pk"],
            bind_role_pk=state.get("role_pk"),
            bind_username=state["username"],
            bind_secret_ciphertext=b"",
            created_by_user_id=user_id,
        )
        self.db.add(setup)
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            try:
                async with self.authentik_factory() as client:
                    await self._undo(client, state)
            except AuthentikError:
                pass
            raise ConflictError(_("The LDAP outpost was just set up.")) from exc
        setup.bind_secret_ciphertext = seal_secret(
            self.settings.secret_key.get_secret_value(), state["password"], self._context(setup.id)
        )
        await self.audit.record(
            "ldap.setup",
            actor,
            organization_id=org_id,
            target_type="organization",
            target_id=org_id,
            details={
                "provider": setup.provider_name,
                "application": setup.application_slug,
                "outpost": setup.outpost_name,
                "bind_account": setup.bind_username,
                "base_dn": setup.base_dn,
                "groups": setup.groups,
            },
        )
        await self.db.commit()
        await self.db.refresh(setup)
        return setup

    async def _create(
        self, client: AuthentikClient, plan: LdapPlan, req: LdapRequest, state: dict[str, Any]
    ) -> None:
        body: dict[str, Any] = {
            "name": plan.provider_name,
            "authorization_flow": plan.flows["bind"],
            "base_dn": plan.base_dn,
            "bind_mode": "cached",
            "search_mode": "cached",
            "mfa_support": True,
        }
        if plan.flows.get("invalidation"):
            body["invalidation_flow"] = plan.flows["invalidation"]
        provider = await client.create_ldap_provider(body)
        state.update(
            provider_pk=int(provider["pk"]), provider_name=provider.get("name") or plan.provider_name
        )

        app: dict[str, Any] | None = None
        for attempt in range(NAME_ATTEMPTS):
            slug = plan.slug if attempt == 0 else f"{plan.slug}-{attempt + 1}"
            try:
                app = await client.create_application(
                    {
                        "name": state["provider_name"],
                        "slug": slug,
                        "provider": state["provider_pk"],
                        "meta_description": _("LDAP for apps without OIDC, created by VaultX"),
                        "policy_engine_mode": "any",
                    }
                )
                break
            except AuthentikError as exc:
                if exc.status == 400 and exc.field_has("slug", "exists") and attempt < NAME_ATTEMPTS - 1:
                    continue
                raise
        assert app is not None
        state["slug"] = app["slug"]

        sa = await client.create_service_account(plan.bind_username)
        state.update(
            user_pk=int(sa["user_pk"]),
            username=sa.get("username") or plan.bind_username,
            password=str(sa.get("token") or ""),
        )
        if not state["password"]:
            raise AuthentikError(_("Authentik returned no app password for the bind account"))
        # Enkel zoeken in deze ene provider: een eigen rol met dat objectrecht, en enkel het
        # bind-account in die rol.
        role = await client.create_role(state["username"])
        state["role_pk"] = str(role["pk"])
        await client.assign_role_permission(
            state["role_pk"], SEARCH_PERMISSION, LDAP_MODEL, str(state["provider_pk"])
        )
        await client.add_user_to_role(state["role_pk"], state["user_pk"])
        order = 0
        for order, group in enumerate(plan.groups):
            await client.create_binding(str(app["pk"]), str(group["pk"]), order)
        if plan.groups:
            # Zonder eigen binding mag het bind-account niet binden zodra er groepsbindingen zijn.
            await client.create_binding(str(app["pk"]), None, order + 1, user=state["user_pk"])

        config = await client.outpost_default_config()
        config["authentik_host"] = self.settings.authentik_public_base
        outpost_body: dict[str, Any] = {
            "name": plan.outpost_name,
            "type": "ldap",
            "providers": [state["provider_pk"]],
            "config": config,
        }
        if req.service_connection:
            outpost_body["service_connection"] = req.service_connection
        outpost = await client.create_outpost(outpost_body)
        state.update(outpost_pk=str(outpost["pk"]), outpost_name=outpost.get("name") or plan.outpost_name)

    async def _undo(self, client: AuthentikClient, state: dict[str, Any]) -> list[str]:
        errors: list[str] = []

        async def attempt(key: str, call) -> None:
            if state.get(key) is None:
                return
            try:
                await call()
                state[key] = None
            except AuthentikError as exc:
                if exc.status == 404:
                    state[key] = None
                else:
                    errors.append(exc.message)

        await attempt("outpost_pk", lambda: client.delete_outpost(state["outpost_pk"]))
        await attempt("slug", lambda: client.delete_application(state["slug"]))
        await attempt("provider_pk", lambda: client.delete_ldap_provider(state["provider_pk"]))
        await attempt("role_pk", lambda: client.delete_role(state["role_pk"]))
        await attempt("user_pk", lambda: client.delete_user(state["user_pk"]))
        return errors

    # ------------------------------------------------------------ uitrollen, config, test

    async def _get(self, p: Principal, org_id: UUID, action: str) -> LdapSetup:
        await self._org(p, org_id, action)
        setup = await self.setup_for(org_id)
        if setup is None:
            raise NotFoundError(_("No LDAP outpost has been set up yet"))
        return setup

    async def deployment(self, p: Principal, org_id: UUID) -> dict[str, Any]:
        """Hoe de outpost draait: gezondheid, en voor handmatig uitrollen het compose-fragment (met token)."""
        setup = await self._get(p, org_id, "deployment_viewed")
        out: dict[str, Any] = {"service_connection": setup.service_connection, "health": [], "compose": None}
        try:
            async with self.authentik_factory() as client:
                if setup.outpost_pk:
                    out["health"] = [
                        {
                            "hostname": h.get("hostname"),
                            "version": h.get("version"),
                            "last_seen": h.get("last_seen"),
                        }
                        for h in await client.outpost_health(setup.outpost_pk)
                    ]
                if not setup.service_connection and setup.outpost_pk:
                    token = await client.token_key(f"ak-outpost-{setup.outpost_pk}-api")
                    out["compose"] = compose_snippet(
                        self.settings.authentik_public_base, token, await client.version()
                    )
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        if out["compose"]:
            await self.audit.record(
                "ldap.deployment_viewed",
                p.actor,
                organization_id=org_id,
                target_type="organization",
                target_id=org_id,
                details={"outpost": setup.outpost_name},
            )
            await self.db.commit()
        return out

    async def config(self, p: Principal, org_id: UUID) -> dict[str, Any]:
        setup = await self._get(p, org_id, "config_viewed")
        password = self.bind_password(setup)
        host = urlsplit(self.settings.authentik_public_base).hostname or ""
        out = {
            "ldap_url": setup.ldap_url,
            "base_dn": setup.base_dn,
            "bind_dn": setup.bind_dn,
            "bind_password": password,
            "users_dn": f"ou=users,{setup.base_dn}",
            "groups_dn": f"ou=groups,{setup.base_dn}",
            "text": app_settings(setup, password, host),
        }
        await self.audit.record(
            "ldap.config_viewed",
            p.actor,
            organization_id=org_id,
            target_type="organization",
            target_id=org_id,
            details={"bind_account": setup.bind_username},
        )
        await self.db.commit()
        return out

    async def update(self, p: Principal, org_id: UUID, ldap_url: str | None, verify_tls: bool) -> LdapSetup:
        setup = await self._get(p, org_id, "update")
        url = (ldap_url or "").strip() or None
        if url and not valid_ldap_url(url):
            raise InvalidOperationError(_("The address must be ldap://host[:port] or ldaps://host[:port]."))
        before = setup.ldap_url
        setup.ldap_url = url
        setup.verify_tls = verify_tls
        setup.last_test_ok = None
        setup.last_test_message = None
        setup.last_check_at = None
        setup.last_check_ok = None
        setup.last_check_message = None
        setup.failing_since = None
        await self.audit.record(
            "ldap.update",
            p.actor,
            organization_id=org_id,
            target_type="organization",
            target_id=org_id,
            details={"from": before, "to": url, "verify_tls": verify_tls},
        )
        await self.db.commit()
        await self.db.refresh(setup)
        return setup

    async def test(
        self, p: Principal, org_id: UUID, username: str | None = None, password: str | None = None
    ) -> dict[str, Any]:
        setup = await self._get(p, org_id, "test")
        if not setup.ldap_url:
            raise InvalidOperationError(
                _("First fill in where the outpost can be reached (ldap:// or ldaps://).")
            )
        user = (username or "").strip() or None
        key = [f"{org_id}:{user.lower()}"] if user else []
        if key and LDAP_TEST.blocked(key, LDAP_TEST_LIMIT, LDAP_TEST_WINDOW):
            raise TooManyAttemptsError(
                _("Too many wrong passwords for {user}. Try again in a quarter of an hour.", user=user)
            )
        secret = self.bind_password(setup)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        try:
            result: LdapResult = await within(
                asyncio.to_thread(
                    bind_test,
                    self.ldap_factory,
                    setup.ldap_url,
                    setup.verify_tls,
                    setup.bind_dn or "",
                    secret,
                    setup.base_dn,
                    user,
                    password,
                ),
                setup.ldap_url,
            )
        except TestTimeout as exc:
            # De knop laadt nooit eindeloos: na 10 s een duidelijke fout.
            result = LdapResult(ok=False, message=exc.message)
        if key and result.user_ok is False:
            LDAP_TEST.fail(key)
        elif key and result.user_ok:
            LDAP_TEST.clear(key)
        setup = await self._get(p, org_id, "test")
        setup.last_test_at = datetime.now(UTC)
        setup.last_test_ok = result.ok
        setup.last_test_message = result.message[:2000]
        await apply_check(self.db, setup, result.ok, result.message, p.actor)
        await self.audit.record(
            "ldap.test",
            p.actor,
            outcome="success" if result.ok else "failure",
            organization_id=org_id,
            target_type="organization",
            target_id=org_id,
            details={
                "message": result.message[:300],
                "users": result.users,
                "groups": result.groups,
                "user": (username or "").strip() or None,
                "user_ok": result.user_ok,
            },
        )
        await self.db.commit()
        return {
            "ok": result.ok,
            "message": result.message,
            "users": result.users,
            "groups": result.groups,
            "sample_users": result.sample_users,
            "sample_groups": result.sample_groups,
            "user_ok": result.user_ok,
            "user_message": result.user_message,
        }

    async def remove(self, p: Principal, org_id: UUID) -> LdapSetup | None:
        setup = await self._get(p, org_id, "remove")
        state = {
            "outpost_pk": setup.outpost_pk,
            "slug": setup.application_slug,
            "provider_pk": setup.provider_pk,
            "role_pk": setup.bind_role_pk,
            "user_pk": setup.bind_user_pk,
        }
        try:
            async with self.authentik_factory() as client:
                errors = await self._undo(client, state)
                if not errors and setup.mfa_objects:
                    from app.services.ldap_mfa import LdapMfaService  # noqa: PLC0415 - kringimport

                    errors = await LdapMfaService._cleanup(client, setup.mfa_objects)
        except AuthentikError as exc:
            errors = [exc.message]
        details = {
            "provider": setup.provider_name,
            "outpost": setup.outpost_name,
            "bind_account": setup.bind_username,
        }
        if errors:
            setup.outpost_pk = state["outpost_pk"]
            setup.application_slug = state["slug"]
            setup.provider_pk = state["provider_pk"]
            setup.bind_user_pk = state["user_pk"]
            setup.bind_role_pk = state["role_pk"]
            setup.cleanup_error = "; ".join(errors)[:2000]
            await self.audit.record(
                "ldap.remove",
                p.actor,
                outcome="failure",
                organization_id=org_id,
                target_type="organization",
                target_id=org_id,
                details={**details, "error": setup.cleanup_error},
            )
            await self.db.commit()
            await self.db.refresh(setup)
            return setup
        await self.db.delete(setup)
        await self.audit.record(
            "ldap.remove",
            p.actor,
            organization_id=org_id,
            target_type="organization",
            target_id=org_id,
            details=details,
        )
        await self.db.commit()
        return None
