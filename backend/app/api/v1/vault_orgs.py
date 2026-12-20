"""Gedeelde kluizen beheren vanuit de webkluis: aanzetten, leden bevestigen, collecties.

Alle sleutels en namen komen versleuteld uit de browser; de server controleert enkel het formaat.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field, field_validator

from app.api.deps import CurrentPrincipal, DbSession
from app.core.i18n import _
from app.schemas.vault import ENC_STRING_TYPE2
from app.services.vault_orgs import VaultOrgService

router = APIRouter(prefix="/me/vault/orgs", tags=["vault"])

# Organisatiesleutel versleuteld met een publieke RSA-sleutel: EncString type 4 (RSA-OAEP-SHA1).
ENC_STRING_TYPE4 = re.compile(r"^4\.[A-Za-z0-9+/]+=*$")


def _type4(v: str) -> str:
    if not ENC_STRING_TYPE4.match(v) or len(v) > 2000:
        raise ValueError(_("Expected an RSA-encrypted key (EncString type 4)"))
    return v


def _type2(v: str) -> str:
    if not ENC_STRING_TYPE2.match(v) or len(v) > 2000:
        raise ValueError(_("Expected an encrypted name (EncString type 2)"))
    return v


class EnableIn(BaseModel):
    key: str
    collection_name: str

    _k = field_validator("key")(_type4)
    _n = field_validator("collection_name")(_type2)


class ConfirmIn(BaseModel):
    key: str

    _k = field_validator("key")(_type4)


class AccessIn(BaseModel):
    team_id: UUID | None = None
    user_id: UUID | None = None
    read_only: bool = False
    hide_passwords: bool = False
    manage: bool = False


class CollectionIn(BaseModel):
    name: str
    access: list[AccessIn] = Field(default_factory=list, max_length=200)

    _n = field_validator("name")(_type2)


@router.get("", summary="My shared vaults (organizations)")
async def overview(p: CurrentPrincipal, db: DbSession) -> list[dict[str, Any]]:
    return await VaultOrgService(db).overview(p)


@router.post("/{org_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Enable shared vault")
async def enable(org_id: UUID, body: EnableIn, p: CurrentPrincipal, db: DbSession) -> Response:
    await VaultOrgService(db).enable(p, org_id, body.key, body.collection_name)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{org_id}/members/{user_id}/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Confirm member: the organization key encrypted for them",
)
async def confirm(
    org_id: UUID, user_id: UUID, body: ConfirmIn, p: CurrentPrincipal, db: DbSession
) -> Response:
    await VaultOrgService(db).confirm(p, org_id, user_id, body.key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{org_id}/collections", status_code=status.HTTP_201_CREATED, summary="Create a collection")
async def create_collection(
    org_id: UUID, body: CollectionIn, p: CurrentPrincipal, db: DbSession
) -> dict[str, str]:
    c = await VaultOrgService(db).create_collection(
        p, org_id, body.name, [a.model_dump() for a in body.access]
    )
    return {"id": str(c.id)}


@router.put("/{org_id}/collections/{collection_id}", summary="Change a collection (name and access)")
async def update_collection(
    org_id: UUID, collection_id: UUID, body: CollectionIn, p: CurrentPrincipal, db: DbSession
) -> dict[str, str]:
    c = await VaultOrgService(db).update_collection(
        p, org_id, collection_id, body.name, [a.model_dump() for a in body.access]
    )
    return {"id": str(c.id)}


@router.delete(
    "/{org_id}/collections/{collection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete collection",
)
async def delete_collection(
    org_id: UUID, collection_id: UUID, p: CurrentPrincipal, db: DbSession
) -> Response:
    await VaultOrgService(db).delete_collection(p, org_id, collection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
