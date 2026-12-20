"""Teams en organisaties van VaultX naar Authentik-groepen schrijven (F1).

VaultX las de groepen tot nu toe enkel (group_mapping.py): `vaultx:<org>` en `vaultx:<org>/<team>`
gaven bij het inloggen lidmaatschap. Nu kan VaultX die groepen ook aanmaken en vullen, zodat je
toegang tot een app geeft door iemand aan een team toe te voegen:

- **Groep aanmaken**: `vaultx:<org>`, of `vaultx:<org>/<team>` met de organisatiegroep als
  parent. Een app die aan de organisatie gebonden is, laat zo ook de teamleden binnen.
- **Leden doorvoeren**: eerst een voorbeeld (wie erbij komt, wie enkel in Authentik zit), daarna
  toevoegen. Iemand uit de groep halen gebeurt enkel als je dat aanvinkt: wie je in Authentik zelf
  in de groep zette en nooit in VaultX inlogde, staat niet in het VaultX-team.

Een VaultX-gebruiker hoort bij een Authentik-gebruiker via de OIDC-subject van zijn login. Die is
de `uid` (gehashte id, standaard), of naargelang de subject-modus van de provider de pk, de uuid of
de gebruikersnaam. Op e-mail koppelt VaultX nooit: die is niet uniek. Wie enkel met een
VaultX-wachtwoord inlogt, heeft geen Authentik-account en staat bij "niet gekoppeld".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, UpstreamError
from app.core.i18n import _
from app.models import Organization, Team, User
from app.repositories import MembershipRepository, OrganizationRepository, TeamRepository
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError, user_for_subject
from app.services.linked_identities import subjects_by_user
from app.services.principal import Principal

AuthentikFactory = Callable[[], AuthentikClient]


@dataclass(slots=True)
class Person:
    label: str
    user_id: str | None = None
    authentik_pk: int | None = None
    username: str | None = None
    reason: str | None = None


@dataclass(slots=True)
class GroupPlan:
    scope: str  # organization | team
    name: str
    exists: bool
    group_pk: str | None = None
    parent_name: str | None = None
    parent_pk: str | None = None
    add: list[Person] = field(default_factory=list)
    only_in_authentik: list[Person] = field(default_factory=list)
    in_sync: list[Person] = field(default_factory=list)
    unmapped: list[Person] = field(default_factory=list)
    error: str | None = None


def _label(u: User) -> str:
    return u.display_name or u.username or u.email or str(u.id)


class AuthentikGroupService:
    def __init__(
        self, db: AsyncSession, settings: Settings, authentik_factory: AuthentikFactory | None = None
    ):
        self.db = db
        self.settings = settings
        self.authentik_factory = authentik_factory or self._default_authentik
        self.audit = AuditService(db)

    def _default_authentik(self) -> AuthentikClient:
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
                f"authentik_group.{action}",
                p.actor,
                organization_id=org_id,
                target_type="team" if team else "organization",
                target_id=team.id if team else org_id,
            )
        return org, team

    def _names(self, org: Organization, team: Team | None) -> tuple[str, str | None]:
        prefix = self.settings.oidc_group_prefix
        org_group = f"{prefix}{org.slug}"
        if team is None:
            return org_group, None
        return f"{org_group}/{team.slug}", org_group

    @staticmethod
    def _match(users: list[dict[str, Any]], subject: str) -> dict[str, Any] | None:
        return user_for_subject(users, subject)

    async def plan(self, p: Principal, org_id: UUID, team_id: UUID | None) -> GroupPlan:
        org, team = await self._scope(p, org_id, team_id, "view")
        name, parent = self._names(org, team)
        members = await MembershipRepository(self.db).list_scope(org_id, team_id)
        people = [m.user for m in members if m.user.is_active]
        # Webcheck 13/12: ook een gekoppeld Authentik-account (eigen identiteit eerst).
        subjects = await subjects_by_user(self.db, people, self.settings.oidc_issuer)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        plan = GroupPlan("team" if team else "organization", name, False, parent_name=parent)
        if not self.settings.authentik_api_enabled:
            plan.error = _("The Authentik API is not set up (Integrations > Authentik API).")
            return plan
        try:
            async with self.authentik_factory() as client:
                group = await client.group_by_name(name)
                if parent:
                    parent_group = await client.group_by_name(parent)
                    plan.parent_pk = str(parent_group["pk"]) if parent_group else None
                users = await client.list_all("/core/users/")
                current: set[int] = set()
                if group is not None:
                    plan.exists = True
                    plan.group_pk = str(group["pk"])
                    full = await client.list_all("/core/groups/", {"name": name, "include_users": "true"})
                    me = next((g for g in full if g.get("name") == name), group)
                    current = {int(u) for u in me.get("users") or [] if str(u).isdigit()}
                    current |= {int(u["pk"]) for u in me.get("users_obj") or [] if isinstance(u, dict)}
        except AuthentikError as exc:
            plan.error = exc.message
            return plan
        by_pk = {int(u["pk"]): u for u in users if str(u.get("pk", "")).isdigit()}
        wanted: set[int] = set()
        for user in people:
            label = _label(user)
            if not subjects[user.id]:
                plan.unmapped.append(
                    Person(label, str(user.id), reason=_("doesn't log in through Authentik"))
                )
                continue
            ak = next((u for u in (self._match(users, s) for s in subjects[user.id]) if u is not None), None)
            if ak is None:
                plan.unmapped.append(Person(label, str(user.id), reason=_("no Authentik user found")))
                continue
            pk = int(ak["pk"])
            wanted.add(pk)
            person = Person(label, str(user.id), pk, ak.get("username"))
            (plan.in_sync if pk in current else plan.add).append(person)
        for pk in sorted(current - wanted):
            u = by_pk.get(pk, {})
            name_ = str(u.get("username") or pk)
            plan.only_in_authentik.append(Person(name_, None, pk, u.get("username")))
        return plan

    async def create(self, p: Principal, org_id: UUID, team_id: UUID | None) -> GroupPlan:
        plan = await self.plan(p, org_id, team_id)
        if plan.error:
            raise UpstreamError(f"Authentik: {plan.error}")
        if plan.exists:
            raise InvalidOperationError(_("The group {name} already exists in Authentik.", name=plan.name))
        try:
            async with self.authentik_factory() as client:
                parent_pk = plan.parent_pk
                if plan.parent_name and parent_pk is None:
                    parent = await client.create_group(plan.parent_name)
                    parent_pk = str(parent["pk"])
                await client.create_group(plan.name, parent_pk)
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        await self.audit.record(
            "authentik_group.create",
            p.actor,
            organization_id=org_id,
            target_type="team" if team_id else "organization",
            target_id=team_id or org_id,
            details={"group": plan.name, "parent": plan.parent_name},
        )
        await self.db.commit()
        return await self.plan(p, org_id, team_id)

    async def sync(
        self, p: Principal, org_id: UUID, team_id: UUID | None, *, remove: list[int] | None = None
    ) -> GroupPlan:
        plan = await self.plan(p, org_id, team_id)
        if plan.error:
            raise UpstreamError(f"Authentik: {plan.error}")
        if not plan.exists or plan.group_pk is None:
            raise InvalidOperationError(
                _("The group {name} doesn't exist in Authentik yet: create it first.", name=plan.name)
            )
        allowed_removals = {x.authentik_pk for x in plan.only_in_authentik}
        removals = [pk for pk in remove or [] if pk in allowed_removals]
        added: list[str] = []
        removed: list[str] = []
        try:
            async with self.authentik_factory() as client:
                for person in plan.add:
                    assert person.authentik_pk is not None
                    await client.add_user_to_group(plan.group_pk, person.authentik_pk)
                    added.append(person.username or person.label)
                for pk in removals:
                    await client.remove_user_from_group(plan.group_pk, pk)
                    removed.append(
                        next((x.label for x in plan.only_in_authentik if x.authentik_pk == pk), str(pk))
                    )
        except AuthentikError as exc:
            await self.audit.record(
                "authentik_group.sync",
                p.actor,
                outcome="failure",
                organization_id=org_id,
                target_type="team" if team_id else "organization",
                target_id=team_id or org_id,
                details={"group": plan.name, "added": added, "removed": removed, "error": exc.message},
            )
            await self.db.commit()
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        await self.audit.record(
            "authentik_group.sync",
            p.actor,
            organization_id=org_id,
            target_type="team" if team_id else "organization",
            target_id=team_id or org_id,
            details={"group": plan.name, "added": added, "removed": removed},
        )
        await self.db.commit()
        return await self.plan(p, org_id, team_id)
