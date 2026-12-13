"""Backlog 279: achtergrondtaken per node (melden, Systeemstatus, doctor `achtergrondtaken`)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import BackgroundRun
from app.services import doctor, job_runs, nodes


async def _rows() -> list[BackgroundRun]:
    async with get_sessionmaker()() as db:
        return list(await db.scalars(select(BackgroundRun).order_by(BackgroundRun.job, BackgroundRun.node)))


async def _record(job: str, node: str, *, ago: timedelta, error: str | None = None) -> None:
    now = datetime.now(UTC) - ago
    async with get_sessionmaker()() as db:
        await job_runs.record(
            db,
            job=job,
            node=node,
            started_at=now - timedelta(seconds=2),
            duration_ms=2000,
            error=error,
            now=now,
        )
        await db.commit()


async def _beat(name: str, *, up: timedelta) -> None:
    now = datetime.now(UTC)
    async with get_sessionmaker()() as db:
        await nodes.beat(db, name=name, sha="a" * 40, started_at=now - up, now=now, offset_ms=0)
        await db.commit()


async def _doctor() -> list[doctor.Finding]:
    async with get_sessionmaker()() as db:
        return await doctor.run_checks(db, get_settings(), only={"achtergrondtaken"})


async def test_track_records_rounds_and_only_the_kind_of_error(monkeypatch):
    monkeypatch.setattr(nodes, "node_name", lambda: "vaultx-1")
    async with job_runs.track("npm-sync"):
        await asyncio.sleep(0.01)
    [row] = await _rows()
    assert (row.job, row.node, row.ok, row.error, row.runs, row.failures) == (
        "npm-sync",
        "vaultx-1",
        True,
        None,
        1,
        0,
    )
    assert row.duration_ms >= 5 and row.last_ok_at == row.finished_at
    first_ok = row.last_ok_at

    # Een fout gaat door naar de lus van de taak; VaultX bewaart enkel de soort, nooit de tekst.
    for _ in range(2):
        with pytest.raises(TimeoutError):
            async with job_runs.track("npm-sync"):
                raise TimeoutError("https://npm.example.com token=geheim")
    [row] = await _rows()
    assert (row.ok, row.error, row.runs, row.failures) == (False, "TimeoutError", 3, 2)
    assert row.last_ok_at == first_ok
    async with job_runs.track("npm-sync"):
        pass
    [row] = await _rows()
    assert (row.ok, row.error, row.runs, row.failures) == (True, None, 4, 0)

    # Plugin uit (links-rss staat standaard uit): de ronde sloeg alles over en telt niet. Gestopt ook niet.
    async with job_runs.track("links-rss"):
        pass
    with pytest.raises(asyncio.CancelledError):
        async with job_runs.track("audit-opruimen"):
            raise asyncio.CancelledError
    assert [r.job for r in await _rows()] == ["npm-sync"]


async def test_reporting_never_breaks_a_job(monkeypatch):
    """Zonder tabel of database (bv. vóór migratie 0081) loopt de taak gewoon verder."""

    async def broken(*args, **kwargs):
        raise RuntimeError("geen tabel")

    monkeypatch.setattr(job_runs, "record", broken)
    ran = []
    async with job_runs.track("npm-sync"):
        ran.append(1)
    assert ran == [1] and await _rows() == []


def _row(node: str, *, ago: timedelta, ok: bool = True, failures: int = 0) -> BackgroundRun:
    at = datetime.now(UTC) - ago
    return BackgroundRun(
        job="x", node=node, started_at=at, finished_at=at, duration_ms=5, ok=ok, failures=failures
    )


def test_judge():
    now = datetime.now(UTC)
    day = {"a": now - timedelta(days=1), "b": now - timedelta(days=1)}
    minute = timedelta(minutes=1)
    # Uit: plugin of instelling.
    assert job_runs.judge(60, False, [], day, now) == ("off", [])
    assert job_runs.judge(None, True, [], day, now) == ("off", [])
    # Nog nooit gelopen: wachten na het starten, daarna te laat (3 rondes + 15 minuten).
    assert job_runs.judge(60, True, [], {"a": now - minute}, now) == ("waiting", [])
    assert job_runs.judge(60, True, [], {}, now) == ("waiting", [])
    assert job_runs.judge(60, True, [], {"a": now - timedelta(minutes=19)}, now) == ("late", [])
    # Op tijd, te laat, en net (her)gestart na een lange stilte.
    assert job_runs.judge(60, True, [_row("a", ago=minute)], day, now) == ("ok", [])
    assert job_runs.judge(60, True, [_row("a", ago=timedelta(hours=1))], day, now) == ("late", [])
    assert job_runs.judge(60, True, [_row("a", ago=timedelta(days=2))], {"a": now - minute}, now) == (
        "ok",
        [],
    )
    # Mislukt: pas vanaf 3 keer na elkaar.
    assert job_runs.judge(60, True, [_row("a", ago=minute, ok=False, failures=2)], day, now)[0] == "ok"
    assert job_runs.judge(60, True, [_row("a", ago=minute, ok=False, failures=3)], day, now)[0] == "failing"
    # Vast op één actieve node, terwijl een andere node de taak wel draait; een gestopte node telt niet.
    rows = [_row("a", ago=minute), _row("b", ago=timedelta(hours=1)), _row("weg", ago=timedelta(days=3))]
    assert job_runs.judge(60, True, rows, day, now) == ("ok", ["b"])
    assert job_runs.judge(3600, True, rows, day, now) == ("ok", [])


async def test_doctor_and_system_page(admin, make_client):
    found = await _doctor()
    assert [f.level for f in found] == [doctor.OK]
    assert "nog niet aan de beurt na het starten" in found[0].message
    assert "staan uit (plugin of instelling)" in found[0].message

    # De nodes draaien al een dag: wat nooit liep, is te laat.
    await _beat("vaultx-1", up=timedelta(days=1))
    await _beat("vaultx-2", up=timedelta(days=1))
    for job in job_runs.JOBS:
        await _record(job.key, "vaultx-1", ago=timedelta(seconds=30))
        await _record(job.key, "vaultx-2", ago=timedelta(seconds=30))
    found = await _doctor()
    assert [f.level for f in found] == [doctor.OK], found
    on = [j for j in job_runs.JOBS if job_runs.plugin_on(j) and j.period(get_settings()) is not None]
    assert 5 < len(on) < len(job_runs.JOBS)
    assert found[0].message == (
        f"{len(on)} taken liepen op tijd, {len(job_runs.JOBS) - len(on)} staan uit (plugin of instelling)"
    )

    # De controle van de SSO-plugins (om de 30 minuten) liep al 3 uur niet meer; de bewaking van de apps zit
    # vast op vaultx-2; de controle van de auditketen mislukt.
    async with get_sessionmaker()() as db:
        await db.execute(BackgroundRun.__table__.delete().where(BackgroundRun.job == "sso-plugins"))
        await db.commit()
    await _record("sso-plugins", "vaultx-1", ago=timedelta(hours=3))
    await _record("app-bewaking", "vaultx-2", ago=timedelta(hours=2))
    for _ in range(3):
        await _record("audit-controle", "vaultx-1", ago=timedelta(seconds=10), error="OperationalError")
    found = await _doctor()
    messages = [f.message for f in found if f.level == doctor.WARN]
    assert len(messages) == 3, messages
    assert messages[0].startswith("Bewaking van de apps loopt niet meer op vaultx-2 (wel op een andere node)")
    assert messages[1].startswith(
        "Controle van de uitgerolde SSO-plugins liep al 3 uur niet meer (verwacht om de 30 minuten; laatst op"
    )
    assert messages[2].startswith(
        "Controle van de auditketen mislukte 3 keer na elkaar op vaultx-1 (OperationalError; laatst gelukt"
    )
    assert all("journalctl -u cf-vaultx.service" in m for m in messages)
    assert doctor.exit_code(found) == 0  # nooit een fout

    r = await admin.get("/api/v1/system/jobs")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["table"] and data["stale_rounds"] == 3 and data["failures_warn"] == 3
    jobs = {j["key"]: j for j in data["jobs"]}
    assert list(jobs) == [j.key for j in job_runs.JOBS]
    # De tests zetten de NPM-sync uit (VAULTX_NPM_SYNC_INTERVAL_MINUTES=0): dan staat de taak uit.
    assert jobs["npm-sync"]["state"] == "off" and jobs["npm-sync"]["period_seconds"] is None
    assert jobs["sso-plugins"]["state"] == "late" and jobs["sso-plugins"]["period_seconds"] == 1800
    assert jobs["audit-controle"]["state"] == "failing"
    assert jobs["links-rss"]["state"] == "off" and not jobs["links-rss"]["plugin_on"]
    stuck = {r["node"]: r["stuck"] for r in jobs["app-bewaking"]["runs"]}
    assert stuck == {"vaultx-1": False, "vaultx-2": True}
    failing = jobs["audit-controle"]["runs"][0]
    assert failing["error"] == "OperationalError" and failing["failures"] == 3 and failing["active_node"]

    member = await make_client()
    await member.login("bob")
    assert (await member.get("/api/v1/system/jobs")).status_code == 403


async def test_doctor_before_migration(monkeypatch):
    async def missing(db):
        return None

    monkeypatch.setattr(job_runs, "_rows", missing)
    found = await _doctor()
    assert [(f.level, f.message) for f in found] == [
        (doctor.INFO, "Nog geen gegevens: de tabel komt met migratie 0081")
    ]


def test_every_job_has_a_name_in_each_language() -> None:
    """Systeemstatus toont de naam uit de vertaling; de naam van de server is enkel de terugval."""
    locales = Path(__file__).resolve().parents[2] / "frontend" / "src" / "i18n" / "locales"
    for code in ("nl", "en"):
        names = json.loads((locales / f"{code}.json").read_text())["system"]["jobs"]["names"]
        assert set(names) == {job.key for job in job_runs.JOBS}, code
    nl = json.loads((locales / "nl.json").read_text())["system"]["jobs"]["names"]
    assert {job.key: job.label for job in job_runs.JOBS} == nl
