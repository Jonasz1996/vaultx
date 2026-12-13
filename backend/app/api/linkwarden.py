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
NO_SESSIONS = (
    "Aanmelden met gebruikersnaam en wachtwoord kan niet bij VaultX: kies in de extensie de methode "
    "API Key, met een sleutel uit Links > Linkwarden-extensie."
)


async def key_principal(request: Request, db: DbSession, meta: MetaDep) -> Principal:
    """Enkel een sleutel van de Linkwarden-extensie (``Authorization: Bearer vxl_...``); geen sessie."""
    authz = request.headers.get("authorization", "")
    token = authz[7:].strip() if authz.lower().startswith("bearer ") else ""
    if not token.startswith(LINKS_PREFIX):
        raise AuthenticationError("Gebruik een sleutel uit Links > Linkwarden-extensie (methode API Key)")
    user = await ApiKeyService(db).authenticate(token, meta, prefix=LINKS_PREFIX)
    memberships = await MembershipRepository(db).for_user(user.id)
    return Principal.build(user, memberships, auth_method="api_key", meta=meta)


KeyPrincipal = Annotated[Principal, Depends(key_principal)]


@router.post("/session", summary="Aanmelden met wachtwoord: kan niet, gebruik een sleutel")
async def session_create() -> None:
    raise AuthenticationError(NO_SESSIONS)


@router.delete("/session", summary="Afmelden in de extensie (een sleutel blijft geldig)")
async def session_delete(p: KeyPrincipal) -> dict[str, str]:
    # Zoals Linkwarden: afmelden trekt enkel een sessie in, nooit een API-sleutel. Intrekken doe je in Links.
    return {"response": "Afgemeld in de extensie; de sleutel blijft geldig tot je hem intrekt in VaultX."}


@router.get("/config", summary="Instellingen van de server (enkel wat clients nodig hebben)")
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


@router.get("/users/me", summary="Wie bij de sleutel hoort")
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


@router.get("/collections", summary="Mijn collecties")
async def collections(p: KeyPrincipal, db: DbSession) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).collections(p)}


@router.get("/tags", summary="Mijn tags, op naam")
async def tags(p: KeyPrincipal, db: DbSession, search: str = Query("", max_length=100)) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).tags(p, search)}


@router.get("/search", summary="Links zoeken (url:<adres> = staat deze pagina al in Links?)")
async def search(
    p: KeyPrincipal, db: DbSession, search_query: str = Query("", alias="searchQueryString", max_length=8200)
) -> dict[str, Any]:
    links = await LinkwardenApi(db).search(p, search_query)
    return {"message": "Success", "data": {"nextCursor": None, "links": links}}


@router.post("/links", summary="Link bewaren")
async def create_link(body: LinkBody, p: KeyPrincipal, db: DbSession) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).create(p, body)}


@router.put("/links/{link_id}", summary="Link wijzigen")
async def update_link(link_id: int, body: LinkBody, p: KeyPrincipal, db: DbSession) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).update(p, link_id, body)}


@router.delete("/links/{link_id}", summary="Link verwijderen")
async def delete_link(link_id: int, p: KeyPrincipal, db: DbSession) -> dict[str, Any]:
    return {"response": await LinkwardenApi(db).delete(p, link_id)}


@router.post("/archives/{link_id}", summary="Screenshot (format 0 of 1) of pdf (2) bij een link opladen")
async def upload_archive(
    link_id: int, request: Request, p: KeyPrincipal, db: DbSession, fmt: int = Query(alias="format")
) -> dict[str, Any]:
    form = await request.form(max_files=1, max_fields=5, max_part_size=ARCHIVE_MAX_BYTES + 1024)
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise InvalidOperationError("Veld 'file' ontbreekt")
    data = await upload.read(ARCHIVE_MAX_BYTES + 1)
    return {"response": await LinkwardenApi(db).upload(p, link_id, fmt, data)}
