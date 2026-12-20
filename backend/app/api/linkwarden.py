"""Backlog 262 (plugin links-linkwarden): Linkwarden-API voor de officiële Linkwarden-extensie.

Adres in de extensie: ``https://<vaultx>/api/linkwarden``, methode *API Key*, met een sleutel
``vxl_...`` uit Links > Linkwarden-extensie. Zie docs/links.md en app/services/linkwarden_api.py.
Fouten hebben de vorm van Linkwarden (``{"response": "..."}``): zie install_error_handlers.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from starlette.datastructures import UploadFile

from app import plugins
from app.api.deps import DbSession, MetaDep
from app.core.errors import AuthenticationError, InvalidOperationError
from app.core.i18n import N_, _
from app.repositories import MembershipRepository
from app.services.api_keys import LINKS_PREFIX, ApiKeyService
from app.services.linkwarden_api import ARCHIVE_MAX_BYTES, PLUGIN, LinkBody, LinkwardenApi, num
from app.services.principal import Principal

PREFIX = "/api/linkwarden/api/v1"
router = APIRouter(
    prefix=PREFIX,
    tags=["linkwarden"],
    dependencies=[Depends(plugins.require("links")), Depends(plugins.require(PLUGIN))],
)
NO_SESSIONS = N_(
    "Signing in with username and password isn't possible with VaultX: choose the API Key method "
    "in the extension, with a key from Links > Linkwarden extension."
)


async def key_principal(request: Request, db: DbSession, meta: MetaDep) -> Principal:
    """Enkel een sleutel van de Linkwarden-extensie (``Authorization: Bearer vxl_...``); geen sessie."""
    authz = request.headers.get("authorization", "")
    token = authz[7:].strip() if authz.lower().startswith("bearer ") else ""
    if not token.startswith(LINKS_PREFIX):
        raise AuthenticationError(_("Use a key from Links > Linkwarden extension (API Key method)"))
    user = await ApiKeyService(db).authenticate(token, meta, prefix=LINKS_PREFIX)
    memberships = await MembershipRepository(db).for_user(user.id)
    return Principal.build(user, memberships, auth_method="api_key", meta=meta)


KeyPrincipal = Annotated[Principal, Depends(key_principal)]


@router.post("/session", summary="Sign in with password: not possible, use a key")
async def session_create() -> None:
    raise AuthenticationError(_(NO_SESSIONS))


@router.delete("/session", summary="Sign out in the extension (a key stays valid)")
async def session_delete(p: KeyPrincipal) -> dict[str, str]:
    # Zoals Linkwarden: afmelden trekt enkel een sessie in, nooit een API-sleutel. Intrekken doe je in Links.
    return {"response": _("Signed out in the extension; the key stays valid until you revoke it in VaultX.")}


@router.get("/config", summary="Server settings (only what clients need)")
async def config(p: KeyPrincipal) -> dict[str, Any]:
    # Geen INSTANCE_VERSION: de extensie haalt dan alle tags in één keer op (zonder pagina's).
    return {
        "response": {
            "DISABLE_REGISTRATION": True,
            "ADMIN": None,
            "RSS_POLLING_INTERVAL_MINUTES": None,
            "EMAIL_PROVIDER": False,
            "MAX_FILE_BUFFER": ARCHIVE_MAX_BYTES // (1024 * 1024),
            "AI_ENABLED": False,
            "INSTANCE_VERSION": None,
        }
    }


@router.get("/users/me", summary="Who the key belongs to")
async def users_me(p: KeyPrincipal) -> dict[str, Any]:
    u = p.user
    return {
        "response": {
            "id": num(u.id),
            "name": u.display_name or u.username or u.email or "",
            "username": u.username or u.email or "",
            "email": u.email,
            "image": None,
            "locale": u.locale,
        }
    }


@router.get("/collections", summary="My collections")
async def collections(p: KeyPrincipal, db: DbSession) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).collections(p)}


@router.get("/tags", summary="My tags, by name")
async def tags(p: KeyPrincipal, db: DbSession, search: str = Query("", max_length=100)) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).tags(p, search)}


@router.get("/search", summary="Search links (url:<address> = is this page already in Links?)")
async def search(
    p: KeyPrincipal, db: DbSession, search_query: str = Query("", alias="searchQueryString", max_length=8200)
) -> dict[str, Any]:
    links = await LinkwardenApi(db).search(p, search_query)
    return {"message": "Success", "data": {"nextCursor": None, "links": links}}


@router.post("/links", summary="Save a link")
async def create_link(body: LinkBody, p: KeyPrincipal, db: DbSession) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).create(p, body)}


@router.put("/links/{link_id}", summary="Link wijzigen")
async def update_link(link_id: int, body: LinkBody, p: KeyPrincipal, db: DbSession) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).update(p, link_id, body)}


@router.delete("/links/{link_id}", summary="Delete link")
async def delete_link(link_id: int, p: KeyPrincipal, db: DbSession) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).delete(p, link_id)}


@router.post("/archives/{link_id}", summary="Upload a screenshot (format 0 or 1) or PDF (2) for a link")
async def upload_archive(
    link_id: int, request: Request, p: KeyPrincipal, db: DbSession, fmt: int = Query(alias="format")
) -> dict[str, Any]:
    form = await request.form(max_files=1, max_fields=5, max_part_size=ARCHIVE_MAX_BYTES + 1024)
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise InvalidOperationError(_("Field 'file' is missing"))
    data = await upload.read(ARCHIVE_MAX_BYTES + 1)
    return {"response": await LinkwardenApi(db).upload(p, link_id, fmt, data)}
