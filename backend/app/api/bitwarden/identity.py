"""/identity: prelogin, token-endpoint en (geweigerde) registratie."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.api.bitwarden.deps import BitwardenRoute, vault_enabled
from app.api.deps import DbSession, MetaDep, SettingsDep
from app.core.errors import InvalidOperationError, TooManyAttemptsError
from app.core.i18n import _
from app.schemas.bitwarden import PreloginIn, prelogin_json, token_json
from app.services import ntfy
from app.services.bitwarden_sso import SSO_CLIENTS
from app.services.login_attempts import (
    IDENTITY_IP,
    IDENTITY_IP_LIMIT,
    IDENTITY_IP_WINDOW,
    PRELOGIN_IP,
    PRELOGIN_IP_LIMIT,
    PRELOGIN_IP_WINDOW,
)
from app.services.vault_auth import IdentityError, TwoFactorInput, VaultAuthService
from app.services.vault_sends import SendAccessService

router = APIRouter(
    prefix="/identity",
    tags=["bitwarden-identity"],
    route_class=BitwardenRoute,
    dependencies=[Depends(vault_enabled)],
)

# client_id's van de officiële clients.
KNOWN_CLIENTS = {"web", "browser", "desktop", "mobile", "cli", "connector"}


@router.post("/accounts/prelogin/password", summary="KDF settings and salt for an email address")
@router.post("/accounts/prelogin", summary="KDF settings (old path)", include_in_schema=False)
async def prelogin(body: PreloginIn, db: DbSession, settings: SettingsDep, meta: MetaDep) -> dict[str, Any]:
    if meta.ip_address and not PRELOGIN_IP.allow(
        [f"ip:{meta.ip_address}"], PRELOGIN_IP_LIMIT, PRELOGIN_IP_WINDOW
    ):
        raise TooManyAttemptsError(
            _("Too many requests from this address. Try again in a minute."),
            retry_after=PRELOGIN_IP_WINDOW,
        )
    return prelogin_json(await VaultAuthService(db, settings).prelogin(body.email))


def _form_value(form: Any, *names: str) -> str:
    for name in names:
        value = form.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _counts_as_failure(exc: IdentityError, grant_type: str) -> bool:
    """Fout wachtwoord, geheim of Send-id; niet: een tweede stap vragen of een verlopen refresh token."""
    if grant_type == "refresh_token" or exc.error not in ("invalid_grant", "invalid_client"):
        return False
    return "TwoFactorProviders2" not in exc.extra and "TwoFactorProviders" not in exc.extra


@router.post("/connect/token", summary="Log in or refresh a token (OAuth2, form-encoded)")
async def token(request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep) -> dict[str, Any]:
    form = await request.form()
    grant_type = _form_value(form, "grant_type")
    ip = [f"ip:{meta.ip_address}"] if meta.ip_address else []
    if (
        ip
        and grant_type != "refresh_token"
        and IDENTITY_IP.blocked(ip, IDENTITY_IP_LIMIT, IDENTITY_IP_WINDOW)
    ):
        raise IdentityError(
            "invalid_grant",
            _("Too many failed attempts from this address. Try again in a quarter of an hour."),
            retry_after=IDENTITY_IP_WINDOW,
        )
    try:
        return await _token(
            form,
            grant_type,
            db,
            settings,
            meta,
            request.headers.get("Bitwarden-Client-Version"),
            request.headers.get("Bitwarden-Client-Name"),
        )
    except IdentityError as exc:
        if ip and _counts_as_failure(exc, grant_type):
            IDENTITY_IP.fail(ip)
            if IDENTITY_IP.blocked(ip, IDENTITY_IP_LIMIT, IDENTITY_IP_WINDOW):
                ntfy.later(
                    settings,
                    f"kluis-ip-limiet:{ntfy.hashed(meta.ip_address)}",
                    _("Sign-in attempts on the vault blocked"),
                    _(
                        (
                            "{IDENTITY_IP_LIMIT} failed sign-ins in {value} minutes from one address "
                            "(Bitwarden apps, password, API key or Send): VaultX refuses that address for "
                            "a while. Details in the audit log."
                        ),
                        IDENTITY_IP_LIMIT=IDENTITY_IP_LIMIT,
                        value=IDENTITY_IP_WINDOW // 60,
                    ),
                    priority=ntfy.WAARSCHUWING,
                    tags=("no_entry",),
                    click="/audit?outcome=failure",
                )
        raise


async def _token(
    form: Any,
    grant_type: str,
    db: Any,
    settings: Any,
    meta: Any,
    client_version: str | None = None,
    client_name: str | None = None,
) -> dict[str, Any]:
    client_id = _form_value(form, "client_id") or "web"
    svc = VaultAuthService(db, settings)
    svc.client_version = client_version
    # "vaultx-sync" is voorbehouden aan de notitie-API (X-VaultX-Sync-Version).
    if client_name:
        svc.client_name = "bitwarden" if client_name.strip().lower() == "vaultx-sync" else client_name[:32]

    if grant_type == "refresh_token":
        refresh = _form_value(form, "refresh_token")
        if not refresh:
            raise IdentityError("invalid_request", _("refresh_token is missing"))
        return token_json(await svc.refresh_grant(refresh, client_id))

    if grant_type == "send_access":
        # Een Send openen (wie de link heeft, zonder account): kort token voor /api/sends/access.
        token_, expires_in, hints = await SendAccessService(db, settings).token(
            _form_value(form, "send_id")[:64],
            _form_value(form, "password_hash_b64")[:1024] or None,
            _form_value(form, "email")[:320] or None,
        )
        return {
            "access_token": token_,
            "expires_in": expires_in,
            "token_type": "Bearer",
            "scope": "api.send.access",
            **hints,  # vaultx_once, vaultx_remaining: voor de VaultX-pagina, clients negeren ze
        }

    if grant_type == "client_credentials":
        client_id = _form_value(form, "client_id")
        secret = _form_value(form, "client_secret")
        identifier = _form_value(form, "deviceIdentifier", "device_identifier")
        if not client_id or not secret or not identifier:
            raise IdentityError(
                "invalid_request", _("client_id, client_secret and deviceIdentifier are required")
            )
        try:
            device_type = int(_form_value(form, "deviceType", "device_type") or "14")
        except ValueError:
            device_type = 14
        return token_json(
            await svc.api_key_grant(
                client_id=client_id[:64],
                client_secret=secret[:128],
                device_identifier=identifier[:255],
                device_name=(_form_value(form, "deviceName", "device_name") or _("unknown"))[:255],
                device_type=device_type,
                meta=meta,
            )
        )

    if grant_type == "authorization_code":
        # Bitwarden-apps via Authentik (plugin bitwarden-sso, backlog 177): de code van na Authentik.
        if client_id not in SSO_CLIENTS:
            raise IdentityError("invalid_client", _("Unknown client"))
        code = _form_value(form, "code")
        verifier = _form_value(form, "code_verifier")
        redirect_uri = _form_value(form, "redirect_uri")
        identifier = _form_value(form, "deviceIdentifier", "device_identifier")
        if not code or not verifier or not redirect_uri or not identifier:
            raise IdentityError(
                "invalid_request", _("code, code_verifier, redirect_uri and deviceIdentifier are required")
            )
        grant = await svc.sso_grant(
            code=code[:128],
            code_verifier=verifier[:128],
            redirect_uri=redirect_uri[:255],
            client_id=client_id,
            device_identifier=identifier[:255],
            device_name=_device_name(form),
            device_type=_device_type(form),
            meta=meta,
            two_factor=_two_factor(form),
        )
        return token_json(grant)

    if grant_type == "webauthn":
        # De webkluis van VaultX ontgrendelen met een passkey (plugin kluis-passkey, backlog 264). De
        # challenge kreeg enkel een VaultX-sessie; de PRF-uitvoer blijft in de browser.
        if client_id != "web":
            raise IdentityError("invalid_client", _("Unknown client"))
        username = _form_value(form, "username")
        response = _form_value(form, "deviceResponse", "device_response")
        identifier = _form_value(form, "deviceIdentifier", "device_identifier")
        if not username or not response or not identifier:
            raise IdentityError(
                "invalid_request", _("username, deviceResponse and deviceIdentifier are required")
            )
        grant = await svc.passkey_grant(
            username=username,
            device_response=_without_prf(response[:16384]),
            client_id=client_id,
            device_identifier=identifier[:255],
            device_name=_device_name(form),
            device_type=_device_type(form),
            meta=meta,
        )
        return token_json(grant)

    if grant_type != "password":
        raise IdentityError(
            "unsupported_grant_type",
            _(
                "This login method is not supported. Log in with email and master password or with "
                "your API key (`bw login --apikey`)."
            ),
        )
    if client_id not in KNOWN_CLIENTS:
        raise IdentityError("invalid_client", _("Unknown client"))
    username = _form_value(form, "username")
    password = _form_value(form, "password")
    identifier = _form_value(form, "deviceIdentifier", "device_identifier")
    if not username or not password or not identifier:
        raise IdentityError("invalid_request", _("username, password and deviceIdentifier are required"))
    auth_request = _form_value(form, "authRequest", "auth_request")
    if auth_request:
        # Inloggen met apparaat (plugin inloggen-met-apparaat, backlog 194): het wachtwoord is de
        # toegangscode van de aanvraag die een ander toestel goedkeurde.
        grant = await svc.auth_request_grant(
            username=username,
            access_code=password[:256],
            auth_request_id=auth_request[:64],
            client_id=client_id,
            device_identifier=identifier[:255],
            device_name=_device_name(form),
            device_type=_device_type(form),
            meta=meta,
            two_factor=_two_factor(form),
        )
        return token_json(grant)
    grant = await svc.password_grant(
        username=username,
        password_hash=password,
        client_id=client_id,
        device_identifier=identifier[:255],
        device_name=_device_name(form),
        device_type=_device_type(form),
        meta=meta,
        two_factor=_two_factor(form),
    )
    return token_json(grant)


def _without_prf(response: str) -> str:
    """Het antwoord van de passkey zonder wat de browser over uitbreidingen meldt (PRF-uitvoer mag de
    server nooit zien). Onleesbare JSON laat de controle zelf weigeren."""
    try:
        data = json.loads(response)
    except ValueError:
        return response
    if not isinstance(data, dict):
        return response
    from app.services.passkey_unlock import without_prf

    return json.dumps(without_prf(data))


def _two_factor(form: Any) -> TwoFactorInput | None:
    token_2fa = _form_value(form, "twoFactorToken")
    if not token_2fa:
        return None
    try:
        provider: int | None = int(_form_value(form, "twoFactorProvider"))
    except ValueError:
        provider = None
    remember = _form_value(form, "twoFactorRemember") in ("1", "true", "True")
    # Een antwoord van een beveiligingssleutel (provider 7) is JSON van enkele honderden bytes.
    return TwoFactorInput(provider, token_2fa[:16384], remember)


def _device_type(form: Any) -> int:
    try:
        return int(_form_value(form, "deviceType", "device_type") or "14")
    except ValueError:
        return 14


def _device_name(form: Any) -> str:
    return (_form_value(form, "deviceName", "device_name") or _("unknown"))[:255]


@router.post("/accounts/register/send-verification-email", include_in_schema=False)
@router.post("/accounts/register/finish", include_in_schema=False)
@router.post("/accounts/register", include_in_schema=False)
async def register(settings: SettingsDep) -> None:
    raise InvalidOperationError(
        _(
            "You create a vault in VaultX itself, after logging in through Authentik: {public_url}/vault",
            public_url=settings.public_url,
        )
    )
