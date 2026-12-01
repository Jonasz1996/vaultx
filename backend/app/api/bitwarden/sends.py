"""/api/sends: Sends beheren (eigenaar) en openen (iedereen met de link)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from app.api.bitwarden.deps import BitwardenRoute, Caller, vault_enabled
from app.api.deps import DbSession, MetaDep, SettingsDep
from app.core.errors import InvalidOperationError
from app.models import VaultAccount, VaultSend
from app.schemas.bitwarden import _CamelIn, iso, list_json
from app.services.vault_auth import VaultAuthError
from app.services.vault_sends import (
    AUTH_NONE,
    AUTH_PASSWORD,
    FILE_UNSUPPORTED,
    SendAccessService,
    SendInput,
    SendService,
    access_id,
    password_marker,
)

router = APIRouter(
    prefix="/api",
    tags=["bitwarden-sends"],
    route_class=BitwardenRoute,
    dependencies=[Depends(vault_enabled)],
)


class SendTextIn(_CamelIn):
    text: str | None = Field(None, max_length=20_000)
    hidden: bool = False


class SendIn(_CamelIn):
    type: int = Field(ge=0, le=9)
    name: str = Field(min_length=1, max_length=20_000)
    notes: str | None = Field(None, max_length=20_000)
    key: str = Field(min_length=1, max_length=20_000)
    text: SendTextIn | None = None
    password: str | None = Field(None, max_length=1024)
    emails: str | None = Field(None, max_length=4096)
    max_access_count: int | None = Field(None, alias="maxAccessCount")
    expiration_date: datetime | None = Field(None, alias="expirationDate")
    deletion_date: datetime | None = Field(None, alias="deletionDate")
    disabled: bool = False
    hide_email: bool = Field(False, alias="hideEmail")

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
        )


class SendAccessIn(_CamelIn):
    password: str | None = Field(None, max_length=1024)


def send_json(send: VaultSend) -> dict[str, Any]:
    marker = password_marker(send)
    return {
        "id": str(send.id),
        "accessId": access_id(send.id),
        "type": send.type,
        "name": send.name,
        "notes": send.notes,
        "file": None,
        "text": {"text": send.text, "hidden": send.text_hidden},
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


def send_access_json(send: VaultSend, owner: VaultAccount) -> dict[str, Any]:
    return {
        "id": access_id(send.id),
        "type": send.type,
        "name": send.name,
        "file": None,
        "text": {"text": send.text, "hidden": send.text_hidden},
        "expirationDate": iso(send.expiration_date),
        "creatorIdentifier": None if send.hide_email else owner.email,
        "object": "send-access",
    }


@router.get("/sends", summary="Alle Sends van de gebruiker")
async def list_sends(c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return list_json([send_json(s) for s in await SendService(db, settings).list(c.account.user_id)])


@router.post("/sends", summary="Nieuwe tekst-Send")
async def create_send(body: SendIn, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return send_json(await SendService(db, settings).create(c, body.to_input()))


@router.post("/sends/file/v2", summary="Bestand-Send (niet ondersteund)")
@router.post("/sends/file", include_in_schema=False)
async def create_file_send(c: Caller) -> None:
    raise InvalidOperationError(FILE_UNSUPPORTED)


@router.get("/sends/{send_id}", summary="Eén Send")
async def get_send(send_id: UUID, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return send_json(await SendService(db, settings).get(c, send_id))


@router.put("/sends/{send_id}", summary="Send wijzigen")
async def update_send(
    send_id: UUID, body: SendIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    return send_json(await SendService(db, settings).update(c, send_id, body.to_input()))


@router.put("/sends/{send_id}/remove-password", summary="Wachtwoord van een Send weghalen")
async def remove_send_password(
    send_id: UUID, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    return send_json(await SendService(db, settings).remove_password(c, send_id))


@router.delete("/sends/{send_id}", summary="Send verwijderen")
async def delete_send(send_id: UUID, c: Caller, db: DbSession, settings: SettingsDep) -> Response:
    await SendService(db, settings).delete(c, send_id)
    return Response(status_code=200)


@router.post("/sends/access", summary="Send openen met een Send-token (uit grant_type=send_access)")
async def access_send(
    request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> dict[str, Any]:
    authz = request.headers.get("authorization", "")
    if not authz.lower().startswith("bearer "):
        raise VaultAuthError("Send-token ontbreekt")
    send, owner = await SendAccessService(db, settings).open(authz[7:].strip(), meta)
    return send_access_json(send, owner)


@router.post("/sends/access/file/{file_id}", include_in_schema=False)
@router.post("/sends/{send_id}/access/file/{file_id}", include_in_schema=False)
async def access_send_file() -> None:
    raise InvalidOperationError("Bestanden via Send ondersteunt VaultX niet")


@router.post("/sends/access/{send_access_id}", summary="Send openen (oud pad, wachtwoord in de body)")
async def access_send_legacy(
    send_access_id: str, db: DbSession, settings: SettingsDep, meta: MetaDep, body: SendAccessIn | None = None
) -> dict[str, Any]:
    password = body.password if body else None
    send, owner = await SendAccessService(db, settings).open_legacy(send_access_id[:64], password, meta)
    return send_access_json(send, owner)
