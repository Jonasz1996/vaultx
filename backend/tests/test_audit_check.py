"""Backlog 198: de auditketen elke dag nakijken (app.services.audit_check, doctor ``audit``)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker
from app.models import AuditChainCheck
from app.services import audit_check
from app.services.audit import AuditService
from app.services.doctor import CHECKS, INFO, OK, WARN, _audit, run_checks
from app.services.principal import Actor


async def _write(n: int = 3) -> None:
    async with get_sessionmaker()() as db:
        audit = AuditService(db)
        for i in range(n):
            await audit.record("test.event", Actor.system("test"), details={"i": i})
        await db.commit()


async def _forge() -> int:
    """Een aanvaller met databasetoegang die de trigger omzeilt (zoals in test_audit)."""
    async with get_engine().begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        row_id = (
            await conn.execute(text("SELECT min(id) FROM audit_logs WHERE organization_id IS NULL"))
        ).scalar_one()
        await conn.execute(
            text("UPDATE audit_logs SET details = '{\"forged\": true}'::jsonb WHERE id = :id"), {"id": row_id}
        )
    return row_id


async def _doctor(now: datetime | None = None):
    async with get_sessionmaker()() as db:
        return await _audit(db, now)


async def test_nothing_to_check_without_audit_rows():
    assert await audit_check.run_check(force=True) == []
    [f] = await _doctor()
    assert (f.level, f.message) == (OK, "Nog geen auditregels")


async def test_before_the_first_check_doctor_only_informs():
    await _write()
    [f] = await _doctor()
    assert f.level == INFO and "Nog niet nagerekend" in f.message


async def test_daily_round_checks_every_chain_once_a_day():
    await _write()
    now = datetime.now(UTC)
    [r] = await audit_check.run_check(now=now)
    assert (r.chain, r.valid, r.checked) == ("instance", True, 3)
    # Binnen 24 uur doet een node (ook een andere) niets.
    assert await audit_check.run_check(now=now + timedelta(hours=23)) is None
    async with get_sessionmaker()() as db:
        row = await db.get(AuditChainCheck, "instance")
        assert row.valid and row.checked == 3 and row.checked_at == now
    [f] = await _doctor(now + timedelta(hours=1))
    assert f.level == OK and f.message == "1 keten(s) kloppen (3 regels), nagerekend 1 uur geleden"
    # Na 24 uur opnieuw, met wat er sindsdien bijkwam.
    await _write(2)
    [r] = await audit_check.run_check(now=now + timedelta(hours=25))
    assert r.checked == 5


async def test_a_round_is_skipped_while_another_node_holds_the_lock():
    await _write()
    async with get_sessionmaker()() as other:
        await other.execute(select(func.pg_advisory_xact_lock(audit_check.ROUND_LOCK)))
        assert await audit_check.run_check(force=True) is None
        await other.rollback()
    assert await audit_check.run_check(force=True) is not None


async def test_forged_row_is_found_confirmed_and_reported(ntfy_box):
    await _write()
    forged = await _forge()
    [r] = await audit_check.run_check(force=True)
    assert (r.valid, r.broken_at_id, r.reason) == (False, forged, "inhoud gewijzigd")
    [f] = await _doctor()
    assert f.level == WARN
    assert f"Keten van de instantie gebroken bij regel #{forged} (inhoud gewijzigd)" in f.message
    await audit_check.notify(get_settings(), [r])
    await ntfy_box.drain()
    [msg] = ntfy_box.sent
    assert msg["title"] == "Auditlog: keten gebroken" and msg["priority"] == 4
    assert f"regel #{forged}" in msg["message"] and msg["click"].endswith("/audit")
    # De volgende dag nog altijd gebroken: geen tweede melding binnen het uur, wel de rij.
    await audit_check.notify(get_settings(), [r])
    await ntfy_box.drain()
    assert len(ntfy_box.sent) == 1


async def test_resolved_when_the_chain_is_whole_again(ntfy_box):
    await _write()
    await _forge()
    [broken] = await audit_check.run_check(force=True)
    await audit_check.notify(get_settings(), [broken])
    healed = audit_check.ChainCheck("instance", None, True, 3)
    await audit_check.notify(get_settings(), [healed])
    await ntfy_box.drain()
    assert ntfy_box.titles()[0] == "Auditlog: keten gebroken"
    assert "klopt weer" in ntfy_box.sent[1]["message"]


async def test_valid_chain_sends_nothing(ntfy_box):
    await _write()
    results = await audit_check.run_check(force=True)
    await audit_check.notify(get_settings(), results)
    await ntfy_box.drain()
    assert ntfy_box.sent == []


async def test_doctor_warns_when_the_last_check_is_too_old():
    await _write()
    now = datetime.now(UTC)
    await audit_check.run_check(now=now)
    [f] = await _doctor(now + timedelta(hours=50))
    assert f.level == WARN and "50 uur geleden (ouder dan 48 uur)" in f.message


async def test_audit_is_a_known_doctor_check_and_never_fails():
    assert "audit" in CHECKS
    await _write()
    await _forge()
    await audit_check.run_check(force=True)
    async with get_sessionmaker()() as db:
        findings = await run_checks(db, get_settings(), only={"audit"})
    assert {f.check for f in findings} == {"audit"}
    assert [f.level for f in findings] == [WARN]


async def test_org_chain_is_named_in_doctor(admin):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    async with get_engine().begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            text("UPDATE audit_logs SET action = 'vervalst' WHERE organization_id = :o"), {"o": org["id"]}
        )
    results = await audit_check.run_check(force=True)
    assert {r.chain: r.valid for r in results} == {"instance": True, org["id"]: False}
    findings = await _doctor()
    assert [f.level for f in findings] == [WARN]
    assert "Keten van organisatie Acme gebroken" in findings[0].message
