"""Backlog 38: de prullenbak van de kluis automatisch legen, met een bewaarde versie per item."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import AuditLog, VaultAccount, VaultCipher, VaultCipherVersion
from app.services.principal import Actor
from app.services.vault_trash import VaultTrash, purge_round
from tests.test_vault_org_ciphers import _item, _setup


async def _age(ids: list[str], days: int) -> None:
    async with get_sessionmaker()() as db:
        for cid in ids:
            c = await db.get(VaultCipher, cid)
            c.deleted_at = datetime.now(UTC) - timedelta(days=days)
        await db.commit()


async def test_trash_purge(admin, make_client):
    org, key, cols, (olga, olga_bw), (bob, bob_acc, bob_bw) = await _setup(admin, make_client)
    ids = {}
    for name, org_id in (("oud", None), ("nieuw", None), ("levend", None), ("gedeeld-oud", org["id"])):
        body = {"cipher": _item(key, name, org_id), "collectionIds": [cols["Servers"]] if org_id else []}
        r = await bob.post("/api/ciphers/create", json=body, headers=bob_bw)
        assert r.status_code == 200, r.text
        ids[name] = r.json()["id"]
    for name in ("oud", "nieuw", "gedeeld-oud"):
        assert (await bob.put(f"/api/ciphers/{ids[name]}/delete", headers=bob_bw)).status_code == 200
    await _age([ids["oud"], ids["gedeeld-oud"]], 40)
    await _age([ids["nieuw"]], 5)

    async with get_sessionmaker()() as db:
        svc = VaultTrash(db)
        assert await svc.preview(30) == {"personal": 1, "organization": 1}
        with pytest.raises(ValueError):
            await svc.preview(0)
        before = await db.scalar(
            select(VaultAccount.revision_date).where(VaultAccount.email == "bob@example.com")
        )
        result = await svc.purge(30, Actor.system("test"))
    assert (result.personal, result.organization) == (1, 1)

    async with get_sessionmaker()() as db:
        left = set(str(x) for x in await db.scalars(select(VaultCipher.id)))
        assert ids["oud"] not in left and ids["gedeeld-oud"] not in left
        assert ids["nieuw"] in left and ids["levend"] in left
        # Niets stil kwijt: een versleutelde versie per verwijderd item, en een auditregel.
        versions = (
            await db.scalars(select(VaultCipherVersion).where(VaultCipherVersion.reason == "trash_purge"))
        ).all()
        assert {str(v.cipher_id) for v in versions} == {ids["oud"], ids["gedeeld-oud"]}
        assert all(v.data and v.deleted_at for v in versions)
        logs = (await db.scalars(select(AuditLog).where(AuditLog.action == "vault.item.purge"))).all()
        assert {r.target_id for r in logs} == {ids["oud"], ids["gedeeld-oud"]}
        after = await db.scalar(
            select(VaultAccount.revision_date).where(VaultAccount.email == "bob@example.com")
        )
        assert after > before

    # De apps zien het item niet meer; een tweede ronde vindt niets.
    sync = (await bob.get("/api/sync", headers=bob_bw)).json()
    assert ids["oud"] not in {c["id"] for c in sync["ciphers"]}
    async with get_sessionmaker()() as db:
        again = await VaultTrash(db).purge(30, Actor.system("test"))
    assert again.total == 0

    # Standaard uit: een ronde doet niets.
    assert get_settings().vault_trash_days == 0
    assert (await purge_round(get_settings())).total == 0


async def test_trash_purge_respects_limit(admin, make_client):
    org, key, cols, _, (bob, _, bob_bw) = await _setup(admin, make_client)
    ids = []
    for i in range(3):
        r = await bob.post("/api/ciphers/create", json={"cipher": _item(key, f"x{i}", None)}, headers=bob_bw)
        ids.append(r.json()["id"])
        await bob.put(f"/api/ciphers/{ids[-1]}/delete", headers=bob_bw)
    await _age(ids, 31)
    async with get_sessionmaker()() as db:
        first = await VaultTrash(db).purge(30, Actor.system("test"), limit=2)
        second = await VaultTrash(db).purge(30, Actor.system("test"), limit=2)
    assert (first.total, second.total) == (2, 1)
