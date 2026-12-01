"""Sync met grote gedeelde kluizen: een vast aantal queries, los van het aantal items en collecties,
en een lid krijgt enkel wat het mag zien."""

from __future__ import annotations

import time

from sqlalchemy import event, insert

from app.core.db import get_engine, get_sessionmaker
from app.models import VaultCipher, VaultCipherCollection, VaultCollection
from tests.test_vault_org_ciphers import _setup
from tests.test_vault_orgs import _enc

ITEMS = 2000
COLLECTIONS = 50


class _Counter:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self, *args, **kwargs) -> None:
        self.n += 1


async def _fill(org_id: str, key: bytes, servers: str) -> None:
    name = _enc(key, "x")
    async with get_sessionmaker()() as db:
        cols = [VaultCollection(organization_id=org_id, name=name) for _ in range(COLLECTIONS)]
        db.add_all(cols)
        await db.flush()
        rows = [
            {"organization_id": org_id, "type": 1, "data": {"name": name, "login": {}}} for _ in range(ITEMS)
        ]
        ids = (await db.scalars(insert(VaultCipher).returning(VaultCipher.id), rows)).all()
        # Elk item in een van de 50 collecties; elk tiende ook in Servers (team Ops van Bob).
        links = [{"cipher_id": cid, "collection_id": cols[i % COLLECTIONS].id} for i, cid in enumerate(ids)]
        links += [{"cipher_id": cid, "collection_id": servers} for cid in ids[::10]]
        await db.execute(insert(VaultCipherCollection), links)
        await db.commit()


async def _sync(client, headers) -> tuple[dict, int, float]:
    counter = _Counter()
    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", counter)
    try:
        start = time.perf_counter()
        r = await client.get("/api/sync", headers=headers)
        took = time.perf_counter() - start
    finally:
        event.remove(engine, "before_cursor_execute", counter)
    assert r.status_code == 200, r.text
    return r.json(), counter.n, took


async def test_sync_scales_with_large_shared_vault(admin, make_client):
    org, key, cols, (olga, olga_bw), (bob, _, bob_bw) = await _setup(admin, make_client)
    small_olga = (await _sync(olga, olga_bw))[1]
    small_bob = (await _sync(bob, bob_bw))[1]
    await _fill(org["id"], key, cols["Servers"])

    data, queries, took = await _sync(olga, olga_bw)
    assert len([c for c in data["ciphers"] if c["organizationId"]]) == ITEMS
    assert len(data["collections"]) == COLLECTIONS + 3
    # Hoogstens één query meer (bijlagen van gedeelde items), niet één per item of collectie.
    assert queries <= small_olga + 1, (queries, small_olga)
    assert took < 10, took

    data, queries, took = await _sync(bob, bob_bw)
    mine = [c for c in data["ciphers"] if c["organizationId"]]
    assert len(mine) == ITEMS // 10
    assert all(cols["Servers"] in c["collectionIds"] for c in mine)
    assert queries <= small_bob + 1, (queries, small_bob)
    assert took < 10, took
