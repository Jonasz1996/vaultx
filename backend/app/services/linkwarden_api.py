"""Backlog 262 (plugin links-linkwarden): het deel van de Linkwarden-API dat de officiële
Linkwarden-extensie gebruikt, bovenop Links.

De extensie zet achter het adres dat je invult ``/api/v1/...``; in VaultX is dat adres
``https://<vaultx>/api/linkwarden``, zodat de routes onder ``/api/`` vallen (nginx en NPM sturen alles
onder /api/ al naar de app, de rest is de webinterface).

Linkwarden telt met gehele getallen, VaultX met UUID's. Het getal van een collectie, tag, link of
gebruiker is daarom de eerste 6 bytes van de UUID (48 bits: past in een getal van JavaScript). Een
link terugvinden op zijn getal is een bereik in de index op ``links.id`` (UUID's sorteren per byte);
collecties en tags vergelijkt VaultX gewoon in de lijst van de gebruiker. Twee UUID's met dezelfde
eerste 6 bytes bij één gebruiker kan in theorie: dan zegt VaultX "niet gevonden" in plaats van te gokken.

Antwoorden hebben de vorm van Linkwarden (``{"response": ...}``, camelCase); velden die VaultX niet
kent (bv. ``members``, ``pinnedBy`` van anderen) zijn leeg.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.models import Link, LinkArchive, LinkCollection, LinkTag
from app.schemas.links import MAX_TAGS, CollectionIn, LinkIn, LinkUpdate
from app.services.icons import sniff_image
from app.services.links import LinksService, url_variants
from app.services.principal import Principal

PLUGIN = "links-linkwarden"
# Wat de extensie als standaardcollectie stuurt: in VaultX is dat "zonder collectie", tenzij je zelf
# een collectie met die naam hebt.
UNORGANIZED = "unorganized"
# Een screenshot van de extensie (volledige pagina, PNG) of een pdf. nginx laat op deze route
# hetzelfde door (deploy/debian/nginx-vaultx.conf); daarboven geeft nginx 413.
ARCHIVE_MAX_BYTES = 10 * 1024 * 1024
# ArchivedFormat van Linkwarden: 0 = png, 1 = jpeg, 2 = pdf.
FORMAT_PNG, FORMAT_JPEG, FORMAT_PDF = 0, 1, 2
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}
SEARCH_MAX = 50


def num(value: UUID) -> int:
    """Het getal waarmee Linkwarden-clients een object aanduiden: de eerste 6 bytes van de UUID."""
    return int.from_bytes(value.bytes[:6], "big")


def uuid_range(n: int) -> tuple[UUID, UUID]:
    """Alle UUID's met dit getal: van <6 bytes> 00..00 tot <6 bytes> ff..ff."""
    if not 0 <= n < 1 << 48:
        raise NotFoundError(_("Link not found"))
    head = n.to_bytes(6, "big")
    return UUID(bytes=head + b"\x00" * 10), UUID(bytes=head + b"\xff" * 10)


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


# ------------------------------------------------------------------------------------------ invoer


class Ref(BaseModel):
    """Een collectie zoals de extensie ze stuurt: met id (gekozen uit de lijst) of enkel een naam."""

    model_config = ConfigDict(extra="ignore")
    id: int | None = None
    name: str = ""


class TagRef(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int | None = None
    name: str = ""


class LinkBody(BaseModel):
    """POST /links en PUT /links/{id} van Linkwarden (onbekende velden vallen weg)."""

    model_config = ConfigDict(extra="ignore")
    url: str | None = Field(None, max_length=8192)
    name: str | None = Field(None, max_length=20_000)
    description: str | None = Field(None, max_length=200_000)
    collection: Ref | None = None
    tags: list[TagRef] | None = None


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(p) for p in err.get("loc", ()))
    return f"{where}: {err.get('msg', _('invalid'))}" if where else str(err.get("msg", _("invalid")))


# ------------------------------------------------------------------------------------------ uitvoer


def collection_json(c: LinkCollection, owner: int, by_id: dict[UUID, LinkCollection], count: int = 0) -> dict:
    parent = by_id.get(c.parent_id) if c.parent_id else None
    return {
        "id": num(c.id),
        "name": c.name,
        "description": c.description,
        "color": c.color,
        "icon": None,
        "isPublic": False,
        "ownerId": owner,
        "createdById": owner,
        "parentId": num(parent.id) if parent else None,
        "parent": {"id": num(parent.id), "name": parent.name} if parent else None,
        "members": [],
        "createdAt": iso(c.created_at),
        "updatedAt": iso(c.updated_at),
        "_count": {"links": count},
    }


def tag_json(t: LinkTag, owner: int, count: int | None = None) -> dict:
    out: dict[str, Any] = {
        "id": num(t.id),
        "name": t.name,
        "ownerId": owner,
        "createdAt": iso(t.created_at),
        "updatedAt": iso(t.created_at),
    }
    if count is not None:
        out["_count"] = {"links": count}
    return out


def link_json(link: Link, owner: int, by_id: dict[UUID, LinkCollection]) -> dict:
    col = by_id.get(link.collection_id) if link.collection_id else None
    return {
        "id": num(link.id),
        "name": link.name,
        "type": "url" if link.url else "pdf",
        "description": link.description,
        "url": link.url or None,
        "collectionId": num(col.id) if col else None,
        "collection": collection_json(col, owner, by_id) if col else None,
        "tags": [tag_json(t, owner) for t in link.tags],
        "pinnedBy": [{"id": owner}] if link.pinned else [],
        "createdById": owner,
        "textContent": None,
        "preview": None,
        "image": None,
        "pdf": None,
        "readable": None,
        "monolith": None,
        "lastPreserved": None,
        "importDate": iso(link.imported_at),
        "createdAt": iso(link.created_at),
        "updatedAt": iso(link.updated_at),
    }


# ------------------------------------------------------------------------------------------ service


class LinkwardenApi:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.links = LinksService(db)

    async def _collections(self, p: Principal) -> dict[UUID, LinkCollection]:
        return {c.id: c for c in await self.links.collection_list(p)}

    async def _link(self, p: Principal, link_num: int) -> Link:
        lo, hi = uuid_range(link_num)
        found = list(
            await self.db.scalars(
                select(Link).where(Link.user_id == p.user.id, Link.id >= lo, Link.id <= hi).limit(2)
            )
        )
        if len(found) != 1:
            raise NotFoundError(_("Link not found"))
        return found[0]

    async def _collection_id(
        self, p: Principal, ref: Ref | None, by_id: dict[UUID, LinkCollection]
    ) -> UUID | None:
        """De collectie van een nieuwe link: op getal (gekozen in de extensie), anders op naam. Een naam die
        niet bestaat, wordt een nieuwe collectie op het hoogste niveau, zoals in Linkwarden; behalve
        "Unorganized" (de standaard van de extensie): dat is in VaultX "zonder collectie"."""
        if ref is None:
            return None
        if ref.id is not None:
            found = [c for c in by_id.values() if num(c.id) == ref.id]
            if len(found) != 1:
                raise InvalidOperationError(_("This collection doesn't exist (any more) in VaultX"))
            return found[0].id
        name = " ".join(ref.name.split())[:255]
        if not name:
            return None
        same = sorted(
            (c for c in by_id.values() if c.parent_id is None and c.name.lower() == name.lower()),
            key=lambda c: c.created_at,
        )
        if same:
            return same[0].id
        if name.lower() == UNORGANIZED:
            return None
        made = await self.links.create_collection(p, CollectionIn(name=name))
        by_id[made.id] = made
        return made.id

    @staticmethod
    def _tags(refs: list[TagRef] | None) -> list[str]:
        return [t.name for t in refs or [] if t.name.strip()][:MAX_TAGS]

    # Lezen

    async def collections(self, p: Principal) -> list[dict]:
        cols, counts = await self.links.collections(p)
        by_id = {c.id: c for c in cols}
        owner = num(p.user.id)
        return [collection_json(c, owner, by_id, counts.get(c.id, 0)) for c in cols]

    async def tags(self, p: Principal, search: str = "") -> list[dict]:
        owner = num(p.user.id)
        needle = search.strip().lower()
        rows = sorted(await self.links.tags(p), key=lambda tn: tn[0].name.lower())
        return [tag_json(t, owner, n) for t, n in rows if needle in t.name.lower()]

    async def search(self, p: Principal, query: str) -> list[dict]:
        """``url:<adres>`` (zo kijkt de extensie of een pagina al bewaard is) of gewone zoektekst."""
        query = query.strip()
        if query.lower().startswith("url:"):
            url = query[4:].strip()
            if not url:
                return []
            variants = list(dict.fromkeys([url, *url_variants(url)]))
            items = list(
                await self.db.scalars(
                    select(Link)
                    .where(Link.user_id == p.user.id, Link.url.in_(variants))
                    .order_by(Link.created_at.desc())
                    .limit(SEARCH_MAX)
                )
            )
        else:
            items, _unused, _unused = await self.links.search(p, limit=SEARCH_MAX, offset=0, q=query or None)
        by_id = await self._collections(p)
        owner = num(p.user.id)
        return [link_json(link, owner, by_id) for link in items]

    # Schrijven

    async def create(self, p: Principal, body: LinkBody) -> dict:
        if not (body.url or "").strip():
            raise InvalidOperationError(_("A link needs an address"))
        by_id = await self._collections(p)
        collection_id = await self._collection_id(p, body.collection, by_id)
        try:
            data = LinkIn(
                url=body.url or "",
                name=(body.name or "")[:2000],
                description=(body.description or "")[:20_000],
                collection_id=collection_id,
                tags=self._tags(body.tags),
            )
        except ValidationError as exc:
            raise InvalidOperationError(_first_error(exc)) from None
        link = await self.links.create(p, data, via="linkwarden")
        return link_json(link, num(p.user.id), by_id)

    async def update(self, p: Principal, link_num: int, body: LinkBody) -> dict:
        link = await self._link(p, link_num)
        by_id = await self._collections(p)
        fields: dict[str, Any] = {}
        if body.url is not None and body.url.strip():
            fields["url"] = body.url
        if body.name is not None:
            fields["name"] = body.name[:2000]
        if body.description is not None:
            fields["description"] = body.description[:20_000]
        if body.tags is not None:
            fields["tags"] = self._tags(body.tags)
        if body.collection is not None:
            fields["collection_id"] = await self._collection_id(p, body.collection, by_id)
        try:
            data = LinkUpdate(**fields)
        except ValidationError as exc:
            raise InvalidOperationError(_first_error(exc)) from None
        link = await self.links.update(p, link.id, data)
        return link_json(link, num(p.user.id), by_id)

    async def delete(self, p: Principal, link_num: int) -> dict:
        link = await self._link(p, link_num)
        out = link_json(link, num(p.user.id), await self._collections(p))
        await self.links.delete(p, link.id)
        return out

    async def upload(self, p: Principal, link_num: int, fmt: int, data: bytes) -> dict:
        """Een screenshot (png/jpeg) of pdf van de extensie bij een link bewaren; een oude vervangt het."""
        if len(data) > ARCHIVE_MAX_BYTES:
            raise InvalidOperationError(_("At most {value} MB", value=ARCHIVE_MAX_BYTES // (1024 * 1024)))
        if fmt in (FORMAT_PNG, FORMAT_JPEG):
            media_type = sniff_image(data[:16])
            if media_type not in IMAGE_TYPES:
                raise InvalidOperationError(_("Expected a PNG, JPEG or WebP image"))
            kind = "screenshot"
        elif fmt == FORMAT_PDF:
            if not data.startswith(b"%PDF-"):
                raise InvalidOperationError(_("Expected a PDF"))
            kind, media_type = "pdf", "application/pdf"
        else:
            raise InvalidOperationError(_("Through the extension VaultX only keeps a screenshot or a PDF"))
        link = await self._link(p, link_num)
        now = datetime.now(UTC)
        put_archive(link, kind, media_type, data, now)
        link.updated_at = now
        await self.links._audit(p.actor, "links.link.upload", "link", link.id, soort=kind, grootte=len(data))
        await self.db.commit()
        return link_json(link, num(p.user.id), await self._collections(p))


def put_archive(link: Link, kind: str, media_type: str, data: bytes, now: datetime) -> None:
    """Zoals een leesbare kopie of een import: een oud archief van die soort vervangen."""
    existing = next((a for a in link.archives if a.kind == kind), None)
    if existing is None:
        link.archives.append(
            LinkArchive(
                link_id=link.id, kind=kind, media_type=media_type, size=len(data), data=data, created_at=now
            )
        )
    else:
        existing.media_type = media_type
        existing.size = len(data)
        existing.data = data
        existing.created_at = now
