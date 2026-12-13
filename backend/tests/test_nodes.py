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


# Backlog 254: de klok van elke node tegenover die van de database.


async def _clock_beat(name: str, offset_ms: int) -> None:
    now = datetime.now(UTC)
    async with get_sessionmaker()() as db:
        await nodes.beat(db, name=name, sha=A, started_at=now, now=now, offset_ms=offset_ms)
        await db.commit()


async def _klok() -> list[doctor.Finding]:
    async with get_sessionmaker()() as db:
        return await doctor.run_checks(db, get_settings(), only={"klok"})


async def test_beat_measures_the_clock_against_the_database():
    await _beat("vaultx-1", A)
    async with get_sessionmaker()() as db:
        row = await db.get(VaultxNode, "vaultx-1")
        assert row is not None and row.clock_offset_ms is not None
        # Dezelfde machine: hoogstens wat afronding en de heen-en-terugtijd.
        assert abs(row.clock_offset_ms) < 1000
        assert abs(await nodes.measure_offset(db)) < 1000
    await _clock_beat("vaultx-1", -7250)
    async with get_sessionmaker()() as db:
        assert (await db.get(VaultxNode, "vaultx-1")).clock_offset_ms == -7250
    assert nodes.format_offset(-7250) == "-7,2 s" and nodes.format_offset(30_000) == "+30,0 s"


async def test_doctor_klok_ok_warn_breaks_and_database_clock(monkeypatch):
    monkeypatch.setattr(nodes, "node_name", lambda: "vaultx-1")
    # Zonder meldingen meet deze node zelf.
    [f] = await _klok()
    assert f.level == doctor.OK and "De klok van 1 node(s) loopt gelijk met de database" in f.message

    await _clock_beat("vaultx-2", 1200)
    await _clock_beat("vaultx-3", -800)
    [f] = await _klok()
    assert f.level == doctor.OK
    assert "3 node(s)" in f.message and "grootste verschil +1,2 s op vaultx-2" in f.message

    await _clock_beat("vaultx-2", 7000)
    [f] = await _klok()
    assert f.level == doctor.WARN and doctor.exit_code([f]) == 0  # nooit een fout
    assert "De klok wijkt af van die van de database: vaultx-2 +7,0 s." in f.message
    assert "Vanaf 30 s mislukken codes van tweestapsverificatie" in f.message
    assert "Zet tijdsynchronisatie aan voor vaultx-2" in f.message and "Proxmox-host" in f.message

    await _clock_beat("vaultx-3", -45_000)
    [f] = await _klok()
    assert "vaultx-2 +7,0 s, vaultx-3 -45,0 s" in f.message
    assert "mislukken nu op die node(s)" in f.message and "vaultx-2 en vaultx-3" in f.message

    # Wijken alle nodes evenveel af, dan loopt eerder de klok van de databaseserver fout.
    async def ahead(db):
        return 8100

    monkeypatch.setattr(nodes, "measure_offset", ahead)
    await _clock_beat("vaultx-2", 8000)
    await _clock_beat("vaultx-3", 8300)
    [f] = await _klok()
    assert f.level == doctor.WARN and "klok van de databaseserver zelf" in f.message

    # Een node die zweeg, telt niet mee.
    async def even(db):
        return 0

    monkeypatch.setattr(nodes, "measure_offset", even)
    now = datetime.now(UTC) - timedelta(minutes=20)
    async with get_sessionmaker()() as db:
        await nodes.beat(db, name="vaultx-2", sha=A, started_at=now, now=now, offset_ms=60_000)
        await nodes.beat(db, name="vaultx-3", sha=A, started_at=now, now=now, offset_ms=60_000)
        await db.commit()
    [f] = await _klok()
    assert f.level == doctor.OK and "1 node(s)" in f.message


async def test_dashboard_and_nodes_page_show_a_clock_that_is_off(admin):
    await _clock_beat("vaultx-1", 300)
    await _clock_beat("vaultx-2", 300)
    data = (await admin.get("/api/v1/dashboard")).json()
    assert not [w for w in data["warnings"] if w["kind"] == "clock"]

    await _clock_beat("vaultx-2", -31_000)
    [w] = [w for w in (await admin.get("/api/v1/dashboard")).json()["warnings"] if w["kind"] == "clock"]
    assert w["message"].startswith("De klok van vaultx-2 -31,0 s wijkt af van die van de database.")
    assert w["link"] == "/systeem" and w["ref"] == "klok"
    # Infra: meldt ClusterForge, niet VaultX via ntfy.
    assert ntfy.is_infra("clock")

    out = (await admin.get("/api/v1/system/nodes")).json()
    assert out["clock_warn_ms"] == nodes.CLOCK_WARN_MS
    assert {n["name"]: n["clock_offset_ms"] for n in out["nodes"]} == {"vaultx-1": 300, "vaultx-2": -31_000}
