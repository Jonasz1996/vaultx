import hashlib
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from app import plugins
from app.api.deps import DbSession, MetaDep, OIDCDep, SettingsDep, current_principal
from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, TooManyAttemptsError, VaultXError
from app.models import AuditLog, VaultDevice
from app.schemas.notes import (
    NoteChangesOut,
    NoteCreate,
    NoteFileOut,
    NoteFilesOut,
    NoteImport,
    NoteOut,
    NoteTransferReport,
    NoteUpdate,
    NoteVersionOut,
    SyncDeviceOut,
)
from app.services import ntfy
from app.services.notes import ENC_FILE_HEADER, NotesService, StaleNoteError
from app.services.principal import Principal
from app.services.vault_auth import VaultAuthError, VaultAuthService, VaultCaller, note_client_version

router = APIRouter(prefix="/me/notes", tags=["notes"])


async def notes_caller(
    request: Request, db: DbSession, settings: SettingsDep, oidc: OIDCDep, meta: MetaDep
) -> Principal | VaultCaller:
    """De webinterface (sessie of Authentik-token) of een kluisclient met een VaultX-access-token
    van /identity/connect/token, zoals de Obsidian-plugin VaultX Sync. Die laatste logt in zoals de
    Bitwarden-apps (master password, tweede stap, apparaat) en ziet hier enkel zijn eigen notities."""
    authz = request.headers.get("authorization", "")
    if authz.lower().startswith("bearer ") and plugins.is_enabled("obsidian-sync", settings):
        try:
            caller = await VaultAuthService(db, settings).authenticate(authz[7:].strip(), meta)
        except VaultAuthError:
            pass  # geen kluistoken: dan een Authentik-token (of fout) via de gewone weg
        else:
            await _throttle(db, settings, caller)
            await _note_client_version(db, caller, request.headers.get(SYNC_VERSION_HEADER))
            return caller
    return await current_principal(request, db, settings, oidc, meta)


SYNC_VERSION_HEADER = "X-VaultX-Sync-Version"
SYNC_CLIENT_NAME = "vaultx-sync"


SYNC_THROTTLED = "notes.sync_throttled"


async def _throttle(db, settings: Settings, caller: VaultCaller) -> None:
    """Backlog 102: te veel aanvragen van één toestel geeft 429 met Retry-After."""
    from app.services.audit import AuditService
    from app.services.sync_limit import limiter

    key = str(caller.device.id)
    wait = limiter.check(key, settings.notes_sync_rate_per_minute)
    if wait is None:
        return
    if limiter.should_audit(key):
        await AuditService(db).record(
            SYNC_THROTTLED,
            caller.actor,
            outcome="failure",
            target_type="vault_device",
            target_id=key,
            details={"per_minute": settings.notes_sync_rate_per_minute, "name": caller.device.name},
        )
        await db.commit()
    raise TooManyAttemptsError(
        f"Te veel aanvragen van dit toestel (max. {settings.notes_sync_rate_per_minute} per minuut). "
        "Kijk het sync-interval van VaultX Sync na.",
        retry_after=wait,
    )


async def _note_client_version(db, caller: VaultCaller, version: str | None) -> None:
    """VaultX Sync meldt zijn versie bij elke aanvraag; enkel een wijziging wordt bewaard."""
    if note_client_version(caller.device, version, SYNC_CLIENT_NAME):
        await db.commit()


CurrentPrincipal = Annotated[Principal | VaultCaller, Depends(notes_caller)]


def _enabled(settings: Settings) -> None:
    if not settings.vault_enabled:
        raise NotFoundError("De kluis is uitgeschakeld op deze server")


# Backlog 223: een client die de lijst al heeft, stuurt de ETag mee en krijgt 304 zonder inhoud. Nooit
# in de cache van de browser (no-store): de client bewaart zelf wat hij nodig heeft.
NOT_MODIFIED = {304: {"description": "Niets veranderd sinds de ETag in If-None-Match"}}


def _etag_matches(request: Request, tag: str) -> bool:
    """If-None-Match, met de zwakke vergelijking van RFC 9110 (W/ telt niet mee)."""
    given = request.headers.get("if-none-match")
    if not given:
        return False
    wanted = tag.removeprefix("W/")
    return any(t.strip() == "*" or t.strip().removeprefix("W/") == wanted for t in given.split(","))


def _not_modified(tag: str) -> Response:
    return Response(
        status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": tag, "Cache-Control": "no-store"}
    )


@router.get(
    "",
    response_model=list[NoteOut],
    summary="Al mijn notities (versleuteld), ook in de prullenbak",
    description="Met ETag: stuur die mee in If-None-Match en je krijgt 304 als er niets veranderde.",
    responses=NOT_MODIFIED,
)
async def list_notes(
    request: Request, response: Response, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
):
    _enabled(settings)
    svc = NotesService(db)
    tag = await svc.list_tag(p)
    if _etag_matches(request, tag):
        return _not_modified(tag)
    response.headers["ETag"] = tag
    response.headers["Cache-Control"] = "no-store"
    return [NoteOut.model_validate(n) for n in await svc.list(p)]


@router.get(
    "/changes",
    response_model=NoteChangesOut,
    summary="Wat veranderde sinds de vorige keer (VaultX Sync)",
    description="Zonder since, of met een since ouder dan 90 dagen: de hele lijst (full=true). Daarna "
    "enkel wat veranderde, en de ids van wat definitief weg is. Stuur de cursor van het antwoord de "
    "volgende keer mee als since. Een notitie kan twee keer meekomen; vergelijk de revisie.",
)
async def note_changes(
    p: CurrentPrincipal, db: DbSession, settings: SettingsDep, since: str | None = None
) -> NoteChangesOut:
    _enabled(settings)
    when: datetime | None = None
    if since:
        try:
            when = datetime.fromisoformat(since.replace(" ", "+"))
        except ValueError:
            raise InvalidOperationError("since: gebruik de cursor van het vorige antwoord") from None
        if when.tzinfo is None:
            raise InvalidOperationError(
                "since: tijdzone ontbreekt; gebruik de cursor van het vorige antwoord"
            )
    result = await NotesService(db).changes(p, when)
    return NoteChangesOut(
        cursor=result.cursor.isoformat(),
        full=result.full,
        notes=[NoteOut.model_validate(n) for n in result.notes],
        deleted=result.deleted,
    )


@router.post("", response_model=NoteOut, status_code=status.HTTP_201_CREATED, summary="Notitie aanmaken")
async def create_note(body: NoteCreate, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> NoteOut:
    _enabled(settings)
    return NoteOut.model_validate(await NotesService(db).create(p, body))


@router.post(
    "/import",
    response_model=list[NoteOut],
    status_code=status.HTTP_201_CREATED,
    summary="Meerdere notities tegelijk aanmaken (import)",
)
async def import_notes(
    body: NoteImport, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> list[NoteOut]:
    _enabled(settings)
    return [NoteOut.model_validate(n) for n in await NotesService(db).import_many(p, body.notes)]


@router.post(
    "/report",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Een export of import van notities melden voor de auditlog (enkel aantallen)",
)
async def report_transfer(
    body: NoteTransferReport, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    _enabled(settings)
    await NotesService(db).report(p, body)
    if body.event == "export":
        amount = f"{body.notes} notities, {body.attachments} bijlagen"
        ntfy.export_done(settings, "notities", p.user.id, amount)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


MiB = 1024 * 1024


class FileTooLargeError(VaultXError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "file_too_large"


def _max_blob(settings: Settings) -> int:
    # Versleuteling voegt een kop en hoogstens één blok padding toe.
    return settings.vault_note_file_max_mb * MiB + ENC_FILE_HEADER + 16


@router.get(
    "/sync-devices",
    response_model=list[SyncDeviceOut],
    summary="Mijn toestellen met VaultX Sync (Obsidian) en hun versie",
    dependencies=[Depends(plugins.require("obsidian-sync"))],
)
async def sync_devices(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> list[SyncDeviceOut]:
    _enabled(settings)
    q = (
        select(VaultDevice)
        .where(
            VaultDevice.user_id == p.user.id,
            VaultDevice.revoked_at.is_(None),
            VaultDevice.client_version.is_not(None),
            VaultDevice.client_name == SYNC_CLIENT_NAME,
        )
        .order_by(VaultDevice.last_seen_at.desc())
    )
    devices = list((await db.execute(q)).scalars())
    # Backlog 102: wanneer een toestel de limiet raakte (laatste 24 uur), voor een melding.
    since = datetime.now(UTC) - timedelta(hours=24)
    rows = await db.execute(
        select(AuditLog.target_id, func.max(AuditLog.occurred_at))
        .where(
            AuditLog.action == SYNC_THROTTLED,
            AuditLog.occurred_at >= since,
            AuditLog.target_id.in_([str(d.id) for d in devices] or [""]),
        )
        .group_by(AuditLog.target_id)
    )
    throttled = {tid: at for tid, at in rows.all()}
    out = []
    for d in devices:
        item = SyncDeviceOut.model_validate(d)
        item.throttled_at = throttled.get(str(d.id))
        item.rate_per_minute = settings.notes_sync_rate_per_minute
        out.append(item)
    return out


@router.get(
    "/files",
    response_model=NoteFilesOut,
    summary="Mijn bijlagen (namen versleuteld, zonder inhoud)",
    description="Met ETag: stuur die mee in If-None-Match en je krijgt 304 als er niets veranderde.",
    responses=NOT_MODIFIED,
)
async def list_files(
    request: Request, response: Response, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
):
    _enabled(settings)
    files, used = await NotesService(db).list_files(p)
    out = NoteFilesOut(
        files=[NoteFileOut.model_validate(f) for f in files],
        used_bytes=used,
        quota_bytes=settings.vault_note_storage_mb * MiB,
        max_file_bytes=settings.vault_note_file_max_mb * MiB,
    )
    # Enkel namen en groottes: de lijst zelf hashen is goedkoop en altijd juist.
    tag = 'W/"files-' + hashlib.sha256(out.model_dump_json().encode()).hexdigest()[:32] + '"'
    if _etag_matches(request, tag):
        return _not_modified(tag)
    response.headers["ETag"] = tag
    response.headers["Cache-Control"] = "no-store"
    return out


@router.post(
    "/files",
    response_model=NoteFileOut,
    status_code=status.HTTP_201_CREATED,
    summary="Versleutelde bijlage opladen",
    description="Body: de EncArrayBuffer als application/octet-stream. "
    "Header X-VaultX-File-Name: de versleutelde bestandsnaam (EncString).",
)
async def upload_file(
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    x_vaultx_file_name: str = Header(min_length=1),
) -> NoteFileOut:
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
    f = await NotesService(db).upload(
        p, x_vaultx_file_name, b"".join(chunks), settings.vault_note_storage_mb * MiB
    )
    return NoteFileOut.model_validate(f)


@router.get(
    "/files/{file_id}",
    summary="Versleutelde bijlage ophalen",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def download_file(file_id: UUID, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> Response:
    _enabled(settings)
    f = await NotesService(db).file(p, file_id)
    # Een bijlage verandert nooit (nieuwe inhoud = nieuw id), dus de browser mag ze bijhouden.
    return Response(
        content=f.data,
        media_type="application/octet-stream",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Bijlage verwijderen")
async def delete_file(file_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await NotesService(db).delete_file(p, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/{note_id}",
    response_model=NoteOut,
    summary="Notitie bewaren",
    responses={409: {"description": "Intussen elders gewijzigd; `current` bevat de actuele versie"}},
)
async def update_note(note_id: UUID, body: NoteUpdate, p: CurrentPrincipal, db: DbSession):
    try:
        note = await NotesService(db).update(p, note_id, body, body.base_revision)
    except StaleNoteError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "error": exc.code,
                "detail": exc.message,
                "current": NoteOut.model_validate(exc.current).model_dump(mode="json"),
            },
        )
    return NoteOut.model_validate(note)


@router.post("/{note_id}/trash", response_model=NoteOut, summary="Naar de prullenbak")
async def trash_note(note_id: UUID, p: CurrentPrincipal, db: DbSession) -> NoteOut:
    return NoteOut.model_validate(await NotesService(db).trash(p, note_id))


@router.post("/{note_id}/restore", response_model=NoteOut, summary="Terugzetten uit de prullenbak")
async def restore_note(note_id: UUID, p: CurrentPrincipal, db: DbSession) -> NoteOut:
    return NoteOut.model_validate(await NotesService(db).restore(p, note_id))


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Definitief verwijderen")
async def delete_note(note_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await NotesService(db).delete(p, note_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{note_id}/versions", response_model=list[NoteVersionOut], summary="Eerdere versies")
async def note_versions(note_id: UUID, p: CurrentPrincipal, db: DbSession) -> list[NoteVersionOut]:
    return [NoteVersionOut.model_validate(v) for v in await NotesService(db).history(p, note_id)]
