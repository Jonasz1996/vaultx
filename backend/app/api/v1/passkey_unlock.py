"""Kluis ontgrendelen met een passkey (backlog 264, plugin kluis-passkey). Zie services/passkey_unlock.py.

Alles hier vraagt een VaultX-sessie in de browser (cookie): een passkey is een browserding, en een
Authentik-token of API-sleutel krijgt zo nooit een challenge. De webkluis haalt daarna haar tokens met
``grant_type=webauthn`` op ``/identity/connect/token``; Notities en de Configs-kluis gebruiken ``/unlock``.
"""

import json
from uuid import UUID

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import PermissionDeniedError
from app.schemas.vault import (
    UnlockPasskeyAdd,
    UnlockPasskeyChallenge,
    UnlockPasskeyOpen,
    UnlockPasskeyOpened,
    UnlockPasskeyOptions,
    UnlockPasskeyOut,
    UnlockPasskeyStart,
)
from app.services.passkey_unlock import PRF_SALT, PasskeyUnlockService, b64url, without_prf
from app.services.principal import Principal

router = APIRouter(prefix="/me/vault/unlock-passkeys", tags=["vault"])


def _browser(p: Principal) -> None:
    if p.auth_method != "session":
        raise PermissionDeniedError("Enkel in de browser, met een VaultX-sessie.")


@router.get("", response_model=list[UnlockPasskeyOut], summary="Mijn passkeys om de kluis te ontgrendelen")
async def list_passkeys(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> list[UnlockPasskeyOut]:
    return [
        UnlockPasskeyOut.model_validate(c)
        for c in await PasskeyUnlockService(db, settings).passkeys(p.user.id)
    ]


@router.post(
    "/options",
    response_model=UnlockPasskeyOptions,
    summary="Passkey koppelen, stap 1 (master password en, als die aan staat, de tweede stap)",
)
async def registration_options(
    body: UnlockPasskeyStart, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> UnlockPasskeyOptions:
    _browser(p)
    options, user_key = await PasskeyUnlockService(db, settings).registration_options(
        p,
        body.master_password_hash,
        body.code,
        json.dumps(body.security_key) if body.security_key else None,
    )
    return UnlockPasskeyOptions(options=options, prf_salt=b64url(PRF_SALT), user_key=user_key)


@router.post(
    "",
    response_model=UnlockPasskeyOut,
    status_code=status.HTTP_201_CREATED,
    summary="Passkey koppelen, stap 2: de passkey en de user key die de browser ermee inpakte",
)
async def add_passkey(
    body: UnlockPasskeyAdd, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> UnlockPasskeyOut:
    _browser(p)
    cred = await PasskeyUnlockService(db, settings).add(p, body.name, body.credential, body.wrapped_user_key)
    return UnlockPasskeyOut.model_validate(cred)


@router.delete("/{passkey_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Passkey weghalen")
async def remove_passkey(
    passkey_id: UUID, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    _browser(p)
    await PasskeyUnlockService(db, settings).remove(p, passkey_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/challenge",
    response_model=UnlockPasskeyChallenge,
    summary="Opties om te ontgrendelen (navigator.credentials.get met PRF)",
)
async def challenge(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> UnlockPasskeyChallenge:
    _browser(p)
    return UnlockPasskeyChallenge(options=await PasskeyUnlockService(db, settings).unlock_options(p))


@router.post(
    "/unlock",
    response_model=UnlockPasskeyOpened,
    summary="Ontgrendelen voor Notities en de Configs-kluis: de ingepakte user key",
)
async def unlock(
    body: UnlockPasskeyOpen, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> UnlockPasskeyOpened:
    _browser(p)
    wrapped, generation = await PasskeyUnlockService(db, settings).open(
        p, json.dumps(without_prf(body.credential))
    )
    return UnlockPasskeyOpened(wrapped_user_key=wrapped, key_generation=generation)
