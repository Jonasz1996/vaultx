"""doctor ``authentik-provider`` (backlog 162): de OAuth2-provider van VaultX in Authentik nakijken.

Leest met het API-token (Integraties > Authentik-API) de provider met ``VAULTX_OIDC_CLIENT_ID`` en
zijn scope-mappings, en legt ze naast wat VaultX nodig heeft (docs/authentik.md):

- een redirect-URI ``<adres>/auth/callback`` (Authorization) voor elk adres waarop je via Authentik
  inlogt (``VAULTX_PUBLIC_URL`` en ``VAULTX_EXTRA_ORIGINS``), zoals Authentik ze vergelijkt: strict
  letterlijk, regex met ``fullmatch``;
- een scope-mapping voor elke scope van ``VAULTX_OIDC_SCOPES``;
- een signing key (VaultX aanvaardt geen HS256), claims in het id_token en grant type
  ``authorization_code`` (Authentik 2026);
- of de e-mailmapping ``email_verified: true`` doorgeeft (#82); de standaard van Authentik zegt
  ``false``;
- het afmelden: ``<adres>/login?logged_out=1`` (Logout) en back-channel logout.

Schrijft niets en geeft nooit een fout: wat inloggen via Authentik breekt is *let op* (lokaal
inloggen blijft werken), de rest *info*. Zonder leesrecht op de provider of de mappings: *info*.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings
from app.core.i18n import N_, _

CALLBACK = "/auth/callback"
LOGGED_OUT = "/login?logged_out=1"
BACKCHANNEL = "/auth/backchannel-logout"
DOCS = "docs/authentik.md"

# De standaard e-mailmapping van Authentik zegt letterlijk "email_verified": False.
_VERIFIED_TRUE = re.compile(r"""email_verified['"]?\s*[:=]\s*True\b""")
_VERIFIED_ANY = re.compile(r"email_verified")

# Wat er misloopt zonder een scope die VaultX vraagt.
SCOPE_EFFECT = {
    "openid": N_("no id_token, so logging in through Authentik fails"),
    "email": N_("no email address, so activating a vault fails"),
    "profile": N_("no groups and name (administrators through the group vaultx-admins, groups to teams)"),
}

WARN, INFO = "warn", "info"


@dataclass(slots=True)
class Result:
    """Wat er niet klopt (niveau, tekst) en, als alles voor het inloggen klopt, een samenvatting."""

    problems: list[tuple[str, str]] = field(default_factory=list)
    summary: str = ""

    def add(self, level: str, message: str) -> None:
        self.problems.append((level, message))

    @property
    def ok(self) -> bool:
        return not any(level == WARN for level, _unused in self.problems)


def redirect_entries(provider: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(soort, matching, url) per redirect-URI. Authentik van voor 2024.10 gaf één tekst met een
    URI per regel, letterlijk of als regex: die regels krijgen matching "either"."""
    raw = provider.get("redirect_uris")
    if isinstance(raw, str):
        return [("authorization", "either", line.strip()) for line in raw.splitlines() if line.strip()]
    out = []
    for e in raw or []:
        if isinstance(e, dict) and isinstance(e.get("url"), str):
            kind = e.get("redirect_uri_type") or "authorization"
            out.append((str(kind), str(e.get("matching_mode") or "strict"), e["url"]))
    return out


def allows(entries: list[tuple[str, str, str]], kind: str, uri: str) -> bool:
    """Laat Authentik deze URI toe, zoals ``check_redirect_uri``: strict letterlijk, regex met
    ``fullmatch`` (een kapotte regex telt niet)."""
    for k, mode, url in entries:
        if k != kind:
            continue
        if mode in ("strict", "either") and url == uri:
            return True
        if mode in ("regex", "either"):
            try:
                if re.fullmatch(url, uri):
                    return True
            except re.error:
                continue
    return False


def email_verified(expressions: list[str]) -> str:
    """ "ja" als een e-mailmapping ``email_verified`` letterlijk True zet, "nee" als geen enkele hem
    zet of allemaal letterlijk False (de standaard van Authentik), anders "mapping"."""
    if any(_VERIFIED_TRUE.search(e) for e in expressions):
        return "ja"
    if all(
        not _VERIFIED_ANY.search(e) or re.search(r"email_verified['\"]?\s*[:=]\s*False\b", e)
        for e in expressions
    ):
        return "nee"
    return "mapping"


def origins(settings: Settings) -> list[str]:
    """De adressen waarop de loginpagina de Authentik-knop toont: het publieke eerst."""
    return [settings.public_origin, *sorted(o for o in settings.extra_origins if o != settings.public_origin)]


def check(provider: dict[str, Any], mappings: list[dict[str, Any]] | None, settings: Settings) -> Result:
    """De provider naast wat VaultX nodig heeft. ``mappings`` = de scope-mappings die het token ziet
    (None: niet leesbaar)."""
    res = Result()
    entries = redirect_entries(provider)
    places = origins(settings)

    missing = [f"{o}{CALLBACK}" for o in places if not allows(entries, "authorization", f"{o}{CALLBACK}")]
    for uri in missing:
        main = uri == f"{settings.public_origin}{CALLBACK}"
        res.add(
            WARN,
            _(
                (
                    "Redirect URI {uri} is not on the provider (Authorization, strict): logging in through "
                    "Authentik "
                ),
                uri=uri,
            )
            + (
                _("fails with 'Redirect URI Error'")
                if main
                else _("at that address (VAULTX_EXTRA_ORIGINS) fails")
            )
            + _(". Add it in Authentik > Providers > ")
            + _("{value}; local login does work.", value=provider.get("name") or _("the provider")),
        )

    scopes = [s for s in settings.oidc_scopes.split() if s]
    attached_pks = {str(pk) for pk in provider.get("property_mappings") or []}
    if mappings is None:
        res.add(INFO, _("Scopes not checked: the API token may not read the scope mappings."))
        attached: list[dict[str, Any]] = []
    else:
        attached = [m for m in mappings if str(m.get("pk")) in attached_pks]
        unseen = attached_pks - {str(m.get("pk")) for m in mappings}
        have = {m.get("scope_name") for m in attached}
        lacking = [s for s in scopes if s not in have]
        if lacking and unseen:
            res.add(
                INFO,
                _(
                    (
                        "Scope {value} can't be confirmed: the API token doesn't see {value2} of the "
                        "provider's {value3} mapping(s)."
                    ),
                    value=", ".join(lacking),
                    value2=len(unseen),
                    value3=len(attached_pks),
                ),
            )
        elif lacking:
            effects = "; ".join(
                f"{s}: {_(SCOPE_EFFECT.get(s, 'VaultX asks for it (VAULTX_OIDC_SCOPES)'))}" for s in lacking
            )
            res.add(
                WARN,
                _(
                    (
                        "Scope {value} is missing on the provider ({effects}). Choose the scope mapping in "
                        "Authentik > Providers > Advanced protocol settings > Scopes."
                    ),
                    value=", ".join(lacking),
                    effects=effects,
                ),
            )

    if not provider.get("signing_key"):
        res.add(
            WARN,
            _(
                "No signing key: Authentik then signs the id_token with HS256 and VaultX refuses that. "
                "Choose a certificate, e.g. 'authentik Self-signed Certificate'."
            ),
        )
    if provider.get("include_claims_in_id_token") is False:
        res.add(
            WARN,
            _(
                "'Include claims in id_token' is off: VaultX reads email, name and username from the "
                "id_token. Turn it on."
            ),
        )
    grants = provider.get("grant_types")
    if isinstance(grants, list) and "authorization_code" not in grants:
        res.add(
            WARN,
            _("Grant type authorization_code is not on: Authentik refuses the login (invalid_request)."),
        )

    verified = ""
    email_maps = [m for m in attached if m.get("scope_name") == "email"]
    if email_maps:
        verified = email_verified([str(m.get("expression") or "") for m in email_maps])
        if verified == "nee" and settings.vault_require_verified_email:
            names = ", ".join(str(m.get("name") or "?") for m in email_maps)
            res.add(
                INFO,
                _(
                    (
                        "The email mapping ({names}) returns email_verified: false, like the Authentik "
                        "default. Activating a vault then only works for administrators and accounts with "
                        "a VaultX password. If your users can't change their email address themselves, see "
                        "{DOCS} (Report email address as verified)."
                    ),
                    names=names,
                    DOCS=DOCS,
                ),
            )

    no_return = [o for o in places if not allows(entries, "logout", f"{o}{LOGGED_OUT}")]
    if no_return:
        res.add(
            INFO,
            _("No logout redirect URI ")
            + ", ".join(f"{o}{LOGGED_OUT}" for o in no_return)
            + _(": after signing out you stay on the Authentik page."),
        )
    method, uri = provider.get("logout_method"), provider.get("logout_uri")
    if method is not None and (
        method != "backchannel" or not str(uri or "").rstrip("/").endswith(BACKCHANNEL)
    ):
        res.add(
            INFO,
            _(
                (
                    "Back-channel logout is not set to <VaultX>{BACKCHANNEL}: signing out in Authentik "
                    "doesn't close your VaultX session right away."
                ),
                BACKCHANNEL=BACKCHANNEL,
            ),
        )

    label = {
        "ja": "email_verified: true",
        "nee": "email_verified: false",
        "mapping": _("email_verified from the mapping"),
    }
    uris = "redirect-URI's" if len(places) > 1 else "redirect-URI"
    parts = [
        _("{uris} for {value}", uris=uris, value=", ".join(places)),
        f"scopes {' '.join(scopes)}" if mappings is not None else "",
        "signing key",
    ]
    res.summary = (
        f"Provider {provider.get('name') or provider.get('pk')} (client-id {provider.get('client_id')}): "
        + ", ".join(p for p in parts if p)
        + _(" in order")
        + (f"; {label[verified]}" if verified else "")
    )
    return res


async def fetch(client: Any, client_id: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]] | None]:
    """De provider met deze client-id en de scope-mappings die het token ziet (None bij 403).
    Authentik filtert op ``client_id``; zonder leesrecht is de lijst leeg."""
    from app.services.authentik_client import AuthentikError

    found = [
        p for p in await client.oauth2_providers_by_client_id(client_id) if p.get("client_id") == client_id
    ]
    if not found:
        return None, None
    try:
        mappings = await client.scope_mappings()
    except AuthentikError as exc:
        if exc.status != 403:
            raise
        mappings = None
    return found[0], mappings
