"""Backlog 167: doctor kijkt via de publieke URL de nginx vóór VaultX na (controle ``proxy``).

Drie lagen: :func:`check` op wat de proef zag (pure functie), de proef zelf (nagebootst antwoord),
en een echte uvicorn zoals op de nodes: ``proto`` in ``/health`` volgt X-Forwarded-Proto van de
nginx op 127.0.0.1.
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.services import proxy_check
from app.services.doctor import INFO, OK, WARN, run_checks
from app.services.proxy_check import Page, blocks_wasm, check, endpoints, parse_csp, probe
from tests.conftest import GOOD_PROXY_HEADERS

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = "https://vaultx.example.com"
NPM_CSP = "default-src 'self'; frame-ancestors 'self'"  # zoals een "security headers"-blok in NPM


def health(proto: str | None = "https", status: int = 200, **extra) -> Page:
    data = {"status": "ok", "service": "vaultx", **extra}
    if proto is not None:
        data["proto"] = proto
    return Page(status, httpx.Headers(), httpx.Response(200, json=data).content)


def root(headers: dict | list | None = None, status: int = 200) -> Page:
    return Page(status, httpx.Headers(GOOD_PROXY_HEADERS if headers is None else headers))


def levels(result) -> list[tuple[str, str]]:
    return [(level, msg) for level, msg in result.problems]


def test_good_setup_gives_one_summary():
    r = check(PUBLIC, health(), root())
    assert r.problems == [] and r.ok
    assert r.summary == f"Via {PUBLIC}: VaultX ziet https, één CSP met meldingen aan VaultX, HSTS aan"
    # Over http (LAN zonder TLS) geen HSTS-vraag.
    r = check("http://vaultx.lan/", health("http"), root())
    assert (
        r.problems == []
        and r.summary == "Via http://vaultx.lan: VaultX ziet http, één CSP met meldingen aan VaultX"
    )


def test_http_behind_https_is_a_warning_with_the_fix():
    [(level, msg)] = levels(check(PUBLIC, health("http"), root()))
    assert level == WARN and "als http, niet https" in msg
    assert "/etc/vaultx/nginx-realip.conf" in msg and "$vaultx_proto" in msg and "#84" in msg
    assert "deploy/debian/nginx-vaultx.conf" in msg and "Inloggen werkt nog" in msg
    r = check(PUBLIC, health("http"), root())
    assert not r.ok and "HSTS aan" in r.summary  # de rest klopte wel, maar geen OK-regel
    # Omgekeerd: VaultX ziet https maar de publieke URL zegt http.
    [(level, msg)] = levels(check("http://vaultx.lan", health("https"), root()))
    assert level == WARN and "VAULTX_PUBLIC_URL begint met http" in msg


def test_health_that_cannot_tell_the_scheme_is_info():
    cases = [
        (health(None), "code zonder 'proto'"),
        (
            Page(302, httpx.Headers({"location": "https://auth.example.com/flow"})),
            "stuurt door (302 naar auth.example.com)",
        ),
        (Page(502), "antwoordt 502"),
        (Page(200, httpx.Headers(), b"<html>NPM</html>"), "geen antwoord van VaultX"),
        (Page(200, httpx.Headers(), b'{"status": "ok"}'), "geen antwoord van VaultX"),
    ]
    for page, text in cases:
        r = check(PUBLIC, page, root())
        [(level, msg)] = [p for p in r.problems if "/health" in p[1] or "proto" in p[1]]
        assert level == INFO and text in msg, (text, msg)
        assert r.ok and "VaultX ziet" not in r.summary


def test_unreachable_is_one_info_line():
    r = check(PUBLIC, Page(None, detail="ConnectError"), None)
    assert levels(r) == [
        (
            INFO,
            f"Deze node bereikt {PUBLIC} niet (ConnectError); de proef via de publieke URL is overgeslagen",
        )
    ]
    assert not r.ok and r.summary == ""


def test_missing_csp_is_a_warning():
    headers = {k: v for k, v in GOOD_PROXY_HEADERS.items() if k != "content-security-policy"}
    [(level, msg)] = levels(check(PUBLIC, health(), root(headers)))
    assert level == WARN and "geen Content-Security-Policy" in msg and "proxy_hide_header" in msg


def test_second_csp_from_npm_without_wasm():
    """NPM zet er een CSP bij: twee policies (info), en zonder 'wasm-unsafe-eval' geen Argon2id (let op)."""
    headers = [*GOOD_PROXY_HEADERS.items(), ("content-security-policy", NPM_CSP)]
    found = levels(check(PUBLIC, health(), root(headers)))
    assert [level for level, _ in found] == [WARN, INFO]
    assert "Argon2id" in found[0][1] and "Er zijn 2 CSP's" in found[0][1]
    assert "2 CSP's" in found[1][1] and "de strengste wint" in found[1][1]
    # Twee policies in één header (komma), allebei met WebAssembly: enkel de info.
    one = GOOD_PROXY_HEADERS["content-security-policy"] + ", frame-ancestors 'none'"
    found = levels(check(PUBLIC, health(), root({**GOOD_PROXY_HEADERS, "content-security-policy": one})))
    assert [level for level, _ in found] == [INFO] and "2 CSP's" in found[0][1]


def test_wasm_rules():
    def blocked(csp: str) -> bool:
        [policy] = parse_csp([csp])
        return blocks_wasm(policy)

    assert blocked("default-src 'self'")
    assert not blocked("default-src 'self' 'wasm-unsafe-eval'")
    assert not blocked("default-src 'none'; script-src 'self' 'unsafe-eval'")
    assert blocked("default-src 'self' 'wasm-unsafe-eval'; script-src 'self'")  # script-src wint
    assert not blocked("img-src 'self'; frame-ancestors 'none'")  # geen script-src of default-src
    assert not blocked("SCRIPT-SRC 'self' 'WASM-UNSAFE-EVAL'")
    assert blocked("script-src 'self'; script-src 'self' 'wasm-unsafe-eval'")  # enkel de eerste telt
    assert parse_csp(["", " ; ", "a b, ,c"]) == [{"a": ["b"]}, {"c": []}]


def test_reporting():
    no_report = "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'"
    [(level, msg)] = levels(
        check(PUBLIC, health(), root({**GOOD_PROXY_HEADERS, "content-security-policy": no_report}))
    )
    assert level == INFO and "#119" in msg and proxy_check.REPORT in msg and proxy_check.ENDPOINTS in msg
    # report-to zonder Reporting-Endpoints: Chromium meldt niets.
    headers = {k: v for k, v in GOOD_PROXY_HEADERS.items() if k != "reporting-endpoints"}
    [(level, msg)] = levels(check(PUBLIC, health(), root(headers)))
    assert level == INFO and "report-to csp" in msg and "Chrome en Edge" in msg
    # Een andere groep in Reporting-Endpoints telt niet; enkel report-uri volstaat.
    [(level, msg)] = levels(
        check(PUBLIC, health(), root({**GOOD_PROXY_HEADERS, "reporting-endpoints": 'x="/r"'}))
    )
    assert "report-to csp" in msg
    only_uri = no_report + "; report-uri /api/v1/csp-report"
    r = check(PUBLIC, health(), root({**GOOD_PROXY_HEADERS, "content-security-policy": only_uri}))
    assert r.problems == [] and "één CSP met meldingen aan VaultX" in r.summary
    assert endpoints(['csp="/api/v1/csp-report", other="https://r.example/x"']) == {
        "csp": "/api/v1/csp-report",
        "other": "https://r.example/x",
    }


def test_hsts_and_root_answers():
    headers = {k: v for k, v in GOOD_PROXY_HEADERS.items() if k != "strict-transport-security"}
    [(level, msg)] = levels(check(PUBLIC, health(), root(headers)))
    assert level == INFO and "HSTS Enabled" in msg
    for page, text in [
        (
            Page(302, httpx.Headers({"location": "/outpost.goauthentik.io/start"})),
            "stuurt door (302 naar /outpost.goauthentik.io/start)",
        ),
        (Page(503), "antwoordt 503"),
        (Page(None, detail="ReadTimeout"), "niet bereikt (ReadTimeout)"),
    ]:
        r = check(PUBLIC, health(), page)
        [(level, msg)] = levels(r)
        assert level == INFO and text in msg, msg
        assert r.ok and r.summary == f"Via {PUBLIC}: VaultX ziet https"


def test_the_node_nginx_configs_pass():
    """De CSP van deploy/debian en docker is wat de test-proxy nabootst, en die doorstaat de controle."""
    for conf in ("deploy/debian/nginx-vaultx.conf", "docker/nginx/default.conf.template"):
        text = (ROOT / conf).read_text()
        [csp] = re.findall(r'add_header Content-Security-Policy "([^"]+)" always;', text)
        [reporting] = re.findall(r"add_header Reporting-Endpoints '([^']+)' always;", text)
        assert csp == GOOD_PROXY_HEADERS["content-security-policy"], conf
        assert reporting == GOOD_PROXY_HEADERS["reporting-endpoints"], conf
        assert f"'{reporting}'" in proxy_check.ENDPOINTS and "report-uri /api/v1/csp-report" in csp
        assert 'map "$vaultx_via_proxy:$http_x_forwarded_proto" $vaultx_proto' in text, conf
    r = check(PUBLIC, health(), root())
    assert r.problems == []


async def test_probe_reads_health_and_root_without_secrets():
    seen: list[httpx.Request] = []

    def proxy(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "service": "vaultx", "proto": "http"})
        return httpx.Response(200, headers=GOOD_PROXY_HEADERS, text="<!doctype html>")

    proxy_check.TRANSPORT = httpx.MockTransport(proxy)
    r = await probe(PUBLIC + "/")
    assert [str(q.url) for q in seen] == [f"{PUBLIC}/health", f"{PUBLIC}/"]
    for q in seen:
        assert q.headers["user-agent"].startswith("VaultX-doctor/")
        assert "cookie" not in q.headers and "authorization" not in q.headers
    assert [level for level, _ in r.problems] == [WARN]

    # Onbereikbaar: één verzoek, één info.
    seen.clear()

    def down(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        raise httpx.ConnectError("geen route", request=request)

    proxy_check.TRANSPORT = httpx.MockTransport(down)
    r = await probe(PUBLIC)
    assert len(seen) == 1 and levels(r) == [
        (
            INFO,
            f"Deze node bereikt {PUBLIC} niet (ConnectError); de proef via de publieke URL is overgeslagen",
        )
    ]

    # Een doorsturing wordt niet gevolgd.
    proxy_check.TRANSPORT = httpx.MockTransport(
        lambda q: httpx.Response(302, headers={"location": "https://auth.example.com/x"})
    )
    r = await probe(PUBLIC)
    assert [msg for _, msg in r.problems] == [
        f"{PUBLIC}/health stuurt door (302 naar auth.example.com): schema niet nagekeken",
        f"{PUBLIC}/ stuurt door (302 naar auth.example.com): headers van de webapp niet nagekeken",
    ]


async def _proxy_findings(settings=None):
    async with get_sessionmaker()() as db:
        return await run_checks(db, settings or get_settings(), only={"proxy"})


async def test_doctor_proxy_check():
    [f] = await _proxy_findings()
    assert (f.check, f.level) == ("proxy", OK)
    assert f.message == "Via http://testserver: VaultX ziet http, één CSP met meldingen aan VaultX"

    behind = get_settings().model_copy(update={"public_url": PUBLIC})
    proxy_check.TRANSPORT = httpx.MockTransport(
        lambda q: (
            httpx.Response(200, json={"status": "ok", "service": "vaultx", "proto": "http"})
            if q.url.path == "/health"
            else httpx.Response(200, headers={"content-security-policy": NPM_CSP})
        )
    )
    found = await _proxy_findings(behind)
    assert {f.check for f in found} == {"proxy"}
    assert [f.level for f in found] == [WARN, WARN, INFO, INFO]
    assert "als http, niet https" in found[0].message and "Argon2id" in found[1].message
    assert "#119" in found[2].message and "HSTS" in found[3].message


async def test_health_reports_the_scheme_vaultx_sees(app, make_client):
    """Op de nodes neemt uvicorn X-Forwarded-Proto over van de nginx op 127.0.0.1
    (--proxy-headers --forwarded-allow-ips 127.0.0.1); dat schema staat in /health."""
    from tests.test_live_sync_check import serve

    assert (await (await make_client()).get("/health")).json()["proto"] == "http"
    async with serve(app) as port, httpx.AsyncClient(trust_env=False) as client:
        url = f"http://127.0.0.1:{port}/health"
        assert (await client.get(url, headers={"X-Forwarded-Proto": "https"})).json()["proto"] == "https"
        assert (await client.get(url)).json()["proto"] == "http"
        proxy_check.TRANSPORT = None  # echt netwerk, enkel naar 127.0.0.1
        r = await probe(f"http://127.0.0.1:{port}")
    assert r.summary.startswith(f"Via http://127.0.0.1:{port}: VaultX ziet http")
