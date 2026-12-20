"""Links (fase 10): een bladwijzerbeheerder zoals Linkwarden.

Anders dan de kluis en de notities zijn links niet end-to-end versleuteld: archiveren,
zoeken in de tekst, RSS en publieke deellinks werken enkel als de server de URL en de
tekst kan lezen. Ze horen bij een VaultX-gebruiker, niet bij zijn kluis.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column, relationship

from app.models.base import Base, TimestampMixin, new_uuid, utcnow

link_tag_map = Table(
    "link_tag_map",
    Base.metadata,
    Column("link_id", UUID(as_uuid=True), ForeignKey("links.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "tag_id",
        UUID(as_uuid=True),
        ForeignKey("link_tags.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
)


class LinkCollection(TimestampMixin, Base):
    """Collectie (map) met links; collecties kunnen genest zijn."""

    __tablename__ = "link_collections"
    __table_args__ = (
        Index(
            "uq_link_collections_browser_bar",
            "user_id",
            unique=True,
            postgresql_where=text("browser_bar"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Een collectie verwijderen haalt ook haar subcollecties en links weg (zoals in Linkwarden).
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("link_collections.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    color: Mapped[str] = mapped_column(String(16), default="#0ea5e9")
    # Plugin links-bladwijzerbalk (migratie 0082): de collectie van de bladwijzerbalk van de browser
    # (hoogstens één per gebruiker) en de plaats in haar map (submappen en links door elkaar; leeg = na
    # de rest, op datum).
    browser_bar: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    position: Mapped[int | None] = mapped_column(Integer)


class LinkTag(Base):
    __tablename__ = "link_tags"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_link_tags_user_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Link(TimestampMixin, Base):
    __tablename__ = "links"
    # Backlog 206: full-text over de tekst van de pagina (migratie 0068, met de functie
    # vaultx_links_with_text die altijd deze index neemt; zie app/repositories/links.py).
    __table_args__ = (
        Index(
            "ix_links_text_fts",
            text("to_tsvector('simple'::regconfig, left(text_content, 100000))"),
            postgresql_using="gin",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Leeg = "Zonder collectie".
    collection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("link_collections.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    # Tekst van de pagina (uit een Linkwarden-archief of later zelf gearchiveerd), voor zoeken.
    text_content: Mapped[str | None] = deferred(mapped_column(Text))
    # Waar de link vandaan komt: manual | linkwarden | bookmarks.
    source: Mapped[str] = mapped_column(String(32), default="manual")
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Leeslijst (backlog 258, plugin links-leeslijst): wanneer je de link op Later lezen zette (leeg = niet op
    # de leeslijst) en wanneer je hem las (leeg = nog niet gelezen).
    read_later_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Plugin links-bladwijzerbalk: plaats in een map van de bladwijzerbalk (leeg = na de rest).
    position: Mapped[int | None] = mapped_column(Integer)

    tags: Mapped[list[LinkTag]] = relationship(secondary=link_tag_map, lazy="selectin", order_by=LinkTag.name)
    archives: Mapped[list["LinkArchive"]] = relationship(
        lazy="selectin", order_by="LinkArchive.kind", cascade="all, delete-orphan", passive_deletes=True
    )


class LinkArchive(Base):
    """Gearchiveerde versie van een link: screenshot, pdf, leesbare versie of volledige pagina."""

    __tablename__ = "link_archives"
    __table_args__ = (UniqueConstraint("link_id", "kind", name="uq_link_archives_link_kind"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    link_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("links.id", ondelete="CASCADE"), index=True
    )
    # screenshot | pdf | readable | page | preview. Een bestand dat als link bewaard is (een link zonder
    # adres, plugin links-bestanden) staat als pdf of, voor een afbeelding, als screenshot.
    kind: Mapped[str] = mapped_column(String(16))
    media_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LinkFeed(TimestampMixin, Base):
    """Een RSS- of Atom-feed die nieuwe items als link in een collectie zet (backlog 193, plugin
    links-rss). De links zelf blijven staan als je de feed niet meer volgt."""

    __tablename__ = "link_feeds"
    __table_args__ = (
        UniqueConstraint("user_id", "collection_id", "url", name="uq_link_feeds_user_collection_url"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Een collectie verwijderen haalt ook haar feeds weg.
    collection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("link_collections.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(String(255), default="")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Korte uitleg van de laatste fout (nl), leeg als het lukte. Mislukt het, dan wacht VaultX
    # langer voor de volgende poging (1, 2, 4, ... hoogstens 24 uur).
    last_error: Mapped[str | None] = mapped_column(Text)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    last_added: Mapped[int] = mapped_column(Integer, default=0)
    added_total: Mapped[int] = mapped_column(Integer, default=0)
    # Korte hashes van de adressen die de feed al gaf: een link die je verwijderde, komt niet terug.
    seen: Mapped[list[str]] = mapped_column(JSONB, default=list)


class LinkArchiveJob(Base):
    """Een link die VaultX nog als leesbare kopie moet bewaren (backlog 205, plugin links-archief):
    nieuwe links, als je dat aanzet. ``due_at`` leeg = opgegeven na 3 pogingen (of een mislukte poging
    met de hand); de fout staat dan bij de link tot je opnieuw probeert."""

    __tablename__ = "link_archive_jobs"

    link_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("links.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LinkCheck(Base):
    """Backlog 215 (plugin links-controle): antwoordt de link nog? ``due_at`` = wanneer ze opnieuw aan de
    beurt is (ook de lease terwijl een node ze nakijkt). ``status``: nieuw, ok, onbereikbaar (nog geen
    drie keer na elkaar), kapot of overgeslagen (een adres dat VaultX niet ophaalt)."""

    __tablename__ = "link_checks"

    link_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("links.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(16), default="nieuw", server_default="nieuw", index=True)
    http_status: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    broken_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), index=True
    )


class LinkArchiveSettings(Base):
    """Per gebruiker: nieuwe links automatisch bewaren (uit, zelf = links die je zelf toevoegt, alles =
    ook links uit RSS-feeds)."""

    __tablename__ = "link_archive_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    auto: Mapped[str] = mapped_column(String(16), default="uit")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LinkShare(Base):
    """Backlog 226 (plugin links-delen): een collectie delen via een geheime link, zoals de publieke
    collecties van Linkwarden. VaultX bewaart enkel de SHA-256 van het token; de link zelf zie je één
    keer. Een collectie verwijderen haalt ook haar deellinks weg."""

    __tablename__ = "link_shares"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    collection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("link_collections.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # Voor wie (enkel voor de eigenaar, nooit op de gedeelde pagina).
    label: Mapped[str] = mapped_column(String(200), default="")
    include_subcollections: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open_count: Mapped[int] = mapped_column(Integer, default=0)
    last_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LinkHighlight(TimestampMixin, Base):
    """Backlog 240 (plugin links-markeringen): een markering in de leesbare kopie van een link, zoals de
    highlights van Linkwarden. Het gemarkeerde stuk tekst, met wat ervoor en erna staat (``prefix`` en
    ``suffix``) en waar het ongeveer stond (``start``, in de tekst van de kopie): zo vindt Links het terug,
    ook als de kopie vernieuwd werd. Met een kleur en een notitie. Een link verwijderen haalt zijn
    markeringen mee weg."""

    __tablename__ = "link_highlights"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    link_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("links.id", ondelete="CASCADE"), index=True
    )
    color: Mapped[str] = mapped_column(String(16), default="geel")
    text: Mapped[str] = mapped_column(Text)
    prefix: Mapped[str] = mapped_column(String(64), default="")
    suffix: Mapped[str] = mapped_column(String(64), default="")
    start: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")


__all__ = [
    "Link",
    "LinkArchive",
    "LinkArchiveJob",
    "LinkArchiveSettings",
    "LinkCheck",
    "LinkCollection",
    "LinkHighlight",
    "LinkFeed",
    "LinkShare",
    "LinkTag",
    "link_tag_map",
]


class LinkUploadPart(Base):
    """Een stuk van een bestand dat als link bewaard wordt (backlog 253, plugin links-bestanden).

    De browser stuurt een bestand in stukken van hoogstens 768 KB, zodat de standaardlimiet van nginx
    (client_max_body_size 1m) volstaat en er geen eigen nginx-regel nodig is. Het laatste verzoek zet de
    stukken in PostgreSQL samen tot een archief van de nieuwe link en ruimt ze op; wat van een afgebroken
    upload blijft liggen, verdwijnt na een halve dag (app/services/link_files.py).
    """

    __tablename__ = "link_upload_parts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Door de browser gekozen (willekeurig); per gebruiker, dus een ander kan er niet aan.
    upload_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    idx: Mapped[int] = mapped_column(Integer, primary_key=True)
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LinkCollectionMember(Base):
    """Backlog 260 (plugin links-samenwerken): een collectie delen met een gebruiker of een team van je
    organisatie, met *Bekijken* (``view``) of *Bewerken* (``edit``), zoals de leden van een collectie in
    Linkwarden. Het geldt ook voor de subcollecties. Enkel de eigenaar beheert de leden; een collectie,
    gebruiker of team verwijderen haalt het lidmaatschap weg."""

    __tablename__ = "link_collection_members"
    __table_args__ = (
        CheckConstraint("num_nonnulls(user_id, team_id) = 1", name="one_member"),
        CheckConstraint("role IN ('view','edit')", name="role_valid"),
        Index(
            "uq_link_collection_members_user",
            "collection_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index(
            "uq_link_collection_members_team",
            "collection_id",
            "team_id",
            unique=True,
            postgresql_where=text("team_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    collection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("link_collections.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("teams.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(8))
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
