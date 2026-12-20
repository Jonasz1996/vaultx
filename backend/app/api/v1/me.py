import json
from uuid import UUID

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.users import (
    LoginKeyRemove,
    LoginKeyStart,
    LoginKeyStatus,
    LoginTotpConfirm,
    LoginTotpConfirmed,
    LoginTotpRemove,
    LoginTotpStarted,
    MeOut,
    PasswordChange,
    SessionOut,
    UserOut,
)
from app.schemas.vault import SecurityKeyAdd, SecurityKeyAdded, SecurityKeyOptions, SecurityKeyOut
from app.services.password_login import LoginSecurityKeyService
from app.services.users import UserService
from app.services.webauthn import rp_id

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=MeOut, summary="Logged-in user with memberships")
async def me(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> MeOut:
    svc = UserService(db, settings)
    second = p.user.login_totp_secret is not None
    if not second and p.user.has_password:
        second = bool(await LoginSecurityKeyService(db, settings).keys(p.user.id))
    return MeOut(
        **UserOut.model_validate(p.user).model_dump(),
        memberships=await svc.memberships_of(p.user.id),
        auth_method=p.auth_method,
        default_locale=settings.default_locale,
        login_second_factor=second,
    )


class LocaleIn(BaseModel):
    locale: str | None = Field(
        default=None,
        pattern=r"^[a-z]{2}(-[A-Z]{2})?$",
        description=("Language code, or null = default language"),
    )


@router.put(
    "/locale", summary=("My language for the web interface (null = default language of the installation)")
)
async def set_locale(data: LocaleIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    p.user.locale = data.locale
    await db.commit()
    return {"locale": data.locale, "default_locale": settings.default_locale}


@router.get("/sessions", response_model=list[SessionOut], summary="My active sessions")
async def my_sessions(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> list[SessionOut]:
    sessions = await UserService(db, settings).list_sessions(p, p.user.id)
    return [
        SessionOut.model_validate(s).model_copy(update={"current": s.id == p.session_id}) for s in sessions
    ]


@router.post("/password", summary="Change my VaultX password")
async def change_my_password(
    data: PasswordChange, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> dict:
    await UserService(db, settings).change_own_password(p, data)
    return {"ok": True}


# --- Beveiligingssleutels als tweede stap na het VaultX-wachtwoord ---------------------


@router.get("/security-keys", response_model=LoginKeyStatus, summary="My keys for the password login")
async def my_security_keys(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> LoginKeyStatus:
    keys = await LoginSecurityKeyService(db, settings).keys(p.user.id)
    return LoginKeyStatus(
        available=rp_id(settings) is not None,
        rp_id=rp_id(settings),
        has_password=p.user.has_password,
        keys=[SecurityKeyOut.model_validate(k) for k in keys],
        totp=p.user.login_totp_secret is not None,
    )


@router.post(
    "/security-keys/options",
    response_model=SecurityKeyOptions,
    summary="Link a key, step 1 (after checking your password)",
)
async def security_key_options(
    body: LoginKeyStart, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> SecurityKeyOptions:
    return SecurityKeyOptions(options=await LoginSecurityKeyService(db, settings).options(p, body.password))


@router.post(
    "/security-keys",
    response_model=SecurityKeyAdded,
    status_code=status.HTTP_201_CREATED,
    summary="Link a key, step 2; returns the recovery code with the first key",
)
async def add_security_key(
    body: SecurityKeyAdd, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> SecurityKeyAdded:
    key, recovery = await LoginSecurityKeyService(db, settings).add(p, body.name, json.dumps(body.credential))
    return SecurityKeyAdded(key=SecurityKeyOut.model_validate(key), recovery_code=recovery)


@router.post(
    "/security-keys/challenge",
    response_model=SecurityKeyOptions,
    summary="Options to confirm with a linked key",
)
async def security_key_challenge(
    p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> SecurityKeyOptions:
    return SecurityKeyOptions(options=await LoginSecurityKeyService(db, settings).challenge(p))


@router.post(
    "/security-keys/{key_id}/remove",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a key: password plus a key or the recovery code",
)
async def remove_security_key(
    key_id: UUID, body: LoginKeyRemove, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    await LoginSecurityKeyService(db, settings).remove(
        p,
        key_id,
        body.password,
        security_key=json.dumps(body.security_key) if body.security_key else None,
        recovery_code=body.recovery_code,
        code=body.code,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Authenticator-app (TOTP) als tweede stap, ook op het LAN-IP ---------------------


@router.post(
    "/login-totp/start",
    response_model=LoginTotpStarted,
    summary="Link an authenticator app, step 1 (after checking your password): secret and QR URI",
)
async def login_totp_start(
    body: LoginKeyStart, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> LoginTotpStarted:
    secret, uri = await LoginSecurityKeyService(db, settings).totp_start(p, body.password)
    return LoginTotpStarted(secret=secret, uri=uri)


@router.post(
    "/login-totp/confirm",
    response_model=LoginTotpConfirmed,
    summary="Link an authenticator app, step 2: confirm with a code; recovery code with the first",
)
async def login_totp_confirm(
    body: LoginTotpConfirm, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> LoginTotpConfirmed:
    return LoginTotpConfirmed(
        recovery_code=await LoginSecurityKeyService(db, settings).totp_confirm(p, body.code)
    )


@router.post(
    "/login-totp/remove",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove an authenticator app: password plus a code or the recovery code",
)
async def login_totp_remove(
    body: LoginTotpRemove, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    await LoginSecurityKeyService(db, settings).totp_remove(
        p, body.password, code=body.code, recovery_code=body.recovery_code
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/identities", summary="My Authentik identities: my own and the linked ones")
async def my_identities(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    from app.services.identity import IdentityService

    linked = await IdentityService(db, settings).identities(p.user)
    return {
        "primary": (
            {"issuer": p.user.oidc_issuer, "username": p.user.username, "email": p.user.email}
            if p.user.oidc_issuer
            else None
        ),
        "linked": [
            {
                "id": str(i.id),
                "username": i.username,
                "email": i.email,
                "created_at": i.created_at.isoformat(),
                "last_login_at": i.last_login_at.isoformat() if i.last_login_at else None,
            }
            for i in linked
        ],
    }


@router.delete(
    "/identities/{identity_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unlink a linked Authentik identity",
)
async def unlink_identity(
    identity_id: UUID, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    from app.services.identity import IdentityService

    await IdentityService(db, settings).unlink(p.user, identity_id, p.meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
