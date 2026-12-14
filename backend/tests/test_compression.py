"""Backlog 26: gzip op sync en itemlijsten voor de Bitwarden-clients, niet op andere paden."""

from __future__ import annotations

from tests.test_vault_orgs import _person

ENC = "2.aGVsbG8gd29ybGQgaGVsbG8gd29ybGQ=|d29ybGQgd29ybGQgd29ybGQ=|bWFjbWFjbWFjbWFjbWFjbWFj"


async def test_sync_is_gzipped(make_client):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    for _ in range(20):
        r = await jonas.post(
            "/api/ciphers", json={"type": 1, "name": ENC, "login": {"password": ENC}}, headers=bw
        )
        assert r.status_code == 200
    r = await jonas.get("/api/sync", headers={**bw, "Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    assert len(r.json()["ciphers"]) == 20
    assert int(r.headers["content-length"]) < len(r.content) / 2

    # Zonder Accept-Encoding: gewoon JSON. Andere paden: nooit gzip.
    r = await jonas.get("/api/sync", headers={**bw, "Accept-Encoding": "identity"})
    assert "content-encoding" not in r.headers
    r = await jonas.get("/api/v1/me", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in r.headers


async def test_notes_list_is_gzipped(make_client):
    """Backlog 218: de lijst van notities (VaultX Sync haalt ze elke 5 minuten op)."""
    jonas, _, _, _ = await _person(make_client, "jonas", [])
    for _ in range(20):
        assert (await jonas.post_json("/api/v1/me/notes", {"content": ENC})).status_code == 201
    r = await jonas.get("/api/v1/me/notes", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    assert len(r.json()) == 20 and int(r.headers["content-length"]) < len(r.content) / 2


async def test_answers_with_secrets_are_never_compressed():
    """BREACH (pentest 14/12): een antwoord met een geheim (tokens, codes, API-sleutels) comprimeert
    VaultX nooit, en met ``no-transform`` doet een proxy ervoor (bv. Cloudflare) het ook niet. Enkel de
    end-to-end versleutelde lijsten (sync, items, notities) comprimeert VaultX zelf: daar kan een
    aanvaller met BREACH hoogstens versleutelde tekst raden."""
    import httpx
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    from app.core.compression import VaultGZipMiddleware
    from app.core.headers import SecurityHeadersMiddleware

    async def big(_request):
        return JSONResponse({"access_token": "x" * 4000, "refresh_token": "y" * 4000})

    paths = ["/identity/connect/token", "/api/v1/me/api-keys", "/auth/password", "/api/accounts/profile"]
    app = Starlette(routes=[Route(p, big, methods=["GET"]) for p in [*paths, "/api/sync"]])
    app.add_middleware(VaultGZipMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        for path in paths:
            r = await c.get(path, headers={"Accept-Encoding": "gzip"})
            assert "content-encoding" not in r.headers, path
            assert "no-transform" in r.headers["cache-control"], path
        r = await c.get("/api/sync", headers={"Accept-Encoding": "gzip"})
        assert r.headers["content-encoding"] == "gzip"
