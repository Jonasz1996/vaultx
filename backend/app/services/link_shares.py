"""Een collectie in Links delen via een geheime link (backlog 226, plugin links-delen).

Zoals de publieke collecties van Linkwarden, maar met een geheim adres: ``<publieke URL>/gedeeld#<token>``.
Het token staat na het #-teken, dus de browser stuurt het nooit mee als hij de pagina laadt (niet in een
access log, niet in een Referer); de pagina vraagt de inhoud op met een POST. VaultX bewaart enkel de
SHA-256 van het token: de link zie je één keer.

De gedeelde pagina toont de naam, beschrijving en kleur van de collectie en per link de titel, het adres,
de beschrijving, de tags, de datum en (met subcollecties) het pad van de subcollectie. Nooit de tekst van
de pagina, leesbare kopieën, screenshots, het label van de deellink of wie deelde.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload

from app.core.errors import InvalidOperationError, NotFoundError, VaultXError
from app.core.i18n import N_, _
from app.models import Link, LinkCollection, LinkShare, User
from app.schemas.link_shares import SharedCollection, SharedLink, ShareIn, ShareOut
from app.services.audit import AuditService
from app.services.principal import Principal

PLUGIN = "links-delen"
# Zoveel deellinks (ook verlopen) hoogstens per gebruiker.
MAX_SHARES = 100
# Zoveel links hoogstens op de gedeelde pagina; daarboven de nieuwste en "truncated".
MAX_LINKS = 2000
# secrets.token_urlsafe(32) geeft 43 tekens; wat er niet op lijkt, zoekt VaultX niet eens op.
TOKEN = re.compile(r"[A-Za-z0-9_-]{20,100}")
UNKNOWN = N_("This link doesn't exist (any more): revoked, or sharing is off.")
EXPIRED = N_("This link has expired.")


class ShareExpiredError(VaultXError):
    status_code = 410
    code = "expired"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def share_url(base: str, token: str) -> str:
    return f"{base.rstrip('/')}/gedeeld#{token}"


def _out(share: LinkShare, name: str, now: datetime) -> ShareOut:
    return ShareOut(
        id=share.id,
        collection_id=share.collection_id,
        collection_name=name,
        label=share.label,
        include_subcollections=share.include_subcollections,
        created_at=share.created_at,
        expires_at=share.expires_at,
        expired=share.expires_at <= now,
        open_count=share.open_count,
        last_opened_at=share.last_opened_at,
    )


def _subtree(root: LinkCollection, cols: list[LinkCollection]) -> dict[UUID, str]:
    """De collectie en al haar subcollecties: id -> pad onder de gedeelde collectie ("" = zelf)."""
    children: dict[UUID, list[LinkCollection]] = {}
    for c in cols:
        if c.parent_id is not None:
            children.setdefault(c.parent_id, []).append(c)
    paths: dict[UUID, str] = {root.id: ""}
    todo = [root.id]
    while todo:
        parent = todo.pop()
        for c in sorted(children.get(parent, []), key=lambda x: x.name.lower()):
            if c.id in paths:  # een lus in oude gegevens: niet eindeloos
                continue
            paths[c.id] = f"{paths[parent]} / {c.name}" if paths[parent] else c.name
            todo.append(c.id)
    return paths


class LinkShares:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _collection(self, p: Principal, collection_id: UUID) -> LinkCollection:
        col = await self.db.scalar(
            select(LinkCollection).where(
                LinkCollection.id == collection_id, LinkCollection.user_id == p.user.id
            )
        )
        if col is None:
            raise NotFoundError(_("Collection not found"))
        return col

    async def list(self, p: Principal, collection_id: UUID | None = None) -> list[ShareOut]:
        q = (
            select(LinkShare, LinkCollection.name)
            .join(LinkCollection, LinkCollection.id == LinkShare.collection_id)
            .where(LinkShare.user_id == p.user.id)
            .order_by(LinkShare.created_at.desc(), LinkShare.id)
        )
        if collection_id is not None:
            q = q.where(LinkShare.collection_id == collection_id)
        now = datetime.now(UTC)
        return [_out(share, name, now) for share, name in (await self.db.execute(q)).all()]

    async def create(self, p: Principal, data: ShareIn, base_url: str) -> tuple[ShareOut, str]:
        col = await self._collection(p, data.collection_id)
        count = await self.db.scalar(
            select(func.count()).select_from(LinkShare).where(LinkShare.user_id == p.user.id)
        )
        if (count or 0) >= MAX_SHARES:
            raise InvalidOperationError(
                _(
                    (
                        "You already have {MAX_SHARES} share links. Revoke a few first or delete the "
                        "expired ones."
                    ),
                    MAX_SHARES=MAX_SHARES,
                )
            )
        token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        share = LinkShare(
            user_id=p.user.id,
            collection_id=col.id,
            token_hash=token_hash(token),
            label=" ".join(data.label.split()),
            include_subcollections=data.include_subcollections,
            created_at=now,
            expires_at=now + timedelta(days=data.days),
            open_count=0,
        )
        self.db.add(share)
        await self.db.flush()
        # Nooit het token of de link in de auditlog: enkel welke collectie, hoe lang en of de
        # subcollecties meedoen.
        await AuditService(self.db).record(
            "links.share.create",
            p.actor,
            target_type="link_collection",
            target_id=col.id,
            details={"name": col.name, "dagen": data.days, "subcollecties": data.include_subcollections},
        )
        await self.db.commit()
        return _out(share, col.name, now), share_url(base_url, token)

    async def revoke(self, p: Principal, share_id: UUID) -> None:
        row = (
            await self.db.execute(
                select(LinkShare, LinkCollection.name)
                .join(LinkCollection, LinkCollection.id == LinkShare.collection_id)
                .where(LinkShare.id == share_id, LinkShare.user_id == p.user.id)
            )
        ).first()
        if row is None:
            raise NotFoundError(_("Share link not found"))
        share, name = row
        await AuditService(self.db).record(
            "links.share.revoke",
            p.actor,
            target_type="link_collection",
            target_id=share.collection_id,
            details={
                "name": name,
                "geopend": share.open_count,
                "verlopen": share.expires_at <= datetime.now(UTC),
            },
        )
        await self.db.delete(share)
        await self.db.commit()

    async def open(self, token: str) -> SharedCollection:
        """De gedeelde collectie voor wie de link heeft (zonder login). Telt het openen."""
        if not TOKEN.fullmatch(token):
            raise NotFoundError(_(UNKNOWN))
        share = await self.db.scalar(select(LinkShare).where(LinkShare.token_hash == token_hash(token)))
        if share is None:
            raise NotFoundError(_(UNKNOWN))
        now = datetime.now(UTC)
        if share.expires_at <= now:
            raise ShareExpiredError(_(EXPIRED))
        owner = await self.db.get(User, share.user_id)
        if owner is None or not owner.is_active:
            raise NotFoundError(_(UNKNOWN))
        root = await self.db.get(LinkCollection, share.collection_id)
        if root is None or root.user_id != share.user_id:
            raise NotFoundError(_(UNKNOWN))
        if share.include_subcollections:
            cols = list(
                await self.db.scalars(select(LinkCollection).where(LinkCollection.user_id == share.user_id))
            )
            paths = _subtree(root, cols)
        else:
            paths = {root.id: ""}
        # Bewaarde bestanden (geen adres, backlog 253) deelt een collectie niet: het bestand zelf ook niet.
        where = (Link.user_id == share.user_id, Link.collection_id.in_(list(paths)), Link.url != "")
        total = await self.db.scalar(select(func.count()).select_from(Link).where(*where)) or 0
        links = await self.db.scalars(
            select(Link)
            .where(*where)
            .options(raiseload(Link.archives))  # nooit de archieven, ook niet per ongeluk
            .order_by(Link.created_at.desc(), Link.id)
            .limit(MAX_LINKS)
        )
        out = [
            SharedLink(
                name=link.name,
                url=link.url,
                description=link.description,
                tags=[t.name for t in link.tags],
                collection=paths.get(link.collection_id, "") if link.collection_id else "",
                created_at=link.created_at,
            )
            for link in links
        ]
        await self.db.execute(
            update(LinkShare)
            .where(LinkShare.id == share.id)
            .values(open_count=LinkShare.open_count + 1, last_opened_at=now)
        )
        await self.db.commit()
        return SharedCollection(
            name=root.name,
            description=root.description,
            color=root.color,
            expires_at=share.expires_at,
            total=total,
            truncated=total > len(out),
            links=out,
        )
