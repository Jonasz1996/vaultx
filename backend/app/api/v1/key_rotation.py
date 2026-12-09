"""Sleutelrotatie van de user key (backlog 202), voor de webkluis.

Het opladen van klaargezette rijen en bijlagen staat onder ``/me/notes/key-rotation``: nginx laat
daar grotere aanvragen toe (zoals voor bijlagen van notities), de rest van de API houdt het bij
1 MB. Starten, opvragen, vervangen en ongedaan maken staan onder ``/me/vault/key-rotation``.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.api.v1.notes import FileTooLargeError, _max_blob, notes_caller
from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError
from app.schemas.key_rotation import (
    KeyRotationCommit,
    KeyRotationDiscardOut,
    KeyRotationOut,
    KeyRotationRowsOut,
    KeyRotationStage,
    KeyRotationStaged,
    KeyRotationStart,
    KeyRotationStartOut,
    KeyRotationStatusOut,
    KeyRotationUndo,
)
from app.services.key_rotation import KEY_GENERATION_HEADER, KeyRotationService, check_generation

router = APIRouter(prefix="/me/vault/key-rotation", tags=["vault"])
upload_router = APIRouter(prefix="/me/notes/key-rotation", tags=["vault"])


def _enabled(settings: Settings) -> None:
    if not settings.vault_enabled:
        raise NotFoundError("De kluis is uitgeschakeld op deze server")


@router.get("", response_model=KeyRotationStatusOut, summary="Stand van de sleutelrotatie van mijn kluis")
async def rotation_status(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> KeyRotationStatusOut:
    _enabled(settings)
    return KeyRotationStatusOut.model_validate(await KeyRotationService(db, settings).status(p))


@router.post(
    "",
    response_model=KeyRotationStartOut,
    status_code=status.HTTP_201_CREATED,
    summary="Sleutelrotatie starten (master password); een vorige die nog klaarzette, valt weg",
)
async def start_rotation(
    body: KeyRotationStart, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> KeyRotationStartOut:
    _enabled(settings)
    rotation, account = await KeyRotationService(db, settings).start(p, body.master_password_hash)
    out = KeyRotationOut.model_validate(rotation)
    return KeyRotationStartOut(**out.model_dump(), user_key=account.user_key, private_key=account.private_key)


@router.get(
    "/{rotation_id}/rows",
    response_model=KeyRotationRowsOut,
    summary="Rijen die nog opnieuw versleuteld en klaargezet moeten worden, per soort",
)
async def rotation_rows(
    rotation_id: UUID,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    kind: str = Query(max_length=16),
    after: str | None = Query(None, max_length=64),
    limit: int = Query(500, ge=1, le=1000),
) -> KeyRotationRowsOut:
    _enabled(settings)
    return KeyRotationRowsOut.model_validate(
        await KeyRotationService(db, settings).rows(p, rotation_id, kind, after, limit)
    )


@router.post(
    "/{rotation_id}/commit",
    response_model=KeyRotationOut,
    summary="Alles in één keer vervangen (409 met wat nog ontbreekt); alle apparaten worden afgemeld",
)
async def commit_rotation(
    rotation_id: UUID, body: KeyRotationCommit, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> KeyRotationOut:
    _enabled(settings)
    return KeyRotationOut.model_validate(await KeyRotationService(db, settings).commit(p, rotation_id, body))


@router.post(
    "/{rotation_id}/undo",
    response_model=KeyRotationOut,
    summary="Rotatie ongedaan maken met de back-up (ook het vorige master password komt terug)",
)
async def undo_rotation(
    rotation_id: UUID, body: KeyRotationUndo, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> KeyRotationOut:
    _enabled(settings)
    return KeyRotationOut.model_validate(
        await KeyRotationService(db, settings).undo(p, rotation_id, body.master_password_hash)
    )


@router.delete(
    "/{rotation_id}",
    response_model=KeyRotationDiscardOut,
    summary="Klaarzetten afbreken, of de back-up van een afgeronde rotatie meteen wissen",
)
async def discard_rotation(
    rotation_id: UUID, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> KeyRotationDiscardOut:
    _enabled(settings)
    return KeyRotationDiscardOut(result=await KeyRotationService(db, settings).discard(p, rotation_id))


@upload_router.put(
    "/{rotation_id}/rows",
    response_model=KeyRotationStaged,
    summary="Opnieuw versleutelde rijen klaarzetten (een id die er al staat, wordt overschreven)",
)
async def stage_rows(
    rotation_id: UUID, body: KeyRotationStage, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> KeyRotationStaged:
    _enabled(settings)
    rows = [r.model_dump() for r in body.rows]
    return KeyRotationStaged(
        staged=await KeyRotationService(db, settings).stage(p, rotation_id, body.kind, rows)
    )


@upload_router.put(
    "/{rotation_id}/files/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Een opnieuw versleutelde bijlage van een notitie klaarzetten",
    description="Body: de EncArrayBuffer als application/octet-stream. "
    "Header X-VaultX-File-Name: de opnieuw versleutelde bestandsnaam (EncString).",
)
async def stage_file(
    rotation_id: UUID,
    file_id: UUID,
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    x_vaultx_file_name: str = Header(min_length=1, max_length=4096),
) -> Response:
    _enabled(settings)
    limit = _max_blob(settings)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise FileTooLargeError(f"Een bijlage mag hoogstens {settings.vault_note_file_max_mb} MB zijn")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise FileTooLargeError(f"Een bijlage mag hoogstens {settings.vault_note_file_max_mb} MB zijn")
        chunks.append(chunk)
    if not total:
        raise InvalidOperationError("Leeg bestand")
    await KeyRotationService(db, settings).stage_file(
        p, rotation_id, file_id, x_vaultx_file_name, b"".join(chunks)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


async def _guard(request: Request, db, user_id: UUID) -> None:
    if request.method in SAFE_METHODS:
        return
    await check_generation(db, user_id, request.headers.get(KEY_GENERATION_HEADER))


async def notes_key_guard(request: Request, db: DbSession, p=Depends(notes_caller)) -> None:  # noqa: B008
    """Notities: een tabblad dat nog met een vorige sleutel werkt, slaat niets meer op (409)."""
    await _guard(request, db, p.user.id)


async def configs_key_guard(request: Request, db: DbSession, p: CurrentPrincipal) -> None:
    """Configs-kluis: idem."""
    await _guard(request, db, p.user.id)
