"""Authentik-bescherming op een NPM proxy host zetten of weghalen: het plan.

Pure functies zonder database of netwerk, net als npm_detect.py. De service
(npm_write.py) haalt de host live uit NPM, laat hier een plan maken, voert het
uit en zet bij problemen de oude config terug.

Wat VaultX schrijft volgt het officiële Authentik-patroon voor NPM (Authentik-
docs 2026.8, onderzoek 03 C1):

- in *Advanced* van de host: de outpost-location en ``@goauthentik_proxy_signin``;
- in een **custom location** ``/``: de ``auth_request``-directives.

Zo blijft NPM de location zelf genereren (proxy_pass, access list, websockets),
in plaats van een eigen ``location /`` in Advanced, die de access list zou
uitschakelen. Bestaan er andere custom locations, dan krijgen die dezelfde
directives: nginx past ``auth_request`` per location toe.

Alles wat VaultX toevoegt staat tussen markeringen, zodat VaultX het later
precies kan terugvinden en weghalen zonder de rest van de config te raken::

    # >>> vaultx:authentik (beheerd door VaultX, niet met de hand wijzigen)
    ...
    # <<< vaultx:authentik
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

from app.core.i18n import N_, _
from app.services.npm_detect import (
    AUTH_REQUEST_RE,
    AUTHENTIK_OUTPOST,
    DEFAULT_LOCATION_RE,
    MANAGED_MARK,
    analyze,
)

MARK_BEGIN = f"{MANAGED_MARK} (managed by VaultX, do not change by hand)"
MARK_END = "# <<< vaultx:authentik"
# In een custom location "/" die VaultX zelf aanmaakte; bij weghalen verdwijnt die location weer.
CREATED_MARK = "# vaultx:created-location"
BLOCK_RE = re.compile(
    r"^[ \t]*# >>> vaultx:authentik[^\n]*\n.*?^[ \t]*# <<< vaultx:authentik[ \t]*\n?", re.M | re.S
)
# Doorgifte van de gebruiker als header (header_login.py): hoort bij het Authentik-blok en gaat mee weg.
HEADER_LOGIN_RE = re.compile(
    r"^[ \t]*# >>> vaultx:header-login[^\n]*\n.*?^[ \t]*# <<< vaultx:header-login[ \t]*\n?", re.M | re.S
)
OUTPOST_LOCATION_RE = re.compile(r"^[^#\n]*\blocation\s+[=~^ ]*/outpost\.goauthentik\.io\b", re.M)
# Velden die NPM 2.16 accepteert in een location (schema proxy-host-object.json).
LOCATION_FIELDS = (
    "id",
    "path",
    "forward_scheme",
    "forward_host",
    "forward_port",
    "forward_path",
    "advanced_config",
    "access_list_id",
)
# Optionele serverdirectives uit het Authentik-patroon. Staan ze al in Advanced, dan laat
# VaultX ze weg: twee keer dezelfde directive is voor nginx een fout ("is duplicate").
SERVER_TUNING = {
    "proxy_buffers": "proxy_buffers 8 16k;",
    "proxy_buffer_size": "proxy_buffer_size 32k;",
    "port_in_redirect": "port_in_redirect off;",
}
OUTPOST_URL_RE = re.compile(r"^https?://[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(:\d{1,5})?$")

Action = Literal["protect", "unprotect"]


@dataclass(frozen=True, slots=True)
class Check:
    code: str
    level: Literal["block", "warn", "info"]
    message: str


@dataclass(slots=True)
class Plan:
    """Wat VaultX in NPM zou wijzigen, en of dat veilig kan."""

    action: Action
    npm_id: int
    modified_on: str | None
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    # Huidige en nieuwe waarde van de velden die VaultX wijzigt (advanced_config, locations).
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    @property
    def has_changes(self) -> bool:
        return not self.blocked and self.before != self.after

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))

    def info(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "info", message))


def normalize_outpost_url(url: str) -> str:
    """'http://authentik-server:9000/' -> 'http://authentik-server:9000'; ValueError als ongeldig.

    Bewust streng (geen pad, query, spaties, aanhalingstekens of puntkomma's): de
    waarde komt letterlijk in de nginx-config.
    """
    url = url.strip().rstrip("/")
    if not OUTPOST_URL_RE.fullmatch(url):
        raise ValueError(
            _(
                "Outpost URL must have the form http(s)://host[:port], without a path, e.g. "
                "http://authentik-server:9000"
            )
        )
    port = urlsplit(url).port
    if port is not None and not 0 < port < 65536:
        raise ValueError(_("Invalid port in the outpost URL"))
    return url


def has_block(cfg: str | None) -> bool:
    return bool(BLOCK_RE.search(cfg or ""))


def strip_block(cfg: str | None) -> str:
    """Advanced-config zonder het VaultX-blok (de rest blijft byte voor byte gelijk)."""
    return BLOCK_RE.sub("", cfg or "")


def is_managed(host: dict[str, Any]) -> bool:
    """Staat er een door VaultX beheerde Authentik-config op deze host?"""
    return has_block(host.get("advanced_config")) or any(
        has_block(loc.get("advanced_config")) for loc in _locations(host)
    )


def _active(cfg: str) -> list[str]:
    """Regels zonder commentaar, voor zoeken naar directives."""
    return [line.split("#", 1)[0] for line in cfg.splitlines()]


def _has_directive(cfg: str, name: str) -> bool:
    return any(re.match(rf"\s*{re.escape(name)}\s", line) for line in _active(cfg))


def balanced(cfg: str) -> bool:
    """Ruwe syntaxcontrole: accolades in evenwicht, buiten commentaar en aanhalingstekens."""
    depth = 0
    for line in cfg.splitlines():
        quote: str | None = None
        for ch in line:
            if quote:
                if ch == quote:
                    quote = None
                continue
            if ch in "\"'":
                quote = ch
            elif ch == "#":
                break
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    return False
    return depth == 0


def _locations(host: dict[str, Any]) -> list[dict[str, Any]]:
    return [loc for loc in host.get("locations") or [] if isinstance(loc, dict)]


def sanitize_location(loc: dict[str, Any]) -> dict[str, Any]:
    """Enkel de velden die NPM terug aanvaardt (anders 400 door additionalProperties: false)."""
    return {k: loc[k] for k in LOCATION_FIELDS if k in loc and loc[k] is not None}


def _append(cfg: str, block: str) -> str:
    """Blok achteraan toevoegen; de bestaande tekst blijft ongewijzigd (op een slotregel na)."""
    if cfg and not cfg.endswith("\n"):
        cfg += "\n"
    return cfg + block


def host_block(outpost_url: str, existing: str) -> str:
    tuning = [line for name, line in SERVER_TUNING.items() if not _has_directive(existing, name)]
    lines = [
        MARK_BEGIN,
        *tuning,
        "",
        "location /outpost.goauthentik.io {",
        f"    proxy_pass              {outpost_url}/outpost.goauthentik.io;",
        "    proxy_set_header        Host $host;",
        "    proxy_set_header        X-Original-URL $scheme://$http_host$request_uri;",
        "    add_header              Set-Cookie $auth_cookie;",
        "    auth_request_set        $auth_cookie $upstream_http_set_cookie;",
        "    proxy_pass_request_body off;",
        '    proxy_set_header        Content-Length "";',
        "}",
        "",
        "location @goauthentik_proxy_signin {",
        "    internal;",
        "    add_header Set-Cookie $auth_cookie;",
        "    return 302 /outpost.goauthentik.io/start?rd=$scheme://$http_host$request_uri;",
        "}",
        MARK_END,
    ]
    return "\n".join(lines) + "\n"


AUTHENTIK_HEADERS = ("username", "groups", "entitlements", "email", "name", "uid")


def location_block(created: bool = False) -> str:
    lines = [MARK_BEGIN]
    if created:
        lines.append(CREATED_MARK)
    lines += [
        "auth_request     /outpost.goauthentik.io/auth/nginx;",
        "error_page       401 = @goauthentik_proxy_signin;",
        "auth_request_set $auth_cookie $upstream_http_set_cookie;",
        "add_header       Set-Cookie $auth_cookie;",
    ]
    lines += [f"auth_request_set $authentik_{h} $upstream_http_x_authentik_{h};" for h in AUTHENTIK_HEADERS]
    lines += [f"proxy_set_header X-authentik-{h} $authentik_{h};" for h in AUTHENTIK_HEADERS]
    lines.append(MARK_END)
    return "\n".join(lines) + "\n"


def _snapshot(host: dict[str, Any]) -> dict[str, Any]:
    return {
        "advanced_config": host.get("advanced_config") or "",
        "locations": [sanitize_location(loc) for loc in _locations(host)],
    }


def _common_checks(plan: Plan, host: dict[str, Any]) -> None:
    if not host.get("enabled", True):
        plan.block("host_disabled", _("The host is off in NPM. Turn it on first."))
    if (host.get("meta") or {}).get("nginx_online") is False:
        plan.block(
            "nginx_offline",
            _(
                "NPM already reports an nginx error for this host. Fix that in NPM first; otherwise "
                "VaultX can't tell whether its change works."
            ),
        )


def own_hosts(settings: Any) -> frozenset[str]:
    """De domeinnamen van VaultX zelf (VAULTX_PUBLIC_URL en VAULTX_EXTRA_ORIGINS)."""
    out = set()
    for url in (settings.public_url, *settings.extra_origins):
        name = urlsplit(url).hostname if "://" in url else url
        if name:
            out.add(name.lower())
    return frozenset(out)


def serves_vaultx(host: dict[str, Any], own: Iterable[str]) -> bool:
    own = {o.lower() for o in own}
    return any(str(d).lower() in own for d in host.get("domain_names") or [])


def has_forward_auth(host: dict[str, Any]) -> bool:
    locs = (loc.get("advanced_config") or "" for loc in _locations(host))
    cfgs = (host.get("advanced_config") or "", *locs)
    return any(AUTH_REQUEST_RE.search(cfg) for cfg in cfgs)


SELF_MESSAGE = N_(
    "This is VaultX itself. With Authentik forward auth in front, the Bitwarden extension, the "
    "apps and unlocking the web vault no longer work (their requests are redirected to "
    "Authentik). VaultX signs in through Authentik itself (OIDC); don't put forward auth in front "
    "of VaultX."
)


def plan_protect(host: dict[str, Any], outpost_url: str | None, own: Iterable[str] = ()) -> Plan:
    plan = Plan(action="protect", npm_id=int(host["id"]), modified_on=host.get("modified_on"))
    plan.before = _snapshot(host)
    plan.after = _snapshot(host)
    _common_checks(plan, host)
    if serves_vaultx(host, own):
        plan.block("vaultx_self", _(SELF_MESSAGE))
        return plan
    if not outpost_url:
        plan.block(
            "no_outpost_url",
            _("First set the Authentik outpost URL on the NPM connection (how NPM reaches the outpost)."),
        )
        return plan
    if is_managed(host):
        plan.block("already_managed", _("VaultX has already protected this host with Authentik."))
        return plan

    host_cfg = host.get("advanced_config") or ""
    locations = _locations(host)
    auth_targets = [
        m
        for cfg in (host_cfg, *(loc.get("advanced_config") or "" for loc in locations))
        for m in AUTH_REQUEST_RE.findall(cfg)
    ]
    if any(AUTHENTIK_OUTPOST in t for t in auth_targets):
        plan.block(
            "already_protected",
            _(
                "This host has already been protected with Authentik by hand. VaultX leaves that "
                "config alone."
            ),
        )
    elif auth_targets:
        plan.block(
            "foreign_auth_request",
            _("There's already an auth_request to another service. nginx only allows one per location."),
        )
    if OUTPOST_LOCATION_RE.search(host_cfg):
        plan.block(
            "outpost_location_exists",
            _("Advanced already contains a 'location /outpost.goauthentik.io'. Remove it in NPM first."),
        )
    if DEFAULT_LOCATION_RE.search(host_cfg):
        plan.block(
            "custom_root_location",
            _(
                "Advanced contains its own 'location /'. VaultX can't set a custom location '/' next "
                "to it; first move that config to a custom location in NPM."
            ),
        )
    access_list = host.get("access_list") if isinstance(host.get("access_list"), dict) else None
    if access_list and access_list.get("satisfy_any"):
        plan.block(
            "satisfy_any",
            _(
                (
                    "Access list '{value}' is set to 'Satisfy Any': an allowed IP address would skip the "
                    "Authentik check. Turn off 'Satisfy Any' or detach the access list."
                ),
                value=access_list.get("name", ""),
            ),
        )
    if not all(balanced(c) for c in (host_cfg, *(loc.get("advanced_config") or "" for loc in locations))):
        plan.block("syntax", _("The existing config has unbalanced braces; VaultX doesn't change it."))
    if any(not isinstance(loc.get("path"), str) for loc in locations):
        plan.block("location_invalid", _("A custom location has no path; VaultX doesn't change this host."))
    if plan.blocked:
        return plan

    if not host.get("certificate_id"):
        plan.warn(
            "no_tls",
            _(
                "The host has no TLS certificate. The Authentik session cookie then travels "
                "unencrypted over the network, and Authentik only sets it over HTTPS by default."
            ),
        )
    elif not host.get("ssl_forced"):
        plan.warn(
            "tls_not_forced", _("TLS is not enforced: whoever comes in over http gets no session cookie.")
        )
    if host.get("block_exploits") and not (host.get("certificate_id") and host.get("ssl_forced")):
        # block-exploits.conf van NPM weigert een query string met "=http://" (403). De aanmeldredirect
        # van Authentik draagt ?rd=http://... zodra iemand de host over http opent.
        plan.warn(
            "block_exploits_http",
            _(
                "'Block Common Exploits' is on and the host is reachable over http. NPM then refuses "
                "Authentik's sign-in redirect (?rd=http://…) with 403. Enforce TLS, or turn that "
                "option off."
            ),
        )
    own_login = analyze(host).auth_method
    if own_login in {"oidc", "saml"}:
        plan.warn(
            "app_has_login",
            _(
                (
                    "The app already signs in through {value} itself. With forward auth in front a user "
                    "first goes through Authentik and then through the app again."
                ),
                value=own_login.upper(),
            ),
        )

    new_host_cfg = _append(host_cfg, host_block(outpost_url, host_cfg))
    plan.after["advanced_config"] = new_host_cfg
    plan.steps.append(_("Advanced of the host: add outpost location and sign-in redirect."))
    skipped = [n for n in SERVER_TUNING if _has_directive(host_cfg, n)]
    if skipped:
        plan.info("tuning_kept", _("Existing {value} in Advanced stay.", value=", ".join(skipped)))

    new_locations: list[dict[str, Any]] = []
    has_root = False
    for loc in locations:
        loc = sanitize_location(loc)
        has_root = has_root or loc.get("path") == "/"
        # Vooraan, zodat bestaande directives van de location erna blijven gelden.
        loc["advanced_config"] = location_block() + (loc.get("advanced_config") or "")
        new_locations.append(loc)
        plan.steps.append(_("Custom location '{path}': add auth_request to the outpost.", path=loc["path"]))
    if not has_root:
        root = {
            "path": "/",
            "forward_scheme": host.get("forward_scheme") or "http",
            "forward_host": host.get("forward_host"),
            "forward_port": host.get("forward_port"),
            "advanced_config": location_block(created=True),
        }
        new_locations.append(root)
        plan.steps.append(
            _(
                (
                    "Create custom location '/' to {forward_scheme}://{forward_host}:{forward_port}, with "
                    "auth_request. NPM itself carries over the host's access list and websocket settings "
                    "into it."
                ),
                forward_scheme=root["forward_scheme"],
                forward_host=root["forward_host"],
                forward_port=root["forward_port"],
            )
        )
    plan.after["locations"] = new_locations
    _check_syntax(plan)
    return plan


def plan_unprotect(host: dict[str, Any]) -> Plan:
    plan = Plan(action="unprotect", npm_id=int(host["id"]), modified_on=host.get("modified_on"))
    plan.before = _snapshot(host)
    plan.after = _snapshot(host)
    _common_checks(plan, host)
    if not is_managed(host):
        plan.block("not_managed", _("This host has no VaultX Authentik config."))
    if plan.blocked:
        return plan

    host_cfg = host.get("advanced_config") or ""
    if has_block(host_cfg):
        plan.after["advanced_config"] = strip_block(host_cfg)
        plan.steps.append(_("Advanced of the host: remove the VaultX block (outpost location and redirect)."))
    new_locations: list[dict[str, Any]] = []
    for loc in _locations(host):
        loc = sanitize_location(loc)
        cfg = loc.get("advanced_config") or ""
        if has_block(cfg) and HEADER_LOGIN_RE.search(cfg):
            # Zonder Authentik bestaat $authentik_* niet meer: nginx zou de config weigeren.
            cfg = HEADER_LOGIN_RE.sub("", cfg)
            loc["advanced_config"] = cfg
            plan.steps.append(
                _("Custom location '{value}': remove VaultX header login.", value=loc.get("path"))
            )
        if CREATED_MARK in cfg and not strip_block(cfg).strip():
            plan.steps.append(
                _("Remove custom location '{value}' that VaultX created.", value=loc.get("path"))
            )
            continue
        if has_block(cfg):
            loc["advanced_config"] = strip_block(cfg)
            plan.steps.append(
                _("Custom location '{value}': remove VaultX auth_request.", value=loc.get("path"))
            )
        new_locations.append(loc)
    plan.after["locations"] = new_locations
    plan.warn(
        "unprotected_after",
        _(
            "After removal the host is no longer protected by Authentik; anyone who reaches it gets in "
            "unless the application itself has a login."
        ),
    )
    _check_syntax(plan)
    return plan


def _check_syntax(plan: Plan) -> None:
    configs = [plan.after.get("advanced_config") or ""] + [
        loc.get("advanced_config") or "" for loc in plan.after.get("locations") or []
    ]
    if not all(balanced(c) for c in configs):
        plan.block("syntax", _("The new config has unbalanced braces; VaultX doesn't apply it."))
        plan.after = copy.deepcopy(plan.before)


def make_plan(action: Action, host: dict[str, Any], outpost_url: str | None, own: Iterable[str] = ()) -> Plan:
    return plan_protect(host, outpost_url, own) if action == "protect" else plan_unprotect(host)


def applied(plan: Plan, host: dict[str, Any]) -> bool:
    """Staat in NPM nu wat het plan wou (na de PUT opnieuw gelezen)?"""
    return _snapshot(host) == {
        "advanced_config": plan.after["advanced_config"],
        "locations": [sanitize_location(loc) for loc in plan.after["locations"]],
    }
