from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession
from app.services.audit import AuditService
from app.services.rotation import RotationRequest, base_url, rotate

router = APIRouter(prefix="/rotation", tags=["vault"])


class RotationIn(BaseModel):
    kind: Literal["npm", "proxmox", "opnsense"]
    url: str = Field(max_length=500)
    username: str = Field(max_length=200)
    current: str = Field(max_length=1000)
    new: str | None = Field(None, max_length=1000)
    api_key: str | None = Field(None, max_length=500)
    api_secret: str | None = Field(None, max_length=500)
    verify_tls: bool = True


class RotationOut(BaseModel):
    ok: bool
    changed: bool = Field(description="Staat het nieuwe wachtwoord (mogelijk) al in de app?")
    verified: bool = Field(description="Aanmelden met het nieuwe wachtwoord is getest en werkt")
    steps: list[str]
    message: str


async def _run(data: RotationIn, p, db, *, apply: bool) -> RotationOut:
    if not p.is_admin:
        raise await AuditService(db).deny("vault.rotate", p.actor, target_type="app")
    req = RotationRequest(**data.model_dump())
    res = await rotate(req, apply=apply)
    if apply:
        # Zonder wachtwoorden: enkel welke app, welk account en hoe het afliep.
        await AuditService(db).record(
            "vault.rotate",
            p.actor,
            outcome="success" if res.ok else "failure",
            target_type="app",
            target_id=base_url(data.url)[:64],
            details={
                "kind": data.kind,
                "username": data.username,
                "changed": res.changed,
                "error": res.message,
            },
        )
        await db.commit()
    return RotationOut(
        ok=res.ok, changed=res.changed, verified=res.verified, steps=res.steps, message=res.message
    )


@router.post(
    "/check", response_model=RotationOut, summary="Roteren voorbereiden: aanmelden met het huidige wachtwoord"
)
async def check(data: RotationIn, p: CurrentPrincipal, db: DbSession):
    return await _run(data, p, db, apply=False)


@router.post("/apply", response_model=RotationOut, summary="Nieuw wachtwoord in de app zetten en testen")
async def apply(data: RotationIn, p: CurrentPrincipal, db: DbSession):
    return await _run(data, p, db, apply=True)
