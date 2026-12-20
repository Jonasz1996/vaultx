"""Browserextensies (menu Browserextensies, plugin invuller): de ondertekende Firefox-XPI.

De gewone downloads staan als statische bestanden in /extensies/ (mee gebouwd met de
webinterface, zie extension/build.mjs). Hier enkel de XPI die Mozilla ondertekende: opladen en
verwijderen door een instantiebeheerder, ophalen door iedereen (ook zonder aanmelding: Firefox
installeert vanuit een gewone link of een policy, en de extensie staat ook in de publieke repo).
"""

from __future__ import annotations

import base64
import binascii
import json

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession
from app.core.config import get_settings
from app.core.errors import InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.services import browser_extensions as be
from app.services.audit import AuditService

router = APIRouter(prefix="/browser-extensions", tags=["browser-extensions"])


class XpiIn(BaseModel):
    data_b64: str = Field(min_length=4, max_length=7_200_000)


@router.get("", summary="Signed Firefox version (if an administrator uploaded one)")
async def overview(p: CurrentPrincipal, db: DbSession) -> dict:
    return {
        "firefox_id": be.FIREFOX_ID,
        "firefox_signed": await be.signed_firefox(db),
        "updates_url": f"{get_settings().public_url.rstrip('/')}{be.UPDATES_PATH}",
    }


@router.get(
    "/updates.json",
    summary="Update manifest for Firefox (public; the update_url in the signed XPI)",
)
async def firefox_updates(db: DbSession) -> Response:
    body = await be.firefox_updates(db, get_settings().public_url)
    return Response(
        json.dumps(body),
        media_type="application/json",
        headers={"Cache-Control": "no-cache"},
    )


@router.put("/firefox", summary="Upload an XPI signed by Mozilla (instance administrator)")
async def upload_firefox(body: XpiIn, p: CurrentPrincipal, db: DbSession) -> dict:
    if not p.is_admin:
        raise await AuditService(db).deny("browser_extension.upload", p.actor)
    try:
        data = base64.b64decode(body.data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidOperationError(_("Invalid content (base64)")) from exc
    out = await be.save_firefox(db, data, p.user.id)
    await AuditService(db).record(
        "browser_extension.upload",
        p.actor,
        target_type="browser_extension",
        details={"target": "firefox", "version": out["version"], "sha256": out["sha256"]},
    )
    await db.commit()
    return out


@router.delete("/firefox", status_code=204, summary="Remove the signed XPI (instance administrator)")
async def delete_firefox(p: CurrentPrincipal, db: DbSession) -> Response:
    if not p.is_admin:
        raise await AuditService(db).deny("browser_extension.delete", p.actor)
    if not await be.delete_firefox(db):
        raise NotFoundError(_("There's no signed Firefox version"))
    await AuditService(db).record("browser_extension.delete", p.actor, target_type="browser_extension")
    await db.commit()
    return Response(status_code=204)


@router.get(
    "/firefox.xpi",
    summary="The signed XPI (public; Firefox installs it with one click)",
    response_class=Response,
)
async def firefox_xpi(db: DbSession) -> Response:
    found = await be.firefox_xpi(db)
    if found is None:
        raise NotFoundError(_("There's no signed Firefox version in VaultX yet"))
    data, version = found
    return Response(
        data,
        media_type="application/x-xpinstall",
        headers={
            "Content-Disposition": f'inline; filename="vaultx-invuller-{version}-firefox.xpi"',
            "Cache-Control": "no-cache",
        },
    )
