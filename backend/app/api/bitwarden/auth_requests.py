"""Inloggen met apparaat (plugin inloggen-met-apparaat, backlog 194): ``/api/auth-requests`` zoals de
Bitwarden-apps het aanroepen. Het verloop en de regels staan in app/services/vault_auth_requests.py; het
aanmelden zelf in ``/identity/connect/token`` (``authRequest``), het wachten op het antwoord in
``/notifications/anonymous-hub``."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from app import plugins
from app.api.bitwarden.deps import BitwardenRoute, Caller, vault_enabled
from app.api.deps import DbSession, MetaDep, SettingsDep
from app.core.errors import NotFoundError, TooManyAttemptsError
from app.schemas.bitwarden import _CamelIn, list_json
from app.services.login_attempts import (
    AUTH_REQUEST_IP,
    AUTH_REQUEST_IP_LIMIT,
    AUTH_REQUEST_IP_WINDOW,
    AUTH_RESPONSE_IP,
    AUTH_RESPONSE_IP_LIMIT,
    AUTH_RESPONSE_IP_WINDOW,
    IDENTITY_IP,
    IDENTITY_IP_LIMIT,
    IDENTITY_IP_WINDOW,
)
from app.services.vault_auth_requests import (
    ACCESS_CODE_MAX,
    KEY_MAX,
    PLUGIN,
    PUBLIC_KEY_MAX,
    AuthRequestService,
)

router = APIRouter(
    prefix="/api",
    tags=["bitwarden-api"],
    route_class=BitwardenRoute,
    dependencies=[Depends(vault_enabled), Depends(plugins.require(PLUGIN))],
)

GONE = "Deze aanmeldaanvraag bestaat niet, is verlopen of de code klopt niet."


class AuthRequestIn(_CamelIn):
    email: str = Field(min_length=3, max_length=320)
    public_key: str = Field(alias="publicKey", min_length=1, max_length=PUBLIC_KEY_MAX)
    device_identifier: str = Field(alias="deviceIdentifier", min_length=1, max_length=255)
    access_code: str = Field(alias="accessCode", min_length=1, max_length=ACCESS_CODE_MAX)
    type: int = 0


class AuthResponseIn(_CamelIn):
    key: str | None = Field(None, max_length=KEY_MAX)
    master_password_hash: str | None = Field(None, alias="masterPasswordHash", max_length=1024)
    device_identifier: str = Field(alias="deviceIdentifier", min_length=1, max_length=255)
    request_approved: bool = Field(alias="requestApproved")


def _device_type(request: Request) -> int | None:
    try:
        return int(request.headers.get("device-type", ""))
    except ValueError:
        return None


@router.post("/auth-requests", summary="Inloggen met apparaat: een bekend toestel vraagt aan te melden")
@router.post("/auth-requests/", include_in_schema=False)
async def create(
    body: AuthRequestIn, request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> dict[str, Any]:
    if meta.ip_address and not AUTH_REQUEST_IP.allow(
        [f"ip:{meta.ip_address}"], AUTH_REQUEST_IP_LIMIT, AUTH_REQUEST_IP_WINDOW
    ):
        raise TooManyAttemptsError(
            "Te veel aanmeldaanvragen vanaf dit adres. Probeer het over een kwartier opnieuw.",
            retry_after=AUTH_REQUEST_IP_WINDOW,
        )
    svc = AuthRequestService(db, settings)
    row = await svc.create(
        email=body.email,
        public_key=body.public_key,
        device_identifier=body.device_identifier,
        access_code=body.access_code,
        request_type=body.type,
        device_type=_device_type(request),
        meta=meta,
    )
    return (await svc.as_json([row]))[0]


@router.post("/auth-requests/admin-request", include_in_schema=False)
async def admin_request() -> None:
    # Goedkeuring door een beheerder hoort bij Trusted Device Encryption, dat VaultX niet kent
    # (CVE-2026-60104 zat net daar).
    raise NotFoundError("Goedkeuring door een beheerder (Trusted Device Encryption) kent VaultX niet.")


@router.get("/auth-requests", summary="Open aanmeldaanvragen van je andere toestellen")
@router.get("/auth-requests/pending", summary="Open aanmeldaanvragen (zoals /auth-requests)")
async def pending(c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    svc = AuthRequestService(db, settings)
    return list_json(await svc.as_json(await svc.pending(c.account.user_id)))


@router.get("/auth-requests/{request_id}", summary="Eén aanmeldaanvraag van deze kluis")
async def get_one(request_id: UUID, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    svc = AuthRequestService(db, settings)
    return (await svc.as_json([await svc.get(c.account.user_id, request_id)]))[0]


@router.put("/auth-requests/{request_id}", summary="Aanmeldaanvraag goedkeuren of weigeren")
async def respond(
    request_id: UUID, body: AuthResponseIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    svc = AuthRequestService(db, settings)
    row = await svc.respond(
        c,
        request_id,
        approve=body.request_approved,
        key=body.key,
        master_password_hash=body.master_password_hash,
        device_identifier=body.device_identifier,
    )
    return (await svc.as_json([row]))[0]


@router.get("/auth-requests/{request_id}/response", summary="Het antwoord, voor het toestel dat aanvroeg")
async def response(
    request_id: UUID,
    db: DbSession,
    settings: SettingsDep,
    meta: MetaDep,
    code: str = Query("", max_length=ACCESS_CODE_MAX),
) -> dict[str, Any]:
    ip = [f"ip:{meta.ip_address}"] if meta.ip_address else []
    if ip and (
        IDENTITY_IP.blocked(ip, IDENTITY_IP_LIMIT, IDENTITY_IP_WINDOW)
        or not AUTH_RESPONSE_IP.allow(ip, AUTH_RESPONSE_IP_LIMIT, AUTH_RESPONSE_IP_WINDOW)
    ):
        raise TooManyAttemptsError(
            "Te veel aanvragen vanaf dit adres. Probeer het over een minuut opnieuw.",
            retry_after=AUTH_RESPONSE_IP_WINDOW,
        )
    svc = AuthRequestService(db, settings)
    row, wrong_code = await svc.response(request_id, code)
    if row is None:
        # Een foute code telt mee voor de grens op mislukte aanmeldingen per IP.
        if wrong_code and ip:
            IDENTITY_IP.fail(ip)
        raise NotFoundError(GONE)
    return (await svc.as_json([row]))[0]
