"""Backlog 171: de lijsten van Links, Notities en de Configs-kluis groeien niet mee in SQL.

Zoals tests/test_sync_queries.py voor de kluis (#281): elke lijst die de webapp ophaalt, kost
evenveel SQL-opdrachten met 1 als met 15 links (met tags, collecties en archieven), notities,
bijlagen, configs of versies. Een relatie die per rij apart geladen wordt (N+1), valt hier op.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from app.core.db import get_sessionmaker
from app.models import LinkArchive
from app.services import configs as configs_service
from app.services import notes as notes_service
from tests.test_configs import BASE as CONFIGS
from tests.test_configs import doc
from tests.test_notes import enc_file, note, upload
from tests.test_sync_queries import get
from tests.test_vault import enroll

N = 15


async def counts(c, paths: list[str]) -> dict[str, int]:
    out = {}
    for path in paths:
        seen, _ = await get(c, path)
        out[path] = len(seen)
    return out


async def test_links_lists_do_not_grow(make_client):
    c = await make_client()
    await c.login("jonas")

    async def add(start: int, stop: int) -> None:
        for i in range(start, stop):
            r = await c.post_json("/api/v1/links/collections", {"name": f"Collectie {i}"})
            assert r.status_code == 201, r.text
            body = {"url": f"https://app{i}.lan/", "name": f"App {i}", "tags": [f"t{i}", "lan"]}
            r = await c.post_json("/api/v1/links", {**body, "collection_id": r.json()["id"]})
            assert r.status_code == 201, r.text
            async with get_sessionmaker()() as db:
                for kind in ("screenshot", "readable"):
                    db.add(
                        LinkArchive(
                            link_id=UUID(r.json()["id"]), kind=kind, media_type="x", size=1, data=b"x"
                        )
                    )
                await db.commit()

    paths = [
        "/api/v1/links",
        "/api/v1/links?q=app&sort=name",
        "/api/v1/links?tag=lan&pinned=false",
        "/api/v1/links/collections",
        "/api/v1/links/tags",
        "/api/v1/links/quick",
    ]
    await add(0, 1)
    one = await counts(c, paths)
    await add(1, N)
    many = await counts(c, paths)
    assert many == one
    _, page = await get(c, "/api/v1/links")
    assert page["total"] == N and all(len(i["archives"]) == 2 and len(i["tags"]) == 2 for i in page["items"])


async def test_notes_lists_do_not_grow(make_client, monkeypatch):
    monkeypatch.setattr(notes_service, "VERSION_INTERVAL", timedelta(0))
    c = await make_client()
    account = await enroll(c, "jonas")
    first = (await c.post_json("/api/v1/me/notes", note(account, "Notitie 0", "v1"))).json()
    assert (await upload(c, account, "bijlage-0.png", enc_file(account, b"0"))).status_code == 201
    versions = f"/api/v1/me/notes/{first['id']}/versions"

    async def save(revision: int) -> None:
        body = {**note(account, "Notitie 0", f"v{revision + 1}"), "base_revision": revision}
        r = await c.put(f"/api/v1/me/notes/{first['id']}", json=body, headers=c.mutating_headers())
        assert r.status_code == 200, r.text

    await save(1)  # één eerdere versie
    paths = ["/api/v1/me/notes", "/api/v1/me/notes/files", versions]
    one = await counts(c, paths)
    for i in range(1, N):
        assert (await c.post_json("/api/v1/me/notes", note(account, f"Notitie {i}", "x"))).status_code == 201
        assert (
            await upload(c, account, f"bijlage-{i}.png", enc_file(account, bytes([i])))
        ).status_code == 201
        await save(i + 1)
    many = await counts(c, paths)
    assert many == one
    assert len((await get(c, versions))[1]) == N


async def test_configs_lists_do_not_grow(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    first = (await c.post_json(CONFIGS, doc(account, "nginx/0.conf", "v1"))).json()
    versions = f"{CONFIGS}/{first['id']}/versions"

    async def save(revision: int) -> None:
        body = {
            **doc(account, "nginx/0.conf", f"v{revision + 1}", file_id=first["id"]),
            "base_revision": revision,
        }
        r = await c.put(f"{CONFIGS}/{first['id']}", json=body, headers=c.mutating_headers())
        assert r.status_code == 200, r.text

    await save(1)
    paths = [CONFIGS, f"{CONFIGS}/usage", versions]
    one = await counts(c, paths)
    for i in range(1, N):
        assert (await c.post_json(CONFIGS, doc(account, f"nginx/{i}.conf", "x"))).status_code == 201
        await save(i + 1)
    many = await counts(c, paths)
    assert many == one
    assert len((await get(c, versions))[1]) == min(N, configs_service.MAX_VERSIONS)
