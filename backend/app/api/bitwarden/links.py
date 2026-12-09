"""VaultX Invuller: een pagina bewaren in Links (backlog 211), met het token van de extensie.

Dezelfde links als in de webinterface (/api/v1/links), maar met het kluis-token van de Invuller in
plaats van de sessie van de browser: zo werkt het ook met enkel de lokale login (zonder Authentik) en
hoeft de Invuller geen tabblad te openen om aan te melden. Enkel wat de extensie nodig heeft: kijken
of een adres er al is (met de collecties en tags voor het formulier), bewaren en bijwerken. De
Invuller stuurt het adres van een pagina pas als je zelf *Bewaren in Links* kiest.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status

from app import plugins
from app.api.bitwarden.deps import BitwardenRoute, Caller, vault_enabled
from app.api.deps import DbSession
from app.models import Link
from app.schemas.links import (
    InvullerCollection,
    InvullerLink,
    InvullerLookup,
    InvullerLookupIn,
    LinkIn,
    LinkUpdate,
)
from app.services.links import LinksService
from app.services.principal import Principal
from app.services.vault_auth import VaultCaller

router = APIRouter(
    prefix="/api/vaultx/links",
    tags=["vaultx-invuller"],
    route_class=BitwardenRoute,
    dependencies=[Depends(vault_enabled), Depends(plugins.require("links"))],
)


def _principal(c: VaultCaller) -> Principal:
    return Principal(user=c.user, auth_method="bitwarden", meta=c.meta)


def _out(link: Link) -> InvullerLink:
    return InvullerLink.model_validate(link, from_attributes=True)


@router.post(
    "/lookup",
    response_model=InvullerLookup,
    summary="VaultX Invuller: staat dit adres al in Links? Met de collecties en tags voor het formulier",
)
async def lookup(body: InvullerLookupIn, c: Caller, db: DbSession) -> InvullerLookup:
    svc = LinksService(db)
    p = _principal(c)
    hits = await svc.lookup(p, body.url)
    return InvullerLookup(
        items=[InvullerLink(**h) for h in hits],
        collections=[
            InvullerCollection(id=x.id, name=x.name, parent_id=x.parent_id)
            for x in await svc.collection_list(p)
        ],
        tags=await svc.popular_tags(p),
    )


@router.post(
    "",
    response_model=InvullerLink,
    status_code=status.HTTP_201_CREATED,
    summary="VaultX Invuller: pagina bewaren in Links",
)
async def create(body: LinkIn, c: Caller, db: DbSession) -> InvullerLink:
    return _out(await LinksService(db).create(_principal(c), body, via="invuller"))


@router.patch("/{link_id}", response_model=InvullerLink, summary="VaultX Invuller: link bijwerken")
async def update(link_id: UUID, body: LinkUpdate, c: Caller, db: DbSession) -> InvullerLink:
    return _out(await LinksService(db).update(_principal(c), link_id, body))
