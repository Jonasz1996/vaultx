"""Sync met media: versleutelde snapshot, push naar (nep-)media, viewer en terugzetten."""

from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy import text

from app.core.db import get_engine
from app.services import media_sync
from tests.test_configs import doc as config_doc
from tests.test_configs import read as read_config
from tests.test_notes import note, read
from tests.test_vault import bearer, enroll, login_item

PASSPHRASE = "lange-wachtzin-voor-media-42"


class FakeMedia:
    """Wat het media-project bouwt (docs/media-sync.md), in het geheugen."""

    def __init__(self) -> None:
        self.snapshots: dict[str, bytes] = {}
        self.viewer: str | None = None
        self.token = "media-token-1234567890"
        self.delete_supported = True

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"detail": "token"})
        path = request.url.path.removeprefix("/api/vaultx-sync/v1")
        if request.method == "PUT" and path.startswith("/snapshots/"):
            self.snapshots[path.split("/")[-1]] = request.content
            return httpx.Response(201, json={"id": path.split("/")[-1], "size": len(request.content)})
        if request.method == "PUT" and path == "/viewer":
            self.viewer = request.content.decode()
            return httpx.Response(204)
        if request.method == "GET" and path == "/snapshots":
            listing = [{"id": k, "size": len(v)} for k, v in sorted(self.snapshots.items())]
            return httpx.Response(200, json={"snapshots": listing[::-1]})
        if request.method == "DELETE" and path.startswith("/snapshots/"):
            if not self.delete_supported:
                return httpx.Response(405, json={"detail": "method"})
            sid = path.split("/")[-1]
            if self.snapshots and sid == max(self.snapshots):
                return httpx.Response(409, json={"detail": "nooit de nieuwste"})
            self.snapshots.pop(sid, None)
            return httpx.Response(204)
        if request.method == "GET" and path.startswith("/snapshots/"):
            sid = path.split("/")[-1]
            if sid == "latest":
                sid = max(self.snapshots)
            return httpx.Response(200, content=self.snapshots[sid])
        return httpx.Response(404)


@pytest.fixture
async def media(monkeypatch, admin):
    fake = FakeMedia()
    values = {
        "media_sync_url": "https://media.example.org",
        "media_sync_token": fake.token,
        "media_sync_passphrase": PASSPHRASE,
    }
    r = await admin.request(
        "PUT", "/api/v1/integrations", json={"values": values}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    original = media_sync.client_from
    monkeypatch.setattr(
        media_sync, "client_from", lambda s, transport=None: original(s, httpx.MockTransport(fake.handler))
    )
    return fake


def test_seal_and_open_roundtrip_and_wrong_passphrase():
    payload = {
        "format": "vaultx-snapshot",
        "created_at": "2026-12-06T12:00:00+00:00",
        "instance": "https://vaultx.example.org",
        "vaultx_version": "0.7.0",
        "schema": "0043",
        "tables": {"vault_accounts": [{"x": 1}], "vault_notes": []},
    }
    blob, header = media_sync.seal(payload, PASSPHRASE)
    assert blob.startswith(b"VXSNAP1\n") and header["users"] == 1
    assert b"vaultx.example.org" in blob  # kop is leesbaar (metadata), de rest niet
    assert media_sync.open_blob(blob, PASSPHRASE)["tables"] == payload["tables"]
    with pytest.raises(media_sync.MediaSyncError):
        media_sync.open_blob(blob, "verkeerde-wachtzin-123")
    # De kop is additional data: wie hem wijzigt, breekt de snapshot.
    tampered = blob.replace(b'"users":1', b'"users":9')
    with pytest.raises(media_sync.MediaSyncError):
        media_sync.open_blob(tampered, PASSPHRASE)
    with pytest.raises(media_sync.MediaSyncError):
        media_sync.seal(payload, "kort")


async def test_push_status_and_restore_into_empty_vault(admin, make_client, media):
    c = await make_client()
    account = await enroll(c, "jonas")
    headers = await bearer(c, account)
    item = login_item(account, "Grafana", "admin", "geheim-123")
    r = await c.post("/api/ciphers", json=item, headers=headers)
    assert r.status_code == 200, r.text
    r = await c.post_json("/api/v1/me/notes", note(account, "Runbook", "# Herstel"))
    assert r.status_code == 201, r.text
    # Configs-kluis (backlog 122) gaat mee in de snapshot.
    r = await c.post_json("/api/v1/me/configs", config_doc(account, "nginx/vaultx.conf", "listen 80;"))
    assert r.status_code == 201, r.text

    r = await admin.post_json("/api/v1/media-sync/push", {})
    assert r.status_code == 200, r.text
    assert r.json()["items"] == 1 and r.json()["notes"] == 1
    assert len(media.snapshots) == 1
    blob = next(iter(media.snapshots.values()))
    assert b"geheim-123" not in blob and b"Runbook" not in blob
    assert media.viewer and "/*__ARGON2__*/" not in media.viewer and "hashwasm" in media.viewer

    r = await admin.get("/api/v1/media-sync/status")
    assert r.json()["configured"] and r.json()["last"]["outcome"] == "success"
    assert len(r.json()["snapshots"]) == 1
    assert r.json()["restorable"] is False

    # Terugzetten weigert zolang er kluizen zijn.
    r = await admin.post_json("/api/v1/media-sync/restore", {"confirm": "TERUGZETTEN"})
    assert r.status_code == 422 and "lege kluis" in r.text

    # "Nieuwe" VaultX: kluizen weg (gebruikers blijven, zoals na een eerste login via Authentik).
    async with get_engine().begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(text("TRUNCATE vault_accounts, vault_ciphers, vault_notes, vault_folders CASCADE"))
    assert (await admin.get("/api/v1/media-sync/status?remote=false")).json()["restorable"] is True
    r = await admin.post_json("/api/v1/media-sync/restore", {"confirm": "nee"})
    assert r.status_code == 422
    r = await admin.post_json("/api/v1/media-sync/restore", {"confirm": "TERUGZETTEN"})
    assert r.status_code == 200, r.text
    assert r.json()["restored"]["vault_ciphers"] == 1

    # Dezelfde master password opent alles weer, ook in de Bitwarden-API.
    app = await make_client()
    headers = await bearer(app, account, "na-herstel")
    sync = (await app.get("/api/sync", headers=headers)).json()
    assert [account.dec(x["name"]) for x in sync["ciphers"]] == ["Grafana"]
    notes = (await c.get("/api/v1/me/notes")).json()
    assert [read(account, n)["title"] for n in notes] == ["Runbook"]
    configs = (await c.get("/api/v1/me/configs")).json()
    assert [read_config(account, f)["path"] for f in configs] == ["nginx/vaultx.conf"]


async def test_not_configured_and_admin_only(admin, make_client):
    r = await admin.post_json("/api/v1/media-sync/push", {})
    assert r.status_code == 422 and "niet ingesteld" in r.text
    c = await make_client()
    await c.login("bob")
    assert (await c.post_json("/api/v1/media-sync/push", {})).status_code == 403


def test_viewer_is_self_contained():
    html = media_sync.viewer_html()
    assert "<script>/*__ARGON2__*/</script>" not in html
    assert "vaultx-snapshot-url" in html
    assert json.dumps("VXSNAP1")[1:-1] in html
    # Backlog 96: dezelfde Markdown als Notities zit erin, zonder dat een "</script" het blok afsluit.
    assert "/*__MARKDOWN__*/" not in html and "var VaultXMarkdown=" in html
    scripts = html.split("<script>")
    assert all(part.count("</script") <= 1 for part in scripts)


async def test_failed_scheduled_push_warns_everywhere(admin, media, monkeypatch):
    """Item 60: een mislukte geplande push geeft een ntfy-melding, een waarschuwing op het
    dashboard, "let op" in doctor en een metric; daarna herstelt alles na een gelukte push."""
    from app.core.config import get_settings
    from app.core.db import get_sessionmaker
    from app.services import doctor, ntfy
    from app.services.metrics import render

    sent: list[tuple[str, str]] = []

    async def fake_problem(settings, key, title, message, **kw):
        assert key == ntfy.MEDIA_KEY and kw["priority"] == ntfy.DEGRADED
        sent.append((title, message))
        return True

    monkeypatch.setattr(ntfy, "problem", fake_problem)
    good = media.handler

    def broken(request):
        if request.method == "PUT":
            return httpx.Response(507, text="schijf vol")
        return good(request)

    media.handler = broken
    settings = get_settings().model_copy(update={"media_sync_interval_hours": 24})
    with pytest.raises(media_sync.MediaSyncError):
        await media_sync.scheduled_round(settings)
    assert len(sent) == 1 and "mislukt" in sent[0][0] and "507" in sent[0][1]

    async with get_sessionmaker()() as db:
        h = await media_sync.health(db, settings)
        assert h["last_ok"] is False and h["stale"] and "507" in h["last_error"]
        found = [f for f in await doctor.run_checks(db, settings, heads=set()) if f.check == "media-sync"]
        assert found == [] or found[0].level == doctor.WARN
        assert [f.level for f in await doctor._media(db, settings)][0] == doctor.WARN
        assert "vaultx_media_sync_ok -0" not in await render(db)
        assert "vaultx_media_sync_ok 0" in await render(db)
    dash = (await admin.get("/api/v1/dashboard")).json()
    assert any(w["kind"] == "media_sync" and "507" in w["message"] for w in dash["warnings"])
    status = (await admin.get("/api/v1/media-sync/status?remote=false")).json()
    assert status["health"]["last_ok"] is False and status["snapshots"] is None

    media.handler = good
    assert (await admin.post_json("/api/v1/media-sync/push", {})).status_code == 200
    async with get_sessionmaker()() as db:
        h = await media_sync.health(db, settings)
        assert h["last_ok"] and not h["stale"] and h["age_hours"] is not None
        assert [f.level for f in await doctor._media(db, settings)][0] == doctor.OK
        assert "vaultx_media_sync_ok 1" in await render(db)
    dash = (await admin.get("/api/v1/dashboard")).json()
    assert not any(w["kind"] == "media_sync" for w in dash["warnings"])


async def test_manual_push_failure_shows_in_status(admin, media):
    """Bugfix 8/12 (media-testronde): een mislukte poging met de knop of meteen na Opslaan staat ook
    in de status (zonder herladen te moeten raden), en media onbereikbaar is een leesbare fout."""
    good = media.handler

    def denied(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            return httpx.Response(500, text="PermissionError: /data/vaultx")
        return good(request)

    media.handler = denied
    r = await admin.post_json("/api/v1/media-sync/push", {})
    assert r.status_code == 422 and "HTTP 500" in r.text
    status = (await admin.get("/api/v1/media-sync/status?remote=false")).json()
    assert status["last"]["outcome"] == "failure" and status["last"]["details"]["manual"] is True
    assert status["health"]["last_ok"] is False and "/data/vaultx" in status["health"]["last_error"]

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    media.handler = unreachable
    r = await admin.post_json("/api/v1/media-sync/push", {})
    assert r.status_code == 422 and "Media niet bereikbaar" in r.text
    status = (await admin.get("/api/v1/media-sync/status?remote=false")).json()
    assert "Media niet bereikbaar" in status["health"]["last_error"]

    media.handler = good
    assert (await admin.post_json("/api/v1/media-sync/push", {})).status_code == 200
    status = (await admin.get("/api/v1/media-sync/status?remote=false")).json()
    assert status["last"]["outcome"] == "success" and status["health"]["last_ok"] is True


async def test_snapshot_header_before_restore(admin, make_client, media):
    """Backlog 82: de onversleutelde kop van een snapshot, om de juiste te kiezen vóór terugzetten."""
    c = await make_client()
    account = await enroll(c, "kop")
    headers = await bearer(c, account)
    r = await c.post("/api/ciphers", json=login_item(account, "Grafana", "admin", "x"), headers=headers)
    assert r.status_code == 200, r.text
    assert (await admin.post_json("/api/v1/media-sync/push", {})).status_code == 200
    sid = next(iter(media.snapshots))

    r = await admin.get(f"/api/v1/media-sync/snapshots/{sid}/header")
    assert r.status_code == 200, r.text
    h = r.json()
    assert h["items"] == 1 and h["users"] >= 1 and h["notes"] == 0
    assert h["schema_ok"] is True and h["schema"] == h["current_schema"]
    assert h["created_at"] and h["size"] == len(media.snapshots[sid])
    assert "kdf" not in h and "cipher" not in h

    # Ander schema: schema_ok onwaar (terugzetten zou geweigerd worden).
    blob = media.snapshots[sid]
    head_end = blob.index(b"\n", len(media_sync.MAGIC))
    head = json.loads(blob[len(media_sync.MAGIC) : head_end])
    head["schema"] = "0001"
    media.snapshots["oud"] = media_sync.MAGIC + json.dumps(head).encode() + blob[head_end:]
    r = await admin.get("/api/v1/media-sync/snapshots/oud/header")
    assert r.status_code == 200 and r.json()["schema_ok"] is False

    # Geen snapshot, rare id, geen beheerder.
    media.snapshots["rommel"] = b"geen snapshot"
    assert (await admin.get("/api/v1/media-sync/snapshots/rommel/header")).status_code == 422
    assert (await admin.get("/api/v1/media-sync/snapshots/a%2Fb/header")).status_code in (404, 422)
    assert (await c.get(f"/api/v1/media-sync/snapshots/{sid}/header")).status_code == 403


async def test_media_verify_opens_snapshot_and_reports_everywhere(admin, make_client, media, monkeypatch):
    """Backlog 83: media-verify haalt de snapshot, opent hem en vergelijkt; doctor en metrics tonen het."""
    from app.core.config import get_settings
    from app.core.db import get_sessionmaker
    from app.services import doctor
    from app.services.principal import Actor

    c = await make_client()
    account = await enroll(c, "verify")
    headers = await bearer(c, account)
    r = await c.post("/api/ciphers", json=login_item(account, "Grafana", "admin", "x"), headers=headers)
    assert r.status_code == 200, r.text
    assert (await admin.post_json("/api/v1/media-sync/push", {})).status_code == 200

    settings = get_settings()
    async with get_sessionmaker()() as db:
        from app.services import integrations

        await integrations.load(db, settings)
        findings = await media_sync.verify(db, settings, Actor.system("test"))
    levels = {f.level for f in findings}
    assert doctor.FAIL not in levels, [f.message for f in findings]
    assert any("Geopend met de wachtzin" in f.message for f in findings)
    assert any("items 1 (live 1)" in f.message for f in findings)

    async with get_sessionmaker()() as db:
        h = await media_sync.health(db, settings)
        assert h["last_verify_ok"] is True and h["last_verify_at"] is not None
        found = await doctor._media(db, settings)
    assert any(f.level == doctor.OK and "gecontroleerd" in f.message for f in found)
    # Backlog 107: een controle ouder dan 2 dagen (timer stilgevallen) is "let op".
    monkeypatch.setattr(doctor, "VERIFY_MAX_AGE_HOURS", -1)
    async with get_sessionmaker()() as db:
        found = await doctor._media(db, settings)
    assert any(f.level == doctor.WARN and "vaultx-media-verify.timer" in f.message for f in found)
    monkeypatch.setattr(doctor, "VERIFY_MAX_AGE_HOURS", 48)
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "metrics"})).json()["token"]
    m = (await admin.get("/api/v1/metrics", headers={"Authorization": f"Bearer {token}"})).text
    assert "vaultx_media_sync_verify_ok 1" in m

    # Beschadigde snapshot (kop klopt niet met de inhoud) en verkeerde wachtzin: FAIL en overal zichtbaar.
    sid = max(media.snapshots)
    blob = media.snapshots[sid]
    end = blob.index(b"\n", len(media_sync.MAGIC))
    media.snapshots["zzz-rommel"] = blob[:end] + blob[end : end + 5] + b"x" + blob[end + 6 :]
    async with get_sessionmaker()() as db:
        await integrations.load(db, settings)
        findings = await media_sync.verify(db, settings, Actor.system("test"))
        assert any(f.level == doctor.FAIL and "wachtzin" in f.message for f in findings)
        found = await doctor._media(db, settings)
    assert any(f.level == doctor.WARN and "mislukt" in f.message for f in found)
    m = (await admin.get("/api/v1/metrics", headers={"Authorization": f"Bearer {token}"})).text
    assert "vaultx_media_sync_verify_ok 0" in m


async def test_verify_button_checks_latest_snapshot(admin, make_client, media):
    """Backlog 125: *Nu controleren* in Integraties doet wat media-verify doet; de status toont het."""
    c = await make_client()
    status = (await admin.get("/api/v1/media-sync/status")).json()
    assert status["health"]["last_verify_at"] is None
    # Nog niets op media: een leesbare fout in de controle zelf, geen 500.
    r = await admin.post_json("/api/v1/media-sync/verify", {})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "fail"
    assert (await admin.get("/api/v1/media-sync/status")).json()["health"]["last_verify_level"] == "fail"

    account = await enroll(c, "knop")
    headers = await bearer(c, account)
    r = await c.post("/api/ciphers", json=login_item(account, "Grafana", "admin", "x"), headers=headers)
    assert r.status_code == 200, r.text
    assert (await admin.post_json("/api/v1/media-sync/push", {})).status_code == 200
    r = await admin.post_json("/api/v1/media-sync/verify", {})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["status"] in ("ok", "warn"), report
    messages = [f["message"] for f in report["findings"]]
    assert any("Geopend met de wachtzin" in m for m in messages), messages
    assert any("items 1 (live 1)" in m for m in messages), messages
    health = (await admin.get("/api/v1/media-sync/status")).json()["health"]
    assert health["last_verify_level"] in ("ok", "warn") and health["last_verify_at"], health

    # Enkel een instantiebeheerder; niet ingesteld = 422.
    r = await c.post("/api/v1/media-sync/verify", json={}, headers=c.mutating_headers())
    assert r.status_code == 403
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {}, "clear": ["media_sync_url", "media_sync_token", "media_sync_passphrase"]},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    assert (await admin.post_json("/api/v1/media-sync/verify", {})).status_code == 422


async def test_snapshot_size_is_watched_and_5000_items_stay_fast(admin, make_client, media, monkeypatch):
    """Backlog 92: grootte in health, metrics en doctor; 5000 items in een snapshot blijft snel."""
    import time

    from app.core.config import get_settings
    from app.core.db import get_sessionmaker
    from app.services import doctor

    c = await make_client()
    account = await enroll(c, "groot")
    headers = await bearer(c, account)
    item = login_item(account, "Grafana", "admin", "x" * 40)
    r = await c.post("/api/ciphers", json=item, headers=headers)
    assert r.status_code == 200, r.text
    # 4999 kopieën rechtstreeks in de database (zelfde versleutelde data, andere id).
    from app.models import Base

    cols = ", ".join(c.name for c in Base.metadata.tables["vault_ciphers"].columns if c.name != "id")
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                f"INSERT INTO vault_ciphers (id, {cols}) SELECT gen_random_uuid(), {cols}"  # noqa: S608
                " FROM vault_ciphers, generate_series(1, 4999)"
            )
        )
    started = time.monotonic()
    r = await admin.post_json("/api/v1/media-sync/push", {})
    took = time.monotonic() - started
    assert r.status_code == 200, r.text
    assert r.json()["items"] == 5000
    assert took < 30, f"snapshot van 5000 items duurde {took:.1f} s"
    size = r.json()["size"]

    settings = get_settings()
    async with get_sessionmaker()() as db:
        h = await media_sync.health(db, settings)
    assert h["size_bytes"] == size and h["too_big"] is False
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "m"})).json()["token"]
    m = (await admin.get("/api/v1/metrics", headers={"Authorization": f"Bearer {token}"})).text
    assert f"vaultx_media_sync_last_size_bytes {size}" in m

    # Kleine grens: doctor en dashboard waarschuwen.
    monkeypatch.setattr(settings, "media_sync_warn_mb", 0.01)
    async with get_sessionmaker()() as db:
        assert (await media_sync.health(db, settings))["too_big"] is True
        found = await doctor._media(db, settings)
    assert any(f.level == doctor.WARN and "MB" in f.message for f in found)
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert any(w["kind"] == "media_sync" and "grote bijlagen" in w["message"] for w in warnings)


def test_prune_plan_keeps_last_weekly_monthly():
    """Backlog 95: de laatste N, de nieuwste per week en per maand; nooit de nieuwste."""
    from datetime import UTC, datetime, timedelta

    start = datetime(2026, 1, 1, 3, 0, tzinfo=UTC)
    ids = [(start + timedelta(hours=6 * i)).strftime("%Y%m%dT%H%M%SZ") for i in range(4 * 365)]  # 1 jaar
    gone = set(media_sync.prune_plan(ids, 14, 12, 12))
    kept = sorted(set(ids) - gone, reverse=True)
    assert ids[-1] in kept and kept[:14] == sorted(ids, reverse=True)[:14]
    weeks = {datetime.strptime(i, "%Y%m%dT%H%M%SZ").isocalendar()[:2] for i in kept}
    months = {i[:6] for i in kept}
    assert len(weeks) >= 12 and len(months) == 12
    assert len(kept) <= 14 + 12 + 12
    # Uit, rommel en een enkele snapshot: niets weg.
    assert media_sync.prune_plan(ids, 0, 12, 12) == []
    assert media_sync.prune_plan(["latest", "x"], 1, 0, 0) == []
    assert media_sync.prune_plan(ids[:1], 1, 0, 0) == []
    assert media_sync.prune_plan(ids[:3], 1, 0, 0) == [ids[1], ids[0]]


async def test_push_prunes_old_snapshots_on_media(admin, media, monkeypatch):
    from app.core.config import get_settings

    old = {f"202601{d:02d}T030000Z": b"oud" for d in range(1, 21)}
    media.snapshots.update(old)
    monkeypatch.setattr(get_settings(), "media_sync_keep_last", 3)
    monkeypatch.setattr(get_settings(), "media_sync_keep_weekly", 0)
    monkeypatch.setattr(get_settings(), "media_sync_keep_monthly", 1)
    r = await admin.post_json("/api/v1/media-sync/push", {})
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["pruned"]) == 18 and out["id"] in media.snapshots
    assert sorted(media.snapshots) == ["20260119T030000Z", "20260120T030000Z", out["id"]]

    # Media zonder DELETE: de push lukt, opruimen wordt overgeslagen en staat in de audit.
    media.delete_supported = False
    media.snapshots.update(old)
    r = await admin.post_json("/api/v1/media-sync/push", {})
    assert r.status_code == 200 and r.json()["pruned"] == []
    assert set(old) <= set(media.snapshots)  # niets verwijderd
    from sqlalchemy import select

    from app.core.db import get_sessionmaker
    from app.models import AuditLog

    async with get_sessionmaker()() as db:
        row = await db.scalar(
            select(AuditLog).where(AuditLog.action == "media_sync.push").order_by(AuditLog.occurred_at.desc())
        )
    assert row.details["prune_unsupported"] is True and row.details["pruned"] == 0


def test_retention_says_why_each_snapshot_stays():
    """Backlog 105: per snapshot waarom hij blijft; leeg = weg bij de volgende push."""
    ids = ["20260105T030000Z", "20260106T030000Z", "20260113T030000Z", "20260201T030000Z", "20260202T030000Z"]
    why = media_sync.retention([*ids, "latest"], 2, 1, 2)
    assert why["20260202T030000Z"] == ["laatste", "week", "maand"]  # nieuwste
    assert why["20260201T030000Z"] == ["laatste"]
    assert why["20260113T030000Z"] == ["maand"]  # nieuwste van januari
    assert why["20260106T030000Z"] == [] and why["20260105T030000Z"] == []
    assert why["latest"] == ["onbekend"]
    assert media_sync.prune_plan([*ids, "latest"], 2, 1, 2) == ["20260106T030000Z", "20260105T030000Z"]
    # Opruimen uit: alles blijft.
    assert all(v == ["alles"] for v in media_sync.retention(ids, 0, 1, 1).values())
    # De nieuwste blijft altijd, ook met 1 laatste en geen weken of maanden.
    assert media_sync.retention(ids, 1, 0, 0)["20260202T030000Z"] == ["laatste"]


async def test_status_shows_retention_and_last_prune(admin, media, monkeypatch):
    from app.core.config import get_settings

    media.snapshots.update({f"202601{d:02d}T030000Z": b"oud" for d in range(1, 6)})
    monkeypatch.setattr(get_settings(), "media_sync_keep_last", 2)
    monkeypatch.setattr(get_settings(), "media_sync_keep_weekly", 0)
    monkeypatch.setattr(get_settings(), "media_sync_keep_monthly", 0)
    s = (await admin.get("/api/v1/media-sync/status")).json()
    assert s["retention"] == {"keep_last": 2, "weekly": 0, "monthly": 0} and s["snapshot_count"] == 5
    assert [x["id"] for x in s["snapshots"]] == sorted(media.snapshots, reverse=True)
    assert [x["kept"] for x in s["snapshots"]] == [["laatste"], ["laatste"], [], [], []]

    r = await admin.post_json("/api/v1/media-sync/push", {})
    assert r.status_code == 200, r.text
    s = (await admin.get("/api/v1/media-sync/status")).json()
    assert s["last"]["details"]["pruned"] == 4
    assert s["last"]["details"]["pruned_ids"] == [f"202601{d:02d}T030000Z" for d in (4, 3, 2, 1)]
    assert s["snapshot_count"] == 2 and all(x["kept"] == ["laatste"] for x in s["snapshots"])
    # Zonder media te vragen: geen lijst, wel het beleid.
    s = (await admin.get("/api/v1/media-sync/status?remote=false")).json()
    assert s["snapshots"] is None and s["snapshot_count"] is None and s["retention"]["keep_last"] == 2
