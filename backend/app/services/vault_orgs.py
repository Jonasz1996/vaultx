"""Gedeelde kluizen (idee 1): een VaultX-organisatie als Bitwarden-organisatie.

De server kent geen enkele sleutel. De beheerder maakt in de webkluis een organisatiesleutel (64
willekeurige bytes), versleutelt die met de eigen publieke sleutel en stuurt dat mee bij het
aanzetten. Een ander lid "bevestigen" = de organisatiesleutel versleutelen met diens publieke sleutel
(in de browser van een beheerder). Collectienamen en items zijn versleuteld met de
organisatiesleutel.

Wie ziet wat (dezelfde regels voor de Bitwarden-API en de webkluis):

- enkel leden van de VaultX-organisatie met een bevestigde sleutel;
- eigenaars en beheerders: alle collecties en alle items, mogen alles;
- leden: de collecties die hun team (Authentik-groep) of zijzelf kregen, met de ruimste rechten als
  er meer dan één toegang is (lezen of bewerken, wachtwoorden verbergen, beheren).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import _
from app.models import (
    Membership,
    Organization,
    Team,
    User,
    VaultAccount,
    VaultCipher,
    VaultCipherArchive,
    VaultCipherCollection,
    VaultCollection,
    VaultCollectionAccess,
    VaultOrg,
    VaultOrgKey,
)
from app.models.membership import OrgRole
from app.repositories import MembershipRepository
from app.services.audit import AuditService
from app.services.principal import Actor, Principal
from app.services.vault_push import PushType, publish

# Bitwarden OrganizationUserType en -Status.
BW_TYPE = {OrgRole.owner.value: 0, OrgRole.admin.value: 1, OrgRole.member.value: 2}
BW_CONFIRMED = 2
MANAGER_ROLES = (OrgRole.owner.value, OrgRole.admin.value)


@dataclass(slots=True)
class Perm:
    read_only: bool = True
    hide_passwords: bool = True
    manage: bool = False

    def widen(self, other: Perm) -> None:
        self.read_only = self.read_only and other.read_only
        self.hide_passwords = self.hide_passwords and other.hide_passwords
        self.manage = self.manage or other.manage


@dataclass(slots=True)
class OrgView:
    org: Organization
    role: str
    key: str
    membership_id: UUID

    @property
    def manager(self) -> bool:
        return self.role in MANAGER_ROLES


@dataclass(slots=True)
class Access:
    """Wat één gebruiker van alle gedeelde kluizen ziet."""

    orgs: dict[UUID, OrgView] = field(default_factory=dict)
    collections: dict[UUID, tuple[VaultCollection, Perm]] = field(default_factory=dict)

    def cipher_perm(self, cipher: VaultCipher, collection_ids: list[UUID]) -> Perm | None:
        view = self.orgs.get(cipher.organization_id) if cipher.organization_id else None
        if view is None:
            return None
        if view.manager:
            return Perm(read_only=False, hide_passwords=False, manage=True)
        perm: Perm | None = None
        for cid in collection_ids:
            got = self.collections.get(cid)
            if got is None:
                continue
            if perm is None:
                perm = Perm(got[1].read_only, got[1].hide_passwords, got[1].manage)
            else:
                perm.widen(got[1])
        return perm


async def access_for(db: AsyncSession, user_id: UUID) -> Access:
    # Plugin uit: geen enkele gedeelde kluis zichtbaar of bruikbaar (sync, delen, collecties);
    # de gegevens blijven staan.
    if not plugins.is_enabled("gedeelde-kluizen"):
        return Access()
    memberships = await MembershipRepository(db).for_user(user_id)
    org_roles = {m.organization_id: m for m in memberships if m.team_id is None}
    team_ids = {m.team_id for m in memberships if m.team_id is not None}
    out = Access()
    if not org_roles:
        return out
    keys = (
        await db.scalars(
            select(VaultOrgKey).where(
                VaultOrgKey.user_id == user_id, VaultOrgKey.organization_id.in_(org_roles.keys())
            )
        )
    ).all()
    for k in keys:
        m = org_roles[k.organization_id]
        out.orgs[k.organization_id] = OrgView(org=m.organization, role=m.role, key=k.key, membership_id=m.id)
    if not out.orgs:
        return out
    collections = (
        await db.scalars(select(VaultCollection).where(VaultCollection.organization_id.in_(out.orgs.keys())))
    ).all()
    rows = (
        await db.scalars(
            select(VaultCollectionAccess).where(
                VaultCollectionAccess.collection_id.in_([c.id for c in collections]),
                (VaultCollectionAccess.user_id == user_id)
                | VaultCollectionAccess.team_id.in_(list(team_ids)),
            )
        )
    ).all()
    granted: dict[UUID, Perm] = {}
    for r in rows:
        p = Perm(r.read_only, r.hide_passwords, r.manage)
        if r.collection_id in granted:
            granted[r.collection_id].widen(p)
        else:
            granted[r.collection_id] = p
    for c in collections:
        if out.orgs[c.organization_id].manager:
            out.collections[c.id] = (c, Perm(read_only=False, hide_passwords=False, manage=True))
        elif c.id in granted:
            out.collections[c.id] = (c, granted[c.id])
    return out


async def visible_cipher_ids(db: AsyncSession, user_id: UUID, ids: set[UUID]) -> set[UUID]:
    """Welke van deze items de gebruiker ziet en niet in de prullenbak liggen: eigen items en items
    van gedeelde kluizen. Voor wat de webkluis per item doorgeeft (vervaldata, gelekte wachtwoorden)."""
    if not ids:
        return set()
    own = await db.scalars(
        select(VaultCipher.id).where(
            VaultCipher.id.in_(ids), VaultCipher.user_id == user_id, VaultCipher.deleted_at.is_(None)
        )
    )
    allowed = set(own.all())
    rest = ids - allowed
    if rest:
        org_ciphers, _unused = await visible_org_ciphers(db, await access_for(db, user_id))
        allowed |= {c.id for c in org_ciphers if c.id in rest and c.deleted_at is None}
    return allowed


async def visible_org_ciphers(
    db: AsyncSession, access: Access
) -> tuple[list[VaultCipher], dict[UUID, list[UUID]]]:
    """Items van gedeelde kluizen die deze gebruiker ziet, met hun collecties."""
    if not access.orgs:
        return [], {}
    # Beheerders zien alles van hun organisatie; een lid enkel items in een collectie waar het bij
    # mag. Dat filter gebeurt in SQL, zodat een lid met één kleine collectie niet alle items van
    # een grote gedeelde kluis laat ophalen.
    managed = [oid for oid, v in access.orgs.items() if v.manager]
    visible = list(access.collections.keys())
    cond = VaultCipher.organization_id.in_(managed) if managed else None
    if visible:
        in_visible = VaultCipher.id.in_(
            select(VaultCipherCollection.cipher_id).where(VaultCipherCollection.collection_id.in_(visible))
        )
        cond = in_visible if cond is None else (cond | in_visible)
    if cond is None:
        return [], {}
    ciphers = (
        await db.scalars(select(VaultCipher).where(VaultCipher.organization_id.in_(access.orgs.keys()), cond))
    ).all()
    links = (
        await db.execute(
            select(VaultCipherCollection.cipher_id, VaultCipherCollection.collection_id).where(
                VaultCipherCollection.cipher_id.in_([c.id for c in ciphers])
            )
        )
    ).all()
    by_cipher: dict[UUID, list[UUID]] = {}
    for cid, col in links:
        by_cipher.setdefault(cid, []).append(col)
    out = [c for c in ciphers if access.cipher_perm(c, by_cipher.get(c.id, [])) is not None]
    return out, {c.id: by_cipher.get(c.id, []) for c in out}


async def org_archives(
    db: AsyncSession, user_id: UUID, cipher_ids: list[UUID] | None = None
) -> dict[UUID, datetime]:
    """Welke items van gedeelde kluizen deze persoon archiveerde, en wanneer (backlog 168)."""
    stmt = select(VaultCipherArchive.cipher_id, VaultCipherArchive.archived_at).where(
        VaultCipherArchive.user_id == user_id
    )
    if cipher_ids is not None:
        if not cipher_ids:
            return {}
        stmt = stmt.where(VaultCipherArchive.cipher_id.in_(cipher_ids))
    return {cid: at for cid, at in (await db.execute(stmt)).all()}


async def visible_org_ciphers_by_id(
    db: AsyncSession, access: Access, cipher_ids: list[UUID]
) -> list[VaultCipher]:
    """Die van ``cipher_ids`` die items van een gedeelde kluis zijn en die deze persoon ziet."""
    if not cipher_ids or not access.orgs:
        return []
    ciphers = (
        await db.scalars(
            select(VaultCipher).where(
                VaultCipher.id.in_(cipher_ids), VaultCipher.organization_id.in_(access.orgs.keys())
            )
        )
    ).all()
    links = (
        await db.execute(
            select(VaultCipherCollection.cipher_id, VaultCipherCollection.collection_id).where(
                VaultCipherCollection.cipher_id.in_([c.id for c in ciphers])
            )
        )
    ).all()
    by_cipher: dict[UUID, list[UUID]] = {}
    for cid, col in links:
        by_cipher.setdefault(cid, []).append(col)
    return [c for c in ciphers if access.cipher_perm(c, by_cipher.get(c.id, [])) is not None]


async def touch_members(db: AsyncSession, org_id: UUID, *, push: bool = True) -> None:
    """Alle leden met een sleutel moeten opnieuw synchroniseren (revisiedatum en live melding)."""
    now = datetime.now(UTC)
    await db.execute(update(VaultOrg).where(VaultOrg.organization_id == org_id).values(revision_date=now))
    users = (await db.scalars(select(VaultOrgKey.user_id).where(VaultOrgKey.organization_id == org_id))).all()
    if users:
        await db.execute(
            update(VaultAccount)
            .where(VaultAccount.user_id.in_(users), VaultAccount.revision_date < now)
            .values(revision_date=now)
        )
    if push:
        for uid in users:
            await publish(db, uid, PushType.SYNC_VAULT)


async def forget_member(db: AsyncSession, org_id: UUID, user_id: UUID, actor: Actor) -> bool:
    """Een beheerder haalde iemand uit de organisatie (backlog 156, zoals Bitwarden): zijn bewaarde
    organisatiesleutel en zijn eigen toegang tot collecties verdwijnen. Komt hij terug, dan moet een
    beheerder hem opnieuw bevestigen. Zijn apps synchroniseren meteen, zodat de gedeelde kluis ook
    uit hun cache gaat.

    Een groepssync uit Authentik roept dit niet op: dan blijft de sleutel staan, anders moet na elke
    hapering bij het inloggen iedereen opnieuw bevestigd worden. Werkt ook als de plugin uit staat,
    zodat ze later aanzetten niemand zonder bevestiging terugbrengt. Geeft True als er een sleutel was.
    """
    await db.execute(
        delete(VaultCollectionAccess).where(
            VaultCollectionAccess.user_id == user_id,
            VaultCollectionAccess.collection_id.in_(
                select(VaultCollection.id).where(VaultCollection.organization_id == org_id)
            ),
        )
    )
    key = await db.get(VaultOrgKey, (org_id, user_id))
    if key is None:
        return False
    await db.delete(key)
    now = datetime.now(UTC)
    await db.execute(
        update(VaultAccount)
        .where(VaultAccount.user_id == user_id, VaultAccount.revision_date < now)
        .values(revision_date=now)
    )
    await publish(db, user_id, PushType.SYNC_VAULT)
    await AuditService(db).record(
        "vault.org_key_revoke", actor, organization_id=org_id, target_type="user", target_id=user_id
    )
    return True


class VaultOrgService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditService(db)

    # --- helpers ----------------------------------------------------------------------

    async def _org(self, org_id: UUID) -> Organization:
        org = await self.db.get(Organization, org_id)
        if org is None:
            raise NotFoundError(_("Organization not found"))
        return org

    async def _account(self, user_id: UUID) -> VaultAccount | None:
        return await self.db.get(VaultAccount, user_id)

    async def _manager_with_key(self, p: Principal, org_id: UUID) -> VaultOrgKey:
        """Een eigenaar of beheerder van de organisatie (lidmaatschap, niet enkel instantiebeheerder)
        die zelf de organisatiesleutel heeft."""
        if p.org_roles.get(org_id) not in MANAGER_ROLES:
            raise PermissionDeniedError(
                _("Only owners and administrators of the organization manage the shared vault.")
            )
        key = await self.db.get(VaultOrgKey, (org_id, p.user.id))
        if key is None:
            raise InvalidOperationError(
                _("You don't have the key of this shared vault yet; have yourself confirmed.")
            )
        return key

    async def _members(self, org_id: UUID) -> list[Membership]:
        rows = await self.db.scalars(
            select(Membership).where(Membership.organization_id == org_id, Membership.team_id.is_(None))
        )
        return list(rows)

    # --- overzicht (webkluis) ---------------------------------------------------------

    async def overview(self, p: Principal) -> list[dict[str, Any]]:
        """De gedeelde kluizen voor de webkluis. Alles in een vast aantal query's, hoeveel organisaties,
        collecties en leden er ook zijn (backlog 159)."""
        access = await access_for(self.db, p.user.id)
        org_ids = sorted(p.org_roles, key=str)
        if not org_ids:
            return []
        orgs = {
            o.id: o for o in await self.db.scalars(select(Organization).where(Organization.id.in_(org_ids)))
        }
        enabled = set(
            await self.db.scalars(
                select(VaultOrg.organization_id).where(VaultOrg.organization_id.in_(org_ids))
            )
        )
        managed = [o for o in org_ids if p.org_roles[o] in MANAGER_ROLES]
        members = await self._member_rows(managed)
        teams: dict[UUID, list[Team]] = {o: [] for o in managed}
        if managed:
            for t in await self.db.scalars(select(Team).where(Team.organization_id.in_(managed))):
                teams[t.organization_id].append(t)
        shown = [
            (c, perm)
            for c, perm in access.collections.values()
            if c.organization_id in access.orgs and c.organization_id in p.org_roles
        ]
        rows = await self._access_rows(
            [c.id for c, _unused in shown if access.orgs[c.organization_id].manager]
        )
        out = []
        for org_id in org_ids:
            org = orgs.get(org_id)
            if org is None:
                raise NotFoundError(_("Organization not found"))
            role = p.org_roles[org_id]
            view = access.orgs.get(org_id)
            item: dict[str, Any] = {
                "organization_id": str(org_id),
                "name": org.name,
                "slug": org.slug,
                "role": role,
                "enabled": org_id in enabled,
                "has_key": view is not None,
                "key": view.key if view else None,
                "can_manage": role in MANAGER_ROLES,
                "collections": [],
                "members": [],
                "teams": [],
            }
            if view is not None:
                item["collections"] = [
                    self._collection_out(c, perm, rows.get(c.id, []) if view.manager else None)
                    for c, perm in shown
                    if c.organization_id == org_id
                ]
            if role in MANAGER_ROLES:
                item["members"] = members.get(org_id, [])
                item["teams"] = [
                    {"id": str(t.id), "name": t.name} for t in sorted(teams[org_id], key=lambda t: t.name)
                ]
            out.append(item)
        return out

    async def _member_rows(self, org_ids: list[UUID]) -> dict[UUID, list[dict[str, Any]]]:
        """Per organisatie de leden (zonder team), met hun kluis en of ze bevestigd zijn."""
        if not org_ids:
            return {}
        memberships = list(
            await self.db.scalars(
                select(Membership).where(
                    Membership.organization_id.in_(org_ids), Membership.team_id.is_(None)
                )
            )
        )
        user_ids = {m.user_id for m in memberships}
        users = (
            {u.id: u for u in await self.db.scalars(select(User).where(User.id.in_(user_ids)))}
            if user_ids
            else {}
        )
        accounts = (
            {
                a.user_id: a
                for a in await self.db.scalars(select(VaultAccount).where(VaultAccount.user_id.in_(user_ids)))
            }
            if user_ids
            else {}
        )
        keys = {
            (k.organization_id, k.user_id)
            for k in await self.db.scalars(
                select(VaultOrgKey).where(VaultOrgKey.organization_id.in_(org_ids))
            )
        }
        out: dict[UUID, list[dict[str, Any]]] = {o: [] for o in org_ids}
        for m in memberships:
            user, account = users.get(m.user_id), accounts.get(m.user_id)
            out[m.organization_id].append(
                {
                    "user_id": str(m.user_id),
                    "name": (user.display_name or user.username) if user else str(m.user_id),
                    "email": account.email if account else (user.email if user else None),
                    "role": m.role,
                    "has_vault": account is not None,
                    "public_key": account.public_key if account else None,
                    "confirmed": (m.organization_id, m.user_id) in keys,
                }
            )
        return {o: sorted(rows, key=lambda r: (r["confirmed"], r["name"].lower())) for o, rows in out.items()}

    async def _access_rows(self, collection_ids: list[UUID]) -> dict[UUID, list[VaultCollectionAccess]]:
        if not collection_ids:
            return {}
        out: dict[UUID, list[VaultCollectionAccess]] = {}
        for r in await self.db.scalars(
            select(VaultCollectionAccess).where(VaultCollectionAccess.collection_id.in_(collection_ids))
        ):
            out.setdefault(r.collection_id, []).append(r)
        return out

    @staticmethod
    def _collection_out(
        c: VaultCollection, perm: Perm, rows: list[VaultCollectionAccess] | None
    ) -> dict[str, Any]:
        """``rows`` = wie toegang heeft (enkel voor beheerders; None = niet tonen)."""
        out: dict[str, Any] = {
            "id": str(c.id),
            "name": c.name,
            "read_only": perm.read_only,
            "hide_passwords": perm.hide_passwords,
            "manage": perm.manage,
        }
        if rows is not None:
            out["access"] = [
                {
                    "team_id": str(r.team_id) if r.team_id else None,
                    "user_id": str(r.user_id) if r.user_id else None,
                    "read_only": r.read_only,
                    "hide_passwords": r.hide_passwords,
                    "manage": r.manage,
                }
                for r in rows
            ]
        return out

    # --- aanzetten en bevestigen -------------------------------------------------------

    async def enable(self, p: Principal, org_id: UUID, key: str, collection_name: str) -> None:
        if p.org_roles.get(org_id) not in MANAGER_ROLES:
            raise PermissionDeniedError(
                _("Only owners and administrators of the organization turn on the shared vault.")
            )
        await self._org(org_id)
        if await self._account(p.user.id) is None:
            raise InvalidOperationError(_("Activate your own vault first."))
        if await self.db.get(VaultOrg, org_id) is not None:
            raise InvalidOperationError(_("The shared vault is already on."))
        now = datetime.now(UTC)
        self.db.add(VaultOrg(organization_id=org_id, created_at=now, created_by=p.user.id, revision_date=now))
        await self.db.flush()
        self.db.add(VaultOrgKey(organization_id=org_id, user_id=p.user.id, key=key, confirmed_by=p.user.id))
        self.db.add(VaultCollection(organization_id=org_id, name=collection_name))
        await self.audit.record(
            "vault.org_enable", p.actor, organization_id=org_id, target_type="organization", target_id=org_id
        )
        await touch_members(self.db, org_id)
        await self.db.commit()

    async def confirm(self, p: Principal, org_id: UUID, user_id: UUID, key: str) -> None:
        await self._manager_with_key(p, org_id)
        if not any(m.user_id == user_id for m in await self._members(org_id)):
            raise InvalidOperationError(_("That person is not a member of the organization."))
        if await self._account(user_id) is None:
            raise InvalidOperationError(_("That person hasn't activated a vault yet."))
        existing = await self.db.get(VaultOrgKey, (org_id, user_id))
        if existing is not None:
            raise InvalidOperationError(_("Already confirmed."))
        self.db.add(VaultOrgKey(organization_id=org_id, user_id=user_id, key=key, confirmed_by=p.user.id))
        await self.audit.record(
            "vault.org_confirm",
            p.actor,
            organization_id=org_id,
            target_type="user",
            target_id=user_id,
        )
        await touch_members(self.db, org_id)
        await self.db.commit()

    # --- collecties -------------------------------------------------------------------

    async def _set_access(self, collection_id: UUID, org_id: UUID, access: list[dict[str, Any]]) -> None:
        await self.db.execute(
            delete(VaultCollectionAccess).where(VaultCollectionAccess.collection_id == collection_id)
        )
        teams = set((await self.db.scalars(select(Team.id).where(Team.organization_id == org_id))).all())
        members = {m.user_id for m in await self._members(org_id)}
        seen: set[tuple[str, UUID]] = set()
        for a in access:
            team_id, user_id = a.get("team_id"), a.get("user_id")
            if (team_id is None) == (user_id is None):
                raise InvalidOperationError(_("Give a team or a person per access."))
            if team_id is not None and team_id not in teams:
                raise InvalidOperationError(_("Team doesn't belong to this organization."))
            if user_id is not None and user_id not in members:
                raise InvalidOperationError(_("Person is not a member of this organization."))
            ident = ("t", team_id) if team_id else ("u", user_id)
            if ident in seen:
                raise InvalidOperationError(_("The same access appears twice."))
            seen.add(ident)  # type: ignore[arg-type]
            self.db.add(
                VaultCollectionAccess(
                    collection_id=collection_id,
                    team_id=team_id,
                    user_id=user_id,
                    read_only=bool(a.get("read_only")),
                    hide_passwords=bool(a.get("hide_passwords")),
                    manage=bool(a.get("manage")),
                )
            )

    async def _collection(self, org_id: UUID, collection_id: UUID) -> VaultCollection:
        c = await self.db.get(VaultCollection, collection_id)
        if c is None or c.organization_id != org_id:
            raise NotFoundError(_("Collection not found"))
        return c

    async def create_collection(
        self, p: Principal, org_id: UUID, name: str, access: list[dict[str, Any]]
    ) -> VaultCollection:
        await self._manager_with_key(p, org_id)
        c = VaultCollection(organization_id=org_id, name=name)
        self.db.add(c)
        await self.db.flush()
        await self._set_access(c.id, org_id, access)
        await self.audit.record(
            "vault.collection_create",
            p.actor,
            organization_id=org_id,
            target_type="collection",
            target_id=c.id,
        )
        await touch_members(self.db, org_id)
        await self.db.commit()
        return c

    async def update_collection(
        self, p: Principal, org_id: UUID, collection_id: UUID, name: str, access: list[dict[str, Any]]
    ) -> VaultCollection:
        await self._manager_with_key(p, org_id)
        c = await self._collection(org_id, collection_id)
        c.name = name
        c.revision_date = datetime.now(UTC)
        await self._set_access(c.id, org_id, access)
        await self.audit.record(
            "vault.collection_update",
            p.actor,
            organization_id=org_id,
            target_type="collection",
            target_id=c.id,
        )
        await touch_members(self.db, org_id)
        await self.db.commit()
        return c

    async def delete_collection(self, p: Principal, org_id: UUID, collection_id: UUID) -> None:
        """Items blijven in de organisatie (beheerders zien ze nog) en verliezen enkel deze collectie."""
        await self._manager_with_key(p, org_id)
        c = await self._collection(org_id, collection_id)
        await self.db.delete(c)
        await self.audit.record(
            "vault.collection_delete",
            p.actor,
            organization_id=org_id,
            target_type="collection",
            target_id=c.id,
        )
        await touch_members(self.db, org_id)
        await self.db.commit()
