"""doctor ``proxy`` (backlog 167): de nginx vóór VaultX nakijken via de publieke URL.

Wat anders enkel met SSH en curl te zien is (de open punten bij #84 en #119 in de mergelijst):

- **schema** (#84): ``/health`` zegt welk schema VaultX ziet (``proto``; uvicorn neemt het over uit
  ``X-Forwarded-Proto`` van de nginx op de node). Is ``VAULTX_PUBLIC_URL`` https maar ziet VaultX
  http, dan gelooft de nginx op de node NPM niet (het IP van NPM staat niet in
  ``set_real_ip_from``) of zet hij de header zelf op ``$scheme`` (zonder de map ``$vaultx_proto``
  van deploy/debian/nginx-vaultx.conf).
- **CSP** (#119): de webapp (``/``) hoort één Content-Security-Policy te krijgen, die van de nodes,
  met ``report-uri`` en ``report-to`` plus de header ``Reporting-Endpoints``: zo komt wat de browser
  blokkeert in de audit (``security.csp_violation``). Zet NPM er zelf een bij, dan past de browser
  ze allebei toe en wint de strengste. Staat één ervan geen WebAssembly toe (``script-src``, of
  anders ``default-src``, zonder ``'wasm-unsafe-eval'``), dan ontgrendelt de webkluis geen account
  met Argon2id (hash-wasm).
- **HSTS**: over https hoort de browser te onthouden dat het domein enkel https spreekt (NPM, tab
  SSL, *HSTS Enabled*).

Schrijft niets en geeft nooit een fout: VaultX zelf werkt; dit gaat over wat ervoor staat. Wat
de beveiliging of de webkluis echt raakt is *let op*, de rest *info*.
"""

from __future__ import annotations

import json
import re
import ssl
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from app import __version__
from app.core.i18n import _

TIMEOUT = 5.0
# Tests zetten hier een httpx.MockTransport (tests/conftest.py); None = echt netwerk.
TRANSPORT: httpx.AsyncBaseTransport | None = None

WARN, INFO = "warn", "info"
NODE_CONF = "deploy/debian/nginx-vaultx.conf"
REPORT = "report-uri /api/v1/csp-report; report-to csp"
ENDPOINTS = "add_header Reporting-Endpoints 'csp=\"/api/v1/csp-report\"' always;"
WASM_OK = frozenset({"'wasm-unsafe-eval'", "'unsafe-eval'"})
HEALTH_MAX = 4096
# Reporting-Endpoints is een structured-header-dictionary: naam="url", naam2="url2".
_ENDPOINT_RE = re.compile(r'([A-Za-z*][A-Za-z0-9_\-.*]*)\s*=\s*"([^"]*)"')

Policy = dict[str, list[str]]


@dataclass(slots=True)
class Page:
    """Wat de proef op één pad zag. ``status`` None: niet bereikt (``detail`` zegt waarom)."""

    status: int | None
    headers: httpx.Headers = field(default_factory=httpx.Headers)
    body: bytes = b""
    detail: str = ""


@dataclass(slots=True)
class Result:
    """Wat niet klopt (niveau, tekst) en wat wel nagekeken werd en klopt (voor de OK-regel)."""

    problems: list[tuple[str, str]] = field(default_factory=list)
    good: list[str] = field(default_factory=list)
    base: str = ""

    def add(self, level: str, message: str) -> None:
        self.problems.append((level, message))

    @property
    def ok(self) -> bool:
        return bool(self.good) and not any(level == WARN for level, _unused in self.problems)

    @property
    def summary(self) -> str:
        return f"Via {self.base}: {', '.join(self.good)}" if self.good else ""


def parse_csp(values: list[str]) -> list[Policy]:
    """Alle policies uit de CSP-headers. Eén header kan er meer bevatten, gescheiden door komma's;
    een directive die twee keer in één policy staat, telt enkel de eerste keer (zoals CSP3)."""
    policies: list[Policy] = []
    for value in values:
        for raw in value.split(","):
            policy: Policy = {}
            for part in raw.split(";"):
                tokens = part.split()
                if tokens:
                    policy.setdefault(tokens[0].lower(), tokens[1:])
            if policy:
                policies.append(policy)
    return policies


def blocks_wasm(policy: Policy) -> bool:
    """WebAssembly compileren valt onder ``script-src`` (anders ``default-src``)."""
    sources = policy.get("script-src", policy.get("default-src"))
    if sources is None:
        return False
    return not {s.lower() for s in sources} & WASM_OK


def report_groups(policies: list[Policy]) -> set[str]:
    return {p["report-to"][0].lower() for p in policies if p.get("report-to")}


def endpoints(values: list[str]) -> dict[str, str]:
    return {m.group(1).lower(): m.group(2) for v in values for m in _ENDPOINT_RE.finditer(v)}


def _where(page: Page) -> str:
    location = page.headers.get("location") or ""
    return urlsplit(location).hostname or location or "?"


def _scheme(result: Result, want: str, health: Page) -> None:
    url = f"{result.base}/health"
    if health.status is not None and 300 <= health.status < 400:
        result.add(
            INFO,
            _(
                "{url} redirects ({status} to {value}): scheme not checked",
                url=url,
                status=health.status,
                value=_where(health),
            ),
        )
        return
    if health.status != 200:
        result.add(INFO, _("{url} answers {status}: scheme not checked", url=url, status=health.status))
        return
    try:
        data = json.loads(health.body)
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("service") != "vaultx":
        result.add(INFO, _("{url} gives no answer from VaultX: scheme not checked", url=url))
        return
    seen = data.get("proto")
    if seen is None:
        result.add(
            INFO,
            _(
                (
                    "The node behind {base} still runs code without 'proto' in /health (an update in "
                    "progress?): schema not checked"
                ),
                base=result.base,
            ),
        )
        return
    if seen == want:
        result.good.append(_("VaultX sees {want}", want=want))
        return
    if want == "https":
        result.add(
            WARN,
            _(
                (
                    "VaultX sees requests through {base} as {seen}, not https: nginx on the nodes doesn't "
                    "trust X-Forwarded-Proto from NPM. Put the IP of NPM in /etc/vaultx/nginx-realip.conf "
                    "(set_real_ip_from) or, with the ClusterForge nginx template, the map $vaultx_proto "
                    "and 'proxy_set_header X-Forwarded-Proto $vaultx_proto' from {NODE_CONF} (#84). "
                    "Logging in still works (VaultX falls back to VAULTX_PUBLIC_URL), but addresses VaultX "
                    "builds itself get http."
                ),
                base=result.base,
                seen=seen,
                NODE_CONF=NODE_CONF,
            ),
        )
        return
    result.add(
        WARN,
        _(
            (
                "VaultX sees requests through {base} as {seen}, but VAULTX_PUBLIC_URL starts with {want}: "
                "set VAULTX_PUBLIC_URL to the address as the browser opens it."
            ),
            base=result.base,
            seen=seen,
            want=want,
        ),
    )


def _headers(result: Result, want: str, root: Page) -> None:
    url = f"{result.base}/"
    if root.status is None:
        result.add(
            INFO,
            _(
                "{url} not reached ({detail}): headers of the web app not checked",
                url=url,
                detail=root.detail,
            ),
        )
        return
    if 300 <= root.status < 400:
        result.add(
            INFO,
            _(
                "{url} redirects ({status} to {value}): headers of the web app not checked",
                url=url,
                status=root.status,
                value=_where(root),
            ),
        )
        return
    if root.status != 200:
        result.add(
            INFO, _("{url} answers {status}: headers of the web app not checked", url=url, status=root.status)
        )
        return
    policies = parse_csp(root.headers.get_list("content-security-policy"))
    if not policies:
        result.add(
            WARN,
            _(
                (
                    "The web app through {url} gets no Content-Security-Policy: the browser then doesn't "
                    "protect the web vault against injected scripts. nginx on the nodes sets it in "
                    "location / ({NODE_CONF}); is it missing in the ClusterForge nginx template, or does "
                    "NPM remove it (proxy_hide_header)?"
                ),
                url=url,
                NODE_CONF=NODE_CONF,
            ),
        )
    else:
        _csp(result, policies, root.headers.get_list("reporting-endpoints"))
    if want == "https":
        if "strict-transport-security" in root.headers:
            result.good.append(_("HSTS on"))
        else:
            result.add(
                INFO,
                _(
                    (
                        "No HSTS through {base}: switch on HSTS Enabled for the VaultX host in NPM (SSL "
                        "tab); then the browser only opens the domain over https."
                    ),
                    base=result.base,
                ),
            )


def _csp(result: Result, policies: list[Policy], reporting: list[str]) -> None:
    count = len(policies)
    clean = True
    if any(blocks_wasm(p) for p in policies):
        clean = False
        extra = _(" There are {count} CSPs: NPM probably adds one itself.", count=count) if count > 1 else ""
        result.add(
            WARN,
            _(
                "A Content-Security-Policy of the web app doesn't allow WebAssembly (script-src "
                "without 'wasm-unsafe-eval'): the web vault then can't unlock an account with Argon2id."
            )
            + extra,
        )
    if count > 1:
        clean = False
        result.add(
            INFO,
            _(
                (
                    "The web app gets {count} CSPs (the nodes and a proxy in front, e.g. add_header in "
                    "Advanced of NPM): the browser applies all of them and the strictest wins. Keep them "
                    "only on the nodes, then every VaultX update brings its own CSP."
                ),
                count=count,
            ),
        )
    groups = report_groups(policies)
    if not groups and not any("report-uri" in p for p in policies):
        clean = False
        result.add(
            INFO,
            _(
                (
                    "The CSP doesn't report blocked content to VaultX (no report-uri or report-to, #119): "
                    "add '{REPORT}' to the CSP and {ENDPOINTS} in location / (see {NODE_CONF})."
                ),
                REPORT=REPORT,
                ENDPOINTS=ENDPOINTS,
                NODE_CONF=NODE_CONF,
            ),
        )
    elif missing := sorted(groups - set(endpoints(reporting))):
        clean = False
        result.add(
            INFO,
            _(
                (
                    "The CSP uses report-to {value}, but the Reporting-Endpoints header doesn't name that "
                    "group: Chrome and Edge then report nothing to VaultX (#119). Add {ENDPOINTS} in "
                    "location / (see {NODE_CONF})."
                ),
                value=", ".join(missing),
                ENDPOINTS=ENDPOINTS,
                NODE_CONF=NODE_CONF,
            ),
        )
    if clean:
        result.good.append(_("one CSP with reports to VaultX"))


def check(public_url: str, health: Page, root: Page | None) -> Result:
    """Legt wat de proef zag naast VAULTX_PUBLIC_URL (pure functie, voor de tests)."""
    result = Result(base=public_url.rstrip("/"))
    if health.status is None:
        result.add(
            INFO,
            _(
                "This node doesn't reach {base} ({detail}); the test through the public URL was skipped",
                base=result.base,
                detail=health.detail,
            ),
        )
        return result
    want = (urlsplit(public_url).scheme or "https").lower()
    _scheme(result, want, health)
    if root is not None:
        _headers(result, want, root)
    return result


async def _get(client: httpx.AsyncClient, url: str, accept: str, limit: int) -> Page:
    try:
        async with client.stream("GET", url, headers={"Accept": accept}) as r:
            body = b""
            if limit:
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) >= limit:
                        break
            return Page(r.status_code, r.headers, body[:limit])
    except httpx.HTTPError as exc:
        return Page(None, detail=type(exc).__name__)
    except (OSError, ssl.SSLError) as exc:  # pragma: no cover - httpx verpakt dit normaal
        return Page(None, detail=type(exc).__name__)


async def probe(public_url: str) -> Result:
    """``/health`` en ``/`` via de publieke URL, zoals een browser. Stuurt geen cookies, tokens of
    geheimen mee en volgt geen doorsturingen. Is ``/health`` onbereikbaar, dan ook geen ``/``."""
    base = public_url.rstrip("/")
    async with httpx.AsyncClient(
        timeout=TIMEOUT,
        transport=TRANSPORT,
        trust_env=False,  # rechtstreeks, zoals een browser op het LAN: geen HTTP(S)_PROXY van de service
        verify=ssl.create_default_context(),  # ook een eigen CA uit /etc/ssl/certs
        follow_redirects=False,
        headers={"User-Agent": f"VaultX-doctor/{__version__}", "Cache-Control": "no-cache"},
    ) as client:
        health = await _get(client, f"{base}/health", "application/json", HEALTH_MAX)
        root = await _get(client, f"{base}/", "text/html", 0) if health.status is not None else None
    return check(public_url, health, root)
