"""Verloopoverzicht (plugin verloopoverzicht): alles wat verloopt, zie app.services.verloop."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.services import verloop

router = APIRouter(tags=["verloopoverzicht"])


@router.get("/verloop", summary="What expires: certificates, tokens, API keys and vault items")
async def overview(
    p: CurrentPrincipal, db: DbSession, settings: SettingsDep, request: Request, vernieuwen: bool = False
):
    """Een instantiebeheerder ziet ook de certificaten (NPM, Authentik) en het Authentik-token;
    API-sleutels en kluisitems zijn altijd enkel de eigen. ``vernieuwen`` leest Authentik opnieuw
    (anders hoogstens 10 minuten oud)."""
    return await verloop.overview(
        db,
        settings,
        p.user,
        refresh=vernieuwen,
        authentik_factory=getattr(request.app.state, "authentik_client_factory", None),
    )


class MarkIn(BaseModel):
    cipher_id: UUID
    expires_on: date
    source: Literal["veld", "kaart"]


class MarksIn(BaseModel):
    items: list[MarkIn] = Field(default_factory=list, max_length=verloop.MAX_MARKS)


@router.put(
    "/verloop/kluis",
    summary="Expiry dates of your vault items (only id and date, calculated by the web vault)",
)
async def put_vault_marks(body: MarksIn, p: CurrentPrincipal, db: DbSession):
    marks = [(m.cipher_id, m.expires_on, m.source) for m in body.items]
    saved = await verloop.set_marks(db, p.user.id, marks)
    return {"saved": saved}
