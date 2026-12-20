"""De Authentik-kant van "Beschermen met Authentik" (fase 4).

Voor VaultX de config in NPM zet (npm_write.py), zorgt het dat Authentik het
domein kent: een proxy provider in forward-auth-modus (single application) met
de externe URL van de host, een applicatie, optioneel groepsbindingen voor de
toegang, en de provider op de gekozen outpost. Bestaat er al een provider voor
dat domein (ook een domain-level provider op die outpost), dan gebruikt VaultX
die en maakt het niets nieuws aan.

Elke stap wordt meteen in een `AkState` bijgehouden, zodat een mislukte stap,
of een mislukte controle achteraf in NPM, precies kan terugdraaien wat VaultX
aanmaakte. Opruimen bij "Bescherming weghalen" gebruikt dezelfde gegevens,
bewaard in authentik_protections.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urlsplit

from app.core.i18n import N_, _
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.authentik_icons import IconFor, set_icon_best_effort
from app.services.npm_protect import Check

ACCESS_RE = re.compile(r"^(all|organization|team:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)$")
PROVIDER_PREFIX = "VaultX: "
SLUG_PREFIX = "vaultx-"
# Authentik: slug max. 50 tekens, providernaam uniek.
MAX_SLUG = 50
NAME_ATTEMPTS = 5


def access_label(access: str, org_slug: str) -> str:
    if access == "all":
        return _("all Authentik users")
    if access == "organization":
        return _("members of organization {org_slug}", org_slug=org_slug)
    return _("members of team {value}", value=access.split(":", 1)[1])


def app_slug(domain: str, attempt: int = 0) -> str:
    base = SLUG_PREFIX + re.sub(r"[^a-z0-9]+", "-", domain.lower()).strip("-")
    suffix = f"-{attempt + 1}" if attempt else ""
    return base[: MAX_SLUG - len(suffix)].rstrip("-") + suffix


def provider_name(domain: str, attempt: int = 0) -> str:
    return PROVIDER_PREFIX + domain + (f" ({attempt + 1})" if attempt else "")


def _host_of(url: str | None) -> str:
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


def access_groups(
    groups: list[dict[str, Any]], prefix: str, org_slug: str, access: str
) -> list[dict[str, Any]]:
    """Authentik-groepen die volgens de groepconventie (group_mapping.py) bij de toegang horen."""
    if access == "organization":
        scope = f"{prefix}{org_slug}"
        ok = lambda n: n == scope or n.startswith(f"{scope}:") or n.startswith(f"{scope}/")  # noqa: E731
    else:
        scope = f"{prefix}{org_slug}/{access.split(':', 1)[1]}"
        ok = lambda n: n == scope or n.startswith(f"{scope}:")  # noqa: E731
    return sorted(
        (g for g in groups if isinstance(g.get("name"), str) and ok(g["name"])), key=lambda g: g["name"]
    )


@dataclass(slots=True)
class AkPlan:
    """Wat VaultX in Authentik zou doen voor één host."""

    domain: str | None
    external_host: str | None
    access: str
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    outpost: dict[str, Any] | None = None
    # Bestaande provider die VaultX hergebruikt (pk, name, mode, assigned_application_slug).
    provider: dict[str, Any] | None = None
    domain_level: bool = False
    create_provider: bool = False
    create_application: bool = False
    assign_outpost: bool = False
    app_name: str = ""
    groups: list[dict[str, Any]] = field(default_factory=list)
    flows: dict[str, str] = field(default_factory=dict)
    # Al eerder door VaultX aangemaakt (uit authentik_protections), bij hergebruik.
    provider_owned: bool = False
    application_owned: bool = False
    outpost_owned: bool = False

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))

    def info(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "info", message))

    def summary(self) -> dict[str, Any]:
        return {
            "external_host": self.external_host,
            "outpost": (self.outpost or {}).get("name"),
            "provider": (self.provider or {}).get("name"),
            "create_provider": self.create_provider,
            "create_application": self.create_application,
            "assign_outpost": self.assign_outpost,
            "access": self.access,
            "groups": [g["name"] for g in self.groups],
            "steps": self.steps,
        }


@dataclass(slots=True)
class AkState:
    """Wat er in Authentik staat door deze wijziging; groeit stap voor stap mee."""

    domain: str
    external_host: str
    access: str
    outpost_pk: str
    outpost_name: str | None = None
    outpost_assigned: bool = False
    provider_pk: int | None = None
    provider_name: str | None = None
    provider_created: bool = False
    application_slug: str | None = None
    application_name: str | None = None
    application_created: bool = False
    groups: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_row(cls, row: Any) -> AkState:
        return cls(**{f: getattr(row, f) for f in cls.__slots__})  # type: ignore[attr-defined]

    def removal_steps(self) -> list[str]:
        steps = []
        if self.outpost_assigned and not self.provider_created:
            steps.append(
                _(
                    "Authentik: remove provider '{provider_name}' from outpost '{outpost_name}'.",
                    provider_name=self.provider_name,
                    outpost_name=self.outpost_name,
                )
            )
        if self.application_created:
            steps.append(
                _(
                    "Authentik: delete application '{application_name}' ({application_slug}).",
                    application_name=self.application_name,
                    application_slug=self.application_slug,
                )
            )
        if self.provider_created:
            steps.append(
                _("Authentik: delete proxy provider '{provider_name}'.", provider_name=self.provider_name)
            )
        return steps

    def leftovers(self) -> str:
        parts = []
        if self.application_created:
            parts.append(_("application {application_slug}", application_slug=self.application_slug))
        if self.provider_created:
            parts.append(f"proxy provider '{self.provider_name}'")
        elif self.outpost_assigned:
            parts.append(
                _(
                    "provider '{provider_name}' on outpost '{outpost_name}'",
                    provider_name=self.provider_name,
                    outpost_name=self.outpost_name,
                )
            )
        return ", ".join(parts)


class AuthentikProtector:
    def __init__(
        self,
        client: AuthentikClient,
        *,
        authorization_flow: str,
        invalidation_flow: str,
        icon_for: IconFor | None = None,
    ) -> None:
        self.client = client
        self.authorization_flow = authorization_flow
        self.invalidation_flow = invalidation_flow
        # Backlog 268: een nieuwe app in Authentik krijgt het pictogram dat VaultX van de app kent.
        self.icon_for = icon_for

    # ------------------------------------------------------------ plan

    async def plan(
        self,
        *,
        domain: str | None,
        https: bool,
        other_domains: list[str],
        app_name: str,
        outpost_pk: str,
        access: str,
        org_slug: str,
        team_slugs: set[str],
        group_prefix: str,
        previous: AkState | None = None,
    ) -> AkPlan:
        """Leest Authentik en beslist wat er moet gebeuren. Wijzigt niets."""
        external = f"{'https' if https else 'http'}://{domain}" if domain else None
        plan = AkPlan(domain=domain, external_host=external, access=access, app_name=app_name)
        if not ACCESS_RE.fullmatch(access):
            plan.block("ak_access_invalid", _("Invalid choice for the access."))
            return plan
        if not domain or external is None:
            plan.block(
                "ak_no_domain",
                _("The host only has wildcard domains; VaultX can't create an Authentik provider for those."),
            )
            return plan
        try:
            outpost = await self.client.outpost(outpost_pk)
        except AuthentikError as exc:
            if exc.status == 404:
                plan.block(
                    "ak_outpost_missing",
                    _("The outpost on the connection no longer exists in Authentik. Choose another one."),
                )
                return plan
            raise
        plan.outpost = {
            "pk": str(outpost["pk"]),
            "name": outpost.get("name"),
            "providers": outpost.get("providers") or [],
        }
        if outpost.get("type") != "proxy":
            plan.block(
                "ak_outpost_type", _("Outpost '{value}' is not a proxy outpost.", value=outpost.get("name"))
            )
            return plan
        if not (outpost.get("config") or {}).get("authentik_host"):
            plan.warn(
                "ak_outpost_host",
                _(
                    (
                        "On outpost '{value}' 'authentik_host' is not set. Then the outpost doesn't know "
                        "which Authentik URL to send a browser to for signing in; fill in the public URL "
                        "of Authentik on the outpost in Authentik."
                    ),
                    value=outpost.get("name"),
                ),
            )
        on_outpost = set(plan.outpost["providers"])

        providers = await self.client.proxy_providers()
        exact = [p for p in providers if _host_of(p.get("external_host")) == domain.lower()]
        domain_level = [
            p
            for p in providers
            if p.get("mode") == "forward_domain"
            and p.get("pk") in on_outpost
            and (cd := str(p.get("cookie_domain") or "").lstrip(".").lower())
            and (domain.lower() == cd or domain.lower().endswith(f".{cd}"))
        ]
        if exact:
            found = sorted(exact, key=lambda p: (p.get("pk") not in on_outpost, p.get("pk")))[0]
            if found.get("mode") not in {"forward_single", "forward_domain"}:
                plan.block(
                    "ak_provider_proxy_mode",
                    _(
                        (
                            "Provider '{value}' for {domain} is in proxy mode, not forward auth. VaultX "
                            "doesn't change it; set it in Authentik to 'Forward auth (single application)'."
                        ),
                        value=found.get("name"),
                        domain=domain,
                    ),
                )
                return plan
            plan.provider = found
            if previous and previous.provider_pk == found.get("pk"):
                plan.provider_owned = previous.provider_created
            if _host_of(found.get("external_host")) and not str(found.get("external_host")).startswith(
                external.split("://")[0] + "://"
            ):
                plan.warn(
                    "ak_scheme_mismatch",
                    _(
                        (
                            "Provider '{value}' has external URL {value2}, the host is {external}. After "
                            "signing in Authentik then redirects to the other scheme."
                        ),
                        value=found.get("name"),
                        value2=found.get("external_host"),
                        external=external,
                    ),
                )
            plan.info(
                "ak_provider_reused",
                _("Existing Authentik provider '{value}' is used.", value=found.get("name")),
            )
        elif domain_level:
            found = domain_level[0]
            plan.provider = found
            plan.domain_level = True
            plan.info(
                "ak_domain_level",
                _(
                    (
                        "Domain-level provider '{value}' on outpost '{value2}' already covers {domain}. "
                        "VaultX creates nothing in Authentik."
                    ),
                    value=found.get("name"),
                    value2=outpost.get("name"),
                    domain=domain,
                ),
            )
            return plan
        else:
            plan.create_provider = True

        if plan.provider is not None:
            slug = plan.provider.get("assigned_application_slug")
            if slug:
                plan.info(
                    "ak_access_existing",
                    _(
                        (
                            "Authentik application '{value}' already exists; VaultX leaves the access "
                            "there as it is."
                        ),
                        value=plan.provider.get("assigned_application_name") or slug,
                    ),
                )
                if previous and previous.application_slug == slug:
                    plan.application_owned = previous.application_created
            else:
                plan.create_application = True
            if plan.provider.get("pk") not in on_outpost:
                plan.assign_outpost = True
            elif previous and previous.provider_pk == plan.provider.get("pk"):
                plan.outpost_owned = previous.outpost_assigned
        else:
            plan.create_application = True
            plan.assign_outpost = True
            for key, slug in (
                ("authorization", self.authorization_flow),
                ("invalidation", self.invalidation_flow),
            ):
                pk = await self.client.flow_pk(slug)
                if pk is None:
                    plan.block(
                        "ak_flow_missing",
                        _(
                            (
                                "Flow '{slug}' does not exist in Authentik. Set "
                                "VAULTX_AUTHENTIK_{value}_FLOW to an existing flow."
                            ),
                            slug=slug,
                            value=key.upper(),
                        ),
                    )
                plan.flows[key] = pk or ""

        if plan.create_application:
            if access == "all":
                plan.warn(
                    "ak_access_all",
                    _(
                        "Everyone with an Authentik account gets in after signing in. Choose an "
                        "organization or team to limit the access."
                    ),
                )
            else:
                if access.startswith("team:") and access.split(":", 1)[1] not in team_slugs:
                    plan.block("ak_team_unknown", _("That team doesn't exist in this organization."))
                    return plan
                found_groups = await self.client.groups(f"{group_prefix}{org_slug}")
                plan.groups = access_groups(found_groups, group_prefix, org_slug, access)
                if not plan.groups:
                    expected = (
                        f"{group_prefix}{org_slug}"
                        if access == "organization"
                        else f"{group_prefix}{org_slug}/{access.split(':', 1)[1]}"
                    )
                    plan.block(
                        "ak_no_group",
                        _(
                            (
                                "No Authentik group found for {value} (expected: '{expected}'). Create "
                                "that group with 'Create group' on the page of the team or the "
                                "organization (or in Authentik), or choose 'all Authentik users'."
                            ),
                            value=access_label(access, org_slug),
                            expected=expected,
                        ),
                    )

        if other_domains:
            plan.warn(
                "ak_extra_domains",
                _(
                    (
                        "The host also has {value}. The provider VaultX creates only covers {domain}; on "
                        "the other domains the outpost returns an error."
                    ),
                    value=", ".join(other_domains),
                    domain=domain,
                ),
            )
        if plan.blocked:
            return plan

        if plan.create_provider:
            names = {p.get("name") for p in providers}
            attempt = 0
            while provider_name(domain, attempt) in names and attempt < NAME_ATTEMPTS:
                attempt += 1
            plan.provider = {"name": provider_name(domain, attempt)}
            plan.steps.append(
                _(
                    (
                        "Authentik: create proxy provider '{name}' (forward auth, single application, "
                        "external URL {external})."
                    ),
                    name=plan.provider["name"],
                    external=external,
                )
            )
        if plan.create_application:
            plan.steps.append(
                _(
                    "Authentik: create application '{app_name}' ({value}).",
                    app_name=app_name,
                    value=app_slug(domain),
                )
            )
            if plan.groups:
                plan.steps.append(
                    _("Authentik: access only for ") + ", ".join(f"'{g['name']}'" for g in plan.groups) + "."
                )
            else:
                plan.steps.append(_("Authentik: access for all Authentik users (no group binding)."))
        if plan.assign_outpost:
            plan.steps.append(
                _("Authentik: assign provider to outpost '{value}'.", value=outpost.get("name"))
            )
        return plan

    # ------------------------------------------------------------ uitvoeren

    async def apply(self, plan: AkPlan, state: AkState) -> None:
        """Voert het plan uit en vult state na elke gelukte stap. Faalt een stap: AuthentikError,
        en state zegt wat er al stond (zie rollback)."""
        assert plan.outpost is not None and plan.provider is not None and plan.domain and plan.external_host
        state.outpost_name = plan.outpost.get("name")
        if plan.domain_level:
            state.provider_pk = plan.provider.get("pk")
            state.provider_name = plan.provider.get("name")
            return
        if plan.create_provider:
            provider = await self._create_provider(plan)
            state.provider_created = True
        else:
            provider = plan.provider
            state.provider_created = plan.provider_owned
        state.provider_pk = int(provider["pk"])
        state.provider_name = provider.get("name")

        if plan.create_application:
            app = await self._create_application(plan, state.provider_pk)
            state.application_created = True
            state.application_slug = app["slug"]
            state.application_name = app.get("name")
            for order, group in enumerate(plan.groups):
                await self.client.create_binding(str(app["pk"]), str(group["pk"]), order)
                state.groups.append(group["name"])
            await set_icon_best_effort(self.client, app["slug"], plan.domain, self.icon_for)
        else:
            state.application_slug = provider.get("assigned_application_slug")
            state.application_name = provider.get("assigned_application_name")
            state.application_created = plan.application_owned

        if plan.assign_outpost:
            # Opnieuw lezen vlak voor het schrijven: de lijst kan intussen gewijzigd zijn.
            current = await self.client.outpost(state.outpost_pk)
            providers = list(current.get("providers") or [])
            if state.provider_pk not in providers:
                await self.client.set_outpost_providers(state.outpost_pk, [*providers, state.provider_pk])
            state.outpost_assigned = True
        else:
            state.outpost_assigned = plan.outpost_owned

    async def _create_provider(self, plan: AkPlan) -> dict[str, Any]:
        assert plan.domain and plan.provider is not None
        name = plan.provider["name"]
        for attempt in range(NAME_ATTEMPTS):
            body = {
                "name": name,
                "mode": "forward_single",
                "external_host": plan.external_host,
                "authorization_flow": plan.flows["authorization"],
                "invalidation_flow": plan.flows["invalidation"],
            }
            try:
                return await self.client.create_proxy_provider(body)
            except AuthentikError as exc:
                if exc.status == 400 and exc.field_has("name", "exists") and attempt < NAME_ATTEMPTS - 1:
                    name = provider_name(plan.domain, attempt + 1)
                    continue
                raise
        raise AuthentikError(_("No free provider name found"))  # pragma: no cover

    async def _create_application(self, plan: AkPlan, provider_pk: int) -> dict[str, Any]:
        assert plan.domain
        for attempt in range(NAME_ATTEMPTS):
            body = {
                "name": plan.app_name,
                "slug": app_slug(plan.domain, attempt),
                "provider": provider_pk,
                "meta_launch_url": plan.external_host,
                "meta_description": "Created by VaultX",
                "policy_engine_mode": "any",
            }
            try:
                return await self.client.create_application(body)
            except AuthentikError as exc:
                if exc.status == 400 and exc.field_has("slug", "exists") and attempt < NAME_ATTEMPTS - 1:
                    continue
                raise
        raise AuthentikError(_("No free application slug found"))  # pragma: no cover

    # ------------------------------------------------------------ terugdraaien / opruimen

    async def undo(self, state: AkState) -> list[str]:
        """Haalt weg wat VaultX aanmaakte of toewees. Geeft de fouten terug (leeg = gelukt).

        Volgorde: eerst van de outpost, dan de applicatie (bindingen gaan mee), dan de provider
        (een verwijderde provider verdwijnt ook van de outpost). Wat al weg is, telt als gelukt.
        """
        errors: list[str] = []
        if state.outpost_assigned and not state.provider_created and state.provider_pk is not None:
            try:
                current = await self.client.outpost(state.outpost_pk)
                providers = list(current.get("providers") or [])
                if state.provider_pk in providers:
                    providers.remove(state.provider_pk)
                    await self.client.set_outpost_providers(state.outpost_pk, providers)
                state.outpost_assigned = False
            except AuthentikError as exc:
                if exc.status != 404:
                    errors.append(exc.message)
        if state.application_created and state.application_slug:
            try:
                await self.client.delete_application(state.application_slug)
                state.application_created = False
            except AuthentikError as exc:
                if exc.status != 404:
                    errors.append(exc.message)
                else:
                    state.application_created = False
        if state.provider_created and state.provider_pk is not None:
            try:
                await self.client.delete_proxy_provider(state.provider_pk)
                state.provider_created = False
                state.outpost_assigned = False
            except AuthentikError as exc:
                if exc.status != 404:
                    errors.append(exc.message)
                else:
                    state.provider_created = False
        return errors


# ---------------------------------------------------------------- toegang wijzigen (backlog 247)


ACCESS_RIGHTS = N_(
    "The VaultX API token may not read or remove the application's group bindings. Also give the "
    "VaultX role in Authentik 'authentik_policies.view_policybinding' and "
    "'authentik_policies.delete_policybinding' (the blueprint "
    "deploy/authentik/vaultx-rechten.yaml has them)."
)


@dataclass(slots=True)
class AccessPlan:
    """De toegang van een beschermde host wijzigen: welke groepsbindingen VaultX toevoegt en weghaalt."""

    access: str
    previous: str
    app_name: str = ""
    app_pk: str = ""
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    # Groepen voor de nieuwe toegang (pk, name); wat VaultX moet binden en welke eigen bindingen weg moeten.
    groups: list[dict[str, Any]] = field(default_factory=list)
    add: list[dict[str, Any]] = field(default_factory=list)
    remove: list[dict[str, Any]] = field(default_factory=list)
    # Groepen die al een binding hebben die VaultX niet maakte (blijven van wie ze zijn).
    foreign: list[str] = field(default_factory=list)
    next_order: int = 0

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    @property
    def changes(self) -> bool:
        return bool(self.add or self.remove)

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))

    def info(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "info", message))


@dataclass(slots=True)
class AccessResult:
    status: str  # applied | unchanged | rolled_back | rollback_failed
    message: str
    groups: list[str] = field(default_factory=list)


def _binding_label(b: dict[str, Any], names: dict[str, str]) -> str:
    if b.get("group"):
        return _("group '{value}'", value=names.get(str(b["group"]), b["group"]))
    if b.get("user") is not None:
        user = b.get("user_obj") or {}
        return _("user '{value}'", value=user.get("username") or b["user"])
    policy = b.get("policy_obj") or {}
    return f"policy '{policy.get('name') or b.get('policy') or '?'}'"


class AccessChanger:
    """Backlog 247: de toegang van een host die VaultX met Authentik beschermde, wijzigen zonder de
    bescherming weg te halen. VaultX raakt enkel de groepsbindingen aan die het zelf op zijn eigen
    applicatie zette (``AkState.groups``). Eerst de nieuwe bindingen, dan pas de oude weg: zo staat de
    applicatie nooit even zonder binding (dan mag iedereen met een Authentik-account erin). Daarna leest
    VaultX de bindingen na; klopt het niet of faalt een stap, dan gaat alles terug zoals het was."""

    def __init__(self, client: AuthentikClient) -> None:
        self.client = client

    async def plan(
        self,
        state: AkState,
        access: str,
        *,
        org_slug: str,
        team_slugs: set[str],
        group_prefix: str,
    ) -> AccessPlan:
        plan = AccessPlan(access=access, previous=state.access)
        if not ACCESS_RE.fullmatch(access):
            plan.block("ak_access_invalid", _("Invalid choice for the access."))
            return plan
        if not state.application_created or not state.application_slug:
            name = state.application_name or state.application_slug
            where = _("application '{name}'", name=name) if name else _("the provider's application")
            plan.block(
                "ak_access_not_owned",
                _(
                    (
                        "VaultX didn't create {where} itself (it reused what was already in Authentik). "
                        "You change its access in Authentik: Applications > the application > Policy / "
                        "Group / User Bindings."
                    ),
                    where=where,
                ),
            )
            return plan
        try:
            app = await self.client.application(state.application_slug)
        except AuthentikError as exc:
            if exc.status == 404:
                plan.block(
                    "ak_app_missing",
                    _(
                        (
                            "The Authentik application '{application_slug}' no longer exists. Remove the "
                            "protection and set it again."
                        ),
                        application_slug=state.application_slug,
                    ),
                )
                return plan
            raise
        plan.app_pk = str(app["pk"])
        plan.app_name = str(app.get("name") or state.application_slug)

        if access != "all":
            if access.startswith("team:") and access.split(":", 1)[1] not in team_slugs:
                plan.block("ak_team_unknown", _("That team doesn't exist in this organization."))
                return plan
            found = await self.client.groups(f"{group_prefix}{org_slug}")
            plan.groups = access_groups(found, group_prefix, org_slug, access)
            if not plan.groups:
                expected = (
                    f"{group_prefix}{org_slug}"
                    if access == "organization"
                    else f"{group_prefix}{org_slug}/{access.split(':', 1)[1]}"
                )
                plan.block(
                    "ak_no_group",
                    _(
                        (
                            "No Authentik group found for {value} (expected: '{expected}'). Create that "
                            "group with 'Create group' on the page of the team or the organization (or in "
                            "Authentik), or choose 'all Authentik users'."
                        ),
                        value=access_label(access, org_slug),
                        expected=expected,
                    ),
                )
                return plan

        try:
            bindings = await self.client.bindings_for(plan.app_pk)
        except AuthentikError as exc:
            if exc.status == 403:
                plan.block("ak_access_rights", _(ACCESS_RIGHTS))
                return plan
            raise
        names = {str(g["pk"]): str(g["name"]) for g in await self.client.all_groups() if g.get("pk")}
        own_names = set(state.groups)
        wanted = {str(g["pk"]) for g in plan.groups}
        bound: set[str] = set()
        others: list[str] = []
        for b in bindings:
            group = str(b.get("group") or "")
            if group and names.get(group) in own_names:
                bound.add(group)
                if group not in wanted:
                    plan.remove.append(
                        {"pk": str(b["pk"]), "group": group, "name": names[group], "order": b.get("order", 0)}
                    )
            else:
                if group in wanted:
                    bound.add(group)
                    plan.foreign.append(names.get(group, group))
                others.append(_binding_label(b, names))
        plan.add = [g for g in plan.groups if str(g["pk"]) not in bound]
        plan.next_order = max((int(b.get("order") or 0) for b in bindings), default=-1) + 1

        label = access_label(access, org_slug)
        if others:
            plan.info(
                "ak_other_bindings",
                _(
                    "The application also has bindings VaultX didn't make ({value}); those stay.",
                    value=", ".join(others),
                ),
            )
        if access == "all":
            if others:
                plan.warn(
                    "ak_access_all_restricted",
                    _(
                        "Other bindings remain: then not everyone may get in, only whoever meets one "
                        "of those bindings."
                    ),
                )
            else:
                plan.warn(
                    "ak_access_all",
                    _(
                        "Everyone with an Authentik account gets in after signing in. Choose an "
                        "organization or team to limit the access."
                    ),
                )
        if not plan.changes:
            if access == state.access:
                plan.info("ak_access_same", _("The access is already set to {label}.", label=label))
            else:
                plan.info(
                    "ak_access_nothing", _("The bindings in Authentik already match {label}.", label=label)
                )
            return plan
        if access == state.access:
            plan.info(
                "ak_access_repair",
                _("The bindings in Authentik no longer match {label}; VaultX restores them.", label=label),
            )
        for g in plan.add:
            plan.steps.append(
                _(
                    "Authentik: give group '{name}' access to '{app_name}'.",
                    name=g["name"],
                    app_name=plan.app_name,
                )
            )
        for b in plan.remove:
            plan.steps.append(_("Authentik: remove the binding of group '{name}'.", name=b["name"]))
        plan.steps.append(
            _("Access: from {value} to {label}.", value=access_label(state.access, org_slug), label=label)
        )
        return plan

    async def apply(self, plan: AccessPlan) -> AccessResult:
        """Nieuwe bindingen eerst, oude daarna, dan nalezen. Bij een fout: alles terug."""
        created: list[tuple[str, str]] = []  # (pk van de binding, naam van de groep)
        removed: list[dict[str, Any]] = []
        try:
            for i, g in enumerate(plan.add):
                b = await self.client.create_binding(plan.app_pk, str(g["pk"]), plan.next_order + i)
                created.append((str(b["pk"]), str(g["name"])))
            for b in plan.remove:
                try:
                    await self.client.delete_binding(b["pk"])
                except AuthentikError as exc:
                    if exc.status != 404:  # al weg = goed
                        raise
                removed.append(b)
            problem = await self._verify(plan)
            if problem is None:
                kept = [g["name"] for g in plan.groups if g["name"] not in plan.foreign]
                return AccessResult("applied", _("Access changed."), kept)
            reason = problem
        except AuthentikError as exc:
            reason = _(ACCESS_RIGHTS) if exc.status == 403 else f"Authentik: {exc.message}"
        errors, left = await self._undo(plan, created, removed)
        if errors:
            # `groups` = de nieuwe bindingen die bleven staan: VaultX blijft ze als de zijne zien, zodat
            # nalezen (dezelfde toegang nog eens kiezen) ze later weghaalt.
            return AccessResult(
                "rollback_failed",
                _(
                    (
                        "{reason} Restoring didn't fully succeed ({value}): check the bindings of "
                        "'{app_name}' in Authentik."
                    ),
                    reason=reason,
                    value="; ".join(errors),
                    app_name=plan.app_name,
                ),
                left,
            )
        return AccessResult("rolled_back", _("{reason} Everything is back as it was.", reason=reason))

    async def _verify(self, plan: AccessPlan) -> str | None:
        bindings = await self.client.bindings_for(plan.app_pk)
        groups = {str(b.get("group")) for b in bindings if b.get("group")}
        missing = [g["name"] for g in plan.groups if str(g["pk"]) not in groups]
        left = [b["name"] for b in plan.remove if b["group"] in groups]
        if missing or left:
            parts = []
            if missing:
                parts.append(_("no binding for {value}", value=", ".join(missing)))
            if left:
                parts.append(_("still a binding for {value}", value=", ".join(left)))
            return _("After the change it doesn't match in Authentik: {value}.", value=" en ".join(parts))
        return None

    async def _undo(
        self, plan: AccessPlan, created: list[tuple[str, str]], removed: list[dict[str, Any]]
    ) -> tuple[list[str], list[str]]:
        """De fouten, en de groepen waarvan de nieuwe binding niet weg kon."""
        errors: list[str] = []
        left: list[str] = []
        for b in removed:  # eerst de oude terug, dan pas de nieuwe weg: nooit even zonder binding
            try:
                await self.client.create_binding(plan.app_pk, b["group"], int(b.get("order") or 0))
            except AuthentikError as exc:
                errors.append(
                    _("restore binding for '{name}': {message}", name=b["name"], message=exc.message)
                )
        for pk, name in created:
            try:
                await self.client.delete_binding(pk)
            except AuthentikError as exc:
                if exc.status != 404:
                    errors.append(
                        _("remove new binding for '{name}': {message}", name=name, message=exc.message)
                    )
                    left.append(name)
        return errors, left
