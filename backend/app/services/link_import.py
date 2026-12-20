"""Links importeren (fase 10): Linkwarden-export, browserbladwijzers, VaultX-export, de CSV-export van
Raindrop.io en Pocket (backlog 280) en rechtstreeks uit een Linkwarden-database (zie app.cli
import-linkwarden). Markeringen in de leesbare
kopie (plugin links-markeringen, backlog 243) komen mee uit een VaultX-export en een Linkwarden-database.

Elke bron wordt eerst omgezet naar een neutrale structuur (ImportData) en daarna op één
manier in VaultX gezet. Opnieuw importeren is veilig: een collectie met dezelfde naam op
dezelfde plaats wordt hergebruikt en een link met dezelfde URL in dezelfde collectie wordt
aangevuld (tags, vastgepind, ontbrekende archieven) in plaats van verdubbeld.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperationError
from app.core.i18n import _
from app.models import Link, LinkArchive, LinkCollection, LinkHighlight, LinkTag
from app.repositories import LinkCollectionRepository, LinkRepository
from app.schemas.link_highlights import CONTEXT, MAX_NOTE, MAX_TEXT
from app.schemas.links import ImportResult, _check_url, _clean_tags
from app.services import link_files, link_highlights, link_reading
from app.services.audit import AuditService
from app.services.links import LinksService
from app.services.principal import Actor

MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
# Bij grote imports met archieven tussentijds committen, zodat niet alles in het geheugen blijft.
COMMIT_EVERY_BYTES = 200 * 1024 * 1024


@dataclass
class ImportArchive:
    kind: str
    media_type: str
    load: Callable[[], bytes | None]


@dataclass
class ImportHighlight:
    """Een markering in de leesbare kopie (plugin links-markeringen)."""

    text: str
    prefix: str = ""
    suffix: str = ""
    start: int = 0
    color: str = "geel"
    note: str = ""
    created_at: datetime | None = None


HIGHLIGHT_COLORS = ("geel", "groen", "blauw", "roze")


def make_highlight(
    text: Any,
    *,
    prefix: Any = "",
    suffix: Any = "",
    start: Any = 0,
    color: Any = "geel",
    note: Any = "",
    created_at: Any = None,
) -> ImportHighlight | None:
    """Een markering uit een bestand of database, of None als ze niet bruikbaar is (geen tekst)."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        begin = max(0, min(int(start or 0), 50_000_000))
    except (TypeError, ValueError):
        begin = 0
    return ImportHighlight(
        text=text[:MAX_TEXT],
        prefix=prefix[-CONTEXT:] if isinstance(prefix, str) else "",
        suffix=suffix[:CONTEXT] if isinstance(suffix, str) else "",
        start=begin,
        color=color if color in HIGHLIGHT_COLORS else "geel",
        note=note.strip()[:MAX_NOTE] if isinstance(note, str) else "",
        created_at=parse_datetime(created_at),
    )


@dataclass
class ImportCollection:
    key: str
    name: str
    parent: str | None = None
    description: str = ""
    color: str | None = None
    created_at: datetime | None = None


@dataclass
class ImportLink:
    url: str
    name: str = ""
    description: str = ""
    collection: str | None = None
    tags: list[str] = field(default_factory=list)
    pinned: bool = False
    created_at: datetime | None = None
    text_content: str | None = None
    archives: list[ImportArchive] = field(default_factory=list)
    highlights: list[ImportHighlight] = field(default_factory=list)
    # Plugin links-leeslijst (backlog 258): uit een export van VaultX.
    read_later_at: datetime | None = None
    read_at: datetime | None = None


@dataclass
class ImportData:
    source: str
    collections: list[ImportCollection] = field(default_factory=list)
    links: list[ImportLink] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Links die het lezen al oversloeg (een opgeladen bestand zonder het bestand), voor ImportResult.skipped.
    skipped: int = 0


def parse_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        if isinstance(value, int | float) or (isinstance(value, str) and value.isdigit()):
            n = float(value)
            # Bladwijzers: seconden, soms microseconden (Chrome) of milliseconden.
            while n > 1e11:
                n /= 1000
            return datetime.fromtimestamp(n, UTC)
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None


def _color(value: Any) -> str | None:
    if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
        try:
            int(value[1:], 16)
            return value.lower()
        except ValueError:
            return None
    return None


# Linkwarden-export (Instellingen > Data > Export Data)


def parse_linkwarden_json(raw: str) -> ImportData:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InvalidOperationError(
            _("Not valid JSON: {msg} (line {lineno})", msg=exc.msg, lineno=exc.lineno)
        ) from exc
    if isinstance(data, dict) and data.get("format") == "vaultx-links":
        return parse_vaultx_json(data)
    cols = data.get("collections") if isinstance(data, dict) else data
    if not isinstance(cols, list):
        raise InvalidOperationError(
            _("This doesn't look like a Linkwarden export: a list 'collections' is missing")
        )
    out = ImportData(source="linkwarden")
    ids = {str(c["id"]) for c in cols if isinstance(c, dict) and c.get("id") is not None}
    pinned_ids: set[str] = set()
    pinned_urls: set[str] = set()
    if isinstance(data, dict):
        for pl in data.get("pinnedLinks") or []:
            if isinstance(pl, dict):
                if pl.get("id") is not None:
                    pinned_ids.add(str(pl["id"]))
                elif pl.get("url"):
                    pinned_urls.add(pl["url"])
    for i, c in enumerate(cols):
        if not isinstance(c, dict):
            continue
        key = str(c["id"]) if c.get("id") is not None else f"#{i}"
        parent = str(c["parentId"]) if c.get("parentId") is not None else None
        out.collections.append(
            ImportCollection(
                key=key,
                name=(c.get("name") or _("Untitled")).strip()[:255] or _("Untitled"),
                parent=parent if parent in ids else None,
                description=c.get("description") or "",
                color=_color(c.get("color")),
                created_at=parse_datetime(c.get("createdAt")),
            )
        )
        for link in c.get("links") or []:
            if not isinstance(link, dict):
                continue
            url = link.get("url")
            if not url:
                out.skipped += 1
                out.warnings.append(
                    _(
                        (
                            "Skipped: '{value}' is an uploaded file; that isn't in a Linkwarden export "
                            "(the import from the Linkwarden database does bring it along)"
                        ),
                        value=link.get("name") or "?",
                    )
                )
                continue
            out.links.append(
                ImportLink(
                    url=url,
                    name=link.get("name") or "",
                    description=link.get("description") or "",
                    collection=key,
                    tags=[t["name"] for t in link.get("tags") or [] if isinstance(t, dict) and t.get("name")],
                    pinned=str(link.get("id")) in pinned_ids or url in pinned_urls,
                    created_at=parse_datetime(link.get("importDate") or link.get("createdAt")),
                    text_content=link.get("textContent") or None,
                )
            )
    return out


def parse_vaultx_json(data: dict[str, Any]) -> ImportData:
    out = ImportData(source="vaultx")
    for c in data.get("collections") or []:
        out.collections.append(
            ImportCollection(
                key=str(c["id"]),
                name=(str(c.get("name") or "").strip()[:255]) or _("Untitled"),
                parent=c.get("parent_id"),
                description=c.get("description") or "",
                color=_color(c.get("color")),
                created_at=parse_datetime(c.get("created_at")),
            )
        )
    for link in data.get("links") or []:
        if not link.get("url"):
            # Een bewaard bestand (backlog 253): het bestand zelf zit niet in een export.
            out.skipped += 1
            out.warnings.append(
                _(
                    "Skipped: '{value}' is a file; that isn't in a VaultX export",
                    value=link.get("name") or "?",
                )
            )
            continue
        marks = [
            make_highlight(
                h.get("text"),
                prefix=h.get("prefix"),
                suffix=h.get("suffix"),
                start=h.get("start"),
                color=h.get("color"),
                note=h.get("note"),
                created_at=h.get("created_at"),
            )
            for h in link.get("highlights") or []
            if isinstance(h, dict)
        ]
        out.links.append(
            ImportLink(
                url=link.get("url") or "",
                name=link.get("name") or "",
                description=link.get("description") or "",
                collection=link.get("collection_id"),
                tags=list(link.get("tags") or []),
                pinned=bool(link.get("pinned")),
                created_at=parse_datetime(link.get("created_at")),
                highlights=[m for m in marks if m is not None],
                read_later_at=parse_datetime(link.get("read_later_at")),
                read_at=parse_datetime(link.get("read_at")),
            )
        )
    return out


# Browserbladwijzers (Netscape-formaat: Edge, Chrome, Firefox, ook Linkwarden en Pocket)

BOOKMARKS_ROOT = "Geïmporteerde bladwijzers"


class _BookmarkParser(HTMLParser):
    def __init__(self, out: ImportData) -> None:
        super().__init__(convert_charrefs=True)
        self.out = out
        self.stack: list[str] = ["root"]
        self.pending_folder: ImportCollection | None = None
        self.capture: str | None = None  # "folder" | "link" | "desc"
        self.text: list[str] = []
        self.current: ImportLink | None = None
        self.last_link: ImportLink | None = None
        self.counter = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): v or "" for k, v in attrs}
        self._end_desc()
        if tag == "h3":
            self.counter += 1
            self.pending_folder = ImportCollection(
                key=f"f{self.counter}",
                name="",
                parent=self.stack[-1],
                created_at=parse_datetime(a.get("add_date")),
            )
            self.capture, self.text = "folder", []
        elif tag == "dl":
            if self.pending_folder is not None:
                self.stack.append(self.pending_folder.key)
                self.pending_folder = None
            else:
                self.stack.append(self.stack[-1])
        elif tag == "a" and a.get("href"):
            tags = [t.strip() for t in (a.get("tags") or "").split(",")]
            self.current = ImportLink(
                url=a["href"],
                collection=self.stack[-1],
                tags=[t for t in tags if t],
                created_at=parse_datetime(a.get("add_date")),
            )
            self.capture, self.text = "link", []
        elif tag == "dd" and self.last_link is not None:
            self.capture, self.text = "desc", []

    def handle_endtag(self, tag: str) -> None:
        if tag == "h3" and self.capture == "folder" and self.pending_folder is not None:
            self.pending_folder.name = " ".join("".join(self.text).split())[:255] or _("Untitled")
            self.out.collections.append(self.pending_folder)
            self.capture = None
        elif tag == "a" and self.capture == "link" and self.current is not None:
            self.current.name = " ".join("".join(self.text).split())
            self.out.links.append(self.current)
            self.last_link, self.current, self.capture = self.current, None, None
        elif tag == "dl":
            self._end_desc()
            if len(self.stack) > 1:
                self.stack.pop()

    def handle_data(self, data: str) -> None:
        if self.capture:
            self.text.append(data)

    def _end_desc(self) -> None:
        if self.capture == "desc" and self.last_link is not None:
            self.last_link.description = "".join(self.text).strip()
            self.last_link = None
            self.capture = None

    def close(self) -> None:
        super().close()
        self._end_desc()


def parse_bookmarks_html(raw: str) -> ImportData:
    out = ImportData(source="bookmarks")
    parser = _BookmarkParser(out)
    parser.feed(raw)
    parser.close()
    if not out.links:
        raise InvalidOperationError(_("No bookmarks found; expected an HTML export from your browser"))
    # Alles komt onder één collectie, de mappen van de browser worden subcollecties.
    out.collections.insert(0, ImportCollection(key="root", name=BOOKMARKS_ROOT))
    return out


# Raindrop.io en Pocket (CSV, backlog 280)

RAINDROP_ROOT = "Raindrop.io"
POCKET_ROOT = "Pocket"
MAX_CSV_ROWS = 100_000
CSV_SOURCES = {"raindrop": "Raindrop.io", "pocket": "Pocket"}
_YES = {"true", "1", "yes", "y", "ja"}


def _csv_rows(raw: str) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """De kolomnamen (in kleine letters) en de rijen met hun regelnummer; lege regels vallen weg."""
    reader = csv.reader(io.StringIO(raw.lstrip("\ufeff"), newline=""))
    rows: list[tuple[int, dict[str, str]]] = []
    try:
        header = next(reader, None)
        if not header:
            raise InvalidOperationError(_("The file is empty"))
        names = [h.strip().lower() for h in header]
        for values in reader:
            if not any(v.strip() for v in values):
                continue
            if len(rows) == MAX_CSV_ROWS:
                raise InvalidOperationError(
                    _("Too many lines: at most {MAX_CSV_ROWS} links per file", MAX_CSV_ROWS=MAX_CSV_ROWS)
                )
            rows.append((reader.line_num, dict(zip(names, values, strict=False))))
    except csv.Error as exc:
        raise InvalidOperationError(
            _("Not a valid CSV (line {line_num}): {exc}", line_num=reader.line_num, exc=exc)
        ) from exc
    return names, rows


def _split(value: str, separators: str) -> list[str]:
    parts = [value]
    for sep in separators:
        parts = [piece for part in parts for piece in part.split(sep)]
    return [p.strip() for p in parts if p.strip()]


def _field(row: dict[str, str], name: str) -> str:
    return (row.get(name) or "").strip()


def _name(row: dict[str, str], url: str) -> str:
    """De titel; Pocket en Raindrop.io zetten het adres als titel als er geen is."""
    title = _field(row, "title")
    return "" if title == url else title


def _parse_raindrop(rows: list[tuple[int, dict[str, str]]]) -> ImportData:
    """Raindrop.io > Instellingen > Backups/Export > CSV: id, title, note, excerpt, url, folder, tags (met
    komma's), created (ISO 8601), cover, highlights, favorite (true/false). Ook het CSV-formaat dat
    Raindrop.io zelf importeert (folder met / voor submappen, created als Unix-tijd) werkt."""
    out = ImportData(source="raindrop")
    out.collections.append(ImportCollection(key="root", name=RAINDROP_ROOT))
    known = {"root"}
    trash = 0
    for line, row in rows:
        url = _field(row, "url")
        if not url:
            out.skipped += 1
            out.warnings.append(_("Skipped: line {line} has no address", line=line))
            continue
        folders = [part[:255] for part in _split(_field(row, "folder"), "/")]
        if folders and folders[0].lower() == "trash":
            trash += 1
            continue
        if folders and folders[0].lower() == "unsorted":
            folders = folders[1:]
        parent = "root"
        for depth, folder in enumerate(folders, start=1):
            key = "root/" + "/".join(folders[:depth])
            if key not in known:
                known.add(key)
                out.collections.append(ImportCollection(key=key, name=folder, parent=parent))
            parent = key
        description = _field(row, "note") or _field(row, "excerpt")
        marks = _field(row, "highlights")
        if marks:
            description = _(
                "{description}\n\nHighlights from Raindrop.io:\n{marks}", description=description, marks=marks
            ).strip()
        out.links.append(
            ImportLink(
                url=url,
                name=_name(row, url),
                description=description,
                collection=parent,
                tags=_split(_field(row, "tags"), ","),
                pinned=_field(row, "favorite").lower() in _YES,
                created_at=parse_datetime(_field(row, "created")),
            )
        )
    if trash:
        out.skipped += trash
        out.warnings.append(_("{trash} links from the Raindrop.io trash skipped", trash=trash))
    return out


def _parse_pocket(rows: list[tuple[int, dict[str, str]]]) -> ImportData:
    """Pocket (export als zip met part_000000.csv, ...): title, url, time_added (Unix-tijd), tags (met |),
    status (unread of archive). Ongelezen komt op de leeslijst, gearchiveerd bij Gelezen (plugin
    links-leeslijst); Pocket bewaart niet wanneer je iets las, dus geldt het tijdstip van bewaren."""
    out = ImportData(source="pocket")
    out.collections.append(ImportCollection(key="root", name=POCKET_ROOT))
    now = datetime.now(UTC)
    for line, row in rows:
        url = _field(row, "url")
        if not url:
            out.skipped += 1
            out.warnings.append(_("Skipped: line {line} has no address", line=line))
            continue
        added = parse_datetime(_field(row, "time_added"))
        link = ImportLink(
            url=url,
            name=_name(row, url),
            collection="root",
            tags=_split(_field(row, "tags"), "|,"),
            pinned=_field(row, "favorite").lower() in _YES,
            created_at=added,
        )
        status = _field(row, "status").lower()
        if status in {"unread", "archive", "archived"}:
            link.read_later_at = added or now
        if status in {"archive", "archived"}:
            link.read_at = added or now
        out.links.append(link)
    return out


def parse_links_csv(raw: str, chosen: str) -> ImportData:
    """Een CSV-export van Raindrop.io of Pocket. Welke van de twee het is, zeggen de kolommen (Pocket heeft
    ``time_added``); koos je de andere, dan staat dat bij de meldingen."""
    names, rows = _csv_rows(raw)
    if "url" not in names:
        raise InvalidOperationError(
            _("No column 'url' found; expected a CSV export from Raindrop.io or Pocket")
        )
    kind = "pocket" if "time_added" in names else "raindrop"
    out = _parse_pocket(rows) if kind == "pocket" else _parse_raindrop(rows)
    if not out.links:
        raise InvalidOperationError(_("No links found in this file"))
    if kind != chosen and chosen in CSV_SOURCES:
        out.warnings.insert(
            0,
            _(
                "This is an export from {value}, not from {value2}; it was read as such",
                value=CSV_SOURCES[kind],
                value2=CSV_SOURCES[chosen],
            ),
        )
    return out


# In VaultX zetten


def _media_ok(a: ImportArchive) -> bool:
    return a.kind in {"screenshot", "pdf", "readable", "page", "preview"}


def _key(collection_id: UUID | None, url: str, name: str, created_at: datetime) -> tuple[Any, ...]:
    """Wanneer een geïmporteerde link er al is: hetzelfde adres in dezelfde collectie. Een bestand (geen
    adres, backlog 253) heeft enkel zijn titel en datum: opnieuw importeren uit dezelfde database maakt het
    zo niet dubbel, en twee bestanden met dezelfde naam blijven twee."""
    return (collection_id, url) if url else (collection_id, "", name, created_at)


class LinkImporter:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.svc = LinksService(db)
        self.collections = LinkCollectionRepository(db)
        self.links = LinkRepository(db)

    async def apply(self, user_id: UUID, actor: Actor, data: ImportData) -> ImportResult:
        res = ImportResult(
            collections_created=0,
            links_created=0,
            links_updated=0,
            tags_created=0,
            archives_added=0,
            skipped=data.skipped,
            warnings=list(data.warnings),
        )
        now = datetime.now(UTC)
        marks_on = link_highlights.active()
        reading_on = link_reading.active()
        marks_off = 0  # markeringen die niet mee konden: de plugin staat uit
        files_on = link_files.active()
        files_off = 0  # opgeladen bestanden die niet mee konden: de plugin links-bestanden staat uit
        reading_off = 0  # links met een leesstand die niet mee kon: de plugin links-leeslijst staat uit

        existing = await self.collections.for_user(user_id)
        by_place: dict[tuple[UUID | None, str], LinkCollection] = {(c.parent_id, c.name): c for c in existing}
        known = {c.key for c in data.collections}
        resolved: dict[str, UUID] = {}
        pending = list(data.collections)
        # Ouders eerst; een cyclus of verdwenen ouder komt op het hoogste niveau.
        while pending:
            progressed = False
            rest = []
            for c in pending:
                if c.parent is not None and c.parent in known and c.parent not in resolved:
                    rest.append(c)
                    continue
                parent_id = resolved.get(c.parent) if c.parent else None
                hit = by_place.get((parent_id, c.name))
                if hit is None:
                    hit = self.collections.add(
                        LinkCollection(
                            user_id=user_id,
                            parent_id=parent_id,
                            name=c.name,
                            description=c.description,
                            color=c.color or "#0ea5e9",
                            created_at=c.created_at or now,
                            updated_at=now,
                        )
                    )
                    await self.db.flush()
                    by_place[(parent_id, c.name)] = hit
                    res.collections_created += 1
                resolved[c.key] = hit.id
                progressed = True
            if not progressed:
                for c in rest:
                    c.parent = None
            pending = rest

        current = {
            _key(link.collection_id, link.url, link.name, link.created_at): link
            for link in await self.links.all_for_user(user_id, with_text=True)
        }
        tag_cache: dict[str, LinkTag] = {}
        pending_bytes = 0
        for item in data.links:
            name = item.name.strip()[:2000]
            if not item.url:
                # Backlog 253: een opgeladen bestand uit Linkwarden, een link zonder adres.
                if not files_on:
                    files_off += 1
                    res.skipped += 1
                    continue
                if not self._load_file(item, res):
                    res.skipped += 1
                    continue
                url, name = "", name or _("File")
            else:
                try:
                    url = _check_url(item.url)
                except ValueError:
                    res.skipped += 1
                    res.warnings.append(_("Skipped: invalid address {value}", value=f"{item.url[:100]!r}"))
                    continue
            collection_id = resolved.get(item.collection) if item.collection else None
            if not reading_on and (item.read_later_at or item.read_at):
                reading_off += 1
            tags, created = await self.svc.resolve_tags(user_id, _clean_tags(item.tags)[:50], tag_cache)
            res.tags_created += created
            created_at = item.created_at or now
            key = _key(collection_id, url, name, created_at)
            link = current.get(key)
            if link is None:
                link = Link(
                    user_id=user_id,
                    collection_id=collection_id,
                    url=url,
                    name=name,
                    description=item.description[:20_000],
                    pinned=item.pinned,
                    text_content=item.text_content,
                    source=data.source,
                    imported_at=now,
                    created_at=created_at,
                    updated_at=now,
                    read_later_at=item.read_later_at if reading_on else None,
                    read_at=item.read_at if reading_on else None,
                    tags=tags,
                    archives=[],
                )
                self.links.add(link)
                await self.db.flush()
                current[key] = link
                res.links_created += 1
                have: set[str] = set()
            else:
                changed = False
                for t in tags:
                    if t not in link.tags:
                        link.tags.append(t)
                        changed = True
                if item.pinned and not link.pinned:
                    link.pinned = changed = True
                # Leeslijst (258): enkel als de link hier nog geen leesstand heeft.
                fresh = link.read_later_at is None and link.read_at is None
                if reading_on and fresh and (item.read_later_at or item.read_at):
                    link.read_later_at, link.read_at, changed = item.read_later_at, item.read_at, True
                if not link.description and item.description:
                    link.description, changed = item.description[:20_000], True
                if not link.name and item.name:
                    link.name, changed = item.name.strip()[:2000], True
                if item.text_content and not link.text_content:
                    link.text_content, changed = item.text_content, True
                have = {a.kind for a in link.archives}
                added_before = res.archives_added
                marks_before = res.highlights_added
                pending_bytes += await self._archives(link, item, have, res)
                if marks_on:
                    await self._highlights(user_id, link, item, res, now)
                else:
                    marks_off += len(item.highlights)
                if changed or res.archives_added > added_before or res.highlights_added > marks_before:
                    link.updated_at = now
                    res.links_updated += 1
                await self.db.flush()
                if pending_bytes > COMMIT_EVERY_BYTES:
                    await self.db.commit()
                    pending_bytes = 0
                continue
            pending_bytes += await self._archives(link, item, have, res)
            if marks_on:
                await self._highlights(user_id, link, item, res, now)
            else:
                marks_off += len(item.highlights)
            await self.db.flush()
            if pending_bytes > COMMIT_EVERY_BYTES:
                await self.db.commit()
                pending_bytes = 0

        if files_off:
            res.warnings.append(
                _(
                    (
                        "{files_off} uploaded files not imported: the plugin Keep files in Links is off "
                        "(Settings > Plugins). Turn it on and import again."
                    ),
                    files_off=files_off,
                )
            )
        if reading_off:
            res.warnings.append(
                _(
                    (
                        "{reading_off} links imported without their reading state (reading list or read): "
                        "the plugin Reading list in Links is off (Settings > Plugins). Turn it on and "
                        "import again."
                    ),
                    reading_off=reading_off,
                )
            )
        if marks_off:
            res.warnings.append(
                _(
                    (
                        "{marks_off} highlights not imported: the plugin Highlights in Links is off "
                        "(Settings > Plugins). Turn it on and import again."
                    ),
                    marks_off=marks_off,
                )
            )
        await AuditService(self.db).record(
            "links.import",
            actor,
            target_type="user",
            target_id=user_id,
            details={
                "source": data.source,
                "collections_created": res.collections_created,
                "links_created": res.links_created,
                "links_updated": res.links_updated,
                "archives_added": res.archives_added,
                "highlights_added": res.highlights_added,
                "skipped": res.skipped,
            },
        )
        await self.db.commit()
        if len(res.warnings) > 50:
            res.warnings = [
                *res.warnings[:50],
                _("... and {value} more notices", value=len(res.warnings) - 50),
            ]
        return res

    async def _highlights(
        self, user_id: UUID, link: Link, item: ImportLink, res: ImportResult, now: datetime
    ) -> None:
        """De markeringen van een link toevoegen. Opnieuw importeren verdubbelt niets: een markering met
        dezelfde tekst op dezelfde plek staat er al. Hoogstens MAX_PER_LINK per link."""
        if not item.highlights:
            return
        rows = (
            await self.db.execute(
                select(LinkHighlight.text, LinkHighlight.start).where(
                    LinkHighlight.link_id == link.id, LinkHighlight.user_id == user_id
                )
            )
        ).all()
        seen = {(text, start) for text, start in rows}
        room = link_highlights.MAX_PER_LINK - len(rows)
        for h in item.highlights:
            if (h.text, h.start) in seen:
                continue
            if room <= 0:
                res.warnings.append(
                    _(
                        "Not all highlights of {value} imported: at most {MAX_PER_LINK} per link",
                        value=link.url[:100],
                        MAX_PER_LINK=link_highlights.MAX_PER_LINK,
                    )
                )
                break
            self.db.add(
                LinkHighlight(
                    user_id=user_id,
                    link_id=link.id,
                    color=h.color,
                    text=h.text,
                    prefix=h.prefix,
                    suffix=h.suffix,
                    start=h.start,
                    note=h.note,
                    created_at=h.created_at or now,
                    updated_at=now,
                )
            )
            seen.add((h.text, h.start))
            room -= 1
            res.highlights_added += 1

    def _load_file(self, item: ImportLink, res: ImportResult) -> bool:
        """Een opgeladen bestand (link zonder adres): het bestand zelf vooraf lezen, want zonder bestand
        blijft er niets over om te bewaren. Het gelezen bestand gaat mee in ``item.archives``."""
        label = item.name.strip()[:100] or "?"
        for i, a in enumerate(item.archives):
            if a.kind not in link_files.FILE_KINDS:
                continue
            blob = a.load()
            if not blob:
                continue
            if len(blob) > MAX_ARCHIVE_BYTES:
                res.warnings.append(_("File too big, skipped: '{label}'", label=label))
                return False
            item.archives[i] = ImportArchive(a.kind, a.media_type, load=lambda blob=blob: blob)
            return True
        res.warnings.append(
            _(
                (
                    "Skipped: '{label}' is an uploaded file, but the file itself is missing (--files: the "
                    "folder with the Linkwarden files)"
                ),
                label=label,
            )
        )
        return False

    async def _archives(self, link: Link, item: ImportLink, have: set[str], res: ImportResult) -> int:
        added = 0
        for a in item.archives:
            if a.kind in have or not _media_ok(a):
                continue
            blob = a.load()
            if not blob:
                continue
            if len(blob) > MAX_ARCHIVE_BYTES:
                res.warnings.append(
                    _("Archive too big, skipped: {kind} of {value}", kind=a.kind, value=link.url[:100])
                )
                continue
            if a.kind == "readable" and not link.text_content:
                try:
                    text = json.loads(blob).get("textContent")
                    if isinstance(text, str) and text.strip():
                        link.text_content = text
                except (ValueError, AttributeError):
                    pass
            arch = LinkArchive(
                link_id=link.id,
                kind=a.kind,
                media_type=a.media_type,
                size=len(blob),
                data=blob,
                created_at=datetime.now(UTC),
            )
            self.db.add(arch)
            await self.db.flush()
            # De bytes niet in de sessie houden; de link kent het archief via zijn soort.
            self.db.expunge(arch)
            have.add(a.kind)
            res.archives_added += 1
            added += len(blob)
        return added


def parse_upload(fmt: str, raw: str) -> ImportData:
    try:
        if fmt == "bookmarks":
            return parse_bookmarks_html(raw)
        if fmt in CSV_SOURCES:
            return parse_links_csv(raw, fmt)
        return parse_linkwarden_json(raw)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        # Een bestand met een onverwachte vorm is een fout in de invoer, geen serverfout.
        raise InvalidOperationError(
            _("This file doesn't have the expected shape and can't be imported")
        ) from exc
