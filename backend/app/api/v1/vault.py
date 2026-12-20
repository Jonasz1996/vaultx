import json
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field

from app import plugins
from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import NotFoundError
from app.core.i18n import _
from app.repositories import VaultAccountRepository
from app.schemas.vault import (
    RecoveryKeyCreate,
    RecoveryKeyFinish,
    RecoveryKeyStart,
    RecoveryKeyStartOut,
    RecoveryKeyStatus,
    SecurityKeyAdd,
    SecurityKeyAdded,
    SecurityKeyOptions,
    SecurityKeyOut,
    SecurityKeyStart,
    TwoFactorDisable,
    TwoFactorEnable,
    TwoFactorEnableOut,
    TwoFactorSetup,
    TwoFactorSetupOut,
    UnlockPasskeyOut,
    VaultDeviceOut,
    VaultEnroll,
    VaultPasswordChange,
    VaultReset,
    VaultStatusOut,
    VaultUnlock,
    VaultUnlockOut,
)
from app.services import ntfy, push_relay
from app.services.passkey_unlock import PLUGIN as PASSKEY_PLUGIN
from app.services.passkey_unlock import PasskeyUnlockService
from app.services.principal import Actor
from app.services.recovery_key import RecoveryKeyService
from app.services.vault import VaultService
from app.services.vault_auth import device_type_name
from app.services.vault_domains import groups_of, save_groups
from app.services.vault_notices import VaultNotices
from app.services.webauthn import rp_id

router = APIRouter(prefix="/me/vault", tags=["vault"])


def _device_out(d) -> VaultDeviceOut:
    from app.services.vault_auth import BITWARDEN_TESTED, bitwarden_outdated

    outdated = bitwarden_outdated(d.client_version, d.client_name)
    return VaultDeviceOut.model_validate(d).model_copy(
        update={
            "type_name": device_type_name(d.type),
            "outdated": outdated,
            "tested_version": BITWARDEN_TESTED if outdated else None,
            "push": push_relay.is_registered(d),
        }
    )


async def _status(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> VaultStatusOut:
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    svc = VaultService(db)
    st = await svc.status(p)
    a = st.account
    keys = await svc.security_keys(p.user.id, settings) if a else []
    unlock_keys = (
        await PasskeyUnlockService(db, settings).passkeys(p.user.id)
        if a and plugins.is_enabled(PASSKEY_PLUGIN, settings)
        else []
    )
    return VaultStatusOut(
        enrolled=a is not None,
        email=st.email,
        blocked_reason=st.blocked_reason,
        server_url=settings.public_url,
        kdf=a.kdf_type if a else None,
        kdf_iterations=a.kdf_iterations if a else None,
        kdf_memory=a.kdf_memory if a else None,
        kdf_parallelism=a.kdf_parallelism if a else None,
        kdf_salt=a.kdf_salt if a else None,
        enrolled_at=a.created_at if a else None,
        revision_date=a.revision_date if a else None,
        item_count=st.item_count,
        trash_count=st.trash_count,
        folder_count=st.folder_count,
        note_count=st.note_count,
        two_factor_enabled=bool(a and a.two_factor_enabled),
        two_factor_enabled_at=a.two_factor_enabled_at if a else None,
        authenticator_enabled=bool(a and a.totp_secret is not None),
        security_keys=[SecurityKeyOut.model_validate(k) for k in keys],
        security_keys_available=rp_id(settings) is not None,
        security_keys_rp_id=rp_id(settings),
        unlock_passkeys=[UnlockPasskeyOut.model_validate(k) for k in unlock_keys],
        devices=[_device_out(d) for d in st.devices],
    )


@router.get("", response_model=VaultStatusOut, summary="Status of my vault")
async def vault_status(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> VaultStatusOut:
    return await _status(p, db, settings)


@router.post(
    "",
    response_model=VaultStatusOut,
    status_code=status.HTTP_201_CREATED,
    summary="Activate the vault with client-side derived keys",
)
async def enroll(
    body: VaultEnroll, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> VaultStatusOut:
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    await VaultService(db).enroll(p, body)
    return await _status(p, db, settings)


class VaultExportReport(BaseModel):
    """Wat de browser meldt na een export (backlog 136, 207): enkel aantallen. Een noodkit, een
    .json of een .zip met bijlagen wordt helemaal in de browser gemaakt."""

    format: Literal["noodkit", "json", "zip"] = "noodkit"
    items: int = Field(ge=0, le=1_000_000)
    notes: int = Field(default=0, ge=0, le=1_000_000)
    attachments: int = Field(default=0, ge=0, le=1_000_000)
    # Met een wachtwoord beveiligd (de noodkit altijd).
    encrypted: bool = True


@router.post(
    "/report",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Report a vault export (emergency kit, .json or .zip) for the audit log (only counts)",
)
async def report_export(
    body: VaultExportReport, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    if body.format != "noodkit" and not plugins.is_enabled("kluis-export", settings):
        raise NotFoundError(_("Exporting with attachments is off (plugin kluis-export)"))
    encrypted = body.encrypted or body.format == "noodkit"
    await VaultService(db).record_export(
        p, body.format, items=body.items, notes=body.notes, attachments=body.attachments, encrypted=encrypted
    )
    if body.format == "noodkit":
        ntfy.export_done(
            settings,
            "noodkit",
            p.user.id,
            _("{items} items, {notes} notes", items=body.items, notes=body.notes),
        )
    else:
        amount = _(
            "{items} items, {attachments} attachments", items=body.items, attachments=body.attachments
        ) + ("" if encrypted else _(", UNENCRYPTED"))
        ntfy.export_done(settings, "kluis", p.user.id, amount)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/unlock",
    response_model=VaultUnlockOut,
    summary="Unlock the vault in the browser (encrypted user key after checking the master password)",
)
async def unlock(
    body: VaultUnlock, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> VaultUnlockOut:
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    account = await VaultService(db).unlock(p, body.master_password_hash, settings)
    return VaultUnlockOut(user_key=account.user_key, key_generation=account.key_generation)


@router.post(
    "/password",
    response_model=VaultStatusOut,
    summary="Change master password or key derivation (all devices are signed out)",
)
async def change_password(
    body: VaultPasswordChange, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> VaultStatusOut:
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    await VaultService(db).change_password(p, body, settings)
    return await _status(p, db, settings)


@router.post(
    "/2fa/setup",
    response_model=TwoFactorSetupOut,
    summary="Set up two-step login: new TOTP secret (after checking the master password)",
)
async def two_factor_setup(
    body: TwoFactorSetup, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> TwoFactorSetupOut:
    secret, uri = await VaultService(db).setup_two_factor(p, body.master_password_hash, settings)
    return TwoFactorSetupOut(secret=secret, otpauth_uri=uri)


@router.post(
    "/2fa/enable",
    response_model=TwoFactorEnableOut,
    summary="Turn on two-step login with a first code; returns the recovery code",
)
async def two_factor_enable(
    body: TwoFactorEnable, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> TwoFactorEnableOut:
    return TwoFactorEnableOut(recovery_code=await VaultService(db).enable_two_factor(p, body.code, settings))


@router.post(
    "/2fa/disable",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Turn off two-step login (master password + code or recovery code)",
)
async def two_factor_disable(
    body: TwoFactorDisable, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    await VaultService(db).disable_two_factor(p, body.master_password_hash, body.code, settings, _key(body))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _key(body: TwoFactorDisable) -> str | None:
    return json.dumps(body.security_key) if body.security_key else None


@router.post(
    "/2fa/authenticator/remove",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove the authenticator app (keys stay); master password + second step",
)
async def remove_authenticator(
    body: TwoFactorDisable, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    await VaultService(db).remove_authenticator(p, body.master_password_hash, body.code, _key(body), settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/2fa/challenge",
    response_model=SecurityKeyOptions,
    summary="Options to confirm with a linked key (empty without keys)",
)
async def two_factor_challenge(
    p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> SecurityKeyOptions:
    return SecurityKeyOptions(options=await VaultService(db).two_factor_challenge(p, settings))


@router.post(
    "/2fa/security-keys/options",
    response_model=SecurityKeyOptions,
    summary="Link a security key or passkey, step 1 (after checking the master password)",
)
async def security_key_options(
    body: SecurityKeyStart, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> SecurityKeyOptions:
    return SecurityKeyOptions(
        options=await VaultService(db).security_key_options(p, body.master_password_hash, settings)
    )


@router.post(
    "/2fa/security-keys",
    response_model=SecurityKeyAdded,
    status_code=status.HTTP_201_CREATED,
    summary="Link a security key or passkey, step 2; returns the recovery code with the first",
)
async def add_security_key(
    body: SecurityKeyAdd, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> SecurityKeyAdded:
    key, recovery = await VaultService(db).add_security_key(
        p, body.name, json.dumps(body.credential), settings
    )
    return SecurityKeyAdded(key=SecurityKeyOut.model_validate(key), recovery_code=recovery)


@router.post(
    "/2fa/security-keys/{key_id}/remove",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a security key; master password + second step",
)
async def remove_security_key(
    key_id: UUID, body: TwoFactorDisable, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    await VaultService(db).remove_security_key(
        p, key_id, body.master_password_hash, body.code, _key(body), settings
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/reset",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete the vault with all items (master password, or just logged in again)",
)
async def reset(body: VaultReset, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> Response:
    await VaultService(db).reset(p, body.master_password_hash, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/devices/{device_id}/revoke", response_model=VaultDeviceOut, summary="Sign a device out of my vault"
)
async def revoke_device(device_id: UUID, p: CurrentPrincipal, db: DbSession) -> VaultDeviceOut:
    return _device_out(await VaultService(db).revoke_device(p, device_id))


class ApiKeyIn(BaseModel):
    master_password_hash: str = Field(max_length=128)
    rotate: bool = False


class ApiKeyOut(BaseModel):
    client_id: str
    client_secret: str
    created_at: datetime


@router.post(
    "/api-key",
    response_model=ApiKeyOut,
    summary="View or renew the API key for `bw login --apikey` (after checking the master password)",
)
async def vault_api_key(
    body: ApiKeyIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> ApiKeyOut:
    client_id, secret, created = await VaultService(db).api_key(
        p, body.master_password_hash, settings, rotate=body.rotate
    )
    return ApiKeyOut(client_id=client_id, client_secret=secret, created_at=created)


class VaultNoticeOut(BaseModel):
    kind: str
    level: str
    at: datetime
    title: str
    detail: str


class VaultNoticesOut(BaseModel):
    since: datetime
    notices: list[VaultNoticeOut]


async def _account(p: CurrentPrincipal, db: DbSession, settings: SettingsDep):
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    account = await VaultAccountRepository(db).get(p.user.id)
    if account is None:
        raise NotFoundError(_("You don't have a vault yet"))
    return account


@router.get(
    "/notices",
    response_model=VaultNoticesOut,
    summary="Security notices: new device, failed sign-ins, emergency access",
)
async def vault_notices(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> VaultNoticesOut:
    account = await _account(p, db, settings)
    return VaultNoticesOut.model_validate(await VaultNotices(db).list(p.user, account))


@router.post(
    "/notices/dismiss",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Mark all current security notices as seen",
)
async def dismiss_vault_notices(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> Response:
    account = await _account(p, db, settings)
    await VaultNotices(db).dismiss(account)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class DomainGroups(BaseModel):
    """Equivalente domeinen: elke groep geldt bij het invullen als één site (backlog 192)."""

    groups: list[list[str]] = Field(default_factory=list, max_length=1000)


@router.get(
    "/domains",
    response_model=DomainGroups,
    summary="Equivalent domains (plugin domeinen)",
    dependencies=[Depends(plugins.require("domeinen"))],
)
async def vault_domains(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> DomainGroups:
    return DomainGroups(groups=groups_of(await _account(p, db, settings)))


@router.put(
    "/domains",
    response_model=DomainGroups,
    summary="Save equivalent domains; the Bitwarden apps fetch them on their next sync",
    dependencies=[Depends(plugins.require("domeinen"))],
)
async def save_vault_domains(
    body: DomainGroups, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> DomainGroups:
    account = await _account(p, db, settings)
    groups = await save_groups(
        db, account, body.groups, Actor.for_user(p.user, p.meta), now=datetime.now(UTC)
    )
    return DomainGroups(groups=groups)


# --- Herstelsleutel (grote update 18/12, punt 7; app/services/recovery_key.py) -------------------


@router.get(
    "/recovery-key", response_model=RecoveryKeyStatus, summary="Is there a recovery key for this vault?"
)
async def recovery_key_status(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> RecoveryKeyStatus:
    return await RecoveryKeyService(db, settings).status(p)


@router.post(
    "/recovery-key",
    response_model=RecoveryKeyStatus,
    summary="Create (or replace) the recovery key: the user key wrapped by the browser, and a proof hash",
)
async def recovery_key_create(
    body: RecoveryKeyCreate, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> RecoveryKeyStatus:
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    return await RecoveryKeyService(db, settings).create(p, body)


@router.delete("/recovery-key", status_code=status.HTTP_204_NO_CONTENT, summary="Remove the recovery key")
async def recovery_key_delete(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> Response:
    await RecoveryKeyService(db, settings).delete(p)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/recovery-key/start",
    response_model=RecoveryKeyStartOut,
    summary="Forgot the master password, step 1: prove the recovery key, get the wrapped user key",
)
async def recovery_key_start(
    body: RecoveryKeyStart, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> RecoveryKeyStartOut:
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    account, row = await RecoveryKeyService(db, settings).start(p, body.auth)
    return RecoveryKeyStartOut(
        enc_user_key=row.enc_user_key,
        kdf=account.kdf_type,
        kdf_iterations=account.kdf_iterations,
        kdf_memory=account.kdf_memory,
        kdf_parallelism=account.kdf_parallelism,
    )


@router.post(
    "/recovery-key/finish",
    response_model=VaultStatusOut,
    summary="Forgot the master password, step 2: set a new master password (all devices are signed out)",
)
async def recovery_key_finish(
    body: RecoveryKeyFinish, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> VaultStatusOut:
    if not settings.vault_enabled:
        raise NotFoundError(_("The vault is switched off on this server"))
    await RecoveryKeyService(db, settings).finish(p, body)
    return await _status(p, db, settings)
