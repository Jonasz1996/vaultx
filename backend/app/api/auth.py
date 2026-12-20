"""Login, callback en logout via Authentik (OIDC authorization code + PKCE), plus de gewone
login met een VaultX-wachtwoord (fase 8)."""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app import plugins
from app.api.deps import CSRF_HEADER, DbSession, MetaDep, OIDCDep, SettingsDep
from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.errors import (
    InvalidOperationError,
    NotFoundError,
    PermissionDeniedError,
    TooManyAttemptsError,
)
from app.core.i18n import N_, _
from app.core.network import from_outside, is_external, lan_host
from app.core.security import new_token, pkce_challenge
from app.models import AuditLog, User
from app.repositories import UserRepository
from app.services import account_reset, bitwarden_sso, ntfy
from app.services.audit import AuditService
from app.services.identity import IdentityService, UnknownIdentityError
from app.services.ldap_login import LdapLoginService, ldap_source
from app.services.ldap_probe import default_connection
from app.services.oidc import CLOCK_LEEWAY_SECONDS, LOGOUT_TOKEN_MAX_AGE, OIDCError
from app.services.password_login import (
    MAX_PASSWORD_LENGTH,
    PasswordChangeRequired,
    PasswordLoginService,
    SecondStep,
)
from app.services.principal import Actor
from app.services.sessions import SessionService

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

STATE_COOKIE = "vaultx_oidc"
STATE_MAX_AGE = 600
# Een Authentik-identiteit zonder account wacht hier (ondertekend, 10 minuten) op de keuze:
# koppelen aan een bestaand account of bewust een nieuw account.
PENDING_COOKIE = "vaultx_oidc_pending"
PENDING_MAX_AGE = 600
PENDING_CLAIMS = (
    "iss",
    "sub",
    "email",
    "email_verified",
    "preferred_username",
    "name",
    "groups",
    "sid",
    "amr",
)
# Antwoorden van Authentik op een stille poging (prompt=none) die enkel betekenen: "hier moet de
# gebruiker zelf iets doen". Geen fout, dan volgt gewoon het echte aanmelden.
SILENT_LOGIN_ERRORS = {
    "login_required",
    "consent_required",
    "interaction_required",
    "account_selection_required",
}


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret_key.get_secret_value(), salt="vaultx-oidc-state")


# Relatief pad binnen VaultX: begint met één "/", geen backslash, spaties of
# stuurtekens (browsers strippen tabs, waardoor "/\t/evil" anders "//evil" wordt).
_SAFE_NEXT_RE = re.compile(r"^/(?![/\\])[A-Za-z0-9\-._~!$&'()*+,;=:@%/?#]*$")


def safe_next(value: str | None) -> str:
    """Enkel relatieve paden binnen VaultX (geen open redirect)."""
    if not value or len(value) > 2048 or not _SAFE_NEXT_RE.match(value):
        return "/"
    return value


def _error_redirect(code: str, next: str | None = None) -> RedirectResponse:
    # Relatief: de browser blijft op het adres waarop hij VaultX opende.
    query = {"error": code}
    if next and next != "/":
        query["next"] = next
    resp = RedirectResponse(f"/login?{urlencode(query)}", status_code=303)
    resp.delete_cookie(STATE_COOKIE, path="/auth")
    return resp


def _request_origin(request: Request) -> str:
    """Origin zoals de browser hem ziet (Host via nginx, schema via X-Forwarded-Proto)."""
    return f"{request.url.scheme}://{request.url.netloc}".lower()


def _allowed_origin(request: Request, settings: Settings) -> str | None:
    """Het origin van deze request als het in de configuratie staat; nooit blind de Host volgen."""
    origin = _request_origin(request)
    return origin if origin in settings.allowed_origins else None


def _cookie_secure(request: Request, settings: Settings) -> bool:
    """Secure-vlag voor cookies op dit adres.

    Altijd Secure, behalve bij een http-verzoek op een adres dat bewust zonder TLS mag: een
    http-origin uit VAULTX_EXTRA_ORIGINS of een privé/loopback-IP (bv. http://192.168.0.50 op
    het LAN). Een browser bewaart een Secure-cookie over http niet, dan lukt inloggen daar nooit.
    Een domeinnaam over http (bv. de publieke naam zonder NPM ervoor) krijgt nooit zo'n cookie.
    """
    if not settings.cookie_secure:
        return False
    if request.url.scheme == "https":
        return True
    if _request_origin(request) in settings.extra_origins:
        return False
    try:
        ip = ipaddress.ip_address((request.url.hostname or "").strip("[]"))
    except ValueError:
        return True
    return not (ip.is_private or ip.is_loopback)


def _authentik_origin(request: Request, settings: Settings) -> str | None:
    """Origin waarvoor een Authentik-login kan: geconfigureerd, of dezelfde host als de publieke URL."""
    origin = _allowed_origin(request, settings)
    if origin is None and request.url.hostname == urlsplit(settings.public_url).hostname:
        origin = settings.public_origin  # zelfde host: de cookie hangt niet af van schema of poort
    return origin


@router.get("/login", summary="Start login at Authentik")
async def login(
    request: Request,
    settings: SettingsDep,
    oidc: OIDCDep,
    next: str | None = None,
    silent: str | None = None,
    link: str | None = None,
) -> Response:
    """Naar Authentik. Met ``silent=1`` eerst stil (prompt=none): wie daar al aangemeld is, komt
    zonder klik terug; anders volgt het echte aanmelden of de loginpagina (zie callback).
    ``silent=only`` (VaultX Invuller): enkel stil, nooit het aanmeldscherm van Authentik."""
    next = safe_next(next)
    linking = link in ("1", "true")
    only = silent == "only" and not linking
    silent = only or (silent in ("1", "true") and settings.oidc_silent_login and not linking)
    if not settings.oidc_configured:
        return _error_redirect("authentik_not_configured", next)
    origin = _authentik_origin(request, settings)
    if origin is None:
        # Authentik stuurt enkel terug naar een geregistreerde redirect-URI. Niet stilletjes naar
        # het publieke adres springen (dat is misschien onbereikbaar): op dit adres kan het niet.
        log.info("Authentik login on %s, which is not in VAULTX_EXTRA_ORIGINS", _request_origin(request))
        return _error_redirect("authentik_not_here", next)
    redirect_uri = f"{origin}/auth/callback"
    state, nonce, verifier = new_token(), new_token(), new_token(48)
    try:
        url = await oidc.authorization_url(
            state=state,
            nonce=nonce,
            code_challenge=pkce_challenge(verifier),
            redirect_uri=redirect_uri,
            # Koppelen: Authentik vraagt opnieuw wie je bent, zodat je een ander account kan kiezen.
            prompt="none" if silent else "login" if linking else None,
        )
    except OIDCError:
        return _error_redirect("idp_unreachable", next)
    resp = RedirectResponse(url, status_code=303)
    resp.set_cookie(
        STATE_COOKIE,
        _serializer(settings).dumps(
            {
                "s": state,
                "n": nonce,
                "v": verifier,
                "next": next,
                "r": redirect_uri,
                "q": "only" if only else silent,
                "l": linking,
            }
        ),
        max_age=STATE_MAX_AGE,
        path="/auth",
        httponly=True,
        secure=_cookie_secure(request, settings),
        samesite="lax",
    )
    return resp


@router.get("/callback", summary="OIDC redirect-URI")
async def callback(
    request: Request,
    db: DbSession,
    settings: SettingsDep,
    oidc: OIDCDep,
    meta: MetaDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> Response:
    audit = AuditService(db)

    async def fail(reason: str, detail: str | None = None) -> RedirectResponse:
        if saved and saved.get("bw"):
            # Bitwarden-app via Authentik (backlog 177): de app toont de reden bij het inruilen.
            target = await bitwarden_sso.fail(db, settings, meta, saved["bw"], reason, detail)
            resp = RedirectResponse(target, status_code=303)
            resp.delete_cookie(STATE_COOKIE, path="/auth")
            return resp
        await audit.record(
            "auth.login",
            Actor.anonymous(meta),
            outcome="failure",
            details={"reason": reason, "detail": detail},
        )
        await db.commit()
        return _error_redirect(reason, saved["next"] if saved else None)

    raw = request.cookies.get(STATE_COOKIE)
    try:
        saved = _serializer(settings).loads(raw, max_age=STATE_MAX_AGE) if raw else None
    except BadSignature:
        saved = None
    if not saved:
        # Geen (geldige) state-cookie: deze browser startte geen login. Niet in de auditlog, anders
        # kan iedereen zonder login die (gehashte, append-only) log volschrijven.
        log.info("OIDC callback without a valid state cookie (error=%r)", (error or "")[:40])
        return _error_redirect("idp_error" if error else "invalid_state")
    if error and saved.get("q"):
        # Stille poging: niet aangemeld bij Authentik. Geen fout en niet in de auditlog. Meteen
        # het echte aanmelden, of (met de gewone login aan) de loginpagina zonder nieuwe poging.
        # Ook bij een ander antwoord: het echte aanmelden toont dan zelf wat er mis is.
        if error not in SILENT_LOGIN_ERRORS:
            log.info("Silent Authentik login: unexpected answer %r", error[:40])
        if settings.oidc_auto_redirect_enabled and saved["q"] != "only":
            resp = RedirectResponse(f"/auth/login?{urlencode({'next': saved['next']})}", status_code=303)
        else:
            query = {"stil": "1"}
            if saved["next"] != "/":
                query["next"] = saved["next"]
            resp = RedirectResponse(f"/login?{urlencode(query)}", status_code=303)
        resp.delete_cookie(STATE_COOKIE, path="/auth")
        return resp
    if error:
        # Enkel een OAuth-foutcode (bv. access_denied) bewaren, geen vrije tekst van de aanroeper.
        return await fail("idp_error", error if re.fullmatch(r"[a-z_]{1,40}", error) else "other")
    if not state or not code or not hmac.compare_digest(saved["s"], state):
        return await fail("invalid_state")

    try:
        tokens = await oidc.exchange_code(
            code=code, code_verifier=saved["v"], redirect_uri=saved.get("r") or settings.redirect_uri
        )
        claims = await oidc.validate_id_token(tokens["id_token"], nonce=saved["n"])
        if "groups" not in claims and tokens.get("access_token"):
            # Sommige providers zetten groepen enkel in userinfo.
            info = await oidc.userinfo(tokens["access_token"])
            if info.get("sub") == claims["sub"] and "groups" in info:
                claims["groups"] = info["groups"]
    except OIDCError as exc:
        log.warning("Login failed: %s", exc.message)
        return await fail("token_invalid", exc.message)

    if saved.get("bw"):
        # Bitwarden-app via Authentik (plugin bitwarden-sso, backlog 177): geen sessie in de
        # webinterface, wel een eenmalige code voor de app (of de reden waarom niet).
        target = await bitwarden_sso.finish(db, settings, meta, claims, saved["bw"], idp_mfa=used_mfa(claims))
        resp = RedirectResponse(target, status_code=303)
        resp.delete_cookie(STATE_COOKIE, path="/auth")
        return resp

    if saved.get("l"):
        # "Authentik-account koppelen" vanuit Mijn account: de identiteit hangt daarna aan het
        # account van de huidige sessie; er komt geen nieuwe sessie.
        return await _link_current(request, db, settings, meta, claims, saved["next"])

    # Twee gelijktijdige eerste logins van dezelfde gebruiker (of nieuwe organisaties uit de
    # groepen) botsen op een unieke sleutel: dan één keer opnieuw, nu bestaat de rij al.
    for attempt in range(2):
        try:
            result = await IdentityService(db, settings).login_from_claims(claims, meta)
            token, _unused = await SessionService(db, settings).create(
                result.user,
                meta=meta,
                oidc_sid=claims.get("sid"),
                id_token=tokens["id_token"],
                mfa=used_mfa(claims),
                idp_auth_time=auth_time(claims),
            )
            await db.commit()
            break
        except PermissionDeniedError:
            return _error_redirect("account_disabled", saved["next"])
        except UnknownIdentityError:
            await db.rollback()
            return _pending_redirect(request, settings, claims, saved)
        except IntegrityError:
            await db.rollback()
            if attempt:
                raise

    # Terug naar de pagina waar de gebruiker stond, op hetzelfde adres (relatief).
    resp = RedirectResponse(safe_next(saved["next"]), status_code=303)
    resp.delete_cookie(STATE_COOKIE, path="/auth")
    _session_cookie(resp, request, settings, token)
    return resp


def _pending_redirect(
    request: Request, settings: Settings, claims: dict[str, Any], saved: dict[str, Any]
) -> RedirectResponse:
    """Onbekende identiteit: naar het keuzescherm (koppelen of nieuw account)."""
    if saved.get("q") == "only":
        # Stil, op de achtergrond (Invuller): geen keuzescherm, gewoon niet aangemeld.
        resp = RedirectResponse("/login?stil=1", status_code=303)
        resp.delete_cookie(STATE_COOKIE, path="/auth")
        return resp
    query = {"next": saved["next"]} if saved["next"] != "/" else {}
    resp = RedirectResponse("/login/nieuw" + (f"?{urlencode(query)}" if query else ""), status_code=303)
    resp.delete_cookie(STATE_COOKIE, path="/auth")
    pending = {k: claims[k] for k in PENDING_CLAIMS if k in claims}
    resp.set_cookie(
        PENDING_COOKIE,
        _serializer(settings).dumps(pending),
        max_age=PENDING_MAX_AGE,
        path="/auth",
        httponly=True,
        secure=_cookie_secure(request, settings),
        samesite="lax",
    )
    return resp


def _pending_claims(request: Request, settings: Settings) -> dict[str, Any]:
    raw = request.cookies.get(PENDING_COOKIE)
    try:
        claims = _serializer(settings).loads(raw, max_age=PENDING_MAX_AGE) if raw else None
    except BadSignature:
        claims = None
    if not claims or "iss" not in claims or "sub" not in claims:
        raise NotFoundError(_("No Authentik sign-in waiting for a choice (or it expired)."))
    return claims


async def _session_user(request: Request, db: AsyncSession, settings: Settings) -> User | None:
    token = request.cookies.get(settings.session_cookie_name)
    resolved = await SessionService(db, settings).resolve(token) if token else None
    return resolved.user if resolved else None


async def _link_current(
    request: Request,
    db: AsyncSession,
    settings: Settings,
    meta: RequestMeta,
    claims: dict[str, Any],
    next: str,
) -> RedirectResponse:
    user = await _session_user(request, db, settings)
    if user is None:
        return _error_redirect("link_no_session", next)
    try:
        added = await IdentityService(db, settings).link(user, claims, meta)
    except InvalidOperationError:
        await db.rollback()
        return _error_redirect("identity_in_use", next)
    await db.commit()
    target = safe_next(next)
    # "eigen": je meldde bij Authentik aan met het account dat al bij dit VaultX-account hoort.
    flag = "1" if added is not None else "eigen"
    resp = RedirectResponse(target + ("&" if "?" in target else "?") + f"gekoppeld={flag}", status_code=303)
    resp.delete_cookie(STATE_COOKIE, path="/auth")
    return resp


def _require_csrf(request: Request) -> None:
    if request.headers.get(CSRF_HEADER) != "1":
        raise PermissionDeniedError(_("CSRF header missing"))


@router.get("/pending", summary="The Authentik identity waiting for a choice (link or new account)")
async def pending(request: Request, settings: SettingsDep) -> dict:
    claims = _pending_claims(request, settings)
    return {
        "username": claims.get("preferred_username"),
        "email": claims.get("email"),
        "name": claims.get("name"),
        # Mag deze identiteit bewust een nieuw account krijgen (VAULTX_OIDC_NEW_ACCOUNTS)?
        "can_create": settings.oidc_new_accounts,
    }


@router.post("/pending/create", summary="Deliberately create a new VaultX account for that identity")
async def pending_create(
    request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep, next: str | None = None
) -> Response:
    _require_csrf(request)
    claims = _pending_claims(request, settings)
    if not settings.oidc_new_accounts:
        raise PermissionDeniedError(
            _(
                "New accounts through Authentik are off. Log in with your existing VaultX account and "
                "link your Authentik account, or ask an administrator for an account."
            )
        )
    result = await IdentityService(db, settings).login_from_claims(claims, meta, allow_create=True)
    token, _unused = await SessionService(db, settings).create(
        result.user, meta=meta, oidc_sid=claims.get("sid"), mfa=used_mfa(claims)
    )
    await db.commit()
    resp = JSONResponse({"redirect_url": safe_next(next)})
    resp.delete_cookie(PENDING_COOKIE, path="/auth")
    _session_cookie(resp, request, settings, token)
    return resp


@router.post(
    "/pending/link",
    summary="Link the waiting identity to the account you just signed in with",
)
async def pending_link(request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep) -> Response:
    _require_csrf(request)
    claims = _pending_claims(request, settings)
    user = await _session_user(request, db, settings)
    if user is None:
        raise PermissionDeniedError(_("Log in with your existing VaultX account first."))
    await IdentityService(db, settings).link(user, claims, meta)
    await db.commit()
    resp = JSONResponse({"linked": claims.get("preferred_username") or claims.get("email")})
    resp.delete_cookie(PENDING_COOKIE, path="/auth")
    return resp


@router.post("/pending/cancel", status_code=204, summary="Forget the waiting identity")
async def pending_cancel(request: Request) -> Response:
    _require_csrf(request)
    resp = Response(status_code=204)
    resp.delete_cookie(PENDING_COOKIE, path="/auth")
    return resp


# Waarden van de claim "amr" (RFC 8176) die op een tweede factor wijzen. Authentik zet "mfa"
# zodra de flow een authenticator-stap had (TOTP, WebAuthn, Duo, statische codes).
MFA_AMR = {"mfa", "otp", "hwk", "swk", "sc"}


def used_mfa(claims: dict[str, Any]) -> bool:
    amr = claims.get("amr")
    return isinstance(amr, list) and any(isinstance(a, str) and a in MFA_AMR for a in amr)


def auth_time(claims: dict[str, Any]) -> datetime | None:
    """Wanneer de gebruiker zich bij Authentik aanmeldde (auth_time, anders iat)."""
    for key in ("auth_time", "iat"):
        value = claims.get(key)
        if isinstance(value, int | float) and value > 0:
            return datetime.fromtimestamp(value, UTC)
    return None


def _session_cookie(resp: Response, request: Request, settings: Settings, token: str) -> None:
    resp.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
        httponly=True,
        secure=_cookie_secure(request, settings),
        samesite="lax",
    )


OUTSIDE = N_(
    "From outside you log in through Authentik. Logging in with a password only works on your home network."
)
LDAP_OUTSIDE = N_(
    "Logging in through LDAP only works on your home network. From outside: Authentik, or your "
    "VaultX password with a second step (Log in without Authentik)."
)


async def _deny_outside(db: AsyncSession, meta: RequestMeta, how: str, reason: str, message: str) -> None:
    await AuditService(db).record(
        "auth.login", Actor.anonymous(meta), outcome="denied", details={"method": how, "reason": reason}
    )
    await db.commit()
    raise PermissionDeniedError(message)


async def _external_guard(
    request: Request, db: AsyncSession, settings: Settings, meta: RequestMeta, how: str
) -> bool:
    """Van buitenaf (Jonas, 1/12): een limiet op mislukte logins per IP, bovenop de vergrendeling
    per account. Geeft True als de request van buitenaf komt."""
    if not is_external(request, settings):
        return False
    if meta.ip_address:
        since = datetime.now(UTC) - timedelta(minutes=settings.external_login_window_minutes)
        failed = await db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.action == "auth.login",
                AuditLog.outcome == "failure",
                AuditLog.ip_address == meta.ip_address,
                AuditLog.occurred_at >= since,
            )
        )
        if (failed or 0) >= settings.external_login_max_failed_per_ip:
            await AuditService(db).record(
                "auth.login",
                Actor.anonymous(meta),
                outcome="denied",
                details={"method": how, "reason": _("from outside: too many failed attempts from this IP")},
            )
            await db.commit()
            ntfy.later(
                settings,
                f"login-ip-limiet:{ntfy.hashed(meta.ip_address)}",
                _("Sign-in attempts from outside blocked"),
                _(
                    (
                        "{failed} failed logins in {external_login_window_minutes} minutes from one "
                        "outside address: VaultX refuses that address for a while. Which accounts were "
                        "tried is in the audit log."
                    ),
                    failed=failed,
                    external_login_window_minutes=settings.external_login_window_minutes,
                ),
                priority=ntfy.WAARSCHUWING,
                tags=("no_entry",),
                click="/audit?action=auth.login&outcome=failure",
            )
            raise TooManyAttemptsError(
                _("Too many failed attempts from this address. Try again in a quarter of an hour.")
            )
    return True


def _alert(settings: Settings, user: User, meta: RequestMeta, how: str) -> BackgroundTask | None:
    """ntfy-melding bij een lokale login van buitenaf (na de response, faalt nooit). Zonder
    persoonsgegevens (ntfy-regel): wie, vanwaar en met welke browser staat in de auditlog. Eén
    melding per uur per account en toestel (IP + browser, enkel als hash in de sleutel)."""
    if not ntfy.wanted(settings, ntfy.WAARSCHUWING):
        return None
    return BackgroundTask(
        ntfy.event,
        settings,
        f"login-buitenaf:{user.id}:{ntfy.hashed(meta.ip_address, meta.user_agent)}",
        _("Login without Authentik from outside"),
        _(
            (
                "Someone logged in from outside with a VaultX password and a second step ({how}), without "
                "Authentik. Wasn't that you? Sign out all sessions and change your password. Who, from "
                "where and with which browser is in the audit log."
            ),
            how=how,
        ),
        priority=ntfy.WAARSCHUWING,
        tags=("warning", "key"),
        click="/audit?action=auth.login",
    )


async def _lan_only(
    request: Request, db: AsyncSession, settings: Settings, meta: RequestMeta, how: str
) -> None:
    """SSO stap 4: wachtwoord- en LDAP-login enkel op het thuisnetwerk (zie app.core.network)."""
    if not from_outside(request, settings):
        return
    await AuditService(db).record(
        "auth.login",
        Actor.anonymous(meta),
        outcome="denied",
        details={"method": how, "reason": _("from outside: only Authentik"), "host": request.url.hostname},
    )
    await db.commit()
    raise PermissionDeniedError(_(OUTSIDE))


@router.get("/methods", summary="Which login methods the login page shows")
async def methods(request: Request, db: DbSession, settings: SettingsDep) -> dict:
    # Geen verbinding met Authentik nodig: de loginpagina laadt ook als Authentik of NPM plat ligt.
    authentik = settings.oidc_configured and _authentik_origin(request, settings) is not None
    outside = from_outside(request, settings)
    external = is_external(request, settings)
    password = settings.local_login_enabled and not outside
    # Van buitenaf is Authentik de enige weg: dan meteen doorsturen, tenzij dat bewust uit staat.
    auto = settings.oidc_auto_redirect_enabled or (outside and settings.oidc_auto_redirect is None)
    # Standalone (1/12): op een IP-adres of LAN-naam (bv. https://192.168.1.160) stuurt de
    # loginpagina nooit zelf door, ook niet naar Authentik: daar moet lokaal inloggen altijd kunnen.
    # De publieke naam zelf (VAULTX_PUBLIC_URL) volgt wel de instellingen.
    host = request.url.hostname
    standalone = lan_host(host) and host != urlsplit(settings.public_url).hostname
    return {
        "authentik": authentik,
        "password": password,
        # FR-606: met je Authentik-account via de LDAP-outpost (gebruikersnaam, wachtwoord, code).
        "ldap": plugins.is_enabled("ldap", settings)
        and not external
        and await ldap_source(db, settings) is not None,
        # De loginpagina stuurt meteen door: eerst stil (prompt=none), en/of naar het aanmelden.
        # Met /login?lokaal=1 doet ze dat nooit (noodtoegang als Authentik plat ligt).
        "silent": authentik and settings.oidc_silent_login and not standalone,
        "auto_redirect": authentik and auto and not standalone,
        # Wachtwoordlogin kan wel, maar niet op dit adres (van buitenaf): de pagina zegt waarom.
        "lan_only": outside and settings.local_login_enabled,
        # Van buitenaf met je VaultX-wachtwoord: altijd een tweede stap (authenticator-app of sleutel).
        "mfa_outside": password and external and settings.external_login_require_mfa,
        # Op een adres waar Authentik niet kan (bv. het LAN-IP): een knop naar de loginpagina op
        # de publieke naam. Enkel een link die je zelf aanklikt, nooit automatisch doorsturen.
        "authentik_url": None
        if authentik or not settings.oidc_configured
        else _authentik_elsewhere(settings),
        # Vroeger (#69) stuurde plain http op een IP-adres door naar de domeinnaam. Nooit meer:
        # VaultX moet standalone werken op elk adres. Het veld blijft voor oudere webapps.
        "redirect_to": None,
        # Taal van de loginpagina zolang niemand ingelogd is (Instellingen > Integraties > Taal).
        "default_locale": settings.default_locale,
    }


def _authentik_elsewhere(settings: Settings) -> str | None:
    if not settings.public_url.startswith("https://"):
        return None
    return f"{settings.public_origin}/login"


class PasswordLogin(BaseModel):
    login: str = Field(min_length=1, max_length=320, description="Username or email address")
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    next: str | None = None


@router.post(
    "/password",
    summary="Log in with username and VaultX password",
    responses={401: {"description": "Incorrect details"}, 429: {"description": "Temporarily locked"}},
)
async def password_login(
    data: PasswordLogin, request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> Response:
    if not settings.local_login_enabled:
        raise NotFoundError(_("Logging in with a password is off"))
    if request.headers.get(CSRF_HEADER) != "1":
        # Ook hier: geen login vanuit een formulier op een andere site (login-CSRF).
        raise PermissionDeniedError(_("CSRF header missing"))
    await _lan_only(request, db, settings, meta, "password")
    external = await _external_guard(request, db, settings, meta, "password")
    result = await PasswordLoginService(db, settings).login(
        data.login, data.password, meta, external=external
    )
    if isinstance(result, PasswordChangeRequired):
        # Tijdelijk wachtwoord (accountherstel): eerst een eigen wachtwoord kiezen, nog geen sessie.
        return JSONResponse(
            {
                "password_change": "required",
                "ticket": result.ticket,
                "temporary_until": result.expires_at.isoformat(),
            }
        )
    if isinstance(result, SecondStep):
        # Wachtwoord klopt; nu de beveiligingssleutel (of de herstelcode), nog geen sessie.
        return JSONResponse(
            {
                "second_step": "security_key",
                "ticket": result.ticket,
                "security_key_options": result.options,
                "totp": result.totp,
            }
        )
    return await _password_session(
        request, db, settings, meta, result, data.next, external=external, how=_("password")
    )


async def _password_session(
    request: Request,
    db: AsyncSession,
    settings: Settings,
    meta: RequestMeta,
    user: User,
    next: str | None,
    *,
    mfa: bool = False,
    external: bool = False,
    how: str = N_("password"),
) -> Response:
    token, _unused = await SessionService(db, settings).create(
        user, meta=meta, auth_method="password", mfa=mfa
    )
    await db.commit()
    # Relatief: wie VaultX op een ander adres opende, blijft daar (de cookie staat ook daar).
    resp = JSONResponse(
        {"redirect_url": safe_next(next)},
        background=_alert(settings, user, meta, how) if external else None,
    )
    _session_cookie(resp, request, settings, token)
    return resp


class ResetRequest(BaseModel):
    login: str = Field(min_length=1, max_length=320, description="Username or email address")


@router.post(
    "/password/reset-request",
    summary="Can't log in: recovery code for the administrator (same answer for every login)",
)
async def password_reset_request(
    data: ResetRequest, request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> Response:
    if not settings.local_login_enabled:
        raise NotFoundError(_("Logging in with a password is off"))
    if request.headers.get(CSRF_HEADER) != "1":
        raise PermissionDeniedError(_("CSRF header missing"))
    await _lan_only(request, db, settings, meta, "password_reset")
    if not data.login.strip():
        raise InvalidOperationError(_("Fill in your username or email address"))
    # Het account wordt hier niet opgezocht: voor elke login hetzelfde antwoord, even snel.
    res = await account_reset.create_request(db, data.login, meta)
    return JSONResponse(
        {"code": res.code, "expires_at": res.expires_at.isoformat()}, headers={"Cache-Control": "no-store"}
    )


class TemporaryPasswordChange(BaseModel):
    ticket: str = Field(min_length=1, max_length=512)
    new_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


@router.post(
    "/password/change-temporary",
    summary="Choose your own password after a temporary password (account recovery)",
    responses={401: {"description": "Expired"}, 422: {"description": "Same as the temporary one"}},
)
async def password_change_temporary(
    data: TemporaryPasswordChange, request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> Response:
    if not settings.local_login_enabled:
        raise NotFoundError(_("Logging in with a password is off"))
    if request.headers.get(CSRF_HEADER) != "1":
        raise PermissionDeniedError(_("CSRF header missing"))
    await _lan_only(request, db, settings, meta, "password")
    if is_external(request, settings):
        # Na een accountherstel is er nog geen tweede stap: dat kan enkel thuis.
        await _deny_outside(
            db,
            meta,
            "password",
            _("from outside: temporary password"),
            _("You use a temporary password on your home network (e.g. https://<LAN-IP>/login?lokaal=1)."),
        )
    user = await PasswordLoginService(db, settings).change_temporary(data.ticket, data.new_password, meta)
    # Altijd eerst naar de eigen pagina: daar stel je je beveiligingssleutel opnieuw in.
    return await _password_session(request, db, settings, meta, user, f"/users/{user.id}?hersteld=1")


class PasswordSecondStep(BaseModel):
    ticket: str = Field(min_length=1, max_length=512)
    security_key: dict[str, Any] | None = None
    recovery_code: str | None = Field(default=None, max_length=64)
    code: str | None = Field(default=None, max_length=16, description="Code from the authenticator app")
    next: str | None = None


@router.post(
    "/password/second-step",
    summary="Second step after the password: security key or recovery code",
    responses={401: {"description": "Incorrect or expired"}, 429: {"description": "Temporarily locked"}},
)
async def password_second_step(
    data: PasswordSecondStep, request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> Response:
    if not settings.local_login_enabled:
        raise NotFoundError(_("Logging in with a password is off"))
    if request.headers.get(CSRF_HEADER) != "1":
        raise PermissionDeniedError(_("CSRF header missing"))
    await _lan_only(request, db, settings, meta, "password")
    external = await _external_guard(request, db, settings, meta, "password")
    user = await PasswordLoginService(db, settings).second_step(
        data.ticket,
        meta,
        security_key=json.dumps(data.security_key) if data.security_key else None,
        recovery_code=data.recovery_code,
        code=data.code,
        external=external,
    )
    how = (
        _("password + key")
        if data.security_key
        else _("password + code")
        if data.code
        else _("password + recovery code")
    )
    return await _password_session(
        request, db, settings, meta, user, data.next, mfa=True, external=external, how=how
    )


class LdapLogin(BaseModel):
    login: str = Field(min_length=1, max_length=320, description="Gebruikersnaam (of e-mail) in Authentik")
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    code: str | None = Field(
        default=None, max_length=16, description="MFA code from Authentik, if you use one"
    )
    next: str | None = None


@router.post(
    "/ldap",
    summary="Log in with your Authentik account through an LDAP bind on the LDAP outpost (FR-606)",
    dependencies=[Depends(plugins.require("ldap"))],
    responses={
        401: {"description": "Incorrect details"},
        429: {"description": "Temporarily locked"},
        502: {"description": "LDAP outpost not reachable"},
    },
)
async def ldap_login(
    data: LdapLogin, request: Request, db: DbSession, settings: SettingsDep, meta: MetaDep
) -> Response:
    if request.headers.get(CSRF_HEADER) != "1":
        raise PermissionDeniedError(_("CSRF header missing"))
    await _lan_only(request, db, settings, meta, "ldap")
    if is_external(request, settings):
        await _deny_outside(db, meta, "ldap", _("from outside: LDAP only at home"), _(LDAP_OUTSIDE))
    factory = getattr(request.app.state, "ldap_connection_factory", None) or default_connection
    user = await LdapLoginService(db, settings, factory).login(data.login, data.password, data.code, meta)
    token, _unused = await SessionService(db, settings).create(user, meta=meta, auth_method="ldap")
    await db.commit()
    resp = JSONResponse({"redirect_url": safe_next(data.next)})
    _session_cookie(resp, request, settings, token)
    return resp


async def _end_session_redirect(
    request: Request, settings: Settings, oidc: Any, id_token: str | None, password_session: bool
) -> str:
    """Waar de browser na het uitloggen heen gaat: de end-session van Authentik, of de loginpagina.
    Wie met een wachtwoord inlogde, heeft geen Authentik-sessie om af te sluiten."""
    if not password_session:
        try:
            origin = _allowed_origin(request, settings) or settings.public_origin
            url = await oidc.end_session_url(
                id_token_hint=id_token, post_logout_redirect_uri=f"{origin}/login?logged_out=1"
            )
            if url:
                return url
        except OIDCError:
            pass
    return "/login?logged_out=1"


@router.post("/logout", summary="Log out (VaultX and Authentik)")
async def logout(
    request: Request, db: DbSession, settings: SettingsDep, oidc: OIDCDep, meta: MetaDep
) -> Response:
    if request.headers.get(CSRF_HEADER) != "1":
        raise PermissionDeniedError(_("CSRF header missing"))
    sessions = SessionService(db, settings)
    token = request.cookies.get(settings.session_cookie_name)
    id_token = None
    password_session = False
    resolved = await sessions.resolve(token) if token else None
    if resolved:
        id_token = resolved.session.id_token
        password_session = resolved.session.auth_method in ("password", "ldap")
        await sessions.revoke(resolved.session, "logout")
        await AuditService(db).record(
            "auth.logout", Actor.for_user(resolved.user, meta), target_type="user", target_id=resolved.user.id
        )
        await db.commit()
    redirect = await _end_session_redirect(request, settings, oidc, id_token, password_session)
    resp = JSONResponse({"redirect_url": redirect})
    resp.delete_cookie(settings.session_cookie_name, path="/")
    return resp


@router.post(
    "/logout-everywhere", summary="Sign out everywhere: all sessions, Bitwarden devices and unlock devices"
)
async def logout_everywhere(
    request: Request, db: DbSession, settings: SettingsDep, oidc: OIDCDep, meta: MetaDep
) -> Response:
    """Zoals uitloggen, maar voor al je apparaten: elke VaultX-sessie, elke Bitwarden-client (die
    vraagt daarna opnieuw je master password, en 2FA onthouden vervalt) en elk apparaat dat met
    Authentik ontgrendelt. Daarna ook naar Authentik om daar af te melden. API-sleutels blijven."""
    if request.headers.get(CSRF_HEADER) != "1":
        raise PermissionDeniedError(_("CSRF header missing"))
    sessions = SessionService(db, settings)
    token = request.cookies.get(settings.session_cookie_name)
    resolved = await sessions.resolve(token) if token else None
    if resolved is None:
        return JSONResponse({"detail": _("Not logged in")}, status_code=401)
    id_token = resolved.session.id_token
    password_session = resolved.session.auth_method in ("password", "ldap")
    counts = await sessions.logout_everywhere(resolved.user.id, "logout_everywhere")
    await AuditService(db).record(
        "auth.logout_everywhere",
        Actor.for_user(resolved.user, meta),
        target_type="user",
        target_id=resolved.user.id,
        details=counts,
    )
    await db.commit()
    redirect = await _end_session_redirect(request, settings, oidc, id_token, password_session)
    resp = JSONResponse({"redirect_url": redirect, **counts})
    resp.delete_cookie(settings.session_cookie_name, path="/")
    return resp


@router.post(
    "/backchannel-logout",
    summary="OIDC back-channel logout (called by Authentik)",
    responses={400: {"description": "Invalid logout token"}},
)
async def backchannel_logout(
    db: DbSession, settings: SettingsDep, oidc: OIDCDep, meta: MetaDep, logout_token: str = Form(...)
) -> Response:
    headers = {"Cache-Control": "no-store"}
    try:
        claims = await oidc.validate_logout_token(logout_token)
    except OIDCError as exc:
        return JSONResponse(
            {"error": "invalid_request", "detail": exc.message}, status_code=400, headers=headers
        )
    sessions = SessionService(db, settings)
    exp = claims.get("exp")
    keep_until = datetime.fromtimestamp(
        max(float(exp) if isinstance(exp, (int, float)) else 0.0, float(claims["iat"]) + LOGOUT_TOKEN_MAX_AGE)
        + CLOCK_LEEWAY_SECONDS,
        UTC,
    )
    if not await sessions.first_use_of_logout_token(str(claims["jti"]), keep_until):
        await db.rollback()
        return JSONResponse(
            {"error": "invalid_request", "detail": _("Logout token was already used")},
            status_code=400,
            headers=headers,
        )
    revoked = []
    if claims.get("sid"):
        revoked = await sessions.revoke_by_sid(claims["sid"], "backchannel_logout")
    elif claims.get("sub"):
        user = await UserRepository(db).by_identity(claims["iss"], str(claims["sub"]))
        if user:
            n = await sessions.revoke_for_user(user.id, "backchannel_logout")
            revoked = [user.id] * n
    await AuditService(db).record(
        "auth.backchannel_logout",
        Actor(type="idp", label=claims["iss"], meta=meta),
        target_type="user",
        target_id=revoked[0] if revoked else None,
        details={"sid": claims.get("sid"), "sub": claims.get("sub"), "sessions_revoked": len(revoked)},
    )
    await db.commit()
    return Response(status_code=200, headers=headers)
