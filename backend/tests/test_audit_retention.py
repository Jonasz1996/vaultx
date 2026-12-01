"""Backlog 32: auditlog exporteren als CSV en een bewaartermijn met checkpoint per keten."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text

from app.core.config import Settings
from app.core.db import get_engine, get_sessionmaker
from app.models import AuditCheckpoint, AuditLog
from app.services.audit import GENESIS_HASH, AuditService, compute_hash
from app.services.audit_retention import AuditRetention
from app.services.principal import Actor


async def _old_rows(org: uuid.UUID | None, n: int, days: int = 200, *, forge: bool = False) -> None:
    """Oude regels aan het begin van een keten (de auditservice schrijft altijd met 'nu')."""
    async with get_sessionmaker()() as db:
        prev = GENESIS_HASH
        for i in range(n):
            e = AuditLog(
                occurred_at=datetime.now(UTC) - timedelta(days=days, minutes=n - i),
                organization_id=org,
                actor_type="system",
                actor_label="oud",
                action="test.old",
                outcome="success",
                details={"i": i},
                prev_hash=prev,
            )
            e.hash = compute_hash(prev, e)
            if forge and i == 1:
                e.details = {"i": "vervalst"}
            db.add(e)
            await db.flush()
            prev = e.hash
        await db.commit()


async def _count(org: uuid.UUID | None) -> int:
    async with get_sessionmaker()() as db:
        cond = AuditLog.organization_id.is_(None) if org is None else AuditLog.organization_id == org
        return await db.scalar(select(func.count()).select_from(AuditLog).where(cond)) or 0


async def _admin(make_client):
    c = await make_client()
    await c.login("admin", groups=["vaultx-admins"])
    return c


async def test_prune_keeps_chain_verifiable(make_client):
    # Oude regels eerst: de keten moet ermee beginnen (lagere id's).
    await _old_rows(None, 5)
    org_id = uuid.uuid4()
    await _old_rows(org_id, 3)
    admin = await _admin(make_client)
    # Nieuwe activiteit sluit aan op de oude regels.
    await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})
    assert (await admin.get("/api/v1/audit/verify")).json()["valid"]
    instance_before = await _count(None)

    # Zonder de vlag weigert de database, en jonge regels nooit (ook niet met de vlag).
    async with get_engine().connect() as conn:
        with pytest.raises(Exception, match="append-only"):
            await conn.execute(text("DELETE FROM audit_logs"))
        await conn.rollback()
        await conn.execute(text("SET vaultx.audit_prune = 'on'"))
        with pytest.raises(Exception, match="append-only"):
            await conn.execute(text("DELETE FROM audit_logs WHERE occurred_at > now() - interval '1 day'"))
        await conn.rollback()

    async with get_sessionmaker()() as db:
        assert await AuditRetention(db).preview(180) == {"instance": 5, str(org_id): 3}
        results = await AuditRetention(db).prune(180, Actor.system("test"))
    assert sorted((r.chain, r.deleted) for r in results) == sorted([("instance", 5), (str(org_id), 3)])
    # Instantieketen: 5 weg, 2 regels audit.prune erbij.
    assert await _count(None) == instance_before - 5 + 2
    assert await _count(org_id) == 0

    r = (await admin.get("/api/v1/audit/verify")).json()
    assert r["valid"], r
    # Een volledig opgeruimde keten loopt verder vanaf het checkpoint.
    async with get_sessionmaker()() as db:
        await AuditService(db).record("test.new", Actor.system("test"), organization_id=org_id)
        await db.commit()
        assert (await AuditService(db).verify(org_id)).valid
        cp = await db.get(AuditCheckpoint, str(org_id))
        assert cp.pruned_count == 3
    ret = (await admin.get("/api/v1/audit/retention")).json()
    assert ret["days"] == 0 and {c["chain"] for c in ret["checkpoints"]} == {"instance", str(org_id)}
    prunes = (await admin.get("/api/v1/audit", params={"action": "audit.prune"})).json()["items"]
    assert {p["details"]["deleted"] for p in prunes} == {5, 3}

    # Tweede keer: niets meer te doen.
    async with get_sessionmaker()() as db:
        assert await AuditRetention(db).prune(180, Actor.system("test")) == []


async def test_prune_refuses_broken_chain():
    await _old_rows(None, 4, forge=True)
    before = await _count(None)
    async with get_sessionmaker()() as db:
        [result] = await AuditRetention(db).prune(180, Actor.system("test"))
    assert result.deleted == 0 and "gebroken" in result.refused
    assert await _count(None) == before + 1  # enkel de regel audit.prune (failure)
    with pytest.raises(ValueError):
        async with get_sessionmaker()() as db:
            await AuditRetention(db).prune(30, Actor.system("test"))


def test_retention_setting_floor():
    with pytest.raises(ValidationError, match="minstens 90"):
        Settings(audit_retention_days=30)
    assert Settings(audit_retention_days=365).audit_retention_days == 365


def _csv(r) -> list[dict[str, str]]:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    return list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))


async def test_csv_export(admin, make_client):
    acme = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    async with get_sessionmaker()() as db:
        await AuditService(db).record("test.inject", Actor.system('=HYPERLINK("http://x")'))
        await db.commit()
    rows = _csv(await admin.get("/api/v1/audit/export.csv"))
    actions = [r["action"] for r in rows]
    assert "organization.created" in actions and "test.inject" in actions
    inject = next(r for r in rows if r["action"] == "test.inject")
    assert inject["actor_label"].startswith("'=")
    org_rows = _csv(await admin.get("/api/v1/audit/export.csv", params={"organization_id": acme["id"]}))
    assert [r["action"] for r in org_rows] == ["organization.created"]
    # De export zelf staat in de audit.
    exports = (await admin.get("/api/v1/audit", params={"action": "audit.export"})).json()["items"]
    assert exports[0]["details"]["rows"] == 1

    u = await make_client()
    await u.login("nosy")
    assert _csv(await u.get("/api/v1/audit/export.csv")) == []
    assert (await u.get("/api/v1/audit/export.csv", params={"instance_only": True})).status_code == 403
    assert (await u.get("/api/v1/audit/retention")).status_code == 403
