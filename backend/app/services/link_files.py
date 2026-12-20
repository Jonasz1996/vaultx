"""Bestanden bewaren als link (backlog 253, plugin links-bestanden).

Een pdf of afbeelding wordt een link zonder adres (``Link.url == ""``) met het bestand als archief: een pdf
als soort ``pdf``, een afbeelding als ``screenshot``. Zo staan de opgeladen bestanden ook in Linkwarden (in
de velden ``pdf`` en ``image`` van de link), en tonen de viewer, de kaarten en de download ze zonder iets
nieuws.

De browser stuurt een bestand in stukken van hoogstens FILE_PART_BYTES (PUT .../{upload}/{n}), zodat de
standaardlimiet van nginx (client_max_body_size 1m) volstaat. Een stuk opnieuw sturen vervangt het, dus een
haperende verbinding mag het gewoon nog eens proberen. Het laatste verzoek (POST .../{upload}) kijkt of alle
stukken er zijn, leest aan de eerste bytes wat het is (niet aan de naam of aan wat de browser zegt) en zet de
stukken in PostgreSQL samen tot het archief, zonder het hele bestand in Python te laden. Wat van een
afgebroken upload blijft liggen, ruimt VaultX na STALE_AFTER op.

De naam van een bestand kan veel zeggen ("belastingaangifte.pdf"): de auditlog krijgt enkel de soort en de
grootte.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from uuid import UUID

from fastapi import status
from sqlalchemy import and_, case, delete, func, not_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app import plugins
from app.core.errors import InvalidOperationError, VaultXError
from app.core.i18n import _
from app.models import Link, LinkUploadPart
from app.models.base import new_uuid
from app.schemas.links import FILE_MAX_BYTES, FILE_MAX_PARTS, FILE_PART_BYTES, LinkFileIn
from app.services.icons import sniff_image
from app.services.links import LinksService

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.principal import Principal

PLUGIN = "links-bestanden"
# Zoveel bytes aan stukken mag één gebruiker tegelijk hebben liggen: twee bestanden van de maximale grootte.
MAX_PENDING_BYTES = 2 * FILE_MAX_BYTES
# Stukken van een upload die niet afgewerkt werd, verdwijnen daarna (bij het volgende stuk van iemand).
STALE_AFTER = timedelta(hours=12)
# Een pdf begint met %PDF-, ergens in de eerste 1024 bytes (zoals Acrobat het aanvaardt).
HEAD_BYTES = 1024
# De archiefsoorten die een bestand kan zijn.
FILE_KINDS = ("pdf", "screenshot")
IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpeg", "image/webp": "webp", "image/gif": "gif"}

ASSEMBLE = text(
    "INSERT INTO link_archives (id, link_id, kind, media_type, size, data, created_at) "
    "SELECT :id, :link_id, :kind, :media_type, :size, "
    "string_agg(data, ''::bytea ORDER BY idx), :now "
    "FROM link_upload_parts WHERE user_id = :user_id AND upload_id = :upload_id"
)


class FileTooLargeError(VaultXError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "file_too_large"


@dataclass(frozen=True)
class FileType:
    kind: str  # pdf | screenshot
    media_type: str
    ext: str


def active() -> bool:
    return plugins.is_enabled(PLUGIN)


def sniff(head: bytes) -> FileType | None:
    """Wat het bestand is, aan de eerste bytes: een pdf of een PNG-, JPEG-, WebP- of GIF-afbeelding."""
    if b"%PDF-" in head[:HEAD_BYTES]:
        return FileType("pdf", "application/pdf", "pdf")
    media = sniff_image(head)
    if media in IMAGE_EXT:
        return FileType("screenshot", media, IMAGE_EXT[media])
    return None


def is_file(link: Link) -> bool:
    """Een link zonder adres is een bewaard bestand (een gewone link heeft altijd een adres)."""
    return not link.url


def title_from(file_name: str) -> str:
    """De titel uit de bestandsnaam: zonder map en zonder extensie ("Factuur 2025.pdf" -> "Factuur 2025")."""
    name = PurePosixPath(file_name.replace("\\", "/")).name.strip()
    stem = name.rsplit(".", 1)[0].strip() if "." in name[1:] else name
    return stem or name


def ext_for(media_type: str) -> str:
    if media_type == "application/pdf":
        return "pdf"
    return IMAGE_EXT.get(media_type, "bin")


class LinkFiles:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _own(self, p: Principal, upload_id: UUID):
        return and_(LinkUploadPart.user_id == p.user.id, LinkUploadPart.upload_id == upload_id)

    async def put_part(
        self, p: Principal, upload_id: UUID, idx: int, data: bytes, now: datetime | None = None
    ) -> None:
        """Stuk ``idx`` van een upload bewaren (of vervangen)."""
        if not 0 <= idx < FILE_MAX_PARTS:
            raise InvalidOperationError(
                _("A file has at most {FILE_MAX_PARTS} parts", FILE_MAX_PARTS=FILE_MAX_PARTS)
            )
        if not data:
            raise InvalidOperationError(_("Empty part"))
        if len(data) > FILE_PART_BYTES:
            raise FileTooLargeError(_("A part may be at most {value} KB", value=FILE_PART_BYTES // 1024))
        now = now or datetime.now(UTC)
        await self.db.execute(delete(LinkUploadPart).where(LinkUploadPart.created_at < now - STALE_AFTER))
        this = and_(LinkUploadPart.upload_id == upload_id, LinkUploadPart.idx == idx)
        same_upload = case((LinkUploadPart.upload_id == upload_id, LinkUploadPart.size), else_=0)
        pending, upload = (
            await self.db.execute(
                select(
                    func.coalesce(func.sum(LinkUploadPart.size), 0),
                    func.coalesce(func.sum(same_upload), 0),
                ).where(LinkUploadPart.user_id == p.user.id, not_(this))
            )
        ).one()
        if upload + len(data) > FILE_MAX_BYTES:
            raise FileTooLargeError(
                _("A file may be at most {value} MB", value=FILE_MAX_BYTES // (1024 * 1024))
            )
        if pending + len(data) > MAX_PENDING_BYTES:
            raise FileTooLargeError(
                _("Too many parts of unfinished uploads are already waiting. Finish those or try again later")
            )
        stmt = pg_insert(LinkUploadPart).values(
            user_id=p.user.id, upload_id=upload_id, idx=idx, size=len(data), data=data, created_at=now
        )
        await self.db.execute(
            stmt.on_conflict_do_update(
                index_elements=["user_id", "upload_id", "idx"],
                set_={"size": stmt.excluded.size, "data": stmt.excluded.data, "created_at": now},
            )
        )
        await self.db.commit()

    async def cancel(self, p: Principal, upload_id: UUID) -> None:
        await self.db.execute(delete(LinkUploadPart).where(self._own(p, upload_id)))
        await self.db.commit()

    async def finish(
        self, p: Principal, upload_id: UUID, data: LinkFileIn, now: datetime | None = None
    ) -> Link:
        """De stukken samen bewaren als een nieuwe link zonder adres. Klopt er iets niet, dan zijn de stukken
        weg (de browser begint opnieuw)."""
        try:
            found = await self._check(p, upload_id, data)
        except VaultXError:
            # Er is nog niets geschreven: enkel de stukken weg.
            await self.cancel(p, upload_id)
            raise
        now = now or datetime.now(UTC)
        svc = LinksService(self.db)
        tags, _unused = await svc.resolve_tags(p.user.id, data.tags)
        link = Link(
            user_id=p.user.id,
            collection_id=data.collection_id,
            url="",
            name=(data.name.strip() or title_from(data.file_name) or _("File"))[:2000],
            description=data.description,
            pinned=data.pinned,
            source="manual",
            created_at=now,
            updated_at=now,
            tags=tags,
            archives=[],
        )
        self.db.add(link)
        await self.db.flush()
        await self.db.execute(
            ASSEMBLE,
            {
                "id": new_uuid(),
                "link_id": link.id,
                "kind": found.kind,
                "media_type": found.media_type,
                "size": data.size,
                "now": now,
                "user_id": p.user.id,
                "upload_id": upload_id,
            },
        )
        await self.db.execute(delete(LinkUploadPart).where(self._own(p, upload_id)))
        await svc._audit(
            p.actor,
            "links.link.create",
            "link",
            link.id,
            bestand="pdf" if found.kind == "pdf" else "afbeelding",
            grootte=data.size,
        )
        await self.db.commit()
        await self.db.refresh(link, attribute_names=["archives"])
        return link

    async def _check(self, p: Principal, upload_id: UUID, data: LinkFileIn) -> FileType:
        """Zijn alle stukken er, is het een pdf of afbeelding en bestaat de collectie? Enkel lezen."""
        rows = (
            await self.db.execute(
                select(LinkUploadPart.idx, LinkUploadPart.size)
                .where(self._own(p, upload_id))
                .order_by(LinkUploadPart.idx)
            )
        ).all()
        if [r.idx for r in rows] != list(range(data.parts)) or sum(r.size for r in rows) != data.size:
            raise InvalidOperationError(_("The file didn't arrive completely. Try again"))
        head = await self.db.scalar(
            select(func.substring(LinkUploadPart.data, 1, HEAD_BYTES)).where(
                self._own(p, upload_id), LinkUploadPart.idx == 0
            )
        )
        found = sniff(bytes(head or b""))
        if found is None:
            raise InvalidOperationError(
                _("Only a PDF or an image (PNG, JPEG, WebP or GIF) can be a file in Links")
            )
        if data.collection_id is not None:
            await LinksService(self.db)._collection(p, data.collection_id)
        return found
