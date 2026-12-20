"""Backlog 261: iemand uitnodigen via Authentik (plugin uitnodigen).

Een beheerder van een organisatie maakt bij een team (of bij de organisatie) een uitnodiging: VaultX
vraagt Authentik een uitnodiging (``POST /stages/invitation/invitations/``) voor de flow
``vaultx-uitnodiging``, één keer te gebruiken en met een vervaldatum. Wie de link opent, maakt zelf een
Authentik-account (gebruikersnaam, naam, e-mail, wachtwoord) en zit meteen in de groep van het team
(``vaultx:<org>/<team>``, of ``vaultx:<org>``): bij de eerste aanmelding in VaultX volgt het lidmaatschap
daaruit, zoals altijd.

De flow zelf (formulier, account aanmaken, de groepen van de uitnodiging, aanmelden) staat in een
blueprint die een beheerder één keer in Authentik importeert (:func:`blueprint`, ook als bestand in
``deploy/authentik/vaultx-uitnodiging.yaml``). De groepen zet een expressiebeleid: zo'n beleid is code in
Authentik, en dat recht hoort niet bij het token van VaultX. Het token heeft enkel de rol *VaultX
uitnodigen* nodig: uitnodigingen lezen, maken en intrekken.

De link (het token van de uitnodiging) staat enkel in het antwoord van :meth:`create`: nooit in de
database, de auditlog, een log of een melding. De lijst met open uitnodigingen geeft dan ook nooit de pk
(= het token), enkel de naam; intrekken gaat op naam.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from string import Template
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, UpstreamError
from app.core.i18n import N_, _
from app.models import Organization, Team
from app.repositories import OrganizationRepository, TeamRepository
from app.services import ntfy
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.principal import Principal

FLOW_SLUG = "vaultx-uitnodiging"
GROUPS_KEY = "vaultx_groups"
DAYS = (1, 3, 7, 14, 30)
NAME_RE = re.compile(r"^vaultx-[a-z0-9-]{1,80}$")
ACTION_CREATE = "authentik_invite.create"
ACTION_REVOKE = "authentik_invite.revoke"
ACTION_VIEW = "authentik_invite.view"
VIEW_RIGHT = "authentik_stages_invitation.view_invitation"
ADD_RIGHT = "authentik_stages_invitation.add_invitation"
DELETE_RIGHT = "authentik_stages_invitation.delete_invitation"
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")
NO_FLOW = N_(
    "The VaultX enrollment flow ({slug}) isn't in Authentik yet. Download the blueprint on this "
    "card and import it once as an administrator in Authentik (Blueprints > Import)."
)
NO_RIGHTS = N_(
    "The Authentik token may not {what} invitations. Add the role 'VaultX uitnodigen' (from "
    "deploy/authentik/vaultx-rechten.yaml) to the group vaultx-serviceaccount, or use an "
    "administrator's token. Needed: {VIEW_RIGHT}, {ADD_RIGHT} and {DELETE_RIGHT}."
)


def _no_rights(what: str) -> str:
    """NO_RIGHTS in the request's language, with the verb (read, create, revoke) translated too."""
    return _(NO_RIGHTS, what=_(what), VIEW_RIGHT=VIEW_RIGHT, ADD_RIGHT=ADD_RIGHT, DELETE_RIGHT=DELETE_RIGHT)


NO_GROUP = N_(
    "The group {group} doesn't exist in Authentik yet: create it first with the card 'Group in "
    "Authentik' on this page. Whoever signs up ends up in that group."
)

# ------------------------------------------------------------------------------------------ blueprint

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "flow_name": "VaultX invitation",
        "title": "Create your account",
        "username": "Username",
        "name": "Name",
        "email": "Email",
        "password": "Password",
        "password_repeat": "Password (repeat)",
    },
    "nl": {
        "flow_name": "VaultX-uitnodiging",
        "title": "Maak je account",
        "username": "Gebruikersnaam",
        "name": "Naam",
        "email": "E-mail",
        "password": "Wachtwoord",
        "password_repeat": "Wachtwoord (nog eens)",
    },
}

_BLUEPRINT = Template(
    """\
# VaultX: sign up with an invitation (backlog 261, plugin uitnodigen). Explanation:
# docs/teams-authentik.md, "Invite someone". Made with: python -m app.cli authentik-invite-blueprint
#
# Import as an administrator in Authentik: open /if/admin/#/blueprints/instances > Import > File upload
# > this file (VaultX also offers it on the Invite card, with the texts in your language).
#
# What this creates: the flow "$slug" (enrollment, only without being signed in) with
# 1. the invitation stage (without a valid invitation the flow stops),
# 2. a form: username, name, email and the password twice (no rules for the
#    strength of the password),
# 3. creating the account, with an expression policy that puts the new user in the groups of the
#    invitation ("$groups_key" in the fixed data, only groups that already exist),
# 4. signing in.
# VaultX creates the invitations themselves (role "VaultX uitnodigen" in vaultx-rechten.yaml): that role
# can't create a flow, stage or policy. This file creates them once, with your administrator account.
#
# Importing again restores the flow and the stages as described here. Tested with Authentik 2026.8.
version: 1
metadata:
  name: VaultX - uitnodigen
  labels:
    blueprints.goauthentik.io/instantiate: "false"
entries:
  - model: authentik_flows.flow
    id: flow
    identifiers:
      slug: $slug
    attrs:
      name: $flow_name
      title: $title
      designation: enrollment
      authentication: require_unauthenticated
$prompts
  - model: authentik_stages_invitation.invitationstage
    id: invitation
    identifiers:
      name: $slug-controle
    attrs:
      continue_flow_without_invitation: false

  - model: authentik_stages_prompt.promptstage
    id: prompt
    identifiers:
      name: $slug-gegevens
    attrs:
      fields:
$prompt_refs
      validation_policies: []

  - model: authentik_stages_user_write.userwritestage
    id: write
    identifiers:
      name: $slug-account
    attrs:
      user_creation_mode: always_create
      create_users_as_inactive: false
      user_type: internal
      user_path_template: users

  - model: authentik_stages_user_login.userloginstage
    id: login
    identifiers:
      name: $slug-aanmelden

  - model: authentik_policies_expression.expressionpolicy
    id: groups
    identifiers:
      name: $slug-groepen
    attrs:
      expression: |
        # VaultX (backlog 261): put the new user in the groups of the invitation. The invitation
        # stage put the invitation in the context; the stage that creates the account adds the
        # groups in "groups". Only groups that already exist.
        from authentik.core.models import Group

        invitation = request.context.get("invitation")
        names = invitation.fixed_data.get("$groups_key", []) if invitation else []
        if names:
            groups = list(Group.objects.filter(name__in=[str(n) for n in names]))
            request.context["flow_plan"].context["groups"] = groups
        return True

  - model: authentik_flows.flowstagebinding
    identifiers:
      target: !KeyOf flow
      stage: !KeyOf invitation
      order: 10
    attrs:
      evaluate_on_plan: true
      re_evaluate_policies: false

  - model: authentik_flows.flowstagebinding
    identifiers:
      target: !KeyOf flow
      stage: !KeyOf prompt
      order: 20
    attrs:
      evaluate_on_plan: true
      re_evaluate_policies: false

  # The policy belongs on this binding and only runs when the stage is due: by then the
  # invitation is already in the context.
  - model: authentik_flows.flowstagebinding
    id: write-binding
    identifiers:
      target: !KeyOf flow
      stage: !KeyOf write
      order: 30
    attrs:
      evaluate_on_plan: false
      re_evaluate_policies: true

  - model: authentik_flows.flowstagebinding
    identifiers:
      target: !KeyOf flow
      stage: !KeyOf login
      order: 100
    attrs:
      evaluate_on_plan: true
      re_evaluate_policies: false

  - model: authentik_policies.policybinding
    identifiers:
      policy: !KeyOf groups
      target: !KeyOf write-binding
      order: 0
    attrs:
      enabled: true
      timeout: 30
"""
)

# (veld, type van Authentik) in de volgorde van het formulier.
_FIELDS = (
    ("username", "username"),
    ("name", "text"),
    ("email", "email"),
    ("password", "password"),
    ("password_repeat", "password"),
)


def blueprint(lang: str = "en") -> str:
    """De blueprint met de inschrijvingsflow, met de teksten van het formulier in ``lang`` (en of nl)."""
    labels = LABELS.get(lang, LABELS["en"])
    prompts = []
    for order, (key, kind) in enumerate(_FIELDS):
        ident = key.replace("_", "-")
        prompts.append(
            f"""
  - model: authentik_stages_prompt.prompt
    id: prompt-{ident}
    identifiers:
      name: {FLOW_SLUG}-{ident}
    attrs:
      field_key: {key}
      label: {labels[key]}
      type: {kind}
      required: true
      placeholder: {labels[key]}
      placeholder_expression: false
      order: {order}
"""
        )
    refs = "\n".join(f"        - !KeyOf prompt-{key.replace('_', '-')}" for key, _unused in _FIELDS)
    return _BLUEPRINT.substitute(
        slug=FLOW_SLUG,
        groups_key=GROUPS_KEY,
        flow_name=labels["flow_name"],
        title=labels["title"],
        prompts="".join(prompts),
        prompt_refs=refs,
    )


# ------------------------------------------------------------------------------------------ service


def _expired(expires: str | None, now: datetime) -> bool:
    if not expires:
        return False
    try:
        when = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    except ValueError:
        return False
    return when <= now


class AuthentikInviteService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        authentik_factory: Callable[[], AuthentikClient] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.authentik_factory = authentik_factory or self._default
        self.audit = AuditService(db)

    def _default(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    async def _scope(
        self, p: Principal, org_id: UUID, team_id: UUID | None, action: str
    ) -> tuple[Organization, Team | None]:
        org = await OrganizationRepository(self.db).get(org_id)
        if org is None or not p.can_view_org(org_id):
            raise NotFoundError(_("Organization not found"))
        team = None
        if team_id is not None:
            team = await TeamRepository(self.db).in_org(org_id, team_id)
            if team is None:
                raise NotFoundError(_("Team not found"))
        if not p.can_manage_org(org_id):
            raise await self.audit.deny(
                action,
                p.actor,
                organization_id=org_id,
                target_type="team" if team else "organization",
                target_id=team.id if team else org_id,
            )
        return org, team

    def group_name(self, org: Organization, team: Team | None) -> str:
        """De Authentik-groep waaruit VaultX bij het aanmelden het lidmaatschap haalt."""
        org_group = f"{self.settings.oidc_group_prefix}{org.slug}"
        return f"{org_group}/{team.slug}" if team else org_group

    def link(self, invite_pk: str) -> str:
        """Het publieke adres van Authentik (zonder OIDC-issuer: het adres van de API)."""
        base = self.settings.authentik_public_base
        if not urlsplit(base).netloc:
            base = self.settings.authentik_base_url
        return f"{base.rstrip('/')}/if/flow/{FLOW_SLUG}/?itoken={invite_pk}"

    @staticmethod
    def _rights(exc: AuthentikError, what: str) -> Exception:
        if exc.status == 403:
            return InvalidOperationError(_no_rights(what))
        return UpstreamError(f"Authentik: {exc.message}")

    async def status(self, p: Principal, org_id: UUID, team_id: UUID | None) -> dict[str, Any]:
        """Staat de flow in Authentik, bestaat de groep, en welke uitnodigingen zijn er nog open?"""
        org, team = await self._scope(p, org_id, team_id, ACTION_VIEW)
        group = self.group_name(org, team)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        out: dict[str, Any] = {
            "authentik": False,
            "flow": False,
            "flow_slug": FLOW_SLUG,
            "group": group,
            "group_exists": False,
            "invites": [],
            "days": list(DAYS),
            "error": None,
        }
        if not self.settings.authentik_api_enabled:
            return out | {"error": _(NOT_SET)}
        now = datetime.now(UTC)
        try:
            async with self.authentik_factory() as client:
                out["authentik"] = True
                if not await client.flow_pk(FLOW_SLUG):
                    return out | {"error": _(NO_FLOW, slug=FLOW_SLUG)}
                out["flow"] = True
                out["group_exists"] = await client.group_by_name(group) is not None
                try:
                    found = await client.invitations(FLOW_SLUG)
                except AuthentikError as exc:
                    if exc.status == 403:
                        return out | {"error": _no_rights(N_("read"))}
                    raise
        except AuthentikError as exc:
            return out | {"error": exc.message}
        invites = []
        for inv in found:
            data = inv.get("fixed_data") or {}
            groups = data.get(GROUPS_KEY) or []
            if group not in groups:
                continue
            invites.append(
                {
                    # Nooit de pk: dat is het token van de link.
                    "name": str(inv.get("name") or ""),
                    "email": str(data.get("email") or ""),
                    "person": str(data.get("name") or ""),
                    "expires": inv.get("expires"),
                    "expired": _expired(inv.get("expires"), now),
                    "created_by": str((inv.get("created_by") or {}).get("username") or ""),
                }
            )
        out["invites"] = sorted(invites, key=lambda i: str(i["expires"] or ""))
        return out

    async def create(
        self,
        p: Principal,
        org_id: UUID,
        team_id: UUID | None,
        *,
        days: int,
        email: str = "",
        name: str = "",
    ) -> dict[str, Any]:
        """Een uitnodiging voor de groep van het team. De link staat enkel in dit antwoord."""
        org, team = await self._scope(p, org_id, team_id, ACTION_CREATE)
        if days not in DAYS:
            raise InvalidOperationError(_("Valid: {value} days", value=", ".join(map(str, DAYS))))
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_(NOT_SET))
        group = self.group_name(org, team)
        await self.db.commit()
        expires = datetime.now(UTC).replace(microsecond=0) + timedelta(days=days)
        # Slugs zijn al [a-z0-9-]; inkorten vóór het willekeurige stuk, zodat elke naam uniek blijft.
        scope = f"{org.slug}-{team.slug if team else 'org'}"[:73]
        invite_name = f"vaultx-{scope}-{secrets.token_hex(3)}"
        fixed: dict[str, Any] = {GROUPS_KEY: [group]}
        if email:
            fixed["email"] = email
        if name:
            fixed["name"] = name
        try:
            async with self.authentik_factory() as client:
                flow = await client.flow_pk(FLOW_SLUG)
                if not flow:
                    raise InvalidOperationError(_(NO_FLOW, slug=FLOW_SLUG))
                if await client.group_by_name(group) is None:
                    raise InvalidOperationError(_(NO_GROUP, group=group))
                try:
                    made = await client.create_invitation(
                        {
                            "name": invite_name,
                            "expires": expires.isoformat(),
                            "fixed_data": fixed,
                            "single_use": True,
                            "flow": flow,
                        }
                    )
                except AuthentikError as exc:
                    raise self._rights(exc, N_("create")) from exc
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        token = str(made.get("pk") or "")
        if not token:
            raise UpstreamError(_("Authentik returned no invitation"))
        await self.audit.record(
            ACTION_CREATE,
            p.actor,
            organization_id=org_id,
            target_type="team" if team else "organization",
            target_id=team.id if team else org_id,
            details={
                "uitnodiging": invite_name,
                "groep": group,
                "dagen": days,
                **({"email": email} if email else {}),
            },
        )
        await self.db.commit()
        ntfy.later(
            self.settings,
            "authentik-uitnodiging",
            _("Invitation created"),
            _(
                "An administrator created an invitation for Authentik in VaultX: with it someone "
                "creates their own account in a team. Not intended? Revoke it on the team's page and "
                "check in the audit log who created it."
            ),
            priority=ntfy.WAARSCHUWING,
            tags=("envelope",),
            click=f"/audit?action={ACTION_CREATE}",
        )
        return {
            "name": invite_name,
            "group": group,
            "expires": expires.isoformat(),
            "link": self.link(token),
        }

    async def revoke(self, p: Principal, org_id: UUID, team_id: UUID | None, invite_name: str) -> None:
        org, team = await self._scope(p, org_id, team_id, ACTION_REVOKE)
        if not NAME_RE.match(invite_name):
            raise NotFoundError(_("Invitation not found"))
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_(NOT_SET))
        group = self.group_name(org, team)
        await self.db.commit()
        try:
            async with self.authentik_factory() as client:
                try:
                    found = [
                        i
                        for i in await client.invitations(FLOW_SLUG)
                        if i.get("name") == invite_name
                        and group in ((i.get("fixed_data") or {}).get(GROUPS_KEY) or [])
                    ]
                    if not found:
                        raise NotFoundError(_("Invitation not found (already used, expired or revoked?)"))
                    for inv in found:
                        await client.delete_invitation(str(inv["pk"]))
                except AuthentikError as exc:
                    if exc.status == 404:
                        raise NotFoundError(_("Invitation not found")) from exc
                    raise self._rights(exc, N_("revoke")) from exc
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        await self.audit.record(
            ACTION_REVOKE,
            p.actor,
            organization_id=org_id,
            target_type="team" if team else "organization",
            target_id=team.id if team else org_id,
            details={"uitnodiging": invite_name, "groep": group},
        )
        await self.db.commit()
