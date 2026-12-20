"""MFA op de LDAP-outpost van Authentik (punt 3, 30/11).

De LDAP-provider die VaultX aanmaakt, heeft MFA-ondersteuning aan: wie in Authentik een
authenticator heeft, bindt met ``wachtwoord;123456`` (code) of keurt een push goed (Duo). Of dat
ook *verplicht* is, hangt af van de bindflow: de standaardflow van Authentik slaat MFA over voor
wie geen authenticator heeft. Deze module:

- leest uit Authentik hoe het nu zit (geen MFA, optioneel, verplicht; code en/of push);
- kan een eigen bindflow ``vaultx-ldap-mfa-<org>`` maken met identificatie, wachtwoord,
  authenticatorcontrole (TOTP, herstelcodes, Duo-push; zonder authenticator: geweigerd) en login,
  en die op de provider zetten. Serviceaccounts (het bind-account van VaultX) slaan de
  MFA-stap over: die kunnen geen code geven;
- zet de vorige flow terug en ruimt alles op.

WebAuthn kan niet over LDAP: een flow met enkel WebAuthn zou elke LDAP-login weigeren.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.core.errors import InvalidOperationError, UpstreamError
from app.core.i18n import _
from app.models import LdapSetup
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.ldap_outpost import LdapOutpostService
from app.services.principal import Principal

VALIDATE_COMPONENT = "ak-stage-authenticator-validate-form"
DEVICE_CLASSES = ["static", "totp", "duo"]
PASSWORD_BACKENDS = [
    "authentik.core.auth.InbuiltBackend",
    "authentik.core.auth.TokenBackend",
    "authentik.sources.ldap.auth.LDAPBackend",
]
SKIP_SERVICE_ACCOUNTS = "return request.user.type != 'service_account'"


def flow_slug(org_slug: str) -> str:
    return f"vaultx-ldap-mfa-{org_slug}"[:50]


@dataclass(slots=True)
class MfaStatus:
    flow_pk: str | None = None
    flow_slug: str | None = None
    mode: str = "none"  # none | optional | required
    device_classes: list[str] = field(default_factory=list)
    mfa_support: bool = False
    managed: bool = False
    # VaultX maakte een flow, maar de provider staat (met de hand in Authentik) op een andere:
    # enkel nog opruimen.
    leftover: bool = False
    messages: list[str] = field(default_factory=list)

    @property
    def code(self) -> bool:
        return bool({"totp", "static"} & set(self.device_classes))

    @property
    def push(self) -> bool:
        return "duo" in self.device_classes

    def as_dict(self) -> dict[str, Any]:
        return {
            "flow_pk": self.flow_pk,
            "flow_slug": self.flow_slug,
            "mode": self.mode,
            "device_classes": self.device_classes,
            "mfa_support": self.mfa_support,
            "code": self.code,
            "push": self.push,
            "managed": self.managed,
            "leftover": self.leftover,
            "messages": self.messages,
        }


async def read_status(client: AuthentikClient, setup: LdapSetup) -> MfaStatus:
    if setup.provider_pk is None:
        raise InvalidOperationError(_("The LDAP provider is missing; set up the outpost again."))
    provider = await client.ldap_provider(setup.provider_pk)
    st = MfaStatus(flow_pk=str(provider.get("authorization_flow") or "") or None)
    st.mfa_support = bool(provider.get("mfa_support"))
    st.managed = bool(setup.mfa_flow_pk) and st.flow_pk == setup.mfa_flow_pk
    st.leftover = bool(setup.mfa_flow_pk) and not st.managed
    if st.leftover:
        st.messages.append(
            _(
                "The provider is no longer on the VaultX flow (put back by hand?). Clean up that flow; "
                "the bind flow itself then stays as it is now."
            )
        )
    if setup.mfa_objects and st.managed:
        st.flow_slug = setup.mfa_objects.get("flow_slug")
    if st.flow_pk is None:
        st.messages.append(_("The provider has no bind flow."))
        return st
    for b in await client.flow_bindings(st.flow_pk):
        stage = b.get("stage_obj") or {}
        if stage.get("component") != VALIDATE_COMPONENT:
            continue
        cfg = await client.stage("authenticator/validate", str(stage.get("pk") or b.get("stage")))
        classes = [c for c in cfg.get("device_classes") or [] if isinstance(c, str)]
        st.device_classes = sorted(set(st.device_classes) | set(classes))
        action = cfg.get("not_configured_action") or "skip"
        mode = "optional" if action == "skip" else "required"
        if st.mode != "required":
            st.mode = mode
    if not st.mfa_support:
        st.messages.append(_("MFA support is off on the provider: codes after the password don't work."))
    if st.mode == "none":
        st.messages.append(_("The bind flow asks for no second factor: whoever knows the password can bind."))
    elif st.mode == "optional":
        st.messages.append(
            _(
                "Second factor only for whoever has an authenticator in Authentik; others bind with "
                "only the password."
            )
        )
    if st.mode != "none" and not (st.code or st.push):
        st.messages.append(
            _("The flow only knows WebAuthn: that can't work over LDAP, every LDAP login will fail.")
        )
    return st


class LdapMfaService:
    def __init__(self, outpost: LdapOutpostService) -> None:
        self.outpost = outpost
        self.db = outpost.db
        self.audit = outpost.audit

    async def status(self, p: Principal, org_id: UUID) -> dict[str, Any]:
        setup = await self.outpost._get(p, org_id, "mfa_view")
        try:
            async with self.outpost.authentik_factory() as client:
                st = await read_status(client, setup)
        except AuthentikError as exc:
            raise UpstreamError(exc.message) from exc
        return st.as_dict()

    def plan(self, org_slug: str) -> list[str]:
        slug = flow_slug(org_slug)
        return [
            _("Create flow '{slug}' (authentication) in Authentik.", slug=slug),
            _(
                "Stages: identification (username or email), password (app passwords too), "
                "authenticator validation (code from an app, recovery code or Duo push; without an "
                "authenticator: refused) and sign-in."
            ),
            _("Service accounts (like the VaultX bind account) skip the authenticator validation."),
            _("Put the LDAP provider on this flow; the previous flow is remembered to restore it."),
            _(
                "Note: whoever doesn't have an authenticator in Authentik yet can no longer log in "
                "through LDAP afterwards."
            ),
        ]

    async def enforce(self, p: Principal, org_id: UUID) -> dict[str, Any]:
        setup = await self.outpost._get(p, org_id, "mfa_enforce")
        if setup.mfa_flow_pk:
            raise InvalidOperationError(_("MFA is already required through the VaultX flow."))
        org = await self.outpost.orgs.get(org_id)
        slug = flow_slug(org.slug)
        made: dict[str, Any] = {"flow_slug": slug, "stages": [], "policy": None}
        try:
            async with self.outpost.authentik_factory() as client:
                if setup.provider_pk is None:
                    raise InvalidOperationError(_("The LDAP provider is missing; set up the outpost again."))
                previous = str(
                    (await client.ldap_provider(setup.provider_pk)).get("authorization_flow") or ""
                )
                try:
                    flow_pk = await self._build(client, slug, org.name, made)
                    await client.set_ldap_provider_flow(setup.provider_pk, flow_pk)
                except (AuthentikError, InvalidOperationError):
                    await self._cleanup(client, made)
                    raise
        except AuthentikError as exc:
            await self.audit.record(
                "ldap.mfa_enforce",
                p.actor,
                outcome="failure",
                organization_id=org_id,
                target_type="organization",
                target_id=org_id,
                details={"error": exc.message},
            )
            await self.db.commit()
            raise UpstreamError(
                _("Making MFA required failed; everything was rolled back. {message}", message=exc.message)
            ) from exc
        setup.mfa_flow_pk = flow_pk
        setup.mfa_previous_flow_pk = previous or None
        setup.mfa_objects = made
        await self.audit.record(
            "ldap.mfa_enforce",
            p.actor,
            organization_id=org_id,
            target_type="organization",
            target_id=org_id,
            details={"flow": slug, "device_classes": DEVICE_CLASSES},
        )
        await self.db.commit()
        return await self.status(p, org_id)

    async def _build(self, client: AuthentikClient, slug: str, org_name: str, made: dict[str, Any]) -> str:
        flow = await client.create_flow(
            {
                "name": f"VaultX LDAP with MFA ({org_name})",
                "slug": slug,
                "title": "LDAP login with second factor",
                "designation": "authentication",
            }
        )
        made["flow_pk"] = str(flow["pk"])

        async def stage(kind: str, body: dict[str, Any]) -> str:
            s = await client.create_stage(kind, {"name": f"{slug}-{body.pop('_suffix')}", **body})
            made["stages"].append({"kind": kind, "pk": str(s["pk"])})
            return str(s["pk"])

        ident = await stage(
            "identification", {"_suffix": "identificatie", "user_fields": ["username", "email"]}
        )
        pw = await stage("password", {"_suffix": "wachtwoord", "backends": PASSWORD_BACKENDS})
        mfa = await stage(
            "authenticator/validate",
            {
                "_suffix": "tweede-factor",
                "device_classes": DEVICE_CLASSES,
                "not_configured_action": "deny",
                "last_auth_threshold": "seconds=0",
            },
        )
        login = await stage("user_login", {"_suffix": "aanmelden"})
        for order, pk in ((10, ident), (20, pw), (100, login)):
            await client.create_flow_binding({"target": made["flow_pk"], "stage": pk, "order": order})
        b = await client.create_flow_binding(
            {
                "target": made["flow_pk"],
                "stage": mfa,
                "order": 30,
                "evaluate_on_plan": False,
                "re_evaluate_policies": True,
            }
        )
        policy = await client.create_expression_policy(
            {"name": f"{slug}-geen-serviceaccounts", "expression": SKIP_SERVICE_ACCOUNTS}
        )
        made["policy"] = str(policy["pk"])
        await client.create_policy_binding(
            {"policy": made["policy"], "target": str(b["pk"]), "order": 0, "enabled": True}
        )
        return made["flow_pk"]

    @staticmethod
    async def _cleanup(client: AuthentikClient, made: dict[str, Any]) -> list[str]:
        errors: list[str] = []

        async def attempt(call) -> None:
            try:
                await call()
            except AuthentikError as exc:
                if exc.status != 404:
                    errors.append(exc.message)

        if made.get("flow_pk"):
            await attempt(lambda: client.delete_flow(made["flow_slug"]))
        for s in reversed(made.get("stages") or []):
            await attempt(lambda s=s: client.delete_stage(s["kind"], s["pk"]))
        if made.get("policy"):
            await attempt(lambda: client.delete_expression_policy(made["policy"]))
        return errors

    async def relax(self, p: Principal, org_id: UUID) -> dict[str, Any]:
        """De vorige bindflow terugzetten en de flow van VaultX weghalen."""
        setup = await self.outpost._get(p, org_id, "mfa_relax")
        if not setup.mfa_flow_pk:
            raise InvalidOperationError(_("MFA is not required through VaultX."))
        try:
            async with self.outpost.authentik_factory() as client:
                current = None
                if setup.provider_pk is not None:
                    current = str(
                        (await client.ldap_provider(setup.provider_pk)).get("authorization_flow") or ""
                    )
                # Met de hand al op een andere flow gezet (runbook-ldap-login.md): die laten staan.
                if setup.provider_pk is not None and current == setup.mfa_flow_pk:
                    previous = setup.mfa_previous_flow_pk or await client.flow_pk(
                        self.outpost.settings.authentik_ldap_bind_flow
                    )
                    if not previous:
                        raise InvalidOperationError(
                            _("The previous bind flow is unknown; choose one in Authentik.")
                        )
                    await client.set_ldap_provider_flow(setup.provider_pk, previous)
                errors = await self._cleanup(client, setup.mfa_objects or {})
        except AuthentikError as exc:
            raise UpstreamError(exc.message) from exc
        setup.mfa_flow_pk = None
        setup.mfa_previous_flow_pk = None
        setup.mfa_objects = None
        if errors:
            setup.cleanup_error = "; ".join(errors)[:2000]
        await self.audit.record(
            "ldap.mfa_relax",
            p.actor,
            organization_id=org_id,
            target_type="organization",
            target_id=org_id,
            details={"errors": errors} if errors else {},
        )
        await self.db.commit()
        return await self.status(p, org_id)
