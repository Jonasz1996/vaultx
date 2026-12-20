"""Browserextensies: de door Mozilla ondertekende XPI van VaultX Invuller bewaren en uitleveren.

Zie app/models/browser_extension.py. VaultX controleert bij het opladen dat het echt deze
extensie is (gecko-id), welke versie, en dat Mozilla ze ondertekende (META-INF/mozilla.rsa of
cose.sig). De handtekening zelf controleert Firefox bij het installeren.

Updatekanaal (client-apps 14/12, punt 1): staat in de ondertekende XPI een update_url naar
/api/v1/browser-extensions/updates.json (de workflow invuller-firefox-sign.yml zet ze erin), dan
vraagt Firefox dat adres elke dag en installeert hij zelf de nieuwste ondertekende versie die
hier opgeladen is.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.errors import InvalidOperationError
from app.core.i18n import _
from app.models import BrowserExtensionPackage

# Zelfde id als browser_specific_settings.gecko.id in extension/manifest.json (een test houdt
# beide gelijk).
FIREFOX_ID = "vaultx-invuller@vaultx.local"
UPDATES_PATH = "/api/v1/browser-extensions/updates.json"
XPI_PATH = "/api/v1/browser-extensions/firefox.xpi"
MAX_BYTES = 5 * 1024 * 1024
VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
SIGNATURES = ("META-INF/mozilla.rsa", "META-INF/cose.sig")


def inspect_xpi(data: bytes) -> dict[str, Any]:
    """Versie en id uit een XPI; gooit als het geen ondertekende VaultX Invuller is."""
    if len(data) > MAX_BYTES:
        raise InvalidOperationError(_("The file is too big for a VaultX Invuller XPI"))
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        info = zf.getinfo("manifest.json")
        if info.file_size > 256 * 1024:
            raise InvalidOperationError(_("manifest.json is too big"))
        manifest = json.loads(zf.read(info))
        names = set(zf.namelist())
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise InvalidOperationError(_("Not a valid XPI file (zip with manifest.json)")) from exc
    gecko = (manifest.get("browser_specific_settings") or manifest.get("applications") or {}).get(
        "gecko"
    ) or {}
    if gecko.get("id") != FIREFOX_ID:
        raise InvalidOperationError(
            _(
                "This is not VaultX Invuller (id {value}, expected {FIREFOX_ID})",
                value=f"{gecko.get('id')!r}",
                FIREFOX_ID=FIREFOX_ID,
            )
        )
    version = str(manifest.get("version") or "")
    if not VERSION.match(version):
        raise InvalidOperationError(_("Unexpected version in manifest.json"))
    if not any(n in names for n in SIGNATURES):
        raise InvalidOperationError(
            _(
                "This XPI is not signed by Mozilla. Have it signed first (web-ext sign, unlisted); the "
                "unsigned version is already in the downloads."
            )
        )
    return {"version": version, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def update_url_of(data: bytes) -> str | None:
    """De update_url in de manifest van een (eerder gecontroleerde) XPI, of None."""
    try:
        manifest = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError):
        return None
    gecko = (manifest.get("browser_specific_settings") or manifest.get("applications") or {}).get(
        "gecko"
    ) or {}
    url = gecko.get("update_url")
    return url if isinstance(url, str) and url else None


def _out(p: BrowserExtensionPackage | None, data: bytes | None = None) -> dict[str, Any] | None:
    """Wat de pagina toont; data = de XPI zelf (anders moet p.data geladen zijn, undefer)."""
    if p is None:
        return None
    return {
        "version": p.version,
        "sha256": p.sha256,
        "size": p.size,
        "uploaded_at": p.updated_at.isoformat() if p.updated_at else None,
        # Werkt deze versie zichzelf bij in Firefox? Enkel met een update_url in de manifest.
        "update_url": update_url_of(p.data if data is None else data),
    }


def _firefox():
    return select(BrowserExtensionPackage).where(BrowserExtensionPackage.target == "firefox")


async def signed_firefox(db: AsyncSession) -> dict[str, Any] | None:
    return _out(await db.scalar(_firefox().options(undefer(BrowserExtensionPackage.data))))


async def firefox_updates(db: AsyncSession, public_url: str) -> dict[str, Any]:
    """updates.json voor Firefox: de ondertekende versie die hier staat, met haar sha256."""
    row = await db.scalar(_firefox())
    updates = []
    if row is not None:
        updates.append(
            {
                "version": row.version,
                "update_link": f"{public_url.rstrip('/')}{XPI_PATH}",
                "update_hash": f"sha256:{row.sha256}",
            }
        )
    return {"addons": {FIREFOX_ID: {"updates": updates}}}


async def save_firefox(db: AsyncSession, data: bytes, user_id: UUID | None) -> dict[str, Any]:
    meta = inspect_xpi(data)
    row = await db.scalar(_firefox())
    if row is None:
        row = BrowserExtensionPackage(target="firefox", data=data, uploaded_by=user_id, **meta)
        db.add(row)
    else:
        row.data = data
        row.uploaded_by = user_id
        row.version, row.sha256, row.size = meta["version"], meta["sha256"], meta["size"]
    await db.flush()
    await db.refresh(row)
    return _out(row, data) or {}


async def delete_firefox(db: AsyncSession) -> bool:
    res = await db.execute(delete(BrowserExtensionPackage).where(BrowserExtensionPackage.target == "firefox"))
    return bool(res.rowcount)


async def firefox_xpi(db: AsyncSession) -> tuple[bytes, str] | None:
    row = await db.scalar(_firefox().options(undefer(BrowserExtensionPackage.data)))
    if row is None:
        return None
    return row.data, row.version
