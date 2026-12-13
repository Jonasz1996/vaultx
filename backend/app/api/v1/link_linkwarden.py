"""Backlog 262 (plugin links-linkwarden): sleutels voor de Linkwarden-extensie beheren (webinterface)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.stats import ApiKeyCreated, ApiKeyIn, ApiKeyOut
from app.models import ApiKey
from app.services.api_keys import LINKS_PREFIX, ApiKeyService

router = APIRouter(prefix="/links/linkwarden", tags=["links"])


@router.get("/keys", response_model=list[ApiKeyOut], summary="Mijn sleutels voor de Linkwarden-extensie")
async def list_keys(p: CurrentPrincipal, db: DbSession) -> list[ApiKey]:
    return await ApiKeyService(db).list(p, prefix=LINKS_PREFIX)


@router.post(
    "/keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Sleutel maken (de sleutel staat enkel in dit antwoord)",
)
async def create_key(body: ApiKeyIn, p: CurrentPrincipal, db: DbSession) -> ApiKeyCreated:
    key, token = await ApiKeyService(db).create(p, body.name, body.expires_in_days, prefix=LINKS_PREFIX)
    return ApiKeyCreated(key=ApiKeyOut.model_validate(key), token=token)


@router.delete("/keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Sleutel intrekken")
async def revoke_key(key_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await ApiKeyService(db).revoke(p, key_id, prefix=LINKS_PREFIX)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
