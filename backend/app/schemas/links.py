"""Links, collecties en tags (fase 10)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from app.schemas.common import ORMModel

COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"
MAX_URL = 8192
MAX_TAGS = 50
# Backlog 253 (plugin links-bestanden): een bestand komt in stukken van hoogstens zoveel bytes binnen, ruim
# onder de standaardlimiet van nginx (client_max_body_size 1m), en is hoogstens FILE_MAX_BYTES groot (zoals
# een archief uit een import). De webinterface gebruikt dezelfde getallen (frontend/src/links/fileUpload.ts).
FILE_PART_BYTES = 768 * 1024
FILE_MAX_BYTES = 100 * 1024 * 1024
FILE_MAX_PARTS = -(-FILE_MAX_BYTES // FILE_PART_BYTES)


def _clean_tags(tags: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for t in tags:
        t = " ".join(t.split()).lstrip("#")[:100]
        if t:
            seen.setdefault(t, None)
    return list(seen)


def _check_url(v: str) -> str:
    v = v.strip()
    scheme = v.split(":", 1)[0].lower() if ":" in v else ""
    # Geen javascript:/data:-links: die zouden in de webinterface code kunnen uitvoeren.
    if scheme not in {"http", "https", "ftp", "file", "mailto"}:
        raise ValueError("verwacht een http(s)-adres")
    return v


# Spaties eraf vóór de lengtecontrole: een naam van enkel spaties is geen naam.
CollectionName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class CollectionIn(BaseModel):
    name: CollectionName
    description: str = Field("", max_length=10_000)
    color: str = Field("#0ea5e9", pattern=COLOR_PATTERN)
    parent_id: UUID | None = None


class CollectionUpdate(BaseModel):
    name: CollectionName | None = None
    description: str | None = Field(None, max_length=10_000)
    color: str | None = Field(None, pattern=COLOR_PATTERN)
    # Expliciet null = naar het hoogste niveau; weglaten = niet verplaatsen.
    parent_id: UUID | None = None


class CollectionOut(ORMModel):
    id: UUID
    parent_id: UUID | None
    name: str
    description: str
    color: str
    created_at: datetime
    updated_at: datetime
    link_count: int = 0


class TagOut(BaseModel):
    id: UUID
    name: str
    link_count: int = 0


class TagRename(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class LinkIn(BaseModel):
    url: str = Field(min_length=1, max_length=MAX_URL)
    name: str = Field("", max_length=2000)
    description: str = Field("", max_length=20_000)
    collection_id: UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)
    pinned: bool = False
    # Plugin links-leeslijst (backlog 258): meteen op de leeslijst; genegeerd als de plugin uit staat.
    read_later: bool = False

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        return _check_url(v)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return _clean_tags(v)


class LinkUpdate(BaseModel):
    url: str | None = Field(None, min_length=1, max_length=MAX_URL)
    name: str | None = Field(None, max_length=2000)
    description: str | None = Field(None, max_length=20_000)
    collection_id: UUID | None = None
    tags: list[str] | None = Field(None, max_length=MAX_TAGS)
    pinned: bool | None = None

    @field_validator("url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return None if v is None else _check_url(v)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_tags(v)


class LinkFileIn(BaseModel):
    """Backlog 253: de stukken 0..parts-1 samen bewaren als link zonder adres. ``size`` = de grootte van het
    hele bestand (een controle dat alles binnen is); ``file_name`` = de naam op je computer, de titel als
    ``name`` leeg is (zonder extensie)."""

    parts: int = Field(ge=1, le=FILE_MAX_PARTS)
    size: int = Field(ge=1, le=FILE_MAX_BYTES)
    file_name: str = Field("", max_length=255)
    name: str = Field("", max_length=2000)
    description: str = Field("", max_length=20_000)
    collection_id: UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)
    pinned: bool = False

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return _clean_tags(v)


# Backlog 210: zoveel links hoogstens in één bulkactie (de webinterface laadt er 50 per keer).
MAX_BULK = 1000
# later en read: plugin links-leeslijst (backlog 258), op de leeslijst zetten en gelezen.
LinkBulkAction = Literal["move", "tag", "untag", "pin", "unpin", "delete", "later", "read"]


class LinkBulk(BaseModel):
    """Meerdere links tegelijk (backlog 210): verplaatsen, tags toevoegen of weghalen, vastpinnen of
    losmaken, verwijderen, en met de plugin links-leeslijst op de leeslijst zetten of gelezen (258). Alles
    of niets: is één link niet (meer) van jou, dan verandert er niets."""

    ids: list[UUID] = Field(min_length=1, max_length=MAX_BULK)
    action: LinkBulkAction
    collection_id: UUID | None = Field(None, description="Bij move: de collectie; leeg = zonder collectie")
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS, description="Bij tag en untag")

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return _clean_tags(v)

    @model_validator(mode="after")
    def _needs_tags(self) -> "LinkBulk":
        if self.action in ("tag", "untag") and not self.tags:
            raise ValueError("Geef minstens één tag")
        return self


class LinkBulkResult(BaseModel):
    changed: int = Field(
        description="Hoeveel links echt veranderden (al in die collectie of met die tag telt niet)"
    )


class ArchiveOut(ORMModel):
    kind: str
    media_type: str
    size: int
    created_at: datetime


class LinkSnippetPart(BaseModel):
    """Een stuk van de tekst rond een treffer (backlog 206): ``hit`` = het gezochte woord."""

    text: str
    hit: bool


class LinkHighlightMatch(BaseModel):
    """Backlog 244: de markering waarin een gezocht woord staat (plugin links-markeringen), met het stuk
    tekst (of de notitie, ``in_note``) rond de treffers."""

    id: UUID
    color: Literal["geel", "groen", "blauw", "roze"]
    in_note: bool
    parts: list[LinkSnippetPart]


class LinkOut(ORMModel):
    id: UUID
    url: str
    name: str
    description: str
    collection_id: UUID | None
    pinned: bool
    source: str
    tags: list[str]
    archives: list[ArchiveOut]
    created_at: datetime
    updated_at: datetime
    imported_at: datetime | None
    # Plugin links-archief (backlog 205): de leesbare kopie wacht nog, of bewaren lukte niet (met de fout).
    archive_status: Literal["wachtrij", "mislukt"] | None = None
    archive_error: str | None = None
    # Backlog 206: bij een zoekterm het stukje tekst van de pagina rond de treffers (anders leeg).
    snippet: list[LinkSnippetPart] | None = None
    # Plugin links-controle (backlog 215): de link is kapot, met de reden en sinds wanneer.
    check_status: Literal["kapot"] | None = None
    check_reason: str | None = None
    check_since: datetime | None = None
    # Plugin links-markeringen (backlog 240): hoeveel markeringen in de leesbare kopie.
    highlight_count: int = 0
    # Backlog 244: bij een zoekterm die in een markering staat, die markering (anders leeg).
    highlight_match: LinkHighlightMatch | None = None
    # Plugin links-leeslijst (backlog 258): wanneer op Later lezen gezet (leeg = niet op de leeslijst) en
    # wanneer gelezen (leeg = nog niet). Met de plugin uit altijd leeg.
    read_later_at: datetime | None = None
    read_at: datetime | None = None

    @field_validator("tags", mode="before")
    @classmethod
    def _tag_names(cls, v: object) -> object:
        return [t if isinstance(t, str) else t.name for t in v]  # type: ignore[union-attr]


class LinkPage(BaseModel):
    items: list[LinkOut]
    total: int
    limit: int
    offset: int


class LinkDuplicateGroup(BaseModel):
    """Backlog 248 (plugin links-dubbels): links die op hetzelfde adres uitkomen."""

    key: str = Field(description="Het opgeschoonde adres waarop ze uitkomen")
    keep: UUID = Field(description="Voorstel om te houden: vastgepind, dan in een collectie, dan de oudste")
    links: list[LinkOut]


class LinkDuplicates(BaseModel):
    groups: list[LinkDuplicateGroup]
    total_groups: int
    total_links: int = Field(description="Links in alle groepen samen (ook die niet getoond zijn)")
    truncated: bool = Field(description="Er zijn meer groepen dan getoond; na samenvoegen volgen de andere")


class LinkMergeIn(BaseModel):
    keep: UUID
    remove: list[UUID] = Field(min_length=1, max_length=100)


class LinkMergeResult(BaseModel):
    kept: LinkOut | None = Field(None, description="De link die bleef (enkel bij één groep)")
    groups: int
    removed: int
    tags_added: int
    highlights_moved: int
    archives_moved: int
    remaining: int = Field(0, description="Alles samenvoegen: hoeveel groepen er nog over zijn")


class InvullerLookupIn(BaseModel):
    """Backlog 211: VaultX Invuller vraagt of de pagina al in Links staat (POST: het adres van de
    pagina komt zo niet in de logs van de webserver)."""

    url: str = Field(min_length=1, max_length=MAX_URL)


class InvullerLink(BaseModel):
    """Een link zoals VaultX Invuller hem toont en bewerkt (geen archieven of tekst)."""

    id: UUID
    url: str
    name: str
    description: str
    collection_id: UUID | None
    tags: list[str]
    pinned: bool
    created_at: datetime
    exact: bool = Field(True, description="False: enkel een / op het einde of het #-deel verschilt")

    @field_validator("tags", mode="before")
    @classmethod
    def _tag_names(cls, v: object) -> object:
        # Op naam, zoals de webinterface ze toont (ook net na bewaren, in de volgorde van het formulier).
        names = [t if isinstance(t, str) else t.name for t in v]  # type: ignore[union-attr]
        return sorted(names, key=str.lower)


class InvullerCollection(BaseModel):
    id: UUID
    name: str
    parent_id: UUID | None


class InvullerLookup(BaseModel):
    items: list[InvullerLink] = Field(description="Links met dit adres (hoogstens 5), het exacte eerst")
    collections: list[InvullerCollection]
    tags: list[str] = Field(description="De meest gebruikte tags, als suggesties")


class QuickLink(BaseModel):
    """Wat de snelkiezer (Ctrl+O) van een link nodig heeft: geen beschrijving, tekst of archieven."""

    id: UUID
    name: str
    url: str
    tags: list[str]
    collection_id: UUID | None
    pinned: bool
    # Backlog 253: een bestand (link zonder adres) opent als dit archief: pdf of screenshot (een afbeelding).
    file: Literal["pdf", "screenshot"] | None = None


class QuickLinks(BaseModel):
    items: list[QuickLink]
    # Meer links dan QUICK_MAX: enkel de nieuwste staan erin.
    truncated: bool


LinkSort = Literal["newest", "oldest", "name", "name_desc"]


class LinkImportIn(BaseModel):
    format: Literal["linkwarden", "bookmarks", "raindrop", "pocket"]
    # De inhoud van het bestand: JSON van Linkwarden of VaultX, HTML-bladwijzers van een browser of de
    # CSV-export van Raindrop.io of Pocket (backlog 280).
    data: str = Field(min_length=1)


class ImportResult(BaseModel):
    collections_created: int
    links_created: int
    links_updated: int
    tags_created: int
    archives_added: int
    skipped: int
    warnings: list[str] = []
    # Plugin links-markeringen (backlog 243): markeringen uit een VaultX-export of Linkwarden-database.
    highlights_added: int = 0


def _check_feed_url(v: str) -> str:
    v = v.strip()
    if v.split(":", 1)[0].lower() not in {"http", "https"} or "://" not in v:
        raise ValueError("verwacht een http(s)-adres van een feed of site")
    return v


class FeedIn(BaseModel):
    """RSS-feed volgen (backlog 193): het adres van de feed, of van een site die er een aanwijst."""

    url: str = Field(min_length=1, max_length=MAX_URL)
    collection_id: UUID
    name: str = Field("", max_length=255)

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        return _check_feed_url(v)


class FeedUpdate(BaseModel):
    name: str | None = Field(None, max_length=255)
    collection_id: UUID | None = None


class FeedOut(ORMModel):
    id: UUID
    collection_id: UUID
    url: str
    name: str
    last_checked_at: datetime | None
    last_ok_at: datetime | None
    last_error: str | None
    fail_count: int
    last_added: int
    added_total: int
    created_at: datetime
    next_check_at: datetime | None = None


class FeedCreated(BaseModel):
    feed: FeedOut
    added: int


class OpmlImportIn(BaseModel):
    """Backlog 272: feeds uit een OPML-bestand van een andere lezer."""

    opml: str = Field(min_length=1, max_length=1_100_000, description="De inhoud van het OPML-bestand")
    collection_id: UUID = Field(description="Hierin komen de feeds (en de mappen als subcollecties)")
    folders: bool = Field(True, description="Mappen uit het bestand als subcollecties")


class OpmlSkipped(BaseModel):
    name: str
    reason: str


class OpmlImportOut(BaseModel):
    added: int = Field(description="Zoveel feeds volgt VaultX nu; ze worden binnen 5 minuten opgehaald")
    skipped: list[OpmlSkipped]
    collections_created: int


class ArchiveSettingsIn(BaseModel):
    """Leesbare kopie (backlog 205): nieuwe links automatisch bewaren? uit, zelf (links die je zelf
    toevoegt) of alles (ook links uit RSS-feeds)."""

    auto: Literal["uit", "zelf", "alles"]


class ArchiveSettingsOut(BaseModel):
    auto: Literal["uit", "zelf", "alles"]
    # Links die nog bewaard worden, en links waarbij het niet lukte.
    wachtrij: int
    mislukt: int


class ArchiveRetried(BaseModel):
    aantal: int


class LinkCheckSummary(BaseModel):
    """Backlog 215: hoeveel van mijn links kapot zijn (plugin links-controle)."""

    kapot: int
    onbereikbaar: int = Field(description="Nog geen drie keer na elkaar onbereikbaar")
    overgeslagen: int = Field(description="Adressen die VaultX niet ophaalt (LAN, geen http of https)")
    nagekeken: int
    links: int


class LinkReadingIn(BaseModel):
    """Backlog 258 (plugin links-leeslijst): de leesstand van een link. Eerst ``later``, dan ``read``."""

    later: bool | None = Field(
        None,
        description="True = op de leeslijst (een gelezen link wordt weer ongelezen); False = eraf",
    )
    read: bool | None = Field(None, description="True = gelezen; False = ongelezen")

    @model_validator(mode="after")
    def _something(self) -> "LinkReadingIn":
        if self.later is None and self.read is None:
            raise ValueError("Geef later of read")
        return self


class LinkReadingSummary(BaseModel):
    later: int = Field(description="Op de leeslijst: op Later lezen gezet en nog niet gelezen")
    read: int = Field(description="Gelezen")
