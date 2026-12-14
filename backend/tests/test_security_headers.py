"""Backlog 135: elk antwoord van de backend krijgt no-store en nosniff, tenzij de route zelf een
Cache-Control zet (zoals Vaultwarden). Security-bundel 13/12: ook een Permissions-Policy, dezelfde
als in de nginx-configs; HSTS en de doorsturing naar https doet de nginx op de node."""

from __future__ import annotations

import re
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

from app.core import headers
from app.core.headers import PERMISSIONS_POLICY, SecurityHeadersMiddleware

ROOT = Path(__file__).resolve().parents[2]
DEBIAN = ROOT / "deploy/debian/nginx-vaultx.conf"
DOCKER = ROOT / "docker/nginx/default.conf.template"


async def test_defaults_are_added_but_never_override_a_route():
    async def plain(_request):
        return JSONResponse({"ok": True})

    async def cached(_request):
        return PlainTextResponse("x", headers={"Cache-Control": "public, max-age=60"})

    async def sniff(_request):
        return PlainTextResponse("x", headers={"X-Content-Type-Options": "nosniff"})

    async def own(_request):
        return PlainTextResponse("x", headers={"Cache-Control": "no-store"})

    routes = [Route("/plain", plain), Route("/cached", cached), Route("/sniff", sniff), Route("/own", own)]
    app = Starlette(routes=routes)
    app.add_middleware(SecurityHeadersMiddleware)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/plain")
        assert r.headers["cache-control"] == "no-store, no-transform"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers.get_list("permissions-policy") == [PERMISSIONS_POLICY]
        r = await c.get("/cached")
        assert r.headers.get_list("cache-control") == ["public, max-age=60"]
        r = await c.get("/sniff")
        assert r.headers.get_list("x-content-type-options") == ["nosniff"]
        assert (await c.get("/bestaat-niet")).headers["cache-control"] == "no-store, no-transform"
        # Een route met een eigen no-store (bv. een antwoord met een code): no-transform komt erbij.
        assert (await c.get("/own")).headers.get_list("cache-control") == ["no-store, no-transform"]


async def test_real_app_api_identity_and_errors_are_not_cached(make_client, admin):
    c = await make_client()
    for path in ("/health", "/api/config", "/api/v1/me"):
        r = await c.get(path)
        assert r.headers.get_list("cache-control") == ["no-store, no-transform"], (path, r.status_code)
        assert r.headers["x-content-type-options"] == "nosniff", path
    r = await admin.get("/api/v1/audit")
    assert r.status_code == 200 and r.headers.get_list("cache-control") == ["no-store, no-transform"]
    r = await c.post("/identity/connect/token", data={"grant_type": "password"})
    assert r.status_code >= 400 and r.headers.get_list("cache-control") == ["no-store, no-transform"]


def test_permissions_policy_is_the_same_everywhere():
    """De webapp (nginx op de node, het Docker-image, vite preview voor de e2e) en de API delen één
    Permissions-Policy: enkel functies die VaultX nooit gebruikt, nooit WebAuthn of het klembord."""
    for path in (DEBIAN, DOCKER):
        assert re.findall(r'add_header Permissions-Policy "([^"]+)" always;', path.read_text()) == [
            PERMISSIONS_POLICY
        ], path
    vite = (ROOT / "frontend/vite.config.ts").read_text()
    assert '"Permissions-Policy": PERMISSIONS_POLICY' in vite
    assert "".join(re.findall(r'"([^"]*)"', vite.split("const PERMISSIONS_POLICY =")[1].split(";")[0])) == (
        PERMISSIONS_POLICY
    )
    features = dict(part.split("=") for part in PERMISSIONS_POLICY.split(", "))
    assert set(features.values()) == {"()"}
    kept = {"publickey-credentials-get", "publickey-credentials-create", "clipboard-write", "fullscreen"}
    assert not kept & set(features)


def test_node_nginx_no_own_hsts_and_https_redirect_only_where_safe():
    """Geen HSTS van VaultX zelf (pentest 14/12): de proxy ervoor zet ze (NPM of ClusterForge centraal),
    anders krijgt de browser er twee. De doorsturing enkel met TLS (de snippet van tls-cert.sh), zonder
    proxy ervoor, voor GET/HEAD en nooit voor de API. Het gedrag zelf test CI met een echte nginx
    (.github/scripts/check-node-nginx.sh)."""
    text = DEBIAN.read_text()
    assert "add_header Strict-Transport-Security" not in text
    assert "vaultx_hsts" not in text
    assert "Strict-Transport-Security" not in Path(headers.__file__).read_text()
    default_tls = 'set $vaultx_tls "";'
    assert default_tls in text and text.index(default_tls) < text.index("include /etc/vaultx/tls/")
    assert "return 301 https://$host$request_uri;" in text
    [pattern] = re.findall(r'"(~\^http  [^"]+)" 1;', text)
    rx = re.compile(pattern[1:])
    for line, redirect in (
        ("http  GET /", True),
        ("http  GET /login?lokaal=1", True),
        ("http  HEAD /assets/index.js", True),
        ("http  GET /apiary", True),
        ("http  POST /auth/password", False),
        ("http  GET /api/v1/me", False),
        ("http  GET /api", False),
        ("http  GET /identity/connect/token", False),
        ("http  GET /health?x=1", False),
        ("http  GET /icons/example.com/icon.png", False),
        ("http  GET /notifications/hub", False),
        ("http https203.0.113.7 GET /", False),
        ("https  GET /", False),
    ):
        assert bool(rx.search(line)) is redirect, line
    snippet = (ROOT / "deploy/debian/tls-cert.sh").read_text()
    assert "set \\$vaultx_tls 1;" in snippet
    # Het Docker-image doet geen TLS: daar zorgt de proxy ervoor voor https en HSTS.
    assert "Strict-Transport-Security" not in DOCKER.read_text()
