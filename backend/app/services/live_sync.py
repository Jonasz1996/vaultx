"""Live sync achter de proxy nakijken (backlog 160): komt de WebSocket-upgrade naar
``/notifications/hub`` tot bij VaultX?

De Bitwarden-apps houden een WebSocket open naar de notificatie-hub. Laat een proxy de upgrade
vallen, dan krijgt VaultX een gewone ``GET /notifications/hub`` (een 404 in zijn log) en zien de
apps een wijziging pas bij hun volgende sync. Twee kanten:

- :func:`npm_gap` leest de proxy host van VaultX zoals NPM hem naar nginx schrijft (pure functie,
  zoals npm_detect.py) en zegt waarom de upgrade-headers ``/notifications/hub`` niet halen;
- :func:`probe` doet een echte WebSocket-handshake zonder token via de publieke URL. VaultX weigert
  die met 401 en de header ``X-VaultX-Hub`` (app/api/bitwarden/notifications.py). Komt er iets
  anders terug, dan laat iets ertussen (NPM of de nginx op de nodes) de upgrade vallen.

Hoe NPM een proxy host schrijft (templates proxy_host.conf en _location.conf, NPM 2.x): met
*Websockets Support* aan staan ``proxy_set_header Upgrade`` en ``Connection`` op serverniveau, in
zijn eigen ``location /`` en in elke custom location. Een ``location`` in *Advanced* die zelf een
``proxy_set_header`` zet (of ``include conf.d/include/proxy.conf``), erft die van het serverniveau
niet: zo gaat nginx met elke ``proxy_set_header``. Een eigen ``location /`` in Advanced vervangt
bovendien die van NPM (zelfde test als NPM: ``DEFAULT_LOCATION_RE``). ``proxy_http_version 1.1``
zet NPM in zijn nginx.conf voor alles.

:func:`plan_hub_fix` (backlog 174) maakt het herstel voor de knop op *Systeemstatus*: staat enkel
*Websockets Support* uit, dan die schakelaar aanzetten (zoals NPM het zelf doet); anders in *Advanced*
het beheerde blok ``vaultx:websockets`` met ``location ^~ /notifications/hub``. Met ``^~`` kiest nginx
die location ook als er een regex-location in Advanced staat die de hub zou vangen. Het uitvoeren gaat
via NPM beheren (voorbeeld, controle, journaal en terugzetten; live_sync_fix.py).
"""

from __future__ import annotations

import base64
import re
import secrets
import ssl
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from app import __version__
from app.core.i18n import N_, _
from app.services.npm_detect import DEFAULT_LOCATION_RE
from app.services.npm_protect import Check, has_forward_auth

HUB_PATH = "/notifications/hub"
# Inloggen met apparaat (plugin inloggen-met-apparaat, backlog 194): het nieuwe toestel wacht hier op het
# antwoord. Een location enkel voor /notifications/hub dekt dit pad niet.
ANON_HUB_PATH = "/notifications/anonymous-hub"
HUB_HEADER = "X-VaultX-Hub"
TIMEOUT = 5.0
# Tests zetten hier een httpx.MockTransport (tests/conftest.py); None = echt netwerk.
TRANSPORT: httpx.AsyncBaseTransport | None = None


def snippet(path: str = HUB_PATH) -> str:
    return (
        f"location {path} {{ proxy_set_header Upgrade $http_upgrade; "
        "proxy_set_header Connection $http_connection; proxy_read_timeout 120s; "
        "include conf.d/include/proxy.conf; }"
    )


SNIPPET = snippet()
_HEAD_RE = re.compile(r"location\s+(=|\^~|~\*|~)?\s*(\S+)", re.S)
_SET_HEADER_RE = re.compile(r"(?:^|[;{}\s])proxy_set_header\s+(\S+)", re.I)
_INCLUDE_RE = re.compile(r"(?:^|[;{}\s])include\s+([^;\s]+)", re.I)
# NPM's eigen include (Host, X-Forwarded-*, proxy_pass): zet proxy_set_header, maar geen upgrade.
NPM_PROXY_INCLUDE = "conf.d/include/proxy.conf"
TOGGLE = N_("Turn it on on the host in NPM (Edit > Details > Websockets Support).")


@dataclass(frozen=True, slots=True)
class Location:
    """Een location zoals nginx ze kiest: ``modifier`` is "", "=", "^~", "~" of "~*"."""

    modifier: str
    path: str
    kind: Literal["advanced", "custom", "default"]
    config: str = ""

    def matches(self, path: str = HUB_PATH) -> bool:
        if self.modifier == "=":
            return self.path == path
        if self.modifier in ("~", "~*"):
            try:
                return re.search(self.path, path, re.I if self.modifier == "~*" else 0) is not None
            except re.error:
                return False
        return path.startswith(self.path)

    def label(self) -> str:
        mod = f"{self.modifier} " if self.modifier else ""
        return f"location {mod}{self.path}"


def _uncomment(cfg: str) -> str:
    """Commentaar weg (buiten aanhalingstekens); regels en posities blijven verder gelijk."""
    lines = []
    for line in cfg.splitlines():
        quote: str | None = None
        cut = len(line)
        for i, ch in enumerate(line):
            if quote:
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == "#":
                cut = i
                break
        lines.append(line[:cut])
    return "\n".join(lines)


def advanced_locations(cfg: str | None) -> list[Location]:
    """De ``location``-blokken op serverniveau in *Advanced*, in volgorde (named ``@`` niet)."""
    text = _uncomment(cfg or "")
    out: list[Location] = []
    depth, head_start, body_start = 0, 0, 0
    head = ""
    quote: str | None = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "{":
            if depth == 0:
                head, body_start = text[head_start:i].strip(), i + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:  # geen geldige config: wat er al was, telt
                break
            if depth == 0:
                m = _HEAD_RE.fullmatch(head)
                if m and not m.group(2).startswith("@"):
                    path = m.group(2).strip("\"'")
                    out.append(Location(m.group(1) or "", path, "advanced", text[body_start:i]))
                head_start = i + 1
        elif ch == ";" and depth == 0:
            head_start = i + 1
    return out


def _custom(loc: dict[str, Any]) -> Location | None:
    m = _HEAD_RE.fullmatch(f"location {str(loc.get('path') or '').strip()}")
    if not m:
        return None
    return Location(m.group(1) or "", m.group(2), "custom", _uncomment(loc.get("advanced_config") or ""))


def locations(host: dict[str, Any]) -> list[Location]:
    """Alle locations van de host in de volgorde van het nginx-bestand van NPM: Advanced, de custom
    locations, dan NPM's eigen ``location /`` (als Advanced of een custom location ``/`` die niet
    vervangt)."""
    advanced = host.get("advanced_config") or ""
    out = advanced_locations(advanced)
    custom = [c for c in (_custom(x) for x in host.get("locations") or [] if isinstance(x, dict)) if c]
    out += custom
    root_taken = DEFAULT_LOCATION_RE.search(advanced) is not None or any(
        c.path == "/" and not c.modifier for c in custom
    )
    if not root_taken:
        out.append(Location("", "/", "default"))
    return out


def serving(locs: list[Location], path: str = HUB_PATH) -> Location | None:
    """De location die nginx kiest voor ``/notifications/hub``: exact, dan de langste prefix (met
    ``^~`` meteen), dan de eerste regex in volgorde, anders die langste prefix."""
    for loc in locs:
        if loc.modifier == "=" and loc.matches(path):
            return loc
    prefixes = [x for x in locs if x.modifier in ("", "^~") and x.matches(path)]
    best = max(prefixes, key=lambda x: len(x.path), default=None)
    if best is not None and best.modifier == "^~":
        return best
    for loc in locs:
        if loc.modifier in ("~", "~*") and loc.matches(path):
            return loc
    return best


def _headers(cfg: str) -> set[str]:
    return {m.group(1).strip("\"'").lower() for m in _SET_HEADER_RE.finditer(cfg)}


def _passes_upgrade(cfg: str) -> bool:
    return {"upgrade", "connection"} <= _headers(cfg)


def needed_paths() -> tuple[str, ...]:
    """De paden die de WebSocket-upgrade nodig hebben: de hub, en met de plugin inloggen-met-apparaat
    ook de anonieme hub (daar wacht het nieuwe toestel op het antwoord)."""
    from app import plugins

    return (HUB_PATH, ANON_HUB_PATH) if plugins.is_enabled("inloggen-met-apparaat") else (HUB_PATH,)


def npm_gap(host: dict[str, Any]) -> str | None:
    """None als nginx de upgrade-headers tot bij ``/notifications/hub`` doorgeeft (en met de plugin
    inloggen-met-apparaat ook tot bij ``/notifications/anonymous-hub``), of als dat niet uit de config
    te lezen is; anders waarom niet en wat te doen (Nederlands, voor doctor)."""
    for path in needed_paths():
        gap = _path_gap(host, path)
        if gap is not None:
            if path == HUB_PATH:
                return gap
            return _(
                "Log in with device ({path}): {value}{value2}",
                path=path,
                value=gap[0].lower(),
                value2=gap[1:],
            )
    return None


def _path_gap(host: dict[str, Any], path: str) -> str | None:
    toggled = bool(host.get("allow_websocket_upgrade"))
    loc = serving(locations(host), path)
    if loc is None or (toggled and loc.kind != "advanced"):
        return None
    if loc.kind != "advanced":
        if loc.kind == "custom" and _passes_upgrade(loc.config):
            return None
        where = (
            ""
            if loc.kind == "default"
            else _((" (the custom location {path} only gets the upgrade this way)"), path=loc.path)
        )
        return _("*Websockets Support* is off{where}. {TOGGLE}", where=where, TOGGLE=_(TOGGLE))
    if _passes_upgrade(loc.config):
        return None
    includes = [m.group(1) for m in _INCLUDE_RE.finditer(loc.config)]
    if any(not inc.endswith(NPM_PROXY_INCLUDE) for inc in includes):
        return None  # wat in dat bestand staat, zien we niet: de proef via de publieke URL beslist
    if not _headers(loc.config) and not includes:
        # Erft de proxy_set_header van het serverniveau: die van NPM (met de schakelaar) en Advanced.
        server = _outside_blocks(_uncomment(host.get("advanced_config") or ""))
        if toggled or _passes_upgrade(server):
            return None
        return _(
            (
                "*Websockets Support* is off, and the custom {value} in Advanced doesn't set the "
                "upgrade either. {TOGGLE}"
            ),
            value=loc.label(),
            TOGGLE=_(TOGGLE),
        )
    why = (
        _("sets proxy_set_header itself")
        if _headers(loc.config)
        else _("includes {NPM_PROXY_INCLUDE}", NPM_PROXY_INCLUDE=NPM_PROXY_INCLUDE)
    )
    toggle = _("Websockets Support doesn't help there") if toggled else _("Websockets Support is off too")
    return _(
        (
            "the custom {value} in Advanced {why}, but not Upgrade and Connection: so it doesn't "
            "inherit the websocket rules of NPM ({toggle}). Put a separate location in Advanced: "
            "{value2}"
        ),
        value=loc.label(),
        why=why,
        toggle=toggle,
        value2=snippet(path),
    )


def _outside_blocks(cfg: str) -> str:
    """De Advanced-config zonder de inhoud van blokken: enkel directives op serverniveau."""
    out, depth = [], 0
    for ch in cfg:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(depth - 1, 0)
        elif depth == 0:
            out.append(ch)
    return "".join(out)


FIX_LABEL = "websockets"


def _fix_location(path: str) -> str:
    return (
        f"location ^~ {path} {{\n"
        "    proxy_set_header Upgrade $http_upgrade;\n"
        "    proxy_set_header Connection $http_connection;\n"
        "    proxy_http_version 1.1;\n"
        "    proxy_read_timeout 120s;\n"
        f"    include {NPM_PROXY_INCLUDE};\n"
        "}\n"
    )


# Met de anonieme hub erbij (backlog 194): ook wie Inloggen met apparaat later aanzet, is gedekt.
FIX_PATHS = (HUB_PATH, ANON_HUB_PATH)
FIX_BLOCK = (
    f"# >>> vaultx:{FIX_LABEL} (live sync of the Bitwarden apps, set through System status)\n"
    + "".join(_fix_location(p) for p in FIX_PATHS)
    + f"# <<< vaultx:{FIX_LABEL}\n"
)
FIX_BLOCK_RE = re.compile(
    rf"^[ \t]*# >>> vaultx:{FIX_LABEL}[^\n]*\n.*?^[ \t]*# <<< vaultx:{FIX_LABEL}[ \t]*\n?", re.M | re.S
)


@dataclass(slots=True)
class HubFix:
    """Het herstel voor één proxy host: ``data`` gaat naar NPM beheren (update van de proxy host)."""

    how: Literal["toggle", "block"] | None = None
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))


def has_fix_block(cfg: str | None) -> bool:
    return FIX_BLOCK_RE.search(cfg or "") is not None


def plan_hub_fix(host: dict[str, Any]) -> HubFix:
    """Wat NPM moet veranderen zodat de upgrade-headers ``/notifications/hub`` halen. Pure functie:
    leest de host zoals NPM hem geeft en schrijft niets."""
    fix = HubFix()
    if npm_gap(host) is None:
        fix.block("no_gap", _("Nothing to repair: NPM already passes the WebSocket upgrade on to the hub."))
        return fix
    if not host.get("allow_websocket_upgrade") and npm_gap({**host, "allow_websocket_upgrade": True}) is None:
        fix.how = "toggle"
        fix.data = {"allow_websocket_upgrade": True}
        fix.steps.append(
            _(
                "NPM: turn on *Websockets Support* on this host, so the upgrade reaches {HUB_PATH}.",
                HUB_PATH=HUB_PATH,
            )
        )
    else:
        advanced = FIX_BLOCK_RE.sub("", host.get("advanced_config") or "")
        taken = [
            loc
            for loc in locations({**host, "advanced_config": advanced})
            if loc.kind != "default" and loc.modifier in ("", "^~") and loc.path in FIX_PATHS
        ]
        if taken:
            where = "in Advanced" if taken[0].kind == "advanced" else _("as custom location")
            fix.block(
                "hub_location_exists",
                _(
                    (
                        "There is already a {value} {where}. Add 'proxy_set_header Upgrade $http_upgrade;' "
                        "and 'proxy_set_header Connection $http_connection;' there in NPM yourself; nginx "
                        "doesn't accept a second location with that path."
                    ),
                    value=taken[0].label(),
                    where=where,
                ),
            )
            return fix
        if advanced and not advanced.endswith("\n"):
            advanced += "\n"
        after = {**host, "advanced_config": advanced + FIX_BLOCK}
        still = npm_gap(after)
        if still is not None:
            fix.block(
                "still_gap", _("Even with the block nginx chooses another location: {still}", still=still)
            )
            return fix
        fix.how = "block"
        fix.data = {"advanced_config": after["advanced_config"]}
        fix.steps.append(
            _(
                (
                    "NPM: put the block vaultx:{FIX_LABEL} in Advanced of this host: location ^~ "
                    "{HUB_PATH} and {ANON_HUB_PATH} with the upgrade headers, as NPM sets them with "
                    "Websockets Support. The rest of Advanced (theme, headers) stays."
                ),
                FIX_LABEL=FIX_LABEL,
                HUB_PATH=HUB_PATH,
                ANON_HUB_PATH=ANON_HUB_PATH,
            )
        )
    if host.get("access_list_id") and fix.how == "block":
        fix.warn(
            "access_list_hub",
            _(
                (
                    "This host's access list doesn't apply to {HUB_PATH}: NPM only puts it in its own "
                    "locations. The hub itself asks for a valid token from the app."
                ),
                HUB_PATH=HUB_PATH,
            ),
        )
    if has_forward_auth(host):
        fix.warn(
            "forward_auth",
            _(
                "This host has Authentik forward auth: then the Bitwarden apps don't work, even with "
                "websockets. Remove that first (see the finding 'forward-auth')."
            ),
        )
    return fix


@dataclass(frozen=True, slots=True)
class Probe:
    """``outcome``: ok (de hub antwoordde), lost (de upgrade viel weg), refused (iets vóór VaultX
    weigert), redirect, error (5xx) of unreachable (geen antwoord)."""

    outcome: Literal["ok", "lost", "refused", "redirect", "error", "unreachable"]
    status: int | None = None
    detail: str = ""


def hub_url(base_url: str, path: str = HUB_PATH) -> str:
    return base_url.rstrip("/") + path


async def probe(base_url: str, path: str = HUB_PATH) -> Probe:
    """Een WebSocket-handshake zonder token naar ``<base_url>/notifications/hub``. Leest enkel de
    statusregel en de headers; stuurt geen token en geen geheimen mee."""
    headers = {
        "Connection": "Upgrade",
        "Upgrade": "websocket",
        "Sec-WebSocket-Version": "13",
        "Sec-WebSocket-Key": base64.b64encode(secrets.token_bytes(16)).decode(),
        "User-Agent": f"VaultX-doctor/{__version__}",
        "Cache-Control": "no-cache",
    }
    try:
        async with (
            httpx.AsyncClient(
                timeout=TIMEOUT,
                transport=TRANSPORT,
                trust_env=False,  # rechtstreeks, zoals de apps: geen HTTP(S)_PROXY van de service
                verify=ssl.create_default_context(),  # ook een eigen CA uit /etc/ssl/certs
                follow_redirects=False,
            ) as client,
            client.stream("GET", hub_url(base_url, path), headers=headers) as r,
        ):
            status, marked, location = r.status_code, HUB_HEADER in r.headers, r.headers.get("location")
    except httpx.HTTPError as exc:
        return Probe("unreachable", detail=type(exc).__name__)
    except (OSError, ssl.SSLError) as exc:  # pragma: no cover - httpx verpakt dit normaal
        return Probe("unreachable", detail=type(exc).__name__)
    if status == 101 or marked:
        return Probe("ok", status)
    if 300 <= status < 400:
        return Probe("redirect", status, urlsplit(location or "").hostname or (location or "?"))
    if status in (401, 403, 407):
        return Probe("refused", status)
    if status >= 500:
        return Probe("error", status)
    return Probe("lost", status)
