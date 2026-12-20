"""Gebruikers aanmaken/bijwerken vanuit OIDC-claims en groepen synchroniseren."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import _
from app.models import Link, Membership, MembershipSource, User, UserIdentity, VaultAccount
from app.repositories import MembershipRepository, OrganizationRepository, TeamRepository, UserRepository
from app.services.audit import AuditService
from app.services.group_mapping import parse_groups
from app.services.principal import Actor
from app.services.sessions import SessionService

log = logging.getLogger(__name__)


@dataclass(slots=True)
class LoginResult:
    user: User
    created: bool


class UnknownIdentityError(Exception):
    """Een Authentik-identiteit zonder VaultX-account: eerst kiezen (koppelen of nieuw account)."""


def _groups_from_claims(claims: dict[str, Any]) -> list[str]:
    groups = claims.get("groups") or []
    if isinstance(groups, str):
        groups = [groups]
    return sorted({str(g) for g in groups if g})


def effective_admin(user: User, settings: Settings) -> bool:
    """Instantiebeheerder via een Authentik-beheerdersgroep (laatst ontvangen groepen) of omdat
    een beheerder het in VaultX toekende. Zo verliest een gewoon account zijn rechten niet en
    haalt een Authentik-login de in VaultX toegekende rechten niet weg."""
    via_group = user.oidc_issuer is not None and any(
        g in settings.oidc_admin_groups for g in (user.idp_groups or [])
    )
    return bool(user.admin_granted) or via_group


class IdentityService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.users = UserRepository(db)
        self.orgs = OrganizationRepository(db)
        self.teams = TeamRepository(db)
        self.memberships = MembershipRepository(db)
        self.audit = AuditService(db)

    async def may_create(self) -> bool:
        """Mag een onbekende identiteit meteen een account krijgen? Enkel in een lege VaultX
        (de allereerste gebruiker), of met VAULTX_OIDC_NEW_ACCOUNTS én VAULTX_OIDC_AUTO_CREATE."""
        if self.settings.oidc_new_accounts and self.settings.oidc_auto_create:
            return True
        return not await self.db.scalar(select(func.count()).select_from(User))

    async def login_from_claims(
        self,
        claims: dict[str, Any],
        meta: RequestMeta,
        *,
        method: str = "oidc",
        allow_create: bool | None = None,
    ) -> LoginResult:
        """Upsert van de gebruiker + groepsynchronisatie. Commit niet.

        Een onbekende identiteit geeft UnknownIdentityError, tenzij ``allow_create`` (of, als dat
        None is, :meth:`may_create`). Een gekoppelde identiteit meldt aan op het account waar ze
        aan hangt, zonder iets aan dat account te veranderen."""
        issuer, subject = claims["iss"], str(claims["sub"])
        user = await self.users.by_primary_identity(issuer, subject)
        if user is None:
            link = await self.users.linked_identity(issuer, subject)
            if link is not None:
                return await self._login_linked(link, claims, meta, method)
        created = user is None
        if created and not (allow_create if allow_create is not None else await self.may_create()):
            raise UnknownIdentityError()
        if user is None:
            user = self.users.add(
                User(oidc_issuer=issuer, oidc_subject=subject, idp_groups=[], admin_granted=False)
            )

        if not created and not user.is_active:
            await self.audit.record(
                "auth.login",
                Actor.for_user(user, meta),
                outcome="denied",
                target_type="user",
                target_id=user.id,
                details={"reason": _("account deactivated in VaultX")},
            )
            await self.db.commit()
            raise PermissionDeniedError(_("This account is deactivated in VaultX"))

        groups = _groups_from_claims(claims)
        user.email = claims.get("email") or user.email
        user.email_verified = bool(claims.get("email_verified", False))
        user.username = claims.get("preferred_username") or user.username
        user.display_name = claims.get("name") or user.display_name
        was_admin = user.is_admin
        user.idp_groups = groups
        user.is_admin = effective_admin(user, self.settings)
        user.last_login_at = datetime.now(UTC)
        await self.db.flush()

        actor = Actor.for_user(user, meta)
        if created:
            await self.audit.record(
                "user.provisioned",
                Actor(type="idp", label=issuer, meta=meta),
                target_type="user",
                target_id=user.id,
                details={"subject": subject, "email": user.email, "is_admin": user.is_admin},
            )
        elif was_admin != user.is_admin:
            await self.audit.record(
                "user.admin_changed",
                Actor(type="idp", label=issuer, meta=meta),
                target_type="user",
                target_id=user.id,
                details={"is_admin": user.is_admin, "source": "idp_groups"},
            )

        if self.settings.oidc_group_sync:
            await self.sync_memberships(user, groups, meta)

        await self.audit.record(
            "auth.login",
            actor,
            target_type="user",
            target_id=user.id,
            details={"groups": groups, "is_admin": user.is_admin}
            | ({"method": method} if method != "oidc" else {}),
        )
        return LoginResult(user=user, created=created)

    async def _login_linked(
        self, link: UserIdentity, claims: dict[str, Any], meta: RequestMeta, method: str
    ) -> LoginResult:
        user = await self.db.get(User, link.user_id)
        assert user is not None
        if not user.is_active:
            await self.audit.record(
                "auth.login",
                Actor.for_user(user, meta),
                outcome="denied",
                target_type="user",
                target_id=user.id,
                details={"reason": _("account deactivated in VaultX"), "identity": link.username},
            )
            await self.db.commit()
            raise PermissionDeniedError(_("This account is deactivated in VaultX"))
        link.username = claims.get("preferred_username") or link.username
        link.email = claims.get("email") or link.email
        link.last_login_at = user.last_login_at = datetime.now(UTC)
        await self.audit.record(
            "auth.login",
            Actor.for_user(user, meta),
            target_type="user",
            target_id=user.id,
            details={"via": _("linked identity"), "identity": link.username, "is_admin": user.is_admin}
            | ({"method": method} if method != "oidc" else {}),
        )
        return LoginResult(user=user, created=False)

    # --- Koppelen ----------------------------------------------------------------------------

    async def is_empty(self, user: User) -> bool:
        """Een account zonder kluis en zonder links: veilig op te ruimen na een koppeling."""
        if await self.db.get(VaultAccount, user.id) is not None:
            return False
        return not await self.db.scalar(select(func.count()).select_from(Link).where(Link.user_id == user.id))

    async def link(self, user: User, claims: dict[str, Any], meta: RequestMeta) -> UserIdentity | None:
        """Hang een (bewezen) Authentik-identiteit aan ``user``. Hoort ze bij een ander, leeg account
        (zonder kluis of links), dan verhuist ze; dat lege account wordt gedeactiveerd en blijft
        staan (nooit zelf verwijderen: dat beslist de beheerder). Commit niet.
        Geeft None als de identiteit al van ``user`` is."""
        issuer, subject = claims["iss"], str(claims["sub"])
        if user.oidc_issuer == issuer and user.oidc_subject == subject:
            return None
        actor = Actor.for_user(user, meta)
        removed: dict[str, Any] | None = None
        other = await self.users.by_primary_identity(issuer, subject)
        existing = await self.users.linked_identity(issuer, subject)
        if existing is not None:
            if existing.user_id == user.id:
                return None
            other = await self.db.get(User, existing.user_id)
        if other is not None:
            if other.id == user.id:
                return None
            if other.oidc_issuer != issuer or other.oidc_subject != subject or not await self.is_empty(other):
                raise InvalidOperationError(
                    _(
                        "This Authentik identity already belongs to another VaultX account with a "
                        "vault or links. Unlink it there first."
                    )
                )
            removed = {"id": str(other.id), "email": other.email, "username": other.username}
            other.oidc_issuer = other.oidc_subject = None
            other.is_active = False
            await SessionService(self.db, self.settings).revoke_for_user(other.id, "identity_moved")
            await self.db.flush()
        if existing is not None and existing.user_id != user.id:
            await self.db.delete(existing)
            await self.db.flush()
        ident = UserIdentity(
            user_id=user.id,
            issuer=issuer,
            subject=subject,
            username=claims.get("preferred_username"),
            email=claims.get("email"),
        )
        self.db.add(ident)
        await self.db.flush()
        await self.audit.record(
            "user.identity_linked",
            actor,
            target_type="user",
            target_id=user.id,
            details={"identity": ident.username, "email": ident.email}
            | ({"deactivated_empty_account": removed} if removed else {}),
        )
        return ident

    async def identities(self, user: User) -> list[UserIdentity]:
        return list(
            await self.db.scalars(
                select(UserIdentity).where(UserIdentity.user_id == user.id).order_by(UserIdentity.created_at)
            )
        )

    async def unlink(self, user: User, identity_id: UUID, meta: RequestMeta) -> None:
        ident = await self.db.get(UserIdentity, identity_id)
        if ident is None or ident.user_id != user.id:
            raise NotFoundError(_("Linked identity not found"))
        await self.db.delete(ident)
        await self.audit.record(
            "user.identity_unlinked",
            Actor.for_user(user, meta),
            target_type="user",
            target_id=user.id,
            details={"identity": ident.username, "email": ident.email},
        )
        await self.db.commit()

    async def sync_memberships(self, user: User, groups: list[str], meta: RequestMeta) -> None:
        desired = parse_groups(groups, self.settings.oidc_group_prefix)
        orgs = await self.orgs.by_slugs(set(desired.orgs) | {o for o, _unused in desired.teams})
        teams = await self.teams.by_org_slug_pairs({(orgs[o].id, t) for o, t in desired.teams if o in orgs})

        # Gewenste toestand: (org_id, team_id|None) -> rol
        want: dict[tuple[UUID, UUID | None], str] = {}
        unmatched: list[str] = []
        for slug, role in desired.orgs.items():
            if slug in orgs:
                want[(orgs[slug].id, None)] = role
            else:
                unmatched.append(slug)
        for (org_slug, team_slug), role in desired.teams.items():
            org = orgs.get(org_slug)
            team = teams.get((org.id, team_slug)) if org else None
            if team is None:
                unmatched.append(f"{org_slug}/{team_slug}")
                continue
            want[(org.id, team.id)] = role

        existing = await self.memberships.for_user(user.id)
        have = {(m.organization_id, m.team_id): m for m in existing}
        # Een handmatig teamlidmaatschap heeft het organisatielidmaatschap nodig:
        # dat laten we dan staan, ook als de groep verdwenen is.
        for (org_id, team_id), m in have.items():
            org_m = have.get((org_id, None))
            if (
                team_id is not None
                and m.source == MembershipSource.manual.value
                and (org_id, None) not in want
                and org_m is not None
                and org_m.source == MembershipSource.idp.value
            ):
                want[(org_id, None)] = org_m.role

        idp_actor = Actor(type="idp", label=self.settings.oidc_issuer, meta=meta)
        changes: dict[UUID, list[dict[str, Any]]] = {}

        for key, m in have.items():
            if m.source != MembershipSource.idp.value:
                continue  # handmatige lidmaatschappen blijven altijd ongemoeid
            if key not in want:
                await self.memberships.delete(m)
                changes.setdefault(key[0], []).append({"op": "removed", "team_id": key[1], "role": m.role})
            elif m.role != want[key]:
                changes.setdefault(key[0], []).append(
                    {"op": "role_changed", "team_id": key[1], "from": m.role, "to": want[key]}
                )
                m.role = want[key]

        for key, role in want.items():
            if key in have:
                continue
            self.memberships.add(
                Membership(
                    user_id=user.id,
                    organization_id=key[0],
                    team_id=key[1],
                    role=role,
                    source=MembershipSource.idp.value,
                )
            )
            changes.setdefault(key[0], []).append({"op": "added", "team_id": key[1], "role": role})

        await self.db.flush()
        for org_id, org_changes in changes.items():
            await self.audit.record(
                "membership.idp_sync",
                idp_actor,
                organization_id=org_id,
                target_type="user",
                target_id=user.id,
                details={"changes": org_changes},
            )
        if unmatched or desired.invalid:
            log.info("Unlinked groups for %s: %s %s", user.id, unmatched, desired.invalid)
            await self.audit.record(
                "user.idp_groups_unmatched",
                idp_actor,
                target_type="user",
                target_id=user.id,
                details={"unknown": sorted(unmatched), "invalid": desired.invalid},
            )
