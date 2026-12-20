"""/api/sends: Sends beheren (eigenaar) en openen (iedereen met de link)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from starlette.datastructures import UploadFile as StarletteUploadFile

from app import plugins
from app.api.bitwarden.deps import BitwardenRoute, Caller, vault_enabled
from app.api.deps import DbSession, MetaDep, SettingsDep
from app.core.errors import InvalidOperationError
from app.core.i18n import _
from app.models import VaultSend
from app.schemas.bitwarden import _CamelIn, iso, list_json
from app.services.attachments import size_name
from app.services.vault_auth import VaultAuthError
from app.services.vault_sends import (
    AUTH_NONE,
    AUTH_PASSWORD,
    FILE,
    Opened,
    SendAccessService,
    SendFileLinks,
    SendInput,
    SendService,
    access_id,
    parse_access_id,
    password_marker,
)

router = APIRouter(
    prefix="/api",
    tags=["bitwarden-sends"],
    route_class=BitwardenRoute,
    dependencies=[Depends(vault_enabled), Depends(plugins.require("sends"))],
)


class SendFileIn(_CamelIn):
    file_name: str | None = Field(None, alias="fileName", max_length=2048)


class SendTextIn(_CamelIn):
    text: str | None = Field(None, max_length=20_000)
    hidden: bool = False


class SendIn(_CamelIn):
    type: int = Field(ge=0, le=9)
    name: str = Field(min_length=1, max_length=20_000)
    notes: str | None = Field(None, max_length=20_000)
    key: str = Field(min_length=1, max_length=20_000)
    text: SendTextIn | None = None
    file: SendFileIn | None = None
    file_length: int | None = Field(None, alias="fileLength", ge=0)
    password: str | None = Field(None, max_length=1024)
    emails: str | None = Field(None, max_length=4096)
    max_access_count: int | None = Field(None, alias="maxAccessCount")
    expiration_date: datetime | None = Field(None, alias="expirationDate")
    deletion_date: datetime | None = Field(None, alias="deletionDate")
    disabled: bool = False
    hide_email: bool = Field(False, alias="hideEmail")
    # Enkel de VaultX-webkluis: eenmalig (de inhoud weg na één keer openen). Bitwarden-apps sturen
    # het niet mee; dan blijft het zoals het was.
    vaultx_once: bool | None = Field(None, alias="vaultxOnce")

    def to_input(self) -> SendInput:
        return SendInput(
            type=self.type,
            name=self.name,
            notes=self.notes,
            key=self.key,
            text=self.text.text if self.text else None,
            hidden=bool(self.text and self.text.hidden),
            password=self.password,
            emails=self.emails,
            max_access_count=self.max_access_count,
            expiration_date=self.expiration_date,
            deletion_date=self.deletion_date,
            disabled=bool(self.disabled),
            hide_email=bool(self.hide_email),
            file_name=self.file.file_name if self.file else None,
            file_length=self.file_length,
            once=self.vaultx_once,
        )


class SendAccessIn(_CamelIn):
    password: str | None = Field(None, max_length=1024)


def _file_json(send: VaultSend | Opened) -> dict[str, Any] | None:
    if send.type != FILE or send.file_id is None:
        return None
    size = send.file_size or 0
    return {
        "id": str(send.file_id),
        "fileName": send.file_name,
        "size": str(size),
        "sizeName": size_name(size),
    }


def _text_json(send: VaultSend | Opened) -> dict[str, Any] | None:
    return None if send.type == FILE else {"text": send.text, "hidden": send.text_hidden}


def send_json(send: VaultSend) -> dict[str, Any]:
    marker = password_marker(send)
    return {
        "id": str(send.id),
        "accessId": access_id(send.id),
        "type": send.type,
        "name": send.name,
        "notes": send.notes,
        "file": _file_json(send),
        "text": _text_json(send),
        "key": send.key,
        "maxAccessCount": send.max_access_count,
        "accessCount": send.access_count,
        "password": marker,
        "emails": None,
        "disabled": send.disabled,
        "hideEmail": send.hide_email,
        "authType": AUTH_PASSWORD if marker else AUTH_NONE,
        "revisionDate": iso(send.revision_date),
        "expirationDate": iso(send.expiration_date),
        "deletionDate": iso(send.deletion_date),
        "object": "send",
    }


def send_access_json(send: Opened) -> dict[str, Any]:
    return {
        "id": access_id(send.id),
        "type": send.type,
        "name": send.name,
        "file": _file_json(send),
        "text": _text_json(send),
        "expirationDate": iso(send.expiration_date),
        "creatorIdentifier": None if send.hide_email else send.owner_email,
        "object": "send-access",
    }


@router.get("/sends", summary="All Sends of the user")
async def list_sends(c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return list_json([send_json(s) for s in await SendService(db, settings).list(c.account.user_id)])


@router.get(
    "/vaultx/sends",
    summary=(
        "Web vault: per Send whether it's one-time, when it was created and last opened (overview of links)"
    ),
)
async def send_status(c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return {"sends": await SendService(db, settings).status(c.account.user_id)}


@router.post("/sends", summary="New text Send")
async def create_send(body: SendIn, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return send_json(await SendService(db, settings).create(c, body.to_input()))


# Vóór /sends/{send_id}/file/{file_id}: anders vangt die route /sends/access/file/... op.
def _download_json(send: VaultSend, url: str) -> dict[str, Any]:
    return {"id": str(send.file_id), "url": url, "object": "send-fileDownload"}


@router.post("/sends/access/file/{file_id}", summary="Download URL of the file (with a Send token)")
async def access_send_file(
    file_id: UUID, request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> dict[str, Any]:
    authz = request.headers.get("authorization", "")
    if not authz.lower().startswith("bearer "):
        raise VaultAuthError(_("Send token is missing"))
    send, url = await SendAccessService(db, settings).open_file(authz[7:].strip(), file_id, meta)
    return _download_json(send, url)


@router.post("/sends/{send_id}/access/file/{file_id}", include_in_schema=False)
async def access_send_file_legacy(
    send_id: str,
    file_id: UUID,
    db: DbSession,
    settings: SettingsDep,
    meta: MetaDep,
    body: SendAccessIn | None = None,
) -> dict[str, Any]:
    sid = parse_access_id(send_id[:64])
    if sid is None:
        try:
            sid = UUID(send_id)
        except ValueError:
            sid = None
    if sid is None:
        raise VaultAuthError(_("This Send doesn't exist (any more)"))
    password = body.password if body else None
    send, url = await SendAccessService(db, settings).open_file_legacy(sid, file_id, password, meta)
    return _download_json(send, url)


@router.get(
    "/sends/{send_id}/{file_id}/download",
    summary="Encrypted file (without login, with the token from the download URL)",
)
async def download_send_file(
    send_id: UUID, file_id: UUID, token: str, db: DbSession, settings: SettingsDep
) -> Response:
    data = await SendAccessService(db, settings).download(send_id, file_id, token)
    return Response(
        data,
        media_type="application/octet-stream",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


def _upload_json(send: VaultSend, settings) -> dict[str, Any]:
    return {
        "url": SendFileLinks(settings).upload_url(send),
        "fileUploadType": 0,  # Direct: de client POST de inhoud naar VaultX zelf
        "sendResponse": send_json(send),
        "object": "send-fileUpload",
    }


@router.post("/sends/file/v2", summary="Announce a file Send (name, size)")
async def create_file_send(body: SendIn, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return _upload_json(await SendService(db, settings).create_file(c, body.to_input()), settings)


@router.post("/sends/file", include_in_schema=False)
async def create_file_send_legacy(c: Caller) -> None:
    raise InvalidOperationError(_("Update your Bitwarden app: this way of sharing files is outdated"))


@router.get("/sends/{send_id}/file/{file_id}", summary="Request the upload URL of a file Send again")
async def renew_send_file(
    send_id: UUID, file_id: UUID, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    return _upload_json(await SendService(db, settings).renew(c, send_id, file_id), settings)


@router.post("/sends/{send_id}/file/{file_id}", status_code=200, summary="Upload an encrypted file")
async def upload_send_file(
    send_id: UUID, file_id: UUID, request: Request, c: Caller, db: DbSession, settings: SettingsDep
) -> None:
    limit = settings.vault_attachment_max_mb * 1024 * 1024
    form = await request.form(max_files=1, max_fields=5, max_part_size=limit + 1024)
    upload = form.get("data")
    if not isinstance(upload, StarletteUploadFile):
        raise InvalidOperationError(_("Field 'data' with the encrypted file is missing"))
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise InvalidOperationError(
            _(
                "Files may be at most {vault_attachment_max_mb} MB",
                vault_attachment_max_mb=settings.vault_attachment_max_mb,
            )
        )
    await SendService(db, settings).upload(c, send_id, file_id, data)


@router.get("/sends/{send_id}", summary="One Send")
async def get_send(send_id: UUID, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return send_json(await SendService(db, settings).get(c, send_id))


@router.put("/sends/{send_id}", summary="Send wijzigen")
async def update_send(
    send_id: UUID, body: SendIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    return send_json(await SendService(db, settings).update(c, send_id, body.to_input()))


@router.put("/sends/{send_id}/remove-password", summary="Remove the password of a Send")
async def remove_send_password(
    send_id: UUID, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    return send_json(await SendService(db, settings).remove_password(c, send_id))


@router.delete("/sends/{send_id}", summary="Delete Send")
async def delete_send(send_id: UUID, c: Caller, db: DbSession, settings: SettingsDep) -> Response:
    await SendService(db, settings).delete(c, send_id)
    return Response(status_code=200)


@router.post("/sends/access", summary="Open a Send with a Send token (from grant_type=send_access)")
async def access_send(
    request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> dict[str, Any]:
    authz = request.headers.get("authorization", "")
    if not authz.lower().startswith("bearer "):
        raise VaultAuthError(_("Send token is missing"))
    return send_access_json(await SendAccessService(db, settings).open(authz[7:].strip(), meta))


@router.post("/sends/access/{send_access_id}", summary="Open a Send (old path, password in the body)")
async def access_send_legacy(
    send_access_id: str, db: DbSession, settings: SettingsDep, meta: MetaDep, body: SendAccessIn | None = None
) -> dict[str, Any]:
    password = body.password if body else None
    opened = await SendAccessService(db, settings).open_legacy(send_access_id[:64], password, meta)
    return send_access_json(opened)
