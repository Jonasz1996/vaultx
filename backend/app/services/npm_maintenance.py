"""Onderhoudspagina voor een proxy host (backlog 259): tijdelijk een eenvoudige pagina in plaats van de app.

*Onderhoud* in NPM beheren zet in *Advanced* van de host (serverniveau) een beheerd blok::

    # >>> vaultx:onderhoud (onderhoudspagina; Retry-After 3600; LAN mag erdoor)
    set $vaultx_onderhoud 1;
    if ($uri ~ "^/\\.well-known/acme-challenge/") {
        set $vaultx_onderhoud 0;
    }
    if ($remote_addr ~ "^(?:10\\.|192\\.168\\.)") {
        set $vaultx_onderhoud 0;
    }
    error_page 503 @vaultx_onderhoud;
    if ($vaultx_onderhoud) {
        return 503;
    }
    location @vaultx_onderhoud {
        default_type text/html;
        charset utf-8;
        add_header Retry-After 3600 always;
        add_header Cache-Control "no-store" always;
        return 503 "<!doctype html>…";
    }
    # <<< vaultx:onderhoud

Elke bezoeker krijgt zo 503 met *Retry-After* (zoekmachines komen later terug en vergeten de pagina niet) en
je eigen titel en tekst. Let's Encrypt kan het certificaat blijven vernieuwen (de ACME-challenge gaat
gewoon door). De regel met ``$remote_addr`` staat er enkel als je LAN erdoor mag: de netwerken uit
VAULTX_LAN_NETWORKS als reguliere expressie (nginx kent geen netwerken op serverniveau; ``geo`` mag enkel in
``http``). Een IPv6-netwerk dat zo niet te schrijven is, slaat VaultX over, met een waarschuwing.

De tekst staat als HTML in de config: alles wat nginx of HTML iets zou zeggen (``" $ \\ { } < > & '``) wordt
een HTML-entiteit, zodat geen tekst de config kan breken of een variabele van nginx kan invullen.

Pure functies, zonder netwerk of database; de service staat in npm_maintenance_service.py.
"""

from __future__ import annotations

import html
import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any

from app.core.i18n import N_, _
from app.services.npm_protect import Check, serves_vaultx

LABEL = "onderhoud"
BLOCK_RE = re.compile(
    rf"^[ \t]*# >>> vaultx:{LABEL}[^\n]*\n.*?^[ \t]*# <<< vaultx:{LABEL}[ \t]*\n?", re.M | re.S
)
# Hoe lang ongeveer (Retry-After, in seconden): de keuzes in de webinterface.
RETRY_AFTER = {900: N_("15 minutes"), 3600: N_("1 hour"), 14400: N_("4 hours"), 86400: N_("1 day")}
MAX_TITLE = 120
MAX_TEXT = 2000
LANGS = re.compile(r"^[a-z]{2}$")
# Wat in de config of in HTML iets betekent, als entiteit (geen nieuwe regels: <br>).
_ENTITIES = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
    "$": "&#36;",
    "\\": "&#92;",
    "{": "&#123;",
    "}": "&#125;",
    ";": "&#59;",
    "#": "&#35;",
}
_TITLE_RE = re.compile(r"<h1>(.*?)</h1>")
_TEXT_RE = re.compile(r"<p>(.*?)</p>")
_RETRY_RE = re.compile(r"add_header Retry-After (\d+) always;")
_LAN_RE = re.compile(r"if \(\$remote_addr ~ ")
_LANG_RE = re.compile(r"<html lang='([a-z]{2})'")

STYLE = (
    "body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
    "font:16px/1.5 system-ui,sans-serif;background:#f5f6f8;color:#1b1f27}"
    "main{max-width:34rem;margin:2rem;padding:2rem 2.5rem;background:#fff;border:1px solid #e1e4ea;"
    "border-radius:12px}h1{font-size:1.5rem;margin:0 0 .75rem}p{margin:0}"
    "@media (prefers-color-scheme:dark){body{background:#0f1218;color:#e6e8ec}"
    "main{background:#171b23;border-color:#2a303c}}"
)


@dataclass(slots=True)
class MaintenanceState:
    active: bool
    title: str | None = None
    text: str | None = None
    retry_after: int | None = None
    lan: bool = False
    lang: str | None = None


@dataclass(slots=True)
class MaintenancePlan:
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)  # voor NpmManageService: advanced_config
    # Wat de controle van buitenaf na de wijziging hoort te zien (None = het gewone oordeel).
    expect_page: bool = False

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))


def _escape(text: str) -> str:
    """Tekst als HTML die ook binnen een nginx-string niets betekent; nieuwe regels worden <br>."""
    lines = [line.rstrip() for line in text.strip().replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "<br>".join("".join(_ENTITIES.get(ch, ch) for ch in line if ch.isprintable()) for line in lines)


def _unescape(fragment: str) -> str:
    return html.unescape(fragment.replace("<br>", "\n"))


def page_html(title: str, text: str, lang: str = "en") -> str:
    """De onderhoudspagina zelf: één regel HTML zonder iets van buitenaf.

    Attributen staan tussen enkele aanhalingstekens: in de config staat de pagina tussen dubbele, en nginx
    noch de controle op accolades (``balanced``) hoeft zo iets te ontsnappen.
    """
    lang = lang if LANGS.fullmatch(lang) else "en"
    t = _escape(title)
    return (
        f"<!doctype html><html lang='{lang}'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<meta name='robots' content='noindex'><title>{t}</title><style>{STYLE}</style></head>"
        f"<body><main><h1>{t}</h1><p>{_escape(text)}</p></main></body></html>"
    )


# ---------------------------------------------------------------- je LAN als reguliere expressie


def _same_length(lo: str, hi: str, digit: str) -> list[str]:
    """Reguliere expressies voor de getallen lo..hi met evenveel cijfers (decimaal of hexadecimaal)."""
    if lo == hi:
        return [lo]
    base = 16 if digit == "[0-9a-f]" else 10
    last = "f" if base == 16 else "9"

    def cls(a: str, b: str) -> str:
        return a if a == b else f"[{a}-{b}]"

    if len(lo) == 1:
        return [cls(lo, hi)]
    if lo[0] == hi[0]:
        return [lo[0] + r for r in _same_length(lo[1:], hi[1:], digit)]
    n = len(lo) - 1
    out: list[str] = []
    first = int(lo[0], base)
    if lo[1:] != "0" * n:
        out += [lo[0] + r for r in _same_length(lo[1:], last * n, digit)]
        first += 1
    end = int(hi[0], base)
    tail = hi[1:] != last * n
    if tail:
        end -= 1
    if first <= end:
        out.append(cls(format(first, "x"), format(end, "x")) + digit * n)
    if tail:
        out += [hi[0] + r for r in _same_length("0" * n, hi[1:], digit)]
    return out


def _octet(lo: int, hi: int) -> str:
    """Een stuk van een IPv4-adres tussen lo en hi (0-255, zonder voorloopnullen)."""
    if (lo, hi) == (0, 255):
        return r"\d{1,3}"
    parts: list[str] = []
    for a, b in ((0, 9), (10, 99), (100, 255)):
        s, e = max(lo, a), min(hi, b)
        if s <= e:
            parts += _same_length(str(s), str(e), r"\d")
    return parts[0] if len(parts) == 1 else "(?:" + "|".join(parts) + ")"


def _ipv4(net: ipaddress.IPv4Network) -> str:
    octets = net.network_address.packed
    full, rest = divmod(net.prefixlen, 8)
    parts = [str(o) for o in octets[:full]]
    if rest:
        size = 1 << (8 - rest)
        parts.append(_octet(octets[full], octets[full] + size - 1))
    if len(parts) == 4:
        return r"\.".join(parts) + "$"
    return r"\.".join(parts) + r"\."


def _ipv6(net: ipaddress.IPv6Network) -> str | None:
    """Enkel wat in de tekstvorm van nginx vast te leggen is: ::1, of een netwerk tot /16 waarvan het eerste
    stuk vier tekens heeft (fc00::/7, fe80::/10, 2001::/16, ...)."""
    if net.prefixlen == 128 and net.network_address == ipaddress.IPv6Address("::1"):
        return "::1$"
    first = int(net.network_address) >> 112
    if not 0 < net.prefixlen <= 16 or first < 0x1000:
        return None
    q = -(-net.prefixlen // 4) * 4
    base = first >> (16 - q)
    alts = [format(base + i, "x") for i in range(1 << (q - net.prefixlen))]
    head = alts[0] if len(alts) == 1 else "(?:" + "|".join(alts) + ")"
    return head + "[0-9a-f]" * (4 - q // 4) + ":"


def lan_regex(networks: list[str]) -> tuple[str | None, list[str]]:
    """De netwerken als reguliere expressie op ``$remote_addr``, en wat nginx zo niet kan herkennen."""
    parts: list[str] = []
    skipped: list[str] = []
    for raw in networks:
        try:
            net = ipaddress.ip_network(raw.strip(), strict=False)
        except ValueError:
            skipped.append(raw)
            continue
        if net.prefixlen == 0:  # "iedereen" is geen LAN
            skipped.append(raw)
            continue
        part = _ipv4(net) if isinstance(net, ipaddress.IPv4Network) else _ipv6(net)
        if part is None:
            skipped.append(raw)
        elif part not in parts:
            parts.append(part)
    if not parts:
        return None, skipped
    return "^(?:" + "|".join(parts) + ")", skipped


# ---------------------------------------------------------------- het blok


def maintenance_block(
    title: str, text: str, retry_after: int, lan_pattern: str | None = None, lang: str = "en"
) -> str:
    lines = [
        f"# >>> vaultx:{LABEL} (maintenance page; Retry-After {retry_after}"
        + ("; LAN allowed through)" if lan_pattern else ")"),
        "set $vaultx_onderhoud 1;",
        'if ($uri ~ "^/\\.well-known/acme-challenge/") {',
        "    set $vaultx_onderhoud 0;",
        "}",
    ]
    if lan_pattern:
        lines += [f'if ($remote_addr ~ "{lan_pattern}") {{', "    set $vaultx_onderhoud 0;", "}"]
    lines += [
        "error_page 503 @vaultx_onderhoud;",
        "if ($vaultx_onderhoud) {",
        "    return 503;",
        "}",
        "location @vaultx_onderhoud {",
        "    default_type text/html;",
        "    charset utf-8;",
        f"    add_header Retry-After {retry_after} always;",
        '    add_header Cache-Control "no-store" always;',
        f'    return 503 "{page_html(title, text, lang)}";',
        "}",
        f"# <<< vaultx:{LABEL}",
    ]
    return "\n".join(lines) + "\n"


def _strip(cfg: str) -> str:
    return BLOCK_RE.sub("", cfg or "")


def _append(cfg: str, block: str) -> str:
    if cfg and not cfg.endswith("\n"):
        cfg += "\n"
    return cfg + block


def read_state(host: dict[str, Any]) -> MaintenanceState:
    m = BLOCK_RE.search(host.get("advanced_config") or "")
    if not m:
        return MaintenanceState(active=False)
    block = m.group(0)
    title, text = _TITLE_RE.search(block), _TEXT_RE.search(block)
    retry, lang = _RETRY_RE.search(block), _LANG_RE.search(block)
    return MaintenanceState(
        active=True,
        title=_unescape(title.group(1)) if title else None,
        text=_unescape(text.group(1)) if text else None,
        retry_after=int(retry.group(1)) if retry else None,
        lan=bool(_LAN_RE.search(block)),
        lang=lang.group(1) if lang else None,
    )


def plan_maintenance(
    host: dict[str, Any],
    *,
    enabled: bool,
    title: str = "",
    text: str = "",
    retry_after: int = 3600,
    lan: bool = False,
    lan_networks: list[str] | None = None,
    lang: str = "en",
    own: frozenset[str] | set[str] = frozenset(),
) -> MaintenancePlan:
    plan = MaintenancePlan()
    if serves_vaultx(host, own):
        plan.block(
            "vaultx_self",
            _(
                "This is VaultX itself. With a maintenance page in front of it, the Bitwarden "
                "extension, the apps and the web vault stop working, and you could no longer remove "
                "the page from here. Do maintenance on VaultX through ClusterForge or on the nodes."
            ),
        )
        return plan
    current = read_state(host)
    cfg = host.get("advanced_config") or ""
    if not enabled:
        if not current.active:
            plan.block("not_in_maintenance", _("This host has no VaultX maintenance page."))
            return plan
        plan.data = {"advanced_config": _strip(cfg)}
        plan.steps.append(_("NPM: remove the maintenance page from Advanced; visitors see the app again."))
        return plan

    title, text = title.strip(), text.strip()
    if not title or len(title) > MAX_TITLE:
        plan.block("title_invalid", _("Give a title of at most {MAX_TITLE} characters.", MAX_TITLE=MAX_TITLE))
    if len(text) > MAX_TEXT:
        plan.block("text_too_long", _("The text may have at most {MAX_TEXT} characters.", MAX_TEXT=MAX_TEXT))
    if retry_after not in RETRY_AFTER:
        plan.block("retry_after_invalid", _("Choose 15 minutes, 1 hour, 4 hours or 1 day."))
    pattern = None
    if lan:
        pattern, skipped = lan_regex(lan_networks or [])
        if pattern is None:
            plan.block(
                "no_lan",
                _(
                    "VaultX knows no LAN network nginx can recognize here (VAULTX_LAN_NETWORKS). "
                    "Untick the box for your LAN, or add the networks."
                ),
            )
        elif skipped:
            plan.warn(
                "lan_skipped",
                _(
                    (
                        "nginx can't recognize these networks from VAULTX_LAN_NETWORKS here: {value}. "
                        "Whoever comes from there sees the maintenance page too."
                    ),
                    value=", ".join(skipped),
                ),
            )
    if plan.blocked:
        return plan

    block = maintenance_block(title, text, retry_after, pattern, lang)
    plan.data = {"advanced_config": _append(_strip(cfg), block)}
    plan.expect_page = pattern is None
    duration = _(RETRY_AFTER[retry_after])
    if current.active:
        plan.steps.append(
            _("NPM: update the maintenance page in Advanced (Retry-After: {duration}).", duration=duration)
        )
    else:
        plan.steps.append(
            _(
                (
                    "NPM: put a maintenance page in Advanced: every visitor gets 503 with your title and "
                    "text (Retry-After: {duration})."
                ),
                duration=duration,
            )
        )
    if pattern:
        plan.steps.append(
            _(
                "Your LAN does get through to the app (the networks from VAULTX_LAN_NETWORKS). VaultX "
                "itself is on your LAN and so can't check the page from outside: check it with your "
                "phone without wifi."
            )
        )
    plan.steps.append(_("Let's Encrypt can keep renewing the certificate (/.well-known/acme-challenge/)."))
    if host.get("enabled") is False:
        plan.warn(
            "host_disabled", _("The host is off in NPM: the maintenance page only works once you turn it on.")
        )
    return plan
