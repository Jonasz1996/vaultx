"""Bitwarden-apps via Authentik: het begin van *Eenmalige aanmelding* (plugin bitwarden-sso, backlog 177).

``/identity/sso/prevalidate`` en ``/identity/connect/authorize`` zoals de clients van Bitwarden ze
aanroepen, plus ``/api/organizations/domain/sso/verified`` (backlog 178) zodat de apps de
SSO-identificatie zelf invullen. Het vervolg (terug van Authentik) zit in ``/auth/callback``, het
inruilen van de code in ``/identity/connect/token`` (``grant_type=authorization_code``). Zie
app/services/bitwarden_sso.py.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app import plugins
from app.api.auth import STATE_COOKIE, STATE_MAX_AGE, _authentik_origin, _cookie_secure, _serializer
from app.api.bitwarden.deps import vault_enabled
from app.api.deps import OIDCDep, SettingsDep
from app.core.i18n import _
from app.core.security import new_token, pkce_challenge
from app.schemas.bitwarden import api_error_json
from app.services import bitwarden_sso
from app.services.oidc import OIDCError

log = logging.getLogger(__name__)

router = APIRouter(prefix="/identity", tags=["bitwarden-identity"], dependencies=[Depends(vault_enabled)])
api_router = APIRouter(prefix="/api", tags=["bitwarden-api"], dependencies=[Depends(vault_enabled)])


def _to_login(code: str) -> RedirectResponse:
    """Een fout vóór Authentik: de loginpagina van VaultX legt uit wat er mis is (relatief adres)."""
    return RedirectResponse(f"/login?{urlencode({'error': code})}", status_code=303)


@router.get("/sso/prevalidate", summary="Bitwarden apps via Authentik: is single sign-on possible here?")
async def prevalidate(settings: SettingsDep, domainHint: Annotated[str, Query(max_length=256)] = "") -> Any:  # noqa: N803
    """De apps vragen dit vóór ze de browser openen. De SSO-identificatie (``domainHint``) maakt
    niet uit: VaultX kent één identity provider. Het token gaat als ``ssoToken`` mee naar
    authorize en wordt daar niet gebruikt (zoals bij Vaultwarden)."""
    if not plugins.is_enabled(bitwarden_sso.PLUGIN, settings):
        return JSONResponse(api_error_json(_(bitwarden_sso.OFF)), status_code=400)
    return {"token": new_token(24)}


@router.get(
    "/connect/authorize",
    summary="Bitwarden apps via Authentik: to Authentik (OAuth2 authorization code + PKCE)",
    response_class=RedirectResponse,
    responses={303: {"description": "To Authentik, or to the login page with the reason"}},
)
async def authorize(
    request: Request,
    settings: SettingsDep,
    oidc: OIDCDep,
    client_id: Annotated[str, Query(max_length=32)] = "",
    redirect_uri: Annotated[str, Query(max_length=255)] = "",
    response_type: Annotated[str, Query(max_length=32)] = "code",
    state: Annotated[str, Query(max_length=512)] = "",
    code_challenge: Annotated[str, Query(max_length=128)] = "",
    code_challenge_method: Annotated[str, Query(max_length=16)] = "",
) -> Response:
    """``scope``, ``response_mode``, ``domain_hint`` en ``ssoToken`` sturen de apps ook mee; VaultX
    heeft ze niet nodig."""
    if not plugins.is_enabled(bitwarden_sso.PLUGIN, settings):
        return _to_login("bitwarden_sso_off")
    pending = bitwarden_sso.check_request(
        client_id=client_id,
        redirect_uri=redirect_uri,
        state=state,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        response_type=response_type,
        origins=settings.allowed_origins,
    )
    if pending is None:
        log.info("Bitwarden SSO: invalid request from client %r to %r", client_id[:16], redirect_uri[:80])
        return _to_login("bitwarden_sso_request")
    if not settings.oidc_configured:
        return _to_login("authentik_not_configured")
    origin = _authentik_origin(request, settings)
    if origin is None:
        return _to_login("authentik_not_here")
    redirect = f"{origin}/auth/callback"
    oidc_state, nonce, verifier = new_token(), new_token(), new_token(48)
    try:
        url = await oidc.authorization_url(
            state=oidc_state, nonce=nonce, code_challenge=pkce_challenge(verifier), redirect_uri=redirect
        )
    except OIDCError:
        return _to_login("idp_unreachable")
    resp = RedirectResponse(url, status_code=303)
    # Dezelfde ondertekende cookie als de gewone Authentik-login, met de vraag van de app erbij
    # ("bw"). Ze bindt de terugkeer ook aan deze browser.
    resp.set_cookie(
        STATE_COOKIE,
        _serializer(settings).dumps(
            {
                "s": oidc_state,
                "n": nonce,
                "v": verifier,
                "next": "/",
                "r": redirect,
                "q": False,
                "l": False,
                "bw": pending,
            }
        ),
        max_age=STATE_MAX_AGE,
        path="/auth",
        httponly=True,
        secure=_cookie_secure(request, settings),
        samesite="lax",
    )
    return resp


class SsoEmailIn(BaseModel):
    email: str = Field(default="", max_length=256)


@api_router.post(
    "/organizations/domain/sso/verified",
    summary="Bitwarden apps via Authentik: the SSO identifier for an email address",
)
async def verified_domains(settings: SettingsDep, body: SsoEmailIn | None = None) -> Any:
    """Na *Eenmalige aanmelding gebruiken* vraagt de app (webkluis-pagina, Android, iPhone) hiermee
    de SSO-identificatie bij het e-mailadres. Met de plugin aan is dat altijd ``vaultx``: de app
    vult ze in en gaat meteen verder. Elk adres krijgt hetzelfde antwoord, dus niemand kan zo nagaan
    wie een account heeft. Plugin uit: 404, zoals vroeger; de app vraagt de identificatie dan zelf,
    zonder foutmelding."""
    if not plugins.is_enabled(bitwarden_sso.PLUGIN, settings):
        return JSONResponse(api_error_json(_(bitwarden_sso.OFF)), status_code=404)
    email = body.email.strip().lower() if body else ""
    domain = email.rpartition("@")[2] if "@" in email else ""
    return {
        "object": "list",
        "data": [
            {
                "organizationName": "VaultX",
                "organizationIdentifier": bitwarden_sso.IDENTIFIER,
                "domainName": domain,
                "object": "verifiedOrganizationDomainSsoDetails",
            }
        ],
        "continuationToken": None,
    }
