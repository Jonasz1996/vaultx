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
