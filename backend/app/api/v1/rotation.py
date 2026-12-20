from typing import Literal

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import InvalidOperationError
from app.core.i18n import _
from app.core.security import open_secret, seal_secret
from app.models.catalog import NpmConnection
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
    changed: bool = Field(description="Is the new password (possibly) already in the app?")
    verified: bool = Field(description="Signing in with the new password has been tested and works")
    steps: list[str]
    message: str


async def _update_npm_connections(db, settings, data: RotationIn) -> list[str]:
    """Gebruikt een NPM-koppeling van VaultX hetzelfde account, dan krijgt ze het nieuwe wachtwoord."""
    key = settings.secret_key.get_secret_value()
    target = base_url(data.url).lower()
    done: list[str] = []
    for conn in (await db.execute(select(NpmConnection))).scalars():
        if conn.identity.lower() != data.username.lower():
            continue
        try:
            if base_url(conn.base_url).lower() != target:
                continue
            if open_secret(key, conn.secret_ciphertext, f"npm:{conn.id}") != data.current:
                continue
        except (ValueError, InvalidOperationError, InvalidTag):  # kapotte koppeling: overslaan
            continue
        conn.secret_ciphertext = seal_secret(key, data.new or "", f"npm:{conn.id}")
        done.append(_("NPM connection '{name}' in VaultX got the new password.", name=conn.name))
    return done


async def _run(data: RotationIn, p, db, *, apply: bool, settings=None) -> RotationOut:
    if not p.is_admin:
        raise await AuditService(db).deny("vault.rotate", p.actor, target_type="app")
    req = RotationRequest(**data.model_dump())
    res = await rotate(req, apply=apply)
    if apply and res.changed and data.kind == "npm":
        res.steps.extend(await _update_npm_connections(db, settings, data))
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
    "/check", response_model=RotationOut, summary="Prepare rotating: sign in with the current password"
)
async def check(data: RotationIn, p: CurrentPrincipal, db: DbSession):
    return await _run(data, p, db, apply=False)


@router.post("/apply", response_model=RotationOut, summary="Set the new password in the app and test it")
async def apply(data: RotationIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep):
    return await _run(data, p, db, apply=True, settings=settings)
