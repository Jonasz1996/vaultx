"""Bitwarden-apps via Authentik: eenmalige aanmelding (SSO), plugin ``bitwarden-sso`` (backlog 177).

Zoals *Eenmalige aanmelding* (Enterprise single sign-on) bij Bitwarden en Vaultwarden 1.35+, met
Authentik als identity provider en zonder nieuwe accounts:

1. De app vraagt ``GET /identity/sso/prevalidate`` en opent ``GET /identity/connect/authorize`` met
   zijn eigen ``state`` en PKCE-challenge. De extensie, de desktop-app en de CLI doen dat via de
   webpagina ``/#/sso``, de gsm-apps rechtstreeks.
2. VaultX aanvaardt enkel de vaste terugkeer-URL van dat soort app (nooit een willekeurig adres),
   bewaart wat het nodig heeft in de ondertekende state-cookie van de gewone Authentik-login en
   stuurt de browser naar Authentik, met dezelfde callback als de webinterface (``/auth/callback``):
   in Authentik verandert niets. De cookie bindt de aanmelding ook aan die browser.
3. Terug van Authentik krijgt enkel een identiteit die aan een VaultX-account hangt (het eigen
   account of een gekoppelde identiteit, zoals bij de webinterface) en een kluis heeft, een
   eenmalige code. Anders gaat er een code met een foutmelding mee, die de app bij het inruilen
   toont (zoals Vaultwarden).
4. De app ruilt de code in met ``grant_type=authorization_code`` en zijn PKCE-verifier
   (:meth:`VaultAuthService.sso_grant`). De tweede stap van de kluis geldt zoals bij het master
   password (Bitwarden doet hetzelfde) en de kluis blijft versleuteld tot de app om het master
   password vraagt.

Lokaal inloggen (e-mail + master password) verandert niet en hangt niet van deze plugin af.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.errors import PermissionDeniedError
from app.core.i18n import N_, _
from app.core.security import hash_token, new_token
from app.models import VaultAccount, VaultSsoCode
from app.services.audit import AuditService
from app.services.identity import IdentityService, UnknownIdentityError
from app.services.principal import Actor

log = logging.getLogger(__name__)

PLUGIN = "bitwarden-sso"
# De SSO-identificatie die VaultX de apps voorstelt (POST /api/organizations/domain/sso/verified).
# Een andere mag ook: VaultX kent één identity provider en kijkt er niet naar.
IDENTIFIER = "vaultx"
# De soorten Bitwarden-apps die zo aanmelden; de webkluis van VaultX zelf heeft zijn eigen login.
SSO_CLIENTS = ("browser", "desktop", "mobile", "cli")
APP_CALLBACK = "bitwarden://sso-callback"
# De CLI (en de desktop-app als AppImage) luistert even op een van deze poorten (zoals Bitwarden).
LOCALHOST_CALLBACKS = tuple(f"http://localhost:{port}" for port in range(8065, 8071))
CODE_TTL = timedelta(minutes=10)
# state komt van de app: willekeurige tekens, bij de extensie ":clientId=browser" en "_identifier=...".
_STATE_RE = re.compile(r"^[\x21-\x7e]{8,512}$")
_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43,128}$")

OFF = N_(
    "Logging in to the Bitwarden apps through Authentik is off in VaultX. An administrator turns "
    "it on at Settings > Plugins (Bitwarden apps via Authentik). Logging in with email and master "
    "password always works."
)
UNLINKED = N_(
    "This Authentik account doesn't belong to any VaultX account. Sign in once in the VaultX web "
    "interface and link it at your name > Authentik accounts, or log in with email and master "
    "password."
)
NO_VAULT = N_(
    "You don't have a vault in VaultX yet. Activate it first in the web interface (My vault) and "
    "then log in again."
)
DISABLED = N_("Your VaultX account is deactivated.")
# Wat de app toont als Authentik zelf weigerde of de terugkeer niet klopte (zie /auth/callback).
CALLBACK_ERRORS = {
    "idp_error": N_("Authentik refused the sign-in"),
    "invalid_state": N_("The sign-in at Authentik didn't come back in the same browser. Try again."),
    "token_invalid": N_("Authentik returned no valid sign-in"),
}


def client_redirect(client_id: str, redirect_uri: str, origins: Iterable[str]) -> str | None:
    """De terugkeer-URL als die bij dit soort app hoort, anders None.

    Zoals de clients van Bitwarden: de extensie keert terug naar ``/sso-connector.html`` op het
    adres van de kluis (een adres van VaultX zelf), de desktop-app naar ``bitwarden://`` of een
    poort op localhost, de gsm-apps naar ``bitwarden://`` en de CLI naar een poort op localhost.
    Een ander adres zou de code naar een vreemde site kunnen sturen.
    """
    if client_id == "browser":
        allowed = {f"{origin.rstrip('/')}/sso-connector.html" for origin in origins}
        return redirect_uri if redirect_uri in allowed else None
    if client_id == "desktop":
        return redirect_uri if redirect_uri == APP_CALLBACK or redirect_uri in LOCALHOST_CALLBACKS else None
    if client_id == "mobile":
        return redirect_uri if redirect_uri == APP_CALLBACK else None
    if client_id == "cli":
        return redirect_uri if redirect_uri in LOCALHOST_CALLBACKS else None
    return None


def check_request(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    code_challenge_method: str,
    response_type: str,
    origins: Iterable[str],
) -> dict[str, str] | None:
    """Wat er in de state-cookie gaat (``c``, ``r``, ``s``, ``p``), of None als de vraag niet klopt."""
    if response_type != "code" or code_challenge_method != "S256":
        return None
    if not _STATE_RE.match(state) or not _CHALLENGE_RE.match(code_challenge):
        return None
    redirect = client_redirect(client_id, redirect_uri, origins)
    if redirect is None:
        return None
    return {"c": client_id, "r": redirect, "s": state, "p": code_challenge}


def redirect_url(pending: dict[str, str], code: str, issuer: str) -> str:
    """De terugkeer-URL van de app met de code en zijn eigen state (plus scope en iss, zoals
    Vaultwarden: iOS heeft ze nodig)."""
    base = pending["r"]
    query = urlencode({"code": code, "state": pending["s"], "scope": "api offline_access", "iss": issuer})
    return f"{base}{'&' if '?' in base else '?'}{query}"


async def issue(
    db: AsyncSession,
    settings: Settings,
    pending: dict[str, str],
    *,
    user_id: UUID | None = None,
    error: str | None = None,
    idp_mfa: bool = False,
) -> str:
    """Bewaar een eenmalige code (met de gebruiker of een foutmelding) en geef de terugkeer-URL."""
    now = datetime.now(UTC)
    code = new_token()
    # Opruimen: verlopen codes (ook van wie nooit inruilde) hebben geen nut meer.
    await db.execute(delete(VaultSsoCode).where(VaultSsoCode.expires_at < now))
    db.add(
        VaultSsoCode(
            code_hash=hash_token(code),
            user_id=user_id,
            client_id=pending["c"],
            redirect_uri=pending["r"],
            code_challenge=pending["p"],
            error=error,
            idp_mfa=idp_mfa,
            created_at=now,
            expires_at=now + CODE_TTL,
        )
    )
    await db.commit()
    return redirect_url(pending, code, settings.public_url)


async def fail(
    db: AsyncSession,
    settings: Settings,
    meta: RequestMeta,
    pending: dict[str, str],
    reason: str,
    detail: str | None,
) -> str:
    """Authentik weigerde of de terugkeer klopte niet: de app krijgt een code met de foutmelding."""
    message = _(CALLBACK_ERRORS.get(reason, CALLBACK_ERRORS["token_invalid"]))
    if detail and reason != "invalid_state":
        message = _(
            "{message} ({value}). Try again or log in with email and master password.",
            message=message,
            value=detail[:120],
        )
    await AuditService(db).record(
        "vault.login",
        Actor.anonymous(meta),
        outcome="failure",
        target_type="vault",
        details={"reason": f"Authentik: {reason}", "via": "authentik", "client": pending["c"]},
    )
    return await issue(db, settings, pending, error=message)


async def finish(
    db: AsyncSession,
    settings: Settings,
    meta: RequestMeta,
    claims: dict[str, Any],
    pending: dict[str, str],
    *,
    idp_mfa: bool,
) -> str:
    """Terug van Authentik met geldige claims: een code voor de app, of een code met de reden."""
    if not plugins.is_enabled(PLUGIN, settings):
        return await issue(db, settings, pending, error=_(OFF))
    # Zoals de webinterface: twee gelijktijdige eerste aanmeldingen kunnen botsen op een unieke
    # sleutel (groepen, organisaties); dan één keer opnieuw.
    for attempt in range(2):
        try:
            result = await IdentityService(db, settings).login_from_claims(
                claims, meta, method="bitwarden-sso", allow_create=False
            )
            await db.flush()
            break
        except UnknownIdentityError:
            await db.rollback()
            await AuditService(db).record(
                "vault.login",
                Actor.anonymous(meta),
                outcome="denied",
                target_type="vault",
                details={
                    "reason": _("Authentik account not linked"),
                    "via": "authentik",
                    "client": pending["c"],
                },
            )
            return await issue(db, settings, pending, error=_(UNLINKED))
        except PermissionDeniedError:
            # login_from_claims schreef de weigering al in de auditlog.
            return await issue(db, settings, pending, error=_(DISABLED))
        except IntegrityError:
            await db.rollback()
            if attempt:
                raise
    user = result.user
    if await db.get(VaultAccount, user.id) is None:
        await AuditService(db).record(
            "vault.login",
            Actor.for_user(user, meta),
            outcome="denied",
            target_type="vault",
            target_id=user.id,
            details={"reason": _("no vault yet"), "via": "authentik", "client": pending["c"]},
        )
        return await issue(db, settings, pending, error=_(NO_VAULT))
    return await issue(db, settings, pending, user_id=user.id, idp_mfa=idp_mfa)
