"""Inloggen via een header (N4): de Authentik-gebruiker als header aan de app doorgeven.

Veel apps aanvaarden een header als login achter een vertrouwde proxy (`Remote-User`, Grafana
`X-WEBAUTH-USER`, ...). Op een host die VaultX met Authentik beschermde, kent nginx de gebruiker
al (`$authentik_username`, ...; zie npm_protect.location_block). VaultX zet daarom:

- in elke custom location met het Authentik-blok van VaultX::

    # >>> vaultx:header-login (Remote-User = gebruikersnaam uit Authentik)
    proxy_set_header Remote-User $authentik_username;
    # <<< vaultx:header-login

- in *Advanced* van de host (serverniveau) een weigering voor dezelfde header van buitenaf::

    # >>> vaultx:header-login (Remote-User van buitenaf geweigerd)
    if ($http_remote_user) {
        return 400;
    }
    # <<< vaultx:header-login

`proxy_set_header` overschrijft een meegestuurde header al, maar enkel in die locations. De
weigering op serverniveau geldt ook voor locations zonder Authentik (bv. een eigen `location /api`
in Advanced), zodat niemand zich daar als een andere gebruiker kan voordoen.

Uitzetten haalt de doorgifte weg en laat de weigering staan: zolang de app de header vertrouwt,
moet hij van buitenaf geweigerd blijven. Weghalen kan daarna via NPM beheren.

Pure functies, zonder netwerk of database; de service staat in header_login_service.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.i18n import N_, _
from app.services.npm_protect import BLOCK_RE as AUTHENTIK_BLOCK_RE
from app.services.npm_protect import HEADER_LOGIN_RE as BLOCK_RE
from app.services.npm_protect import Check, sanitize_location

LABEL = "header-login"
HEADER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,62}$")
FIELDS = {"username": N_("username"), "email": N_("email"), "name": N_("name"), "uid": "uid"}
# Headers die nginx of NPM zelf zetten, of die de app nooit als login mag zien.
RESERVED = {
    "host",
    "cookie",
    "authorization",
    "connection",
    "upgrade",
    "content-length",
    "content-type",
    "x-forwarded-for",
    "x-forwarded-proto",
    "x-forwarded-scheme",
    "x-real-ip",
    "x-original-url",
}
PASS_RE = re.compile(r"proxy_set_header\s+([A-Za-z0-9-]+)\s+\$authentik_(\w+);")
GUARD_RE = re.compile(r"if\s+\(\$http_(\w+)\)")


@dataclass(slots=True)
class HeaderState:
    protected: bool  # minstens één location met het Authentik-blok van VaultX
    enabled: bool  # de header wordt doorgegeven
    header: str | None = None
    field: str | None = None
    guarded: bool = False  # weigering van buitenaf staat in Advanced


@dataclass(slots=True)
class HeaderPlan:
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)  # voor NpmManageService: advanced_config, locations

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))


def _var(header: str) -> str:
    return "http_" + header.lower().replace("-", "_")


def _protected(loc: dict[str, Any]) -> bool:
    return bool(AUTHENTIK_BLOCK_RE.search(loc.get("advanced_config") or ""))


def _strip(cfg: str) -> str:
    return BLOCK_RE.sub("", cfg or "")


def _append(cfg: str, block: str) -> str:
    if cfg and not cfg.endswith("\n"):
        cfg += "\n"
    return cfg + block


def pass_block(header: str, fld: str) -> str:
    return (
        f"# >>> vaultx:{LABEL} ({header} = {_(FIELDS[fld])} from Authentik)\nproxy_set_header {header} "
        f"$authentik_{fld};\n# <<< vaultx:{LABEL}\n"
    )


def guard_block(header: str) -> str:
    return (
        f"# >>> vaultx:{LABEL} ({header} from outside refused)\nif (${_var(header)}) {{\n    return "
        f"400;\n}}\n# <<< vaultx:{LABEL}\n"
    )


def read_state(host: dict[str, Any]) -> HeaderState:
    locs = host.get("locations") or []
    state = HeaderState(protected=any(_protected(loc) for loc in locs), enabled=False)
    for loc in locs:
        for block in BLOCK_RE.finditer(loc.get("advanced_config") or ""):
            m = PASS_RE.search(block.group(0))
            if m:
                state.enabled = True
                state.header, state.field = m.group(1), m.group(2)
    for block in BLOCK_RE.finditer(host.get("advanced_config") or ""):
        m = GUARD_RE.search(block.group(0))
        if m:
            state.guarded = True
            if state.header is None:
                # Uitgezet: de naam uit de weigering halen (http_remote_user -> Remote-User).
                state.header = "-".join(p.capitalize() for p in m.group(1).split("_"))
    return state


def plan_header_login(host: dict[str, Any], header: str, fld: str, enabled: bool) -> HeaderPlan:
    plan = HeaderPlan()
    header = header.strip()
    if not HEADER_RE.fullmatch(header):
        plan.block("header_invalid", _("A header consists of letters, digits and dashes, e.g. Remote-User."))
    elif header.lower() in RESERVED or header.lower().startswith("x-authentik-"):
        plan.block(
            "header_reserved",
            _(("{header} is set by nginx, NPM or Authentik itself. Choose another header."), header=header),
        )
    if fld not in FIELDS:
        plan.block("field_invalid", _("Choose username, email, name or uid."))
    locs = host.get("locations") or []
    protected = [loc for loc in locs if _protected(loc)]
    if not protected:
        plan.block(
            "not_protected",
            _(
                "This host has no VaultX Authentik protection. Protect it with Authentik first: "
                "without Authentik in front anyone can send the header themselves."
            ),
        )
    if plan.blocked:
        return plan

    new_locs = []
    for loc in locs:
        clean = sanitize_location(loc)
        cfg = _strip(clean.get("advanced_config") or "")
        if enabled and _protected(loc):
            cfg = _append(cfg, pass_block(header, fld))
        clean["advanced_config"] = cfg
        new_locs.append(clean)
    advanced = _append(_strip(host.get("advanced_config") or ""), guard_block(header))
    plan.data = {"advanced_config": advanced, "locations": new_locs}

    paths = ", ".join(str(loc.get("path")) for loc in protected)
    if enabled:
        plan.steps.append(
            _(
                "NPM: in location {paths} set the header {header} to the {value} from Authentik.",
                paths=paths,
                header=header,
                value=_(FIELDS[fld]),
            )
        )
    else:
        plan.steps.append(
            _("NPM: stop passing on the header {header} in location {paths}.", header=header, paths=paths)
        )
    plan.steps.append(_("NPM: in Advanced refuse a request that sends {header} itself (400).", header=header))
    unprotected = [str(loc.get("path")) for loc in locs if not _protected(loc)]
    if unprotected:
        plan.warn(
            "locations_without_authentik",
            _(
                (
                    "Location {value} has no Authentik: there the app doesn't get the header, and whoever "
                    "sends it themselves gets a 400."
                ),
                value=", ".join(unprotected),
            ),
        )
    if enabled:
        plan.warn(
            "app_reachable_directly",
            _(
                "The app only trusts the header safely if it is reachable only through NPM. Set NPM as "
                "a trusted proxy in the app, or have it listen only on an internal network."
            ),
        )
    return plan
