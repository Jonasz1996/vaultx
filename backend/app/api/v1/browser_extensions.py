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
from app.services import browser_extensions as be
from app.services.audit import AuditService

router = APIRouter(prefix="/browser-extensions", tags=["browser-extensions"])


class XpiIn(BaseModel):
    data_b64: str = Field(min_length=4, max_length=7_200_000)


@router.get("", summary="Ondertekende Firefox-versie (als een beheerder er een opliet)")
async def overview(p: CurrentPrincipal, db: DbSession) -> dict:
    return {
        "firefox_id": be.FIREFOX_ID,
        "firefox_signed": await be.signed_firefox(db),
        "updates_url": f"{get_settings().public_url.rstrip('/')}{be.UPDATES_PATH}",
    }


@router.get(
    "/updates.json",
    summary="Updatemanifest voor Firefox (openbaar; de update_url in de ondertekende XPI)",
)
async def firefox_updates(db: DbSession) -> Response:
    body = await be.firefox_updates(db, get_settings().public_url)
    return Response(
        json.dumps(body),
        media_type="application/json",
        headers={"Cache-Control": "no-cache"},
    )


@router.put("/firefox", summary="Door Mozilla ondertekende XPI opladen (instantiebeheerder)")
async def upload_firefox(body: XpiIn, p: CurrentPrincipal, db: DbSession) -> dict:
    if not p.is_admin:
        raise await AuditService(db).deny("browser_extension.upload", p.actor)
    try:
        data = base64.b64decode(body.data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidOperationError("Ongeldige inhoud (base64)") from exc
    out = await be.save_firefox(db, data, p.user.id)
    await AuditService(db).record(
        "browser_extension.upload",
        p.actor,
        target_type="browser_extension",
        details={"target": "firefox", "version": out["version"], "sha256": out["sha256"]},
    )
    await db.commit()
    return out


@router.delete("/firefox", status_code=204, summary="Ondertekende XPI weghalen (instantiebeheerder)")
async def delete_firefox(p: CurrentPrincipal, db: DbSession) -> Response:
    if not p.is_admin:
        raise await AuditService(db).deny("browser_extension.delete", p.actor)
    if not await be.delete_firefox(db):
        raise NotFoundError("Er is geen ondertekende Firefox-versie")
    await AuditService(db).record("browser_extension.delete", p.actor, target_type="browser_extension")
    await db.commit()
    return Response(status_code=204)


@router.get(
    "/firefox.xpi",
    summary="De ondertekende XPI (openbaar; Firefox installeert hem met één klik)",
    response_class=Response,
)
async def firefox_xpi(db: DbSession) -> Response:
    found = await be.firefox_xpi(db)
    if found is None:
        raise NotFoundError("Er is nog geen ondertekende Firefox-versie in VaultX")
    data, version = found
    return Response(
        data,
        media_type="application/x-xpinstall",
        headers={
            "Content-Disposition": f'inline; filename="vaultx-invuller-{version}-firefox.xpi"',
            "Cache-Control": "no-cache",
        },
    )
