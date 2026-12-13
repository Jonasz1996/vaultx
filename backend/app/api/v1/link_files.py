"""Bestanden bewaren als link (backlog 253, plugin links-bestanden): opladen in stukken.

Zie app/services/link_files.py.
"""

from uuid import UUID

from fastapi import APIRouter, Request, Response, status

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.links import _links_out
from app.schemas.links import FILE_PART_BYTES, LinkFileIn, LinkOut
from app.services.link_files import FileTooLargeError, LinkFiles

# Vóór de router van Links ingeladen, zoals de andere routers onder /links.
router = APIRouter(prefix="/links/bestanden", tags=["links"])


@router.put(
    "/{upload_id}/{idx}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Een stuk van een bestand opladen",
    description=(
        f"Body: stuk `idx` (vanaf 0) van het bestand, hoogstens {FILE_PART_BYTES // 1024} KB, als "
        "application/octet-stream. `upload_id` kies je zelf (een willekeurige UUID per bestand). Hetzelfde "
        "stuk opnieuw sturen vervangt het. Daarna POST /links/bestanden/{upload_id}."
    ),
)
async def put_part(
    upload_id: UUID, idx: int, request: Request, p: CurrentPrincipal, db: DbSession
) -> Response:
    declared = request.headers.get("content-length")
    too_big = f"Een stuk mag hoogstens {FILE_PART_BYTES // 1024} KB zijn"
    if declared and declared.isdigit() and int(declared) > FILE_PART_BYTES:
        raise FileTooLargeError(too_big)
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > FILE_PART_BYTES:
            raise FileTooLargeError(too_big)
        chunks.append(chunk)
    await LinkFiles(db).put_part(p, upload_id, idx, b"".join(chunks))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{upload_id}",
    response_model=LinkOut,
    status_code=status.HTTP_201_CREATED,
    summary="De opgeladen stukken bewaren als link (een pdf of afbeelding, zonder adres)",
)
async def finish_upload(upload_id: UUID, body: LinkFileIn, p: CurrentPrincipal, db: DbSession) -> LinkOut:
    """Enkel een pdf of een PNG-, JPEG-, WebP- of GIF-afbeelding (VaultX kijkt naar de inhoud, niet naar de
    naam). De link heeft een leeg adres; het bestand is het archief `pdf` of, voor een afbeelding,
    `screenshot`. Lukt het niet, dan zijn de stukken weg."""
    return (await _links_out(db, [await LinkFiles(db).finish(p, upload_id, body)]))[0]


@router.delete(
    "/{upload_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Een upload afbreken (de stukken weg)"
)
async def cancel_upload(upload_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await LinkFiles(db).cancel(p, upload_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
