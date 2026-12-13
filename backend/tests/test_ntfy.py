"""Plugin ntfy (handleiding ntfy-integratie, 8/12): waarheen, prioriteiten, hoogstens 1× per uur,
Opgelost, Click-link, geen geheimen of persoonsgegevens, nooit falen, wachtrij, dashboard."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, update

from app import plugins
from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.models import ConfigExport, NtfyOutbox, NtfyState
from app.services import ntfy
from tests.test_password_login import create, pw_login
from tests.test_vault import enroll, token


async def _age(key: str, hours: float = 2) -> None:
    """De vorige melding van ``key`` laten lijken alsof ze zoveel uur oud is."""
    async with get_sessionmaker()() as db:
        await db.execute(
            update(NtfyState)
            .where(NtfyState.key == key)
            .values(last_sent_at=datetime.now(UTC) - timedelta(hours=hours))
        )
        await db.commit()


def test_target_from_settings(monkeypatch):
    s = get_settings().model_copy()
    s.ntfy_url, s.ntfy_token, s.ntfy_topic = None, None, None
    assert ntfy.target(s) is None  # leeg = melden uit
    s.ntfy_url = "http://192.168.1.109"
    assert ntfy.target(s) is None  # server zonder token: ook uit (de centrale ntfy weigert alles)
    s.ntfy_url, s.ntfy_token = None, SecretStr("tk_x")
    assert ntfy.target(s) is None  # token zonder server: uit (geen vaste server meer)
    s.ntfy_url = "http://192.168.1.109"
    t = ntfy.target(s)
    assert (t.base, t.topic, t.token) == ("http://192.168.1.109", "vaultx", "tk_x")
    s.ntfy_url = "https://ntfy.sh/mijn-geheim-topic/"  # oude stijl: volledige topic-URL
    s.ntfy_token = None
    t = ntfy.target(s)
    assert (t.base, t.topic, t.token) == ("https://ntfy.sh", "mijn-geheim-topic", "")
    s.ntfy_url, s.ntfy_topic = "https://example.org/ntfy", "vaultx-test"  # ntfy onder een pad
    assert ntfy.target(s).topic_url == "https://example.org/ntfy/vaultx-test"
    s.ntfy_topic = "vaultx/../admin"
    assert ntfy.target(s) is None
    with pytest.raises(ntfy.NtfyError, match="Ongeldige ntfy-URL"):
        ntfy.resolve_target(s, url="ftp://x", topic="vaultx")


def test_env_names_from_clusterforge(monkeypatch):
    """ClusterForge zet NTFY_URL/NTFY_TOKEN/NTFY_TOPIC; die winnen van VAULTX_NTFY_*."""
    monkeypatch.setenv("VAULTX_NTFY_URL", "http://192.168.1.172:8093/jonas-alerts")
    monkeypatch.setenv("NTFY_URL", "http://192.168.1.109")
    monkeypatch.setenv("NTFY_TOKEN", "tk_uit_clusterforge")
    monkeypatch.setenv("NTFY_TOPIC", "vaultx")
    s = Settings()  # type: ignore[call-arg]
    assert s.ntfy_url == "http://192.168.1.109" and s.ntfy_topic == "vaultx"
    assert s.ntfy_token.get_secret_value() == "tk_uit_clusterforge"
    assert ntfy.target(s).topic_url == "http://192.168.1.109/vaultx"
    assert "tk_uit_clusterforge" not in repr(s)


def test_scrub_keeps_secrets_and_people_out():
    text = ntfy.scrub(
        "jonas@example.com: token=abc123 en Bearer eyJhbGciOi.xx faalde; sleutel "
        "tk_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA. Je VaultX-wachtwoord en je tweede stap."
    )
    assert "jonas" not in text and "abc123" not in text and "eyJ" not in text and "tk_AAAA" not in text
    assert "Je VaultX-wachtwoord en je tweede stap." in text


async def test_event_once_per_hour_with_count(ntfy_box):
    s = get_settings()
    assert await ntfy.event(s, "k1", "Titel é", "Tekst", priority=4, tags=("lock",), click="/audit")
    assert not await ntfy.event(s, "k1", "Titel é", "Tekst", priority=4)
    assert not await ntfy.event(s, "k1", "Titel é", "Tekst", priority=4)
    [msg] = ntfy_box.sent
    assert msg == {
        "topic": "vaultx",
        "title": "Titel é",
        "message": "Tekst",
        "priority": 4,
        "tags": ["lock", "melding"],
        "click": "http://testserver/audit",
        "sequence_id": "vaultx-k1",
    }
    req = ntfy_box.requests[0]
    assert str(req.url) == "https://ntfy.example.org/"
    assert req.headers["authorization"].startswith("Bearer tk_")
    await _age("k1")
    assert await ntfy.event(s, "k1", "Titel é", "Tekst", priority=4)
    assert "Sinds de vorige melding gebeurde dit nog 2×." in ntfy_box.sent[-1]["message"]
    # Een andere key is een andere melding.
    assert await ntfy.event(s, "k2", "Ander", "Tekst")
    assert len(ntfy_box.sent) == 3


async def test_minimum_priority_and_plugin_off(ntfy_box, monkeypatch, admin):
    s = get_settings()
    monkeypatch.setattr(s, "ntfy_min_priority", 4)
    assert not await ntfy.event(s, "laag", "Info", "x", priority=3)
    assert await ntfy.event(s, "hoog", "Belangrijk", "x", priority=4)
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"ntfy": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200
    assert not ntfy.wanted(s, 5)
    assert not await ntfy.event(s, "uit", "Dringend", "x", priority=5)
    assert not await ntfy.problem(s, "p", "Probleem", "x", priority=5)
    assert ntfy_box.titles() == ["Belangrijk"]


async def test_problem_once_then_resolved_once(ntfy_box):
    s = get_settings()
    assert await ntfy.problem(s, "p1", "Outpost plat", "LDAP antwoordt niet", priority=4, click="/sso")
    assert not await ntfy.problem(s, "p1", "Outpost plat", "nog steeds", priority=4)
    assert not await ntfy.problem(s, "p1", "Outpost plat", "erger, maar binnen het uur", priority=5)
    await _age("p1")
    assert await ntfy.problem(s, "p1", "Outpost plat", "erger", priority=5)
    assert await ntfy.resolved(s, "p1", "Werkt weer.")
    assert not await ntfy.resolved(s, "p1")
    first, worse, done = ntfy_box.sent
    assert (first["priority"], worse["priority"]) == (4, 5)
    pid = ntfy.problem_id("p1")
    assert first["sequence_id"] == worse["sequence_id"] == done["sequence_id"] == pid
    assert first["message"].endswith(f"Probleem-ID: {pid}") and "probleem" in first["tags"]
    assert done["title"] == "Opgelost: Outpost plat" and done["message"] == f"Werkt weer.\nProbleem-ID: {pid}"
    assert done["priority"] == 2 and done["tags"] == ["white_check_mark", "opgelost"]
    assert done["click"] == first["click"]
    # Meteen terug (flapperen): binnen het uur geen nieuwe melding, en dan ook geen tweede Opgelost.
    assert not await ntfy.problem(s, "p1", "Outpost plat", "terug", priority=4)
    assert not await ntfy.resolved(s, "p1")
    # Opgelost voor iets dat nooit gemeld werd: niets, en geen rij.
    assert not await ntfy.resolved(s, "nooit-gemeld")
    async with get_sessionmaker()() as db:
        assert await db.get(NtfyState, "nooit-gemeld") is None
    assert len(ntfy_box.sent) == 3


async def test_never_fails_and_retries_later(ntfy_box, monkeypatch):
    """Standalone: ntfy plat = geen fout, enkel een rij in de wachtrij; later alsnog weg."""
    s = get_settings()

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("geen route")

    monkeypatch.setattr(ntfy, "TRANSPORT", httpx.MockTransport(down))
    assert not await ntfy.event(s, "e1", "Nieuw toestel", "x", priority=4)
    ntfy_box.status = 500
    monkeypatch.setattr(ntfy, "TRANSPORT", httpx.MockTransport(ntfy_box.handler))
    assert not await ntfy.problem(s, "p2", "Back-up mislukt", "y")
    async with get_sessionmaker()() as db:
        rows = (await db.scalars(select(NtfyOutbox).order_by(NtfyOutbox.id))).all()
        assert [r.payload["title"] for r in rows] == ["Nieuw toestel", "Back-up mislukt"]
        assert "ConnectError" in rows[0].last_error and "500" in rows[1].last_error
        assert all("tk_" not in (r.last_error or "") for r in rows)
        await db.execute(
            update(NtfyOutbox).values(
                next_attempt_at=datetime.now(UTC), created_at=datetime.now(UTC) - timedelta(minutes=10)
            )
        )
        await db.commit()
    assert (await ntfy.outbox_status())["waiting"] == 2
    # Nog steeds plat: de ronde stopt na de eerste, die schuift op.
    assert await ntfy.flush_outbox(s) == 0
    async with get_sessionmaker()() as db:
        first = (await db.scalars(select(NtfyOutbox).order_by(NtfyOutbox.id))).first()
        assert first.attempts == 2 and first.next_attempt_at > datetime.now(UTC)
        await db.execute(update(NtfyOutbox).values(next_attempt_at=datetime.now(UTC)))
        await db.commit()
    ntfy_box.status = 200
    assert await ntfy.flush_outbox(s) == 2
    assert ntfy_box.titles() == ["Nieuw toestel", "Back-up mislukt"]
    assert "(Vertraagd: eigenlijk van" in ntfy_box.sent[0]["message"]
    assert (await ntfy.outbox_status())["waiting"] == 0
    # Na een dag geeft VaultX het op.
    async with get_sessionmaker()() as db:
        db.add(
            NtfyOutbox(
                payload=ntfy.Message("Oud", "x").as_dict(),
                created_at=datetime.now(UTC) - timedelta(days=2),
                next_attempt_at=datetime.now(UTC),
            )
        )
        await db.commit()
    assert await ntfy.flush_outbox(s) == 0
    assert (await ntfy.outbox_status())["waiting"] == 0


async def test_five_seconds_at_most(ntfy_box, monkeypatch):
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    monkeypatch.setattr(ntfy, "TIMEOUT", 0.2)
    monkeypatch.setattr(ntfy, "TRANSPORT", httpx.MockTransport(slow))
    started = asyncio.get_running_loop().time()
    assert not await ntfy.event(get_settings(), "traag", "Traag", "x")
    assert asyncio.get_running_loop().time() - started < 2
    assert (await ntfy.outbox_status())["last_error"].endswith("(time-out na 0.2 s)")


async def test_later_runs_in_background_and_guards_floods(ntfy_box):
    s = get_settings()
    for _ in range(20):
        ntfy.later(s, "golf", "Te veel pogingen", "x", priority=4)
    await ntfy_box.drain()
    assert ntfy_box.titles() == ["Te veel pogingen"]


async def test_new_vault_device_and_lockout(make_client, admin, ntfy_box, monkeypatch):
    """Nieuw toestel en vergrendeling: wat er gebeurde, nooit wie of de naam van het toestel."""
    c = await make_client()
    account = await enroll(c, "jonas")
    r = await token(c, account.email, account.password_hash, "dev-1", deviceName="iPhone van Jonas")
    assert r.status_code == 200, r.text
    assert (await token(c, account.email, account.password_hash, "dev-1")).status_code == 200
    await ntfy_box.drain()
    [msg] = ntfy_box.sent
    assert msg["title"] == "Nieuw toestel bij een kluis" and "Linux-CLI" in msg["message"]
    assert msg["click"] == "http://testserver/vault/settings" and msg["priority"] == 3
    assert msg["sequence_id"] == "vaultx-toestel" and "melding" in msg["tags"]  # gebundeld per soort
    assert "Jonas" not in msg["message"] and "jonas" not in msg["message"]

    monkeypatch.setattr(get_settings(), "local_login_max_failed", 2)
    await create(admin)
    lan = await make_client("https://192.168.1.160")
    for _ in range(2):
        assert (await pw_login(lan, "carol", password="fout-fout-fout")).status_code == 401
    await ntfy_box.drain()
    assert ntfy_box.titles()[-1] == "Account vergrendeld"
    assert "carol" not in ntfy_box.sent[-1]["message"]


async def test_dashboard_warnings_become_problems_and_resolve(ntfy_box, admin, monkeypatch):
    """Met VAULTX_NTFY_INFRA (VaultX zonder ClusterForge) meldt de bewaking ook infra."""
    s = get_settings()
    monkeypatch.setattr(s, "ntfy_infra", True)
    async with get_sessionmaker()() as db:
        db.add(ConfigExport(trigger="nightly", status="error", errors=["NPM: 401 voor token=geheim123"]))
        await db.commit()
    assert (await ntfy.watch_round(s))["sent"] == 1
    assert (await ntfy.watch_round(s))["sent"] == 0  # blijft: geen nieuwe melding
    [msg] = ntfy_box.sent
    assert msg["title"] == "Nachtelijke config-export mislukt" and msg["priority"] == 4
    assert msg["click"] == "http://testserver/config-exports" and "geheim123" not in msg["message"]
    async with get_sessionmaker()() as db:
        later = datetime.now(UTC) + timedelta(seconds=1)
        db.add(ConfigExport(trigger="nightly", status="ok", created_at=later))
        await db.commit()
    assert (await ntfy.watch_round(s))["resolved"] == 1
    assert ntfy_box.titles()[-1] == "Opgelost: Nachtelijke config-export mislukt"

    # Plugin van de waarschuwing uit: niet melden.
    async with get_sessionmaker()() as db:
        later = datetime.now(UTC) + timedelta(seconds=2)
        db.add(ConfigExport(trigger="nightly", status="error", created_at=later))
        await db.commit()
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"config-backup": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200
    assert (await ntfy.watch_round(s)) == {"warnings": 0, "sent": 0, "resolved": 0}


async def test_doctor_reports_ntfy(ntfy_box, admin, monkeypatch):
    from app.services import doctor

    s = get_settings()
    async with get_sessionmaker()() as db:
        [ok] = await doctor._ntfy(db, s)
    assert ok.level == doctor.OK and "topic vaultx op https://ntfy.example.org (met token" in ok.message
    assert "tk_" not in ok.message
    # Een oude waarde in Integraties overschrijft wat ClusterForge zet: let op.
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"ntfy_url": "http://192.168.1.172:8093/jonas-alerts"}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200
    ntfy_box.status = 503
    async with get_sessionmaker()() as db:
        findings = await doctor._ntfy(db, s)
    levels = {f.level for f in findings}
    assert levels == {doctor.OK, doctor.WARN}
    assert any("overschrijft NTFY_URL" in f.message for f in findings)
    assert any("antwoordt 503" in f.message for f in findings)
    await admin.request(
        "PUT", "/api/v1/integrations", json={"clear": ["ntfy_url"]}, headers=admin.mutating_headers()
    )
    monkeypatch.setattr(s, "ntfy_token", None)  # server zonder token = melden uit
    async with get_sessionmaker()() as db:
        [off] = await doctor._ntfy(db, s)
    assert off.level == doctor.INFO and "Melden staat uit" in off.message
    # Plugin uit in Instellingen > Plugins: ook doctor --only ntfy op een node (eigen proces, lege
    # cache) zwijgt dan.
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"ntfy": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200
    plugins.reset_cache()
    async with get_sessionmaker()() as db:
        assert await doctor._ntfy(db, s) == []


async def test_verify_backup_and_cli_test(ntfy_box, monkeypatch):
    from app import cli
    from app.services.doctor import FAIL, OK, Finding

    # Back-ups zijn infra (ClusterForge): standaard meldt VaultX ze niet.
    assert not await cli.backup_notify([Finding("back-up", FAIL, "pg_restore: dump is beschadigd")])
    assert ntfy_box.sent == []
    monkeypatch.setattr(get_settings(), "ntfy_infra", True)  # VaultX zonder ClusterForge
    assert await cli.backup_notify([Finding("back-up", FAIL, "pg_restore: dump is beschadigd")])
    assert not await cli.backup_notify([Finding("back-up", FAIL, "nog steeds")])
    assert await cli.backup_notify([Finding("back-up", OK, "Teruggezet en gecontroleerd")])
    assert ntfy_box.titles() == ["Back-up niet terug te zetten", "Opgelost: Back-up niet terug te zetten"]
    assert "beschadigd" in ntfy_box.sent[0]["message"]
    assert await cli.ntfy_test() == 0
    assert ntfy_box.titles()[-1] == "Testmelding van VaultX"


def test_problem_id_is_stable_and_valid_sequence_id():
    import re

    ok = re.compile(r"^[-_A-Za-z0-9]{1,64}$")  # sequenceIDRegex van ntfy (= topicRegex)
    a = ntfy.problem_id("dashboard:host_drift:8f1c0e9a-0000-4000-8000-000000000000")
    assert a == ntfy.problem_id("dashboard:host_drift:8f1c0e9a-0000-4000-8000-000000000000")
    assert a.startswith("vaultx-dashboard-host_drift-") and ok.match(a)
    assert a != ntfy.problem_id("dashboard:host_drift:ander")
    long = ntfy.problem_id("x" * 300 + ":é/ü")
    assert ok.match(long) and len(long) <= 64
    assert ntfy.problem_id("login-buitenaf:1:abc", bundle=True) == "vaultx-login-buitenaf"


async def test_priority_table():
    assert (ntfy.PLAT, ntfy.DEGRADED, ntfy.WAARSCHUWING, ntfy.INFO, ntfy.GELUKT) == (5, 4, 3, 2, 1)
    assert type(get_settings()).model_fields["ntfy_min_priority"].default == 2
    assert ntfy.RESOLVED_PRIORITY == ntfy.INFO


async def test_event_repeats_bundled_under_one_id(ntfy_box):
    s = get_settings()
    assert await ntfy.event(s, "login-ip-limiet:aaa", "Geblokkeerd", "x", priority=3)
    assert await ntfy.event(s, "login-ip-limiet:bbb", "Geblokkeerd", "y", priority=3)
    assert [m["sequence_id"] for m in ntfy_box.sent] == ["vaultx-login-ip-limiet"] * 2


async def test_infra_is_clusterforge_domain(ntfy_box, admin, monkeypatch):
    """Rolverdeling 8/12: infra (back-up-job, certificaten, outpost, app down) meldt ClusterForge.
    Een probleem dat nog openstond, sluit VaultX één keer met dezelfde ID."""
    s = get_settings()
    monkeypatch.setattr(s, "ntfy_infra", True)
    async with get_sessionmaker()() as db:
        db.add(ConfigExport(trigger="nightly", status="error", errors=["NPM: 401"]))
        await db.commit()
    assert (await ntfy.watch_round(s))["sent"] == 1
    monkeypatch.setattr(s, "ntfy_infra", False)
    assert (await ntfy.watch_round(s)) == {"warnings": 0, "sent": 0, "resolved": 1}
    first, done = ntfy_box.sent
    assert done["title"] == "Opgelost: Nachtelijke config-export mislukt"
    assert "ClusterForge" in done["message"] and done["sequence_id"] == first["sequence_id"]
    assert (await ntfy.watch_round(s)) == {"warnings": 0, "sent": 0, "resolved": 0}
    assert ntfy.is_infra("host_unreachable") and ntfy.is_infra("ldap_outpost")
    assert not ntfy.is_infra("host_drift") and not ntfy.is_infra("host_unprotected")
    assert not ntfy.is_infra("media_sync") and not ntfy.is_infra("access_request")
