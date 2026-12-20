"""Automatische login voor een app uit de catalogus (fase 5).

Het hoofdscenario uit de opdracht: een gebruiker die al bij Authentik is
aangemeld, opent een app achter NPM en zit er meteen in, zonder tweede login.
Methode 4 uit 02b: de app wordt zelf een OpenID Connect-client van Authentik.

VaultX praat daarvoor enkel met Authentik (de app-URL komt uit de catalogus,
dus uit NPM). Het koppelt niet met de app zelf: de beheerder vult issuer,
client ID en secret in de app in.

1. Voorbeeld: VaultX leest Authentik (flows, scope mappings, certificaat,
   groepen, bestaande providers). Er verandert niets.
2. Toepassen: in Authentik een OAuth2/OpenID-provider met de redirect URI's
   van de app, een applicatie en groepsbindingen voor de toegang. Faalt een
   stap, dan draait VaultX terug wat het al aanmaakte.
3. Config: de instellingen voor de app, met het client secret (staat
   versleuteld in app_logins; opvragen staat in de auditlog).
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, InvalidOperationError, NotFoundError, UpstreamError
from app.core.i18n import _
from app.core.security import open_secret, seal_secret
from app.models import Application, AppLogin, DiscoveredHost, NpmConnection
from app.repositories import (
    ApplicationRepository,
    AppLoginRepository,
    OrganizationRepository,
    TeamRepository,
)
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.authentik_icons import IconFor, set_icon_best_effort
from app.services.authentik_protect import ACCESS_RE, NAME_ATTEMPTS, access_groups, access_label
from app.services.npm_protect import Check
from app.services.principal import Principal

PROVIDER_PREFIX = "VaultX login: "
SLUG_PREFIX = "vaultx-login-"
MAX_SLUG = 50
# provider_name is String(255): prefix + domein + " (n)" moet daarin passen.
MAX_NAME_DOMAIN = 255 - len(PROVIDER_PREFIX) - 6
# Scopes die de provider meekrijgt (beheerde scope mappings van Authentik).
SCOPES = ("openid", "email", "profile", "offline_access")
SCOPE_MANAGED = {s: f"goauthentik.io/providers/oauth2/scope-{s}" for s in SCOPES}

AuthentikFactory = Callable[[], AuthentikClient]


def login_slug(domain: str, attempt: int = 0) -> str:
    base = SLUG_PREFIX + re.sub(r"[^a-z0-9]+", "-", domain.lower()).strip("-")
    suffix = f"-{attempt + 1}" if attempt else ""
    return base[: MAX_SLUG - len(suffix)].rstrip("-") + suffix


def login_provider_name(domain: str, attempt: int = 0) -> str:
    return PROVIDER_PREFIX + domain[:MAX_NAME_DOMAIN] + (f" ({attempt + 1})" if attempt else "")


def normalize_app_url(url: str | None) -> str | None:
    """https://app.example.be/ -> https://app.example.be; None bij een ongeldige URL."""
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
        parts.port  # noqa: B018 - gooit ValueError bij een ongeldige poort
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.query or "#" in url:
        return None
    if parts.username or parts.password:
        return None
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def valid_redirect_uri(uri: str) -> bool:
    """Een redirect URI moet een absolute http(s)-URL zijn, zonder fragment (RFC 6749 §3.1.2) en
    zonder gebruikersnaam of wachtwoord."""
    try:
        parts = urlsplit(uri)
        parts.port  # noqa: B018
    except ValueError:
        return False
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and "#" not in uri
        and not (parts.username or parts.password)
        and not any(c.isspace() for c in uri)
    )


@dataclass(frozen=True, slots=True)
class AuthentikUrls:
    """URL's van Authentik zoals browsers en de app ze gebruiken (publieke URL)."""

    base: str
    slug: str

    @property
    def issuer(self) -> str:
        return f"{self.base}/application/o/{self.slug}/"

    @property
    def discovery(self) -> str:
        return f"{self.issuer}.well-known/openid-configuration"

    @property
    def authorize(self) -> str:
        return f"{self.base}/application/o/authorize/"

    @property
    def token(self) -> str:
        return f"{self.base}/application/o/token/"

    @property
    def userinfo(self) -> str:
        return f"{self.base}/application/o/userinfo/"

    @property
    def end_session(self) -> str:
        return f"{self.issuer}end-session/"


def config_text(urls: AuthentikUrls, client_id: str, client_secret: str, redirects: list[str]) -> str:
    """De instellingen om in de app in te vullen, als tekst om te kopiëren."""
    lines = [
        _("# To fill in in the app (OpenID Connect / OAuth2)."),
        f"Issuer:                  {urls.issuer}",
        f"Discovery-URL:           {urls.discovery}",
        f"Client ID:               {client_id}",
        f"Client secret:           {client_secret}",
        f"Scopes:                  {' '.join(SCOPES)}",
        f"Authorization URL:       {urls.authorize}",
        f"Token URL:               {urls.token}",
        f"Userinfo URL:            {urls.userinfo}",
        _("Log out (end session): {end_session}", end_session=urls.end_session),
        _("Redirect URI(s) Authentik accepts:"),
        *[f"  {u}" for u in redirects],
        _("Username claim: preferred_username; email: email; groups: groups."),
    ]
    return "\n".join(lines) + "\n"


@dataclass(slots=True)
class LoginRequest:
    redirect_uris: list[str]
    access: str = "organization"
    app_url: str | None = None


@dataclass(slots=True)
class LoginPlan:
    app_url: str | None
    redirect_uris: list[str]
    access: str
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    provider_name: str = ""
    app_name: str = ""
    groups: list[dict[str, Any]] = field(default_factory=list)
    flows: dict[str, str] = field(default_factory=dict)
    mappings: list[str] = field(default_factory=list)
    signing_key: str | None = None

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))


class AppLoginService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        authentik_factory: AuthentikFactory | None = None,
        icon_for: IconFor | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.apps = ApplicationRepository(db)
        self.logins = AppLoginRepository(db)
        self.orgs = OrganizationRepository(db)
        self.audit = AuditService(db)
        self.authentik_factory = authentik_factory or self._default_authentik
        # Backlog 268: een nieuwe app in Authentik krijgt het pictogram dat VaultX van de app kent.
        self.icon_for = icon_for

    def _default_authentik(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    def _secret_context(self, login_id: UUID) -> str:
        return f"app-login:{login_id}"

    def _urls(self, slug: str) -> AuthentikUrls:
        return AuthentikUrls(self.settings.authentik_public_base, slug)

    # ------------------------------------------------------------ laden en rechten

    async def _app(self, p: Principal, org_id: UUID, app_id: UUID) -> Application:
        if not p.can_view_org(org_id) or await self.orgs.get(org_id) is None:
            raise NotFoundError(_("Organization not found"))
        app = await self.apps.in_org(org_id, app_id)
        if app is None:
            raise NotFoundError(_("Application not found"))
        return app

    async def _manage(self, p: Principal, org_id: UUID, app_id: UUID, action: str) -> Application:
        app = await self._app(p, org_id, app_id)
        if not p.can_manage_org(org_id):
            raise await self.audit.deny(
                f"app_login.{action}",
                p.actor,
                organization_id=org_id,
                target_type="application",
                target_id=app_id,
            )
        return app

    async def get(self, p: Principal, org_id: UUID, app_id: UUID) -> dict[str, Any]:
        app = await self._app(p, org_id, app_id)
        return {
            "configured": self.settings.authentik_api_enabled,
            "authentik_url": self.settings.authentik_public_base,
            "suggested_app_url": normalize_app_url(app.url),
            "login": await self.logins.for_application(app.id),
        }

    # ------------------------------------------------------------ voorbeeld

    async def _context(self, app: Application, p: Principal | None = None) -> dict[str, Any]:
        org = await self.orgs.get(app.organization_id)
        teams = await TeamRepository(self.db).list_for_org(app.organization_id)
        # Domeinen die VaultX van deze organisatie kent (NPM-hosts en app-URL's): redirect URI's
        # van een org-beheerder moeten daarheen, anders kan hij tokens naar een eigen server sturen.
        domains: set[str] = set()
        hosts = await self.db.execute(
            select(DiscoveredHost.domain_names)
            .join(NpmConnection, NpmConnection.id == DiscoveredHost.connection_id)
            .where(NpmConnection.organization_id == app.organization_id)
        )
        for names in hosts.scalars():
            domains |= {str(n).lower() for n in names or []}
        urls = await self.db.execute(
            select(Application.url).where(Application.organization_id == app.organization_id)
        )
        for url in urls.scalars():
            if url and (h := urlsplit(url if "//" in url else f"https://{url}").hostname):
                domains.add(h.lower())
        return {
            "org_slug": org.slug if org else "",
            "team_slugs": {t.slug for t in teams},
            "domains": domains,
            "instance_admin": bool(p and p.is_admin),
        }

    async def _plan(
        self, client: AuthentikClient, app: Application, req: LoginRequest, ctx: dict[str, Any]
    ) -> LoginPlan:
        app_url = normalize_app_url(req.app_url or app.url)
        redirects = list(dict.fromkeys(u.strip() for u in req.redirect_uris if u.strip()))
        plan = LoginPlan(app_url=app_url, redirect_uris=redirects, access=req.access)
        plan.app_name = app.name
        if not ACCESS_RE.fullmatch(req.access):
            plan.block("ak_access_invalid", _("Invalid choice for the access."))
            return plan
        if app_url is None:
            plan.block(
                "login_app_url",
                _(
                    "The app has no valid URL (http(s)://host[/path]). Fill in the URL where users "
                    "open the app."
                ),
            )
            return plan
        if not redirects:
            plan.block("login_redirect_missing", _("Give at least one redirect URI of the app."))
        app_host = (urlsplit(app_url).hostname or "").lower()
        known = set(ctx.get("domains") or ()) | {app_host}
        for uri in redirects:
            if not valid_redirect_uri(uri):
                plan.block("login_redirect_invalid", _("Invalid redirect URI: {uri}", uri=uri))
                continue
            if (urlsplit(uri).hostname or "").lower() not in known:
                host = urlsplit(uri).hostname
                if ctx.get("instance_admin"):
                    plan.warn(
                        "login_redirect_foreign",
                        _(
                            (
                                "Redirect URI {uri} goes to {host}, a domain VaultX doesn't know from NPM "
                                "or the catalog. Users' tokens then go to that server."
                            ),
                            uri=uri,
                            host=host,
                        ),
                    )
                else:
                    plan.block(
                        "login_redirect_foreign",
                        _(
                            (
                                "Redirect URI {uri} goes to {host}, a domain that doesn't belong to the "
                                "apps or NPM hosts of this organization. Only an instance administrator "
                                "may do that."
                            ),
                            uri=uri,
                            host=host,
                        ),
                    )
            if urlsplit(uri).scheme == "http":
                plan.warn(
                    "login_http",
                    _(
                        (
                            "Redirect URI {uri} uses http: codes and tokens then travel unencrypted over "
                            "the network. Turn on HTTPS in NPM."
                        ),
                        uri=uri,
                    ),
                )
        if plan.blocked:
            return plan

        # Authentik: flows, scope mappings, certificaat, groepen.
        for key, slug in (
            ("authorization", self.settings.authentik_authorization_flow),
            ("invalidation", self.settings.authentik_invalidation_flow),
        ):
            pk = await client.flow_pk(slug)
            if pk is None:
                plan.block(
                    "ak_flow_missing",
                    _(
                        (
                            "Flow '{slug}' does not exist in Authentik. Set VAULTX_AUTHENTIK_{value}_FLOW "
                            "to an existing flow."
                        ),
                        slug=slug,
                        value=key.upper(),
                    ),
                )
            plan.flows[key] = pk or ""
        managed = {m.get("managed"): str(m["pk"]) for m in await client.scope_mappings() if m.get("managed")}
        for scope, key in SCOPE_MANAGED.items():
            if key in managed:
                plan.mappings.append(managed[key])
            elif scope != "offline_access":
                plan.block(
                    "ak_scope_missing",
                    _(
                        "The default scope mapping for '{scope}' is missing in Authentik ({key}).",
                        scope=scope,
                        key=key,
                    ),
                )
        keys = await client.certificate_keypairs()
        found = next((k for k in keys if k.get("name") == self.settings.authentik_signing_key), None)
        if found:
            plan.signing_key = str(found["pk"])
        else:
            plan.warn(
                "ak_signing_key",
                _(
                    (
                        "Certificate '{authentik_signing_key}' not found in Authentik. ID tokens are then "
                        "signed with the client secret (HS256); set VAULTX_AUTHENTIK_SIGNING_KEY."
                    ),
                    authentik_signing_key=self.settings.authentik_signing_key,
                ),
            )

        if req.access == "all" and not ctx.get("instance_admin"):
            plan.block(
                "ak_access_all_admin",
                _(
                    "Only an instance administrator can choose access for everyone with an Authentik "
                    "account. Choose the organization or a team."
                ),
            )
            return plan
        if req.access == "all":
            plan.warn(
                "ak_access_all",
                _(
                    "Everyone with an Authentik account can sign in to this app. Choose an "
                    "organization or team to limit that."
                ),
            )
        else:
            if req.access.startswith("team:") and req.access.split(":", 1)[1] not in ctx["team_slugs"]:
                plan.block("ak_team_unknown", _("That team doesn't exist in this organization."))
                return plan
            prefix = self.settings.oidc_group_prefix
            groups = await client.groups(f"{prefix}{ctx['org_slug']}")
            plan.groups = access_groups(groups, prefix, ctx["org_slug"], req.access)
            if not plan.groups:
                expected = (
                    f"{prefix}{ctx['org_slug']}"
                    if req.access == "organization"
                    else f"{prefix}{ctx['org_slug']}/{req.access.split(':', 1)[1]}"
                )
                plan.block(
                    "ak_no_group",
                    _(
                        (
                            "No Authentik group found for {value} (expected: '{expected}'). Create that "
                            "group with 'Create group' on the page of the team or the organization (or in "
                            "Authentik), or choose 'all Authentik users'."
                        ),
                        value=access_label(req.access, ctx["org_slug"]),
                        expected=expected,
                    ),
                )

        domain = urlsplit(app_url).hostname or app.name
        names = {p.get("name") for p in await client.oauth2_providers(PROVIDER_PREFIX + domain)}
        attempt = 0
        while login_provider_name(domain, attempt) in names and attempt < NAME_ATTEMPTS:
            attempt += 1
        plan.provider_name = login_provider_name(domain, attempt)
        plan.steps.append(
            _(
                (
                    "Authentik: create OAuth2/OpenID provider '{provider_name}' (redirect URI {value}, "
                    "scopes {value2})."
                ),
                provider_name=plan.provider_name,
                value=", ".join(plan.redirect_uris),
                value2=", ".join(SCOPES),
            )
        )
        plan.steps.append(
            _("Authentik: create application '{name}' ({value}).", name=app.name, value=login_slug(domain))
        )
        if plan.groups:
            plan.steps.append(
                _("Authentik: sign-in only for ") + ", ".join(f"'{g['name']}'" for g in plan.groups) + "."
            )
        else:
            plan.steps.append(_("Authentik: sign-in for all Authentik users (no group binding)."))
        plan.steps.append(
            _(
                "Then VaultX shows the issuer, client ID and secret to fill in in the app. VaultX "
                "changes nothing in the app itself."
            )
        )
        return plan

    async def preview(self, p: Principal, org_id: UUID, app_id: UUID, req: LoginRequest) -> LoginPlan:
        app = await self._manage(p, org_id, app_id, "configure")
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_("The Authentik API is not set up on the VaultX server"))
        existing = await self.logins.for_application(app.id)
        ctx = await self._context(app, p)
        try:
            async with self.authentik_factory() as client:
                plan = await self._plan(client, app, req, ctx)
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        if existing is not None:
            plan.block("login_exists", _("Automatic login is already set up. Remove it first to change it."))
        return plan

    # ------------------------------------------------------------ toepassen

    async def apply(self, p: Principal, org_id: UUID, app_id: UUID, req: LoginRequest) -> AppLogin:
        plan = await self.preview(p, org_id, app_id, req)
        if plan.blocked:
            raise InvalidOperationError(
                " ".join(c.message for c in plan.checks if c.level == "block") or _("Not possible")
            )
        app = await self._app(p, org_id, app_id)
        # Nu al: na een mislukte flush (en rollback) kan p.user niet meer geladen worden.
        actor = p.actor
        assert plan.app_url is not None
        domain = urlsplit(plan.app_url).hostname or app.name
        state: dict[str, Any] = {
            "provider_pk": None,
            "provider_created": False,
            "slug": None,
            "app_created": False,
        }
        try:
            async with self.authentik_factory() as client:
                try:
                    provider = await self._create_provider(client, plan, domain)
                    state.update(provider_pk=int(provider["pk"]), provider_created=True)
                    state["provider_name"] = provider.get("name")
                    created = await self._create_application(client, plan, domain, state["provider_pk"])
                    state.update(slug=created["slug"], app_created=True, app_name=created.get("name"))
                    for order, group in enumerate(plan.groups):
                        await client.create_binding(str(created["pk"]), str(group["pk"]), order)
                    await set_icon_best_effort(client, created["slug"], domain, self.icon_for)
                except AuthentikError as exc:
                    errors = await self._undo(client, state)
                    message = f"Authentik: {exc.message}"
                    if errors:
                        message += _(" Rolling back in Authentik did not fully succeed: ") + "; ".join(errors)
                    else:
                        message += _(" VaultX rolled back what it created in Authentik.")
                    await self.audit.record(
                        "app_login.configure",
                        p.actor,
                        outcome="failure",
                        organization_id=org_id,
                        target_type="application",
                        target_id=app.id,
                        details={"app_url": plan.app_url, "error": message[:500]},
                    )
                    await self.db.commit()
                    raise UpstreamError(message) from exc
        except AuthentikError as exc:  # factory of contextmanager
            raise UpstreamError(f"Authentik: {exc.message}") from exc

        login = AppLogin(
            organization_id=org_id,
            application_id=app.id,
            app_url=plan.app_url,
            redirect_uris=plan.redirect_uris,
            access=req.access,
            groups=[g["name"] for g in plan.groups],
            provider_pk=state["provider_pk"],
            provider_name=state.get("provider_name") or plan.provider_name,
            provider_created=True,
            application_slug=state["slug"],
            application_name=state.get("app_name"),
            application_created=True,
            client_id=str(provider["client_id"]),
            client_secret_ciphertext=b"",
            created_by_user_id=p.user.id,
        )
        self.logins.add(login)
        try:
            await self.db.flush()
        except SQLAlchemyError as exc:
            # Meestal richtte iemand anders tegelijk de login voor deze app in: wat VaultX net in
            # Authentik aanmaakte, moet weer weg.
            await self.db.rollback()
            try:
                async with self.authentik_factory() as client:
                    errors = await self._undo(client, state)
            except AuthentikError as undo_exc:
                errors = [undo_exc.message]
            conflict = isinstance(exc, IntegrityError)
            message = (
                _("An automatic login was just set up for this app.")
                if conflict
                else _("The login could not be saved in the database.")
            )
            if errors:
                message += _(
                    (
                        " Rolling back in Authentik did not fully succeed (provider '{value}', "
                        "application '{value2}'): "
                    ),
                    value=state.get("provider_name") or plan.provider_name,
                    value2=state.get("slug"),
                ) + "; ".join(errors)
            else:
                message += _(" VaultX rolled back what it created in Authentik.")
            await self.audit.record(
                "app_login.configure",
                actor,
                outcome="failure",
                organization_id=org_id,
                target_type="application",
                target_id=app_id,
                details={"app_url": plan.app_url, "error": message[:500]},
            )
            await self.db.commit()
            if conflict:
                raise ConflictError(message) from exc
            raise UpstreamError(message) from exc
        login.client_secret_ciphertext = seal_secret(
            self.settings.secret_key.get_secret_value(),
            str(provider.get("client_secret") or ""),
            self._secret_context(login.id),
        )
        await self.audit.record(
            "app_login.configure",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={
                "app_url": plan.app_url,
                "redirect_uris": plan.redirect_uris,
                "provider": login.provider_name,
                "application": login.application_slug,
                "client_id": login.client_id,
                "access": req.access,
                "groups": login.groups,
            },
        )
        await self.db.commit()
        await self.db.refresh(login)
        return login

    async def _create_provider(self, client: AuthentikClient, plan: LoginPlan, domain: str) -> dict[str, Any]:
        """Maakt de provider aan, met een client secret dat VaultX zelf kiest.

        Authentik geeft het secret enkel terug aan wie de provider mag wijzigen; het serviceaccount
        heeft dat recht niet nodig als VaultX het secret zelf meegeeft. Het antwoord krijgt het
        secret er weer bij.
        """
        name = plan.provider_name
        secret = secrets.token_urlsafe(48)
        for attempt in range(NAME_ATTEMPTS):
            body: dict[str, Any] = {
                "name": name,
                "client_secret": secret,
                "authorization_flow": plan.flows["authorization"],
                "invalidation_flow": plan.flows["invalidation"],
                "client_type": "confidential",
                # Zonder expliciete grant types weigert Authentik 2026.x de authorize-stap.
                "grant_types": ["authorization_code", "refresh_token"],
                "redirect_uris": [{"matching_mode": "strict", "url": u} for u in plan.redirect_uris],
                "property_mappings": plan.mappings,
                "sub_mode": "hashed_user_id",
                "include_claims_in_id_token": True,
                "issuer_mode": "per_provider",
            }
            if plan.signing_key:
                body["signing_key"] = plan.signing_key
            try:
                return {**await client.create_oauth2_provider(body), "client_secret": secret}
            except AuthentikError as exc:
                if exc.status == 400 and exc.field_has("name", "exists") and attempt < NAME_ATTEMPTS - 1:
                    name = login_provider_name(domain, attempt + 1)
                    continue
                raise
        raise AuthentikError(_("No free provider name found"))  # pragma: no cover

    async def _create_application(
        self, client: AuthentikClient, plan: LoginPlan, domain: str, provider_pk: int
    ) -> dict[str, Any]:
        for attempt in range(NAME_ATTEMPTS):
            body = {
                "name": plan.app_name,
                "slug": login_slug(domain, attempt),
                "provider": provider_pk,
                "meta_launch_url": plan.app_url,
                "meta_description": _("Automatic login, created by VaultX"),
                "policy_engine_mode": "any",
            }
            try:
                return await client.create_application(body)
            except AuthentikError as exc:
                if exc.status == 400 and exc.field_has("slug", "exists") and attempt < NAME_ATTEMPTS - 1:
                    continue
                raise
        raise AuthentikError(_("No free application slug found"))  # pragma: no cover

    async def _undo(self, client: AuthentikClient, state: dict[str, Any]) -> list[str]:
        """Haalt de applicatie (met bindingen) en de provider weg die VaultX aanmaakte."""
        errors: list[str] = []
        if state.get("app_created") and state.get("slug"):
            try:
                await client.delete_application(state["slug"])
                state["app_created"] = False
            except AuthentikError as exc:
                if exc.status == 404:
                    state["app_created"] = False
                else:
                    errors.append(exc.message)
        if state.get("provider_created") and state.get("provider_pk") is not None:
            try:
                await client.delete_oauth2_provider(state["provider_pk"])
                state["provider_created"] = False
            except AuthentikError as exc:
                if exc.status == 404:
                    state["provider_created"] = False
                else:
                    errors.append(exc.message)
        return errors

    # ------------------------------------------------------------ config opvragen

    async def config(self, p: Principal, org_id: UUID, app_id: UUID) -> dict[str, Any]:
        app = await self._manage(p, org_id, app_id, "config_viewed")
        login = await self.logins.for_application(app.id)
        if login is None:
            raise NotFoundError(_("No automatic login set up for this app"))
        try:
            secret = open_secret(
                self.settings.secret_key.get_secret_value(),
                login.client_secret_ciphertext,
                self._secret_context(login.id),
            )
        except Exception as exc:  # InvalidTag, ValueError
            raise UpstreamError(
                _(
                    "The client secret cannot be decrypted (was VAULTX_SECRET_KEY changed?). Remove "
                    "the login and set it up again."
                )
            ) from exc
        urls = self._urls(login.application_slug or "")
        out = {
            "client_id": login.client_id,
            "client_secret": secret,
            "issuer": urls.issuer,
            "discovery_url": urls.discovery,
            "authorization_url": urls.authorize,
            "token_url": urls.token,
            "userinfo_url": urls.userinfo,
            "end_session_url": urls.end_session,
            "scopes": list(SCOPES),
            "redirect_uris": login.redirect_uris,
            "text": config_text(urls, login.client_id, secret, login.redirect_uris),
        }
        await self.audit.record(
            "app_login.config_viewed",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={"client_id": login.client_id},
        )
        await self.db.commit()
        return out

    # ------------------------------------------------------------ weghalen

    async def remove(self, p: Principal, org_id: UUID, app_id: UUID) -> AppLogin | None:
        """Ruimt de provider en applicatie in Authentik op.

        Geeft None als alles weg is, anders de rij met cleanup_error.
        """
        app = await self._manage(p, org_id, app_id, "remove")
        login = await self.logins.for_application(app.id)
        if login is None:
            raise NotFoundError(_("No automatic login set up for this app"))
        details: dict[str, Any] = {"client_id": login.client_id}
        state = {
            "provider_pk": login.provider_pk,
            "provider_created": login.provider_created,
            "slug": login.application_slug,
            "app_created": login.application_created,
        }
        try:
            async with self.authentik_factory() as client:
                errors = await self._undo(client, state)
        except AuthentikError as exc:
            errors = [exc.message]
        if errors:
            login.provider_created = state["provider_created"]
            login.application_created = state["app_created"]
            login.cleanup_error = "; ".join(errors)[:2000]
            await self.audit.record(
                "app_login.remove",
                p.actor,
                outcome="failure",
                organization_id=org_id,
                target_type="application",
                target_id=app.id,
                details={**details, "error": login.cleanup_error},
            )
            await self.db.commit()
            await self.db.refresh(login)
            return login
        await self.logins.delete(login)
        await self.audit.record(
            "app_login.remove",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={**details, "provider": login.provider_name, "application": login.application_slug},
        )
        await self.db.commit()
        return None
