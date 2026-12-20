"""Rechtstreeks lezen uit een Linkwarden-database (PostgreSQL, Prisma-schema van Linkwarden 2.x).

Handig als Linkwarden zelf niet meer draait: neemt collecties met hun nesting, links, tags,
vastgepinde links, markeringen (tabel "Highlight", als die er is) en datums mee, en met de map met
Linkwarden-bestanden (STORAGE_FOLDER, standaard `data`) ook de screenshots, pdf's, leesbare versies,
volledige pagina's en opgeladen bestanden (links zonder adres, plugin links-bestanden).
Er wordt enkel gelezen; de Linkwarden-database blijft ongewijzigd.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

from app.core.errors import VaultXError
from app.core.i18n import _
from app.services.link_import import (
    ImportArchive,
    ImportCollection,
    ImportData,
    ImportHighlight,
    ImportLink,
    make_highlight,
    parse_datetime,
)

# Linkwarden-kolom -> soort archief in VaultX
ARCHIVE_FIELDS = {
    "image": "screenshot",
    "pdf": "pdf",
    "readable": "readable",
    "monolith": "page",
    "preview": "preview",
}
MEDIA_TYPES = {
    ".png": "image/png",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".json": "application/json",
    ".html": "text/html",
}


# Kleuren van de markeerstift in Linkwarden (vrije tekst) -> VaultX; onbekend wordt geel.
HIGHLIGHT_COLORS = {
    "yellow": "geel",
    "green": "groen",
    "blue": "blauw",
    "red": "roze",
    "pink": "roze",
    "purple": "roze",
    "orange": "roze",
}


def highlight_color(value: object) -> str:
    name = str(value or "").strip().lower()
    for key, color in HIGHLIGHT_COLORS.items():
        if key in name:
            return color
    return "geel"


@dataclass
class LinkwardenUser:
    id: int
    email: str | None
    username: str | None
    name: str | None
    collections: int


def _dsn(dsn: str) -> str:
    # Ook de SQLAlchemy-schrijfwijze van VAULTX_DATABASE_URL aanvaarden.
    return dsn.replace("postgresql+psycopg://", "postgresql://", 1)


class LinkwardenDatabase:
    def __init__(self, dsn: str) -> None:
        try:
            self.conn = psycopg.connect(_dsn(dsn), connect_timeout=15)
        except psycopg.Error as exc:
            raise VaultXError(_("Can't connect to the Linkwarden database: {exc}", exc=exc)) from exc
        self.conn.read_only = True
        # Archiefbestanden die in de database staan maar niet in de opgegeven map.
        self.missing_files = 0

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> LinkwardenDatabase:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _rows(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            cur.execute(sql, params)  # type: ignore[arg-type]
            return list(cur.fetchall())

    def _columns(self, table: str) -> set[str]:
        rows = self._rows(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = %s",
            (table,),
        )
        return {r["column_name"] for r in rows}

    def _has_table(self, table: str) -> bool:
        return bool(self._columns(table))

    def users(self) -> list[LinkwardenUser]:
        if not self._has_table("Link") or not self._has_table("Collection"):
            raise VaultXError(
                _('This is not a Linkwarden database: the tables "Link" and "Collection" are missing')
            )
        rows = self._rows(
            "SELECT u.id, u.email, u.username, u.name, "
            '(SELECT count(*) FROM "Collection" c WHERE c."ownerId" = u.id) AS collections '
            'FROM "User" u ORDER BY u.id'
        )
        return [LinkwardenUser(**r) for r in rows]

    def pick_user(self, wanted: str | None) -> LinkwardenUser:
        users = self.users()
        if wanted:
            w = wanted.strip().lower()
            hits = [u for u in users if w in {str(u.id), (u.email or "").lower(), (u.username or "").lower()}]
        else:
            # Zonder --from: de enige gebruiker, of de enige met collecties.
            hits = users if len(users) == 1 else [u for u in users if u.collections]
        if len(hits) != 1:
            listing = ", ".join(
                _(
                    "{id}: {value} ({collections} collections)",
                    id=u.id,
                    value=u.username or u.email,
                    collections=u.collections,
                )
                for u in users
            )
            raise VaultXError(
                _("Choose a Linkwarden user with --from. Found: {value}", value=listing or _("none"))
            )
        return hits[0]

    def read(self, user: LinkwardenUser, files: Path | None) -> ImportData:
        out = ImportData(source="linkwarden")
        col_cols = self._columns("Collection")
        fields = ["id", "name", "description", "color", "parentId", "createdAt"]
        cols = self._rows(
            "SELECT " + ", ".join(f'"{f}"' for f in fields if f in col_cols) + ' FROM "Collection" '  # noqa: S608
            'WHERE "ownerId" = %s ORDER BY id',
            (user.id,),
        )
        ids = {c["id"] for c in cols}
        for c in cols:
            parent = c.get("parentId")
            out.collections.append(
                ImportCollection(
                    key=str(c["id"]),
                    name=(c.get("name") or _("Untitled")).strip()[:255] or _("Untitled"),
                    parent=str(parent) if parent in ids else None,
                    description=c.get("description") or "",
                    color=c.get("color")
                    if isinstance(c.get("color"), str) and len(c["color"]) == 7
                    else None,
                    created_at=parse_datetime(c.get("createdAt")),
                )
            )
        if not ids:
            return out

        link_cols = self._columns("Link")
        wanted = [
            "id",
            "name",
            "type",
            "description",
            "url",
            "textContent",
            "collectionId",
            "createdAt",
            "importDate",
        ]
        wanted += [f for f in ARCHIVE_FIELDS if f in link_cols]
        links = self._rows(
            "SELECT " + ", ".join(f'"{f}"' for f in wanted if f in link_cols) + ' FROM "Link" '  # noqa: S608
            'WHERE "collectionId" = ANY(%s) ORDER BY id',
            (list(ids),),
        )
        link_ids = [link["id"] for link in links]

        tags: dict[int, list[str]] = {}
        if self._has_table("_LinkToTag"):
            for r in self._rows(
                'SELECT lt."A" AS link, t.name FROM "_LinkToTag" lt JOIN "Tag" t ON t.id = lt."B" '
                'WHERE lt."A" = ANY(%s) ORDER BY t.name',
                (link_ids,),
            ):
                tags.setdefault(r["link"], []).append(r["name"])

        pinned: set[int] = set()
        for table in ("_PinnedLinks", "_LinkToUser"):
            if self._has_table(table):
                pinned |= {
                    r["link"]
                    for r in self._rows(f'SELECT "A" AS link FROM "{table}" WHERE "B" = %s', (user.id,))  # noqa: S608
                }
                break

        marks: dict[int, list[ImportHighlight]] = {}
        if self._has_table("Highlight") and link_ids:
            # Enkel de eigen markeringen: in een gedeelde collectie kan een ander er ook hebben.
            for r in self._rows(
                'SELECT "linkId" AS link, color, comment, "startOffset" AS start, text, "createdAt" '
                'FROM "Highlight" WHERE "linkId" = ANY(%s) AND "userId" = %s ORDER BY id',
                (link_ids, user.id),
            ):
                mark = make_highlight(
                    r["text"],
                    start=r["start"],
                    color=highlight_color(r["color"]),
                    note=r["comment"] or "",
                    created_at=r["createdAt"],
                )
                if mark is not None:
                    marks.setdefault(r["link"], []).append(mark)

        root = files.resolve() if files else None
        with_archives = 0

        def loader(rel: str):
            def load() -> bytes | None:
                assert root is not None
                for base in (root, root / "data"):
                    path = (base / rel).resolve()
                    if path.is_relative_to(root) and path.is_file():
                        return path.read_bytes()
                self.missing_files += 1
                return None

            return load

        for link in links:
            # Zonder adres = een opgeladen pdf of afbeelding (in het veld pdf of image); de import neemt het
            # mee als bestand als de plugin links-bestanden aan staat (backlog 253).
            url = link.get("url") or ""
            archives: list[ImportArchive] = []
            for field, kind in ARCHIVE_FIELDS.items():
                rel = link.get(field)
                if not isinstance(rel, str) or not rel.startswith("archives/"):
                    continue  # leeg, "unavailable" of "pending"
                media = MEDIA_TYPES.get(Path(rel).suffix.lower())
                if media is None:
                    continue
                if root is not None:
                    archives.append(ImportArchive(kind=kind, media_type=media, load=loader(rel)))
            if any(link.get(f) and str(link.get(f)).startswith("archives/") for f in ARCHIVE_FIELDS):
                with_archives += 1
            out.links.append(
                ImportLink(
                    url=url,
                    name=link.get("name") or "",
                    description=link.get("description") or "",
                    collection=str(link["collectionId"]),
                    tags=tags.get(link["id"], []),
                    pinned=link["id"] in pinned,
                    created_at=parse_datetime(link.get("importDate") or link.get("createdAt")),
                    text_content=link.get("textContent") or None,
                    archives=archives,
                    highlights=marks.get(link["id"], []),
                )
            )
        if with_archives and root is None:
            out.warnings.append(
                _(
                    (
                        "{with_archives} links have archives in Linkwarden (screenshot, pdf, ...). Pass "
                        "--files with the Linkwarden folder (STORAGE_FOLDER, default data) to bring them "
                        "along."
                    ),
                    with_archives=with_archives,
                )
            )
        return out
