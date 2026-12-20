"""Collecties van Links delen met gebruikers en teams (backlog 260, plugin links-samenwerken).

Zoals de leden van een collectie in Linkwarden: de eigenaar deelt een collectie met een gebruiker of een team
van een van zijn organisaties, met *Bekijken* (``view``) of *Bewerken* (``edit``). Het geldt ook voor de
subcollecties; wie via twee wegen toegang heeft, krijgt de ruimste.

- Wie een collectie gedeeld kreeg, ziet ze onder *Gedeeld met mij*: de links met titel, adres, beschrijving,
  tags en de bewaarde kopieën. Niet wat van de eigenaar zelf is: vastgezet, leeslijst, markeringen.
- Met *Bewerken* kan je er links toevoegen, wijzigen, verplaatsen (binnen wat gedeeld is) en verwijderen. De
  link blijft van de eigenaar van de collectie (ook de tags die je toevoegt, komen bij hem).
- Enkel de eigenaar wijzigt of verwijdert de collectie en beheert de leden. Een lid kan zichzelf weghalen.
- Toegang wordt bij elk verzoek opnieuw berekend: wie uit het team gaat, ziet de collectie meteen niet meer.

De eigen routes van Links (``/links``, ``/links/{id}``) blijven enkel voor je eigen links; dit deel heeft
zijn eigen routes onder ``/links/shared`` en ``/links/collections/{id}/members``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app import plugins
from app.core.errors import ConflictError, InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import _
from app.models import (
    Link,
    LinkArchive,
    LinkCollection,
    LinkCollectionMember,
    Membership,
    Organization,
    Team,
    User,
)
from app.repositories import LinkRepository
from app.schemas.link_members import MemberIn, SharedLinkIn, SharedLinkUpdate
from app.services import link_archive, link_check
from app.services.audit import AuditService
from app.services.links import LinksService
from app.services.principal import Principal

PLUGIN = "links-samenwerken"
RANK = {"view": 1, "edit": 2}
CANDIDATES_MAX = 20
PAGE_MAX = 200


def active() -> bool:
    return plugins.is_enabled(PLUGIN)


def _wider(a: str, b: str | None) -> str:
    return a if b is None or RANK[a] >= RANK[b] else b


def user_label(u: User) -> str:
    return u.display_name or u.username or u.email or str(u.id)


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class LinkMembersService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditService(db)

    # ------------------------------------------------------------ toegang

    async def roles(self, p: Principal) -> dict[UUID, str]:
        """Elke collectie die met ``p`` gedeeld is (ook de subcollecties), met de ruimste rol; nooit een
        eigen collectie."""
        cond = LinkCollectionMember.user_id == p.user.id
        teams = list(p.team_roles)
        if teams:
            cond = or_(cond, LinkCollectionMember.team_id.in_(teams))
        rows = (
            await self.db.execute(
                select(LinkCollectionMember.collection_id, LinkCollectionMember.role)
                .join(LinkCollection, LinkCollection.id == LinkCollectionMember.collection_id)
                # Een gedeactiveerd account deelt niets meer (zoals bij links-delen).
                .join(User, User.id == LinkCollection.user_id)
                .where(cond, LinkCollection.user_id != p.user.id, User.is_active.is_(True))
            )
        ).all()
        roots: dict[UUID, str] = {}
        for cid, role in rows:
            roots[cid] = _wider(role, roots.get(cid))
        if not roots:
            return {}
        # De subcollecties erbij (UNION, niet UNION ALL: ook een lus in parent_id stopt).
        tree = (
            select(LinkCollection.id.label("id"), LinkCollection.id.label("root"))
            .where(LinkCollection.id.in_(list(roots)))
            .cte("shared_tree", recursive=True)
        )
        child = aliased(LinkCollection)
        tree = tree.union(select(child.id, tree.c.root).where(child.parent_id == tree.c.id))
        out: dict[UUID, str] = {}
        for cid, root in (await self.db.execute(select(tree.c.id, tree.c.root))).all():
            out[cid] = _wider(roots[root], out.get(cid))
        return out

    async def _shared(self, p: Principal, collection_id: UUID, need: str = "view") -> LinkCollection:
        role = (await self.roles(p)).get(collection_id)
        col = await self.db.get(LinkCollection, collection_id) if role else None
        if col is None:
            raise NotFoundError(_("Collection not found"))
        if RANK[role] < RANK[need]:
            raise PermissionDeniedError(_("This collection was shared with you to view, not to edit"))
        return col

    async def _shared_link(self, p: Principal, link_id: UUID, need: str = "view") -> tuple[Link, str]:
        link = await self.db.get(Link, link_id)
        roles = await self.roles(p)
        role = roles.get(link.collection_id) if link is not None and link.collection_id else None
        if link is None or role is None:
            raise NotFoundError(_("Link not found"))
        if RANK[role] < RANK[need]:
            raise PermissionDeniedError(_("This collection was shared with you to view, not to edit"))
        return link, role

    async def _owned(self, p: Principal, collection_id: UUID) -> LinkCollection:
        col = await self.db.get(LinkCollection, collection_id)
        if col is None or col.user_id != p.user.id:
            raise NotFoundError(_("Collection not found"))
        return col

    # ------------------------------------------------------------ leden (enkel de eigenaar)

    async def _org_ids(self, p: Principal) -> list[UUID]:
        return list(p.org_roles)

    async def candidates(self, p: Principal, collection_id: UUID, q: str = "") -> list[dict[str, Any]]:
        """Gebruikers en teams van je organisaties waarmee je kan delen (enkel wie er nog niet bij is)."""
        col = await self._owned(p, collection_id)
        orgs = await self._org_ids(p)
        if not orgs:
            return []
        have = await self._members(col.id)
        users_in = {m.user_id for m in have if m.user_id}
        teams_in = {m.team_id for m in have if m.team_id}
        q = q.strip()[:100]
        stmt = (
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(
                Membership.organization_id.in_(orgs),
                Membership.team_id.is_(None),
                User.id != p.user.id,
                User.is_active.is_(True),
            )
            .distinct()
            .order_by(User.display_name, User.username, User.email)
            .limit(CANDIDATES_MAX + len(users_in))
        )
        if q:
            stmt = stmt.where(
                or_(
                    User.display_name.ilike(_like(q)),
                    User.username.ilike(_like(q)),
                    User.email.ilike(_like(q)),
                )
            )
        out: list[dict[str, Any]] = [
            {"kind": "user", "id": u.id, "label": user_label(u), "detail": u.email or ""}
            for u in (await self.db.scalars(stmt)).all()
            if u.id not in users_in
        ][:CANDIDATES_MAX]
        tstmt = (
            select(Team, Organization.name)
            .join(Organization, Organization.id == Team.organization_id)
            .where(Team.organization_id.in_(orgs))
            .order_by(Team.name)
            .limit(CANDIDATES_MAX + len(teams_in))
        )
        if q:
            tstmt = tstmt.where(or_(Team.name.ilike(_like(q)), Team.slug.ilike(_like(q))))
        out += [
            {"kind": "team", "id": t.id, "label": t.name, "detail": org}
            for t, org in (await self.db.execute(tstmt)).all()
            if t.id not in teams_in
        ][:CANDIDATES_MAX]
        return out

    async def _members(self, collection_id: UUID) -> list[LinkCollectionMember]:
        return list(
            (
                await self.db.scalars(
                    select(LinkCollectionMember)
                    .where(LinkCollectionMember.collection_id == collection_id)
                    .order_by(LinkCollectionMember.created_at)
                )
            ).all()
        )

    async def _describe(self, members: list[LinkCollectionMember]) -> list[dict[str, Any]]:
        users = {
            u.id: u
            for u in (
                await self.db.scalars(
                    select(User).where(User.id.in_([m.user_id for m in members if m.user_id]))
                )
            ).all()
        }
        teams = {
            t.id: (t, org)
            for t, org in (
                await self.db.execute(
                    select(Team, Organization.name)
                    .join(Organization, Organization.id == Team.organization_id)
                    .where(Team.id.in_([m.team_id for m in members if m.team_id]))
                )
            ).all()
        }
        out = []
        for m in members:
            if m.user_id:
                u = users.get(m.user_id)
                label, detail = (user_label(u), u.email or "") if u else ("?", "")
            else:
                t, org = teams.get(m.team_id, (None, ""))
                label, detail = (t.name if t else "?", org)
            out.append(
                {
                    "id": m.id,
                    "kind": "user" if m.user_id else "team",
                    "user_id": m.user_id,
                    "team_id": m.team_id,
                    "label": label,
                    "detail": detail,
                    "role": m.role,
                    "created_at": m.created_at,
                }
            )
        return out

    async def members(self, p: Principal, collection_id: UUID) -> list[dict[str, Any]]:
        col = await self._owned(p, collection_id)
        return await self._describe(await self._members(col.id))

    async def _allowed(self, p: Principal, data: MemberIn) -> tuple[str, str]:
        """(soort, naam) van wie je wil toevoegen, als die bij een van je organisaties hoort."""
        orgs = await self._org_ids(p)
        if data.user_id is not None:
            if data.user_id == p.user.id:
                raise InvalidOperationError(_("You are the owner of this collection yourself"))
            user = await self.db.scalar(
                select(User)
                .join(Membership, Membership.user_id == User.id)
                .where(
                    User.id == data.user_id,
                    Membership.organization_id.in_(orgs),
                    Membership.team_id.is_(None),
                )
                .limit(1)
            )
            if user is None:
                raise NotFoundError(_("You can only share with people of your organizations"))
            return "user", user_label(user)
        team = await self.db.scalar(
            select(Team).where(Team.id == data.team_id, Team.organization_id.in_(orgs))
        )
        if team is None:
            raise NotFoundError(_("You can only share with teams of your organizations"))
        return "team", team.name

    async def add(self, p: Principal, collection_id: UUID, data: MemberIn) -> dict[str, Any]:
        col = await self._owned(p, collection_id)
        kind, label = await self._allowed(p, data)
        for m in await self._members(col.id):
            if (data.user_id and m.user_id == data.user_id) or (data.team_id and m.team_id == data.team_id):
                raise ConflictError(_("This collection is already shared with them"))
        member = LinkCollectionMember(
            collection_id=col.id,
            user_id=data.user_id,
            team_id=data.team_id,
            role=data.role,
            added_by=p.user.id,
            created_at=datetime.now(UTC),
        )
        self.db.add(member)
        await self.db.flush()
        await self.audit.record(
            "links.collection.member_add",
            p.actor,
            target_type="link_collection",
            target_id=col.id,
            details={"collection": col.name, "kind": kind, "member": label, "role": data.role},
        )
        await self.db.commit()
        return (await self._describe([member]))[0]

    async def _member(self, collection_id: UUID, member_id: UUID) -> LinkCollectionMember:
        m = await self.db.get(LinkCollectionMember, member_id)
        if m is None or m.collection_id != collection_id:
            raise NotFoundError(_("Member not found"))
        return m

    async def set_role(self, p: Principal, collection_id: UUID, member_id: UUID, role: str) -> dict[str, Any]:
        col = await self._owned(p, collection_id)
        m = await self._member(col.id, member_id)
        if m.role != role:
            described = (await self._describe([m]))[0]
            m.role = role
            await self.audit.record(
                "links.collection.member_role",
                p.actor,
                target_type="link_collection",
                target_id=col.id,
                details={
                    "collection": col.name,
                    "kind": described["kind"],
                    "member": described["label"],
                    "role": role,
                },
            )
            await self.db.commit()
        return (await self._describe([m]))[0]

    async def remove(self, p: Principal, collection_id: UUID, member_id: UUID) -> None:
        """De eigenaar haalt een lid weg, of een gebruiker haalt zichzelf weg (niet zijn team)."""
        col = await self.db.get(LinkCollection, collection_id)
        if col is None:
            raise NotFoundError(_("Collection not found"))
        m = await self._member(col.id, member_id)
        own = col.user_id == p.user.id
        if not own and m.user_id != p.user.id:
            raise NotFoundError(_("Member not found"))
        described = (await self._describe([m]))[0]
        await self.db.delete(m)
        await self.audit.record(
            "links.collection.member_remove" if own else "links.collection.member_leave",
            p.actor,
            target_type="link_collection",
            target_id=col.id,
            details={"collection": col.name, "kind": described["kind"], "member": described["label"]},
        )
        await self.db.commit()

    async def sharing(self, p: Principal) -> dict[str, Any]:
        """Hoeveel leden elke eigen collectie heeft, en hoeveel collecties met jou gedeeld zijn."""
        counts = dict(
            (
                await self.db.execute(
                    select(LinkCollectionMember.collection_id, func.count())
                    .join(LinkCollection, LinkCollection.id == LinkCollectionMember.collection_id)
                    .where(LinkCollection.user_id == p.user.id)
                    .group_by(LinkCollectionMember.collection_id)
                )
            ).all()
        )
        return {"members": {str(k): v for k, v in counts.items()}, "shared_with_me": len(await self.roles(p))}

    # ------------------------------------------------------------ gedeeld met mij

    async def shared_collections(self, p: Principal) -> list[dict[str, Any]]:
        roles = await self.roles(p)
        if not roles:
            return []
        cols = (
            await self.db.scalars(
                select(LinkCollection).where(LinkCollection.id.in_(list(roles))).order_by(LinkCollection.name)
            )
        ).all()
        owners = {
            u.id: user_label(u)
            for u in (await self.db.scalars(select(User).where(User.id.in_({c.user_id for c in cols})))).all()
        }
        counts = dict(
            (
                await self.db.execute(
                    select(Link.collection_id, func.count())
                    .where(Link.collection_id.in_(list(roles)))
                    .group_by(Link.collection_id)
                )
            ).all()
        )
        mine = dict(
            (
                await self.db.execute(
                    select(LinkCollectionMember.collection_id, LinkCollectionMember.id).where(
                        LinkCollectionMember.user_id == p.user.id,
                        LinkCollectionMember.collection_id.in_(list(roles)),
                    )
                )
            ).all()
        )
        return [
            {
                "id": c.id,
                "parent_id": c.parent_id if c.parent_id in roles else None,
                "name": c.name,
                "description": c.description,
                "color": c.color,
                "role": roles[c.id],
                "owner": owners.get(c.user_id, "?"),
                "owner_id": c.user_id,
                "link_count": counts.get(c.id, 0),
                "member_id": mine.get(c.id),
            }
            for c in cols
        ]

    async def links(
        self, p: Principal, collection_id: UUID, *, q: str = "", limit: int = 50, offset: int = 0
    ) -> tuple[list[Link], int, str]:
        col = await self._shared(p, collection_id)
        role = (await self.roles(p))[col.id]
        cond = [Link.collection_id == col.id]
        q = q.strip()[:200]
        if q:
            cond.append(
                or_(Link.name.ilike(_like(q)), Link.url.ilike(_like(q)), Link.description.ilike(_like(q)))
            )
        total = await self.db.scalar(select(func.count()).select_from(Link).where(*cond)) or 0
        items = (
            await self.db.scalars(
                select(Link)
                .where(*cond)
                .order_by(Link.created_at.desc(), Link.id)
                .limit(max(1, min(limit, PAGE_MAX)))
                .offset(max(0, offset))
            )
        ).all()
        return list(items), total, role

    async def create(self, p: Principal, collection_id: UUID, data: SharedLinkIn) -> Link:
        col = await self._shared(p, collection_id, "edit")
        # De link (en nieuwe tags) zijn van de eigenaar van de collectie.
        tags, _unused = await LinksService(self.db).resolve_tags(col.user_id, data.tags)
        now = datetime.now(UTC)
        link = Link(
            user_id=col.user_id,
            collection_id=col.id,
            url=data.url,
            name=data.name.strip(),
            description=data.description,
            pinned=False,
            source="manual",
            created_at=now,
            updated_at=now,
            tags=tags,
            archives=[],
        )
        self.db.add(link)
        await self.db.flush()
        await self.audit.record(
            "links.link.create",
            p.actor,
            target_type="link",
            target_id=link.id,
            details={"url": link.url, "via": "gedeeld", "collection": col.name},
        )
        await link_archive.queue_new(self.db, col.user_id, [link], "zelf")
        await self.db.commit()
        return link

    async def update(self, p: Principal, link_id: UUID, data: SharedLinkUpdate) -> Link:
        link, _unused = await self._shared_link(p, link_id, "edit")
        if "collection_id" in data.model_fields_set and data.collection_id != link.collection_id:
            if data.collection_id is None:
                raise InvalidOperationError(_("A shared link stays in a shared collection"))
            target = await self._shared(p, data.collection_id, "edit")
            if target.user_id != link.user_id:
                raise InvalidOperationError(
                    _("Moving is only possible within the collections of the same owner")
                )
            link.collection_id = target.id
        if data.url is not None and data.url != link.url:
            link.url = data.url
            await link_check.reset(self.db, link.id)
        if data.name is not None:
            link.name = data.name.strip()
        if data.description is not None:
            link.description = data.description
        if data.tags is not None:
            link.tags, _unused = await LinksService(self.db).resolve_tags(link.user_id, data.tags)
        link.updated_at = datetime.now(UTC)
        await self.db.commit()
        return link

    async def delete(self, p: Principal, link_id: UUID) -> None:
        link, _unused = await self._shared_link(p, link_id, "edit")
        await self.audit.record(
            "links.link.delete",
            p.actor,
            target_type="link",
            target_id=link.id,
            details={"url": link.url, "via": "gedeeld"},
        )
        await self.db.delete(link)
        await self.db.commit()

    async def archive(self, p: Principal, link_id: UUID, kind: str) -> tuple[Link, LinkArchive]:
        link, _unused = await self._shared_link(p, link_id)
        a = await LinkRepository(self.db).archive(link.id, kind)
        if a is None:
            raise NotFoundError(_("This archive doesn't exist for this link"))
        return link, a
