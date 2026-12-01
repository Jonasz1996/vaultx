"""Noodtoegang tot de kluis (backlog 24): zie services/vault_emergency.py."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field, field_validator

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.bitwarden import cipher_json
from app.schemas.vault import ENC_STRING_TYPE2, _check_hash
from app.services.vault_emergency import (
    MAX_WAIT_DAYS,
    MIN_WAIT_DAYS,
    EmergencyService,
    EmergencyView,
    key_fingerprint,
    phrase,
)

router = APIRouter(prefix="/me/vault/emergency", tags=["vault"])


class EmergencyOut(BaseModel):
    id: UUID
    user_id: UUID
    name: str
    email: str | None
    wait_days: int
    # view: bekijken; takeover: ook een nieuw master password kunnen zetten.
    access_type: str
    status: str
    requested_at: datetime | None
    auto_approve_at: datetime | None
    approved_at: datetime | None
    last_viewed_at: datetime | None
    taken_over_at: datetime | None
    # False: de vertrouwde persoon heeft een nieuw sleutelpaar; de eigenaar moet opnieuw bevestigen.
    key_valid: bool
    created_at: datetime


class EmergencyOverview(BaseModel):
    granted: list[EmergencyOut]
    trusted: list[EmergencyOut]


class CandidateOut(BaseModel):
    user_id: UUID
    name: str
    email: str
    public_key: str
    fingerprint: str
    phrase: str


class GrantIn(BaseModel):
    grantee_id: UUID
    wait_days: int = Field(ge=MIN_WAIT_DAYS, le=MAX_WAIT_DAYS)
    key_encrypted: str = Field(min_length=10, max_length=4096)
    fingerprint: str = Field(min_length=64, max_length=64)
    # Leeg bij opnieuw bevestigen: het soort blijft dan wat het was (nieuw: bekijken).
    access_type: Literal["view", "takeover"] | None = None


class TakeoverIn(BaseModel):
    master_password_hash: str = Field(max_length=128)
    user_key: str = Field(max_length=1024)

    @field_validator("master_password_hash")
    @classmethod
    def _hash(cls, v: str) -> str:
        return _check_hash(v)

    @field_validator("user_key")
    @classmethod
    def _enc(cls, v: str) -> str:
        if not ENC_STRING_TYPE2.match(v):
            raise ValueError("verwacht een EncString van type 2 (AES-256-CBC-HMAC)")
        return v


class DecisionIn(BaseModel):
    approve: bool


def _out(v: EmergencyView) -> EmergencyOut:
    r = v.row
    return EmergencyOut(
        id=r.id,
        user_id=v.other.id,
        name=v.other.display_name or v.other.username or v.other.email or "?",
        email=v.other.email,
        wait_days=r.wait_days,
        access_type=r.access_type,
        status=v.status,
        requested_at=r.requested_at,
        auto_approve_at=v.auto_approve_at,
        approved_at=r.approved_at,
        last_viewed_at=r.last_viewed_at,
        taken_over_at=r.taken_over_at,
        key_valid=v.key_valid,
        created_at=r.created_at,
    )


@router.get("", response_model=EmergencyOverview, summary="Wie bij mijn kluis mag, en bij wie ik mag")
async def overview(p: CurrentPrincipal, db: DbSession) -> EmergencyOverview:
    granted, trusted = await EmergencyService(db).overview(p)
    return EmergencyOverview(granted=[_out(v) for v in granted], trusted=[_out(v) for v in trusted])


@router.get("/lookup", response_model=CandidateOut, summary="Vertrouwd persoon zoeken op e-mailadres")
async def lookup(email: str, p: CurrentPrincipal, db: DbSession) -> CandidateOut:
    user, account = await EmergencyService(db).lookup(p, email[:320])
    fp = key_fingerprint(account.public_key)
    return CandidateOut(
        user_id=user.id,
        name=user.display_name or user.username or account.email,
        email=account.email,
        public_key=account.public_key,
        fingerprint=fp,
        phrase=phrase(fp),
    )


@router.post("", status_code=status.HTTP_201_CREATED, summary="Vertrouwd persoon toevoegen of bijwerken")
async def grant(body: GrantIn, p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    svc = EmergencyService(db)
    row = await svc.grant(
        p, body.grantee_id, body.wait_days, body.key_encrypted, body.fingerprint, body.access_type
    )
    return {"id": str(row.id)}


@router.delete("/{row_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Noodtoegang intrekken")
async def revoke(row_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await EmergencyService(db).revoke(p, row_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{row_id}/request", summary="Toegang aanvragen (vertrouwd persoon)")
async def request_access(row_id: UUID, p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    row = await EmergencyService(db).request(p, row_id)
    return {"status": row.status}


@router.post("/{row_id}/decision", summary="Aanvraag goedkeuren of weigeren (eigenaar)")
async def decide(row_id: UUID, body: DecisionIn, p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    row = await EmergencyService(db).decide(p, row_id, body.approve)
    return {"status": row.status}


@router.get("/{row_id}/vault", summary="Kluis van de eigenaar bekijken (na goedkeuring)")
async def view(row_id: UUID, p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    row, ciphers = await EmergencyService(db).view(p, row_id)
    return {"key_encrypted": row.key_encrypted, "ciphers": [cipher_json(c) for c in ciphers]}


@router.get("/{row_id}/takeover", summary="Gegevens om de kluis van de eigenaar over te nemen")
async def takeover_params(row_id: UUID, p: CurrentPrincipal, db: DbSession) -> dict[str, Any]:
    row, grantor = await EmergencyService(db).takeover_params(p, row_id)
    return {
        "key_encrypted": row.key_encrypted,
        "email": grantor.email,
        "salt": grantor.kdf_salt,
        "kdf": grantor.kdf_type,
        "iterations": grantor.kdf_iterations,
        "memory": grantor.kdf_memory,
        "parallelism": grantor.kdf_parallelism,
    }


@router.post("/{row_id}/takeover", summary="Nieuw master password zetten op de kluis van de eigenaar")
async def takeover(
    row_id: UUID, body: TakeoverIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    grantor = await EmergencyService(db).takeover(
        p, row_id, body.master_password_hash, body.user_key, settings
    )
    return {"email": grantor.email}
