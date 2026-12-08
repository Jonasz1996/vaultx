"""Backlog 141: draaien alle nodes dezelfde commit? (heartbeat, doctor `nodes`, dashboard)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import VaultxNode
from app.services import doctor, nodes, ntfy

A = "a" * 40
B = "b" * 40


async def _beat(name: str, sha: str | None, *, ago: timedelta = timedelta(0)) -> None:
    now = datetime.now(UTC) - ago
    async with get_sessionmaker()() as db:
        await nodes.beat(db, name=name, sha=sha, started_at=now - timedelta(hours=1), now=now)
        await db.commit()


async def _doctor() -> list[doctor.Finding]:
    async with get_sessionmaker()() as db:
        return await doctor.run_checks(db, get_settings(), only={"nodes"})


async def test_beat_inserts_updates_and_forgets():
    await _beat("vaultx-1", A)
    await _beat("vaultx-1", B)
    await _beat("weg", A, ago=nodes.FORGET + timedelta(minutes=1))
    # Eén rij per node (bijgewerkt); een node die al een week zweeg, is vergeten zodra een andere
    # node zich meldt.
    await _beat("vaultx-2", B)
    async with get_sessionmaker()() as db:
        rows = (await db.scalars(select(VaultxNode).order_by(VaultxNode.name))).all()
        assert [(r.name, r.commit_sha) for r in rows] == [("vaultx-1", B), ("vaultx-2", B)]
        st = await nodes.state(db)
    assert not st.mixed and st.describe() == "vaultx-1 en vaultx-2: bbbbbbb"


async def test_doctor_ok_mixed_stale_and_not_restarted(monkeypatch):
    found = await _doctor()
    assert [(f.check, f.level) for f in found] == [("nodes", doctor.INFO)]
    assert "Nog geen enkele node" in found[0].message

    monkeypatch.setattr(nodes, "node_name", lambda: "vaultx-1")
    monkeypatch.setattr("app.core.build.commit", lambda: A)
    await _beat("vaultx-1", A)
    await _beat("vaultx-2", A)
    found = await _doctor()
    assert [f.level for f in found] == [doctor.OK]
    assert "2 node(s) actief, allemaal commit aaaaaaa: vaultx-1, vaultx-2" in found[0].message
    assert doctor.exit_code(found) == 0

    # Rollende update: vaultx-2 draait al de nieuwe commit, vaultx-1 nog niet.
    await _beat("vaultx-2", B)
    found = await _doctor()
    assert [f.level for f in found] == [doctor.WARN]
    assert "vaultx-1: aaaaaaa; vaultx-2: bbbbbbb" in found[0].message
    assert doctor.exit_code(found) == 0  # nooit een fout: de nodes werken nog

    # De code op schijf is al bijgewerkt, maar de service op deze node herstartte niet.
    monkeypatch.setattr("app.core.build.commit", lambda: B)
    found = await _doctor()
    assert [f.level for f in found] == [doctor.WARN, doctor.WARN]
    assert "deze node (vaultx-1) draait nog commit aaaaaaa, maar de code hier is bbbbbbb" in found[1].message

    # Een node die al 20 minuten zweeg, telt niet meer mee maar staat er als info.
    await _beat("vaultx-1", B)
    await _beat("vaultx-3", A, ago=timedelta(minutes=20))
    found = await _doctor()
    assert [f.level for f in found] == [doctor.OK, doctor.INFO]
    assert "vaultx-3" in found[1].message and "commit aaaaaaa" in found[1].message


async def test_dashboard_warns_admins_when_nodes_differ(admin, make_client):
    await _beat("vaultx-1", A)
    await _beat("vaultx-2", A)
    data = (await admin.get("/api/v1/dashboard")).json()
    assert not [w for w in data["warnings"] if w["kind"] == "nodes"]

    await _beat("vaultx-2", B)
    [w] = [w for w in (await admin.get("/api/v1/dashboard")).json()["warnings"] if w["kind"] == "nodes"]
    assert "vaultx-1: aaaaaaa" in w["message"] and "vaultx-2: bbbbbbb" in w["message"]
    assert w["ref"] == "nodes"

    # Infra: dat meldt ClusterForge, niet VaultX via ntfy (tenzij VAULTX_NTFY_INFRA).
    assert ntfy.is_infra("nodes")
