"""Een notitie publiceren via een geheime link (backlog 263, plugin notities-publiceren).

Zoals Obsidian Publish, maar met een geheim adres: ``<publieke URL>/gepubliceerd#<token>``. Notities zijn
end-to-end versleuteld, dus de server kan er zelf geen pagina van maken: de browser van de eigenaar zet de
leesbare versie hier (titel en HTML, met de afbeeldingen als data:-adres erin). Enkel die versie is leesbaar
op de server; de notitie zelf, haar eigenschappen, bijlagen en versies blijven versleuteld. *Bijwerken*
vervangt de leesbare versie, met dezelfde link.

Het token staat na het #-teken, dus de browser stuurt het nooit mee als hij de pagina laadt (niet in een
access log, niet in een Referer); de pagina vraagt de inhoud op met een POST. VaultX bewaart enkel de
SHA-256 van het token: de link zie je één keer (*Nieuwe link* maakt een nieuwe en de oude werkt niet meer).
De publieke pagina zuivert de HTML opnieuw met DOMPurify voor ze iets toont: wat hier staat, komt van een
browser en wordt nooit zomaar vertrouwd. De auditlog krijgt nooit de titel, de tekst of het token.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.errors import ConflictError, InvalidOperationError, NotFoundError
from app.core.i18n import N_, _
from app.models import User, VaultNote, VaultNotePublication
from app.schemas.note_publish import (
    MAX_HTML_BYTES,
    PublicationOut,
    PublishCreate,
    PublishedNote,
    PublishIn,
)
from app.services.audit import AuditService
from app.services.link_shares import TOKEN, ShareExpiredError, token_hash
from app.services.principal import Principal

PLUGIN = "notities-publiceren"
# Zoveel gepubliceerde notities hoogstens per gebruiker (ook verlopen).
MAX_PUBLICATIONS = 200
UNKNOWN = N_("This page doesn't exist (any more): no longer published, or publishing is off.")
EXPIRED = N_("This page has expired.")
NOT_FOUND = N_("Note not found")
PUBLICATION_NOT_FOUND = N_("Publication not found")
# Wat de weergave van Notities nooit maakt (DOMPurify haalt het weg): komt het toch binnen, dan kwam de
# HTML niet uit VaultX. Tekst over HTML staat in een notitie als &lt;script&gt;, dus nooit vals alarm.
FORBIDDEN = re.compile(
    r"<\s*(script|iframe|object|embed|style|form|meta|base|link|frame|frameset)[\s/>]", re.IGNORECASE
)


def publication_url(base: str, token: str) -> str:
    return f"{base.rstrip('/')}/gepubliceerd#{token}"


def _out(pub: VaultNotePublication, now: datetime) -> PublicationOut:
    return PublicationOut(
        id=pub.id,
        note_id=pub.note_id,
        title=pub.title,
        size=pub.size,
        created_at=pub.created_at,
        updated_at=pub.updated_at,
        expires_at=pub.expires_at,
        expired=pub.expires_at <= now,
        open_count=pub.open_count,
        last_opened_at=pub.last_opened_at,
    )


def _clean(data: PublishIn) -> tuple[str, str, int]:
    title = " ".join(data.title.split())
    if not title:
        raise InvalidOperationError(_("Give the page a title."))
    size = len(data.html.encode())
    if size > MAX_HTML_BYTES:
        raise InvalidOperationError(
            _(
                "The page is too big ({value} kB, max. {value2} kB): fewer or smaller images.",
                value=size // 1024,
                value2=MAX_HTML_BYTES // 1024,
            )
        )
    found = FORBIDDEN.search(data.html)
    if found:
        raise InvalidOperationError(
            _(
                "The page contains <{value}>: the Notes rendering never makes that.",
                value=found.group(1).lower(),
            )
        )
    return title, data.html, size


class NotePublisher:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditService(db)

    async def _own(self, p: Principal, publication_id: UUID) -> VaultNotePublication:
        pub = await self.db.scalar(
            select(VaultNotePublication).where(
                VaultNotePublication.id == publication_id, VaultNotePublication.user_id == p.user.id
            )
        )
        if pub is None:
            raise NotFoundError(_(PUBLICATION_NOT_FOUND))
        return pub

    async def _record(self, p: Principal, action: str, note_id: UUID, **details: object) -> None:
        # Nooit de titel, de tekst, de link of het token: enkel welke notitie en hoe lang.
        await self.audit.record(action, p.actor, target_type="vault_note", target_id=note_id, details=details)

    async def list(self, p: Principal) -> list[PublicationOut]:
        rows = await self.db.scalars(
            select(VaultNotePublication)
            .where(VaultNotePublication.user_id == p.user.id)
            .order_by(VaultNotePublication.updated_at.desc(), VaultNotePublication.id)
        )
        now = datetime.now(UTC)
        return [_out(pub, now) for pub in rows]

    async def create(self, p: Principal, data: PublishCreate, base_url: str) -> tuple[PublicationOut, str]:
        note = await self.db.scalar(
            select(VaultNote).where(VaultNote.id == data.note_id, VaultNote.user_id == p.user.id)
        )
        if note is None:
            raise NotFoundError(_(NOT_FOUND))
        if note.deleted_at is not None:
            raise InvalidOperationError(_("This note is in the trash: restore it first."))
        title, html, size = _clean(data)
        existing = await self.db.scalar(
            select(VaultNotePublication.id).where(VaultNotePublication.note_id == note.id)
        )
        if existing is not None:
            raise ConflictError(_("This note is already published: choose Update or New link."))
        count = await self.db.scalar(
            select(func.count())
            .select_from(VaultNotePublication)
            .where(VaultNotePublication.user_id == p.user.id)
        )
        if (count or 0) >= MAX_PUBLICATIONS:
            raise InvalidOperationError(
                _(
                    "You already have {MAX_PUBLICATIONS} published notes. Take a few offline first.",
                    MAX_PUBLICATIONS=MAX_PUBLICATIONS,
                )
            )
        token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        pub = VaultNotePublication(
            user_id=p.user.id,
            note_id=note.id,
            token_hash=token_hash(token),
            title=title,
            html=html,
            size=size,
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(days=data.days),
            open_count=0,
        )
        self.db.add(pub)
        await self.db.flush()
        await self._record(p, "vault.note.publish", note.id, dagen=data.days, grootte=size)
        await self.db.commit()
        return _out(pub, now), publication_url(base_url, token)

    async def update(self, p: Principal, publication_id: UUID, data: PublishIn) -> PublicationOut:
        pub = await self._own(p, publication_id)
        title, html, size = _clean(data)
        now = datetime.now(UTC)
        pub.title, pub.html, pub.size = title, html, size
        pub.updated_at = now
        pub.expires_at = now + timedelta(days=data.days)
        await self._record(p, "vault.note.publish.update", pub.note_id, dagen=data.days, grootte=size)
        await self.db.commit()
        return _out(pub, now)

    async def new_link(self, p: Principal, publication_id: UUID, base_url: str) -> tuple[PublicationOut, str]:
        pub = await self._own(p, publication_id)
        token = secrets.token_urlsafe(32)
        pub.token_hash = token_hash(token)
        pub.open_count = 0
        pub.last_opened_at = None
        await self._record(p, "vault.note.publish.link", pub.note_id)
        await self.db.commit()
        return _out(pub, datetime.now(UTC)), publication_url(base_url, token)

    async def unpublish(self, p: Principal, publication_id: UUID) -> None:
        pub = await self._own(p, publication_id)
        await self._record(
            p,
            "vault.note.unpublish",
            pub.note_id,
            geopend=pub.open_count,
            verlopen=pub.expires_at <= datetime.now(UTC),
        )
        await self.db.delete(pub)
        await self.db.commit()

    async def open(self, token: str) -> PublishedNote:
        """De leesbare versie voor wie de link heeft (zonder login). Telt het openen."""
        if not TOKEN.fullmatch(token):
            raise NotFoundError(_(UNKNOWN))
        pub = await self.db.scalar(
            select(VaultNotePublication)
            .where(VaultNotePublication.token_hash == token_hash(token))
            .options(undefer(VaultNotePublication.html))
        )
        if pub is None:
            raise NotFoundError(_(UNKNOWN))
        now = datetime.now(UTC)
        if pub.expires_at <= now:
            raise ShareExpiredError(_(EXPIRED))
        owner = await self.db.get(User, pub.user_id)
        note = await self.db.get(VaultNote, pub.note_id)
        # In de prullenbak of van een uitgeschakeld account: niet tonen (terugzetten maakt ze weer zichtbaar).
        if owner is None or not owner.is_active or note is None or note.deleted_at is not None:
            raise NotFoundError(_(UNKNOWN))
        page = PublishedNote(
            title=pub.title, html=pub.html, updated_at=pub.updated_at, expires_at=pub.expires_at
        )
        await self.db.execute(
            update(VaultNotePublication)
            .where(VaultNotePublication.id == pub.id)
            .values(open_count=VaultNotePublication.open_count + 1, last_opened_at=now)
        )
        await self.db.commit()
        return page
