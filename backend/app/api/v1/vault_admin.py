"""Kluisoverzicht voor instantiebeheerders (backlog 30): zie services/vault_admin.py."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import CurrentPrincipal, DbSession
from app.services.vault_admin import VaultAdminService

router = APIRouter(prefix="/admin/vaults", tags=["vault"])


class VaultAccountOut(BaseModel):
    user_id: UUID
    name: str
    email: str | None
    is_active: bool
    has_vault: bool
    vault_email: str | None
    created_at: datetime | None
    kdf: str | None
    kdf_weak: bool
    totp: bool
    security_keys: int
    # Backlog 274: passkeys die de kluis openen zonder master password (plugin kluis-passkey); nooit namen.
    unlock_passkeys: int = 0
    devices: int
    last_sync_at: datetime | None
    items: int
    trashed: int
    sends: int
    shared_vaults: int
    emergency_contacts: int
    api_key: bool
    locked_until: datetime | None


class VaultTotals(BaseModel):
    users: int
    vaults: int
    with_2fa: int
    without_2fa: int
    with_unlock_passkey: int = 0


class VaultAdminPage(BaseModel):
    items: list[VaultAccountOut]
    total: int
    limit: int
    offset: int
    totals: VaultTotals


@router.get(
    "",
    response_model=VaultAdminPage,
    summary=(
        "Kluisoverzicht: per gebruiker kluis, tweestapsverificatie, passkeys om te ontgrendelen, apparaten "
        "(nooit inhoud)"
    ),
)
async def vault_overview(
    p: CurrentPrincipal,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=100)] = None,
    only_vault: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> VaultAdminPage:
    rows, total, totals = await VaultAdminService(db).overview(
        p, q=q, only_vault=only_vault, limit=limit, offset=offset
    )
    return VaultAdminPage(
        items=[VaultAccountOut.model_validate(r, from_attributes=True) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
        totals=VaultTotals(**totals),
    )
