import json
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Query, Response, status
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentPrincipal, DbSession
from app.models import Link, LinkArchive
from app.repositories.links import ReadingView
from app.schemas.links import (
    CollectionIn,
    CollectionOut,
    CollectionUpdate,
    ImportResult,
    LinkBulk,
    LinkBulkResult,
    LinkHighlightMatch,
    LinkImportIn,
    LinkIn,
    LinkOut,
    LinkPage,
    LinkSnippetPart,
    LinkSort,
    LinkUpdate,
    QuickLink,
    QuickLinks,
    TagOut,
    TagRename,
)
from app.services import link_archive, link_check, link_files, link_highlights, link_reading
from app.services.link_import import LinkImporter, parse_upload
from app.services.links import LinksService

router = APIRouter(prefix="/links", tags=["links"])

ArchiveKind = Literal["screenshot", "pdf", "readable", "page", "preview"]

# Een gearchiveerde pagina is vreemde HTML: zonder scripts, formulieren of eigen origin tonen.
# Enkel ingebedde (data:) bronnen, zodat openen ook niets naar buiten lekt.
# Welk bestandstype elke soort archief mag hebben. Een archief met een ander type (bv. HTML
# als "screenshot" uit een gemanipuleerde Linkwarden-database) wordt enkel als download gegeven,
# anders draait die HTML als VaultX zelf in de browser.
ARCHIVE_TYPES = {
    "screenshot": {"image/png", "image/jpeg", "image/webp", "image/gif"},
    "preview": {"image/png", "image/jpeg", "image/webp", "image/gif"},
    "pdf": {"application/pdf"},
    "readable": {"application/json"},
    "page": {"text/html"},
}

PAGE_CSP = (
    "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline' data:; "
    "font-src data:; media-src data:"
)


async def _links_out(
    db: DbSession,
    links: list[Link],
    snippets: dict[UUID, list[tuple[str, bool]]] | None = None,
    found: dict[UUID, LinkHighlightMatch] | None = None,
) -> list[LinkOut]:
    """Links naar de API, met de stand van een leesbare kopie die nog wacht of mislukte (plugin
    links-archief; één query voor de hele lijst, niets als de plugin uit staat) en bij een zoekterm
    het stukje tekst rond de treffers (backlog 206) en de markering met het gezochte woord (244)."""
    ids = [link.id for link in links]
    states = await link_archive.states(db, ids)
    broken = await link_check.states(db, ids)
    marked = await link_highlights.counts(db, ids)
    reading = link_reading.active()
    out = []
    for link in links:
        item = LinkOut.model_validate(link)
        update: dict[str, object] = {}
        if not reading and (link.read_later_at or link.read_at):  # plugin links-leeslijst uit (258)
            update["read_later_at"] = update["read_at"] = None
        if link.id in states:
            update["archive_status"], update["archive_error"] = states[link.id]
        if link.id in broken:
            update["check_status"] = "kapot"
            update["check_reason"], update["check_since"] = broken[link.id]
        if link.id in marked:
            update["highlight_count"] = marked[link.id]
        if snippets and link.id in snippets:
            update["snippet"] = [LinkSnippetPart(text=text, hit=hit) for text, hit in snippets[link.id]]
        if found and link.id in found:
            update["highlight_match"] = found[link.id]
        out.append(item.model_copy(update=update) if update else item)
    return out


def _collection_out(c, counts) -> CollectionOut:
    return CollectionOut.model_validate(c).model_copy(update={"link_count": counts.get(c.id, 0)})


@router.get(
    "/collections", response_model=list[CollectionOut], summary="Mijn collecties (plat, met parent_id)"
)
async def list_collections(p: CurrentPrincipal, db: DbSession) -> list[CollectionOut]:
    cols, counts = await LinksService(db).collections(p)
    return [_collection_out(c, counts) for c in cols]


@router.post(
    "/collections",
    response_model=CollectionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Collectie aanmaken",
)
async def create_collection(body: CollectionIn, p: CurrentPrincipal, db: DbSession) -> CollectionOut:
    return CollectionOut.model_validate(await LinksService(db).create_collection(p, body))


@router.patch(
    "/collections/{collection_id}", response_model=CollectionOut, summary="Collectie wijzigen of verplaatsen"
)
async def update_collection(
    collection_id: UUID, body: CollectionUpdate, p: CurrentPrincipal, db: DbSession
) -> CollectionOut:
    svc = LinksService(db)
    c = await svc.update_collection(p, collection_id, body)
    _, counts = await svc.collections(p)
    return _collection_out(c, counts)


@router.delete(
    "/collections/{collection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Collectie verwijderen, met haar subcollecties en links",
)
async def delete_collection(collection_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await LinksService(db).delete_collection(p, collection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/tags", response_model=list[TagOut], summary="Mijn tags met het aantal links")
async def list_tags(p: CurrentPrincipal, db: DbSession) -> list[TagOut]:
    return [TagOut(id=t.id, name=t.name, link_count=n) for t, n in await LinksService(db).tags(p)]


@router.patch(
    "/tags/{tag_id}", response_model=TagOut, summary="Tag hernoemen (samenvoegen als de naam al bestaat)"
)
async def rename_tag(tag_id: UUID, body: TagRename, p: CurrentPrincipal, db: DbSession) -> TagOut:
    t = await LinksService(db).rename_tag(p, tag_id, body.name)
    return TagOut(id=t.id, name=t.name)


@router.delete(
    "/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Tag verwijderen (links blijven)"
)
async def delete_tag(tag_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await LinksService(db).delete_tag(p, tag_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/import",
    response_model=ImportResult,
    summary="Links importeren (Linkwarden- of VaultX-JSON, bladwijzers, CSV van Raindrop.io of Pocket)",
)
async def import_links(body: LinkImportIn, p: CurrentPrincipal, db: DbSession) -> ImportResult:
    # Een bestand van tientallen MB parsen mag de andere verzoeken niet ophouden.
    data = await run_in_threadpool(parse_upload, body.format, body.data)
    return await LinkImporter(db).apply(p.user.id, p.actor, data)


@router.post(
    "/bulk",
    response_model=LinkBulkResult,
    summary="Meerdere links tegelijk verplaatsen, taggen, vastpinnen of verwijderen",
)
async def bulk_links(body: LinkBulk, p: CurrentPrincipal, db: DbSession) -> LinkBulkResult:
    """Backlog 210 (Links > Selecteren). Alles of niets: is één link niet (meer) van jou, dan 404 en
    verandert er niets. Eén regel in de auditlog (`links.bulk`), bij verwijderen met de hosts."""
    return LinkBulkResult(changed=await LinksService(db).bulk(p, body))


@router.get("/export", summary="Alle links en collecties als JSON")
async def export_links(p: CurrentPrincipal, db: DbSession) -> Response:
    body = json.dumps(await LinksService(db).export(p), ensure_ascii=False, indent=2)
    return Response(
        content=body,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="vaultx-links.json"'},
    )


@router.get("/quick", response_model=QuickLinks, summary="Alle links compact, voor de snelkiezer (Ctrl+O)")
async def quick_links(p: CurrentPrincipal, db: DbSession) -> QuickLinks:
    """Titel, adres, tags, collectie en vastgepind van al je links (de nieuwste QUICK_MAX), zodat de
    snelkiezer meteen zoekt terwijl je typt. Geen beschrijving, tekst of archieven."""
    items, truncated = await LinksService(db).quick(p)
    return QuickLinks(items=[QuickLink(**i) for i in items], truncated=truncated)


@router.get("", response_model=LinkPage, summary="Links zoeken en filteren")
async def list_links(
    p: CurrentPrincipal,
    db: DbSession,
    q: str | None = Query(
        None,
        max_length=500,
        description=(
            "Elk woord moet ergens staan: in titel, URL, beschrijving of tags (een stuk van een woord "
            "volstaat), in de tekst van de pagina (het begin van een woord, met het stukje tekst "
            "rond de treffer in `snippet`) of in een markering (plugin links-markeringen, in "
            "`highlight_match`)"
        ),
    ),
    collection_id: UUID | None = None,
    unsorted: bool = Query(False, description="Enkel links zonder collectie"),
    tag: str | None = Query(None, max_length=100),
    pinned: bool | None = None,
    broken: bool = Query(False, description="Enkel kapotte links (plugin links-controle)"),
    reading: ReadingView | None = Query(
        None,
        description=(
            "Plugin links-leeslijst: `later` = de leeslijst (op Later lezen gezet en nog niet gelezen), "
            "`read` = gelezen. Nieuwste en Oudste eerst gaan dan op wanneer de link erop kwam of gelezen "
            "werd"
        ),
    ),
    sort: LinkSort = "newest",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> LinkPage:
    if broken and not link_check.active():  # met de plugin uit is er geen enkele link "kapot"
        return LinkPage(items=[], total=0, limit=limit, offset=offset)
    if reading and not link_reading.active():  # en geen leeslijst (backlog 258)
        return LinkPage(items=[], total=0, limit=limit, offset=offset)
    items, total, snippets = await LinksService(db).search(
        p,
        q=q,
        collection_id=collection_id,
        unsorted=unsorted,
        tag=tag,
        pinned=pinned,
        broken=broken,
        reading=reading,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    found = await link_highlights.matches(db, p.user.id, [i.id for i in items], q)
    out = await _links_out(db, items, snippets, found)
    return LinkPage(items=out, total=total, limit=limit, offset=offset)


@router.post("", response_model=LinkOut, status_code=status.HTTP_201_CREATED, summary="Link opslaan")
async def create_link(body: LinkIn, p: CurrentPrincipal, db: DbSession) -> LinkOut:
    return (await _links_out(db, [await LinksService(db).create(p, body)]))[0]


@router.get("/{link_id}", response_model=LinkOut, summary="Eén link")
async def get_link(link_id: UUID, p: CurrentPrincipal, db: DbSession) -> LinkOut:
    return (await _links_out(db, [await LinksService(db).get(p, link_id)]))[0]


@router.patch("/{link_id}", response_model=LinkOut, summary="Link wijzigen")
async def update_link(link_id: UUID, body: LinkUpdate, p: CurrentPrincipal, db: DbSession) -> LinkOut:
    return (await _links_out(db, [await LinksService(db).update(p, link_id, body)]))[0]


@router.delete("/{link_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Link verwijderen")
async def delete_link(link_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await LinksService(db).delete(p, link_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{link_id}/archives/{kind}",
    summary="Gearchiveerde versie (screenshot, pdf, leesbare versie, volledige pagina)",
    response_class=Response,
)
async def get_archive(
    link_id: UUID, kind: ArchiveKind, p: CurrentPrincipal, db: DbSession, download: bool = False
) -> Response:
    link, a = await LinksService(db).archive(p, link_id, kind)
    return archive_response(link, a, kind, download)


def archive_response(link: Link, a: LinkArchive, kind: str, download: bool = False) -> Response:
    """Een bewaarde kopie of een bewaard bestand naar de browser (ook voor gedeelde collecties, backlog
    260): het juiste type, nooit iets uitvoerbaars, en een bestandsnaam."""
    link_id = link.id
    headers = {
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }
    media_type = a.media_type.split(";")[0].strip().lower()
    ext = {"screenshot": "png", "preview": "jpeg", "pdf": "pdf", "readable": "json", "page": "html"}[kind]
    if media_type.startswith("image/"):
        ext = link_files.IMAGE_EXT.get(media_type, ext)
    if kind == "page":
        headers["Content-Security-Policy"] = PAGE_CSP
    if media_type not in ARCHIVE_TYPES[kind]:
        media_type = "application/octet-stream"
        headers["Content-Security-Policy"] = PAGE_CSP
        download = True
    # Een bewaard bestand (backlog 253) krijgt zijn titel als naam, ook als de browser het toont (de
    # downloadknop van zijn pdf-viewer neemt die over); een archief heet naar de link.
    name = link.name if link_files.is_file(link) and kind in link_files.FILE_KINDS else ""
    if download:
        headers["Content-Disposition"] = _disposition("attachment", name, f"link-{link_id}-{kind}", ext)
    elif name:
        headers["Content-Disposition"] = _disposition("inline", name, f"link-{link_id}-{kind}", ext)
    return Response(content=a.data, media_type=media_type, headers=headers)


def _disposition(how: str, name: str, fallback: str, ext: str) -> str:
    """Content-Disposition met de naam in ASCII (voor oude browsers) en in UTF-8 (RFC 6266)."""
    clean = "".join(ch for ch in name if ch.isprintable() and ch not in '\\/:*?"<>|').strip(" .")[:150]
    if not clean:
        return f'{how}; filename="{fallback}.{ext}"'
    plain = clean.encode("ascii", "replace").decode().replace("?", "_")
    return f"{how}; filename=\"{plain}.{ext}\"; filename*=UTF-8''{quote(clean + '.' + ext, safe='')}"
