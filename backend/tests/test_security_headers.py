"""Backlog 135: elk antwoord van de backend krijgt no-store en nosniff, tenzij de route zelf een
Cache-Control zet (zoals Vaultwarden)."""

from __future__ import annotations

import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

from app.core.headers import SecurityHeadersMiddleware


async def test_defaults_are_added_but_never_override_a_route():
    async def plain(_request):
        return JSONResponse({"ok": True})

    async def cached(_request):
        return PlainTextResponse("x", headers={"Cache-Control": "public, max-age=60"})

    async def sniff(_request):
        return PlainTextResponse("x", headers={"X-Content-Type-Options": "nosniff"})

    app = Starlette(routes=[Route("/plain", plain), Route("/cached", cached), Route("/sniff", sniff)])
    app.add_middleware(SecurityHeadersMiddleware)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/plain")
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff"
        r = await c.get("/cached")
        assert r.headers.get_list("cache-control") == ["public, max-age=60"]
        r = await c.get("/sniff")
        assert r.headers.get_list("x-content-type-options") == ["nosniff"]
        assert (await c.get("/bestaat-niet")).headers["cache-control"] == "no-store"


async def test_real_app_api_identity_and_errors_are_not_cached(make_client, admin):
    c = await make_client()
    for path in ("/health", "/api/config", "/api/v1/me"):
        r = await c.get(path)
        assert r.headers.get_list("cache-control") == ["no-store"], (path, r.status_code)
        assert r.headers["x-content-type-options"] == "nosniff", path
    r = await admin.get("/api/v1/audit")
    assert r.status_code == 200 and r.headers.get_list("cache-control") == ["no-store"]
    r = await c.post("/identity/connect/token", data={"grant_type": "password"})
    assert r.status_code >= 400 and r.headers.get_list("cache-control") == ["no-store"]
