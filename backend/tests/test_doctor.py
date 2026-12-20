"""`python -m app.cli doctor`: database, migraties, instellingen, Authentik en NPM in één overzicht."""

from __future__ import annotations

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.services.authentik_client import AuthentikClient
from app.services.doctor import FAIL, OK, WARN, exit_code, migration_heads, render, run_checks
from app.services.npm_client import NPMClient
from tests.conftest import AUTHENTIK_TOKEN


async def _checks(fake_npm, fake_authentik, **kw):
    def ak() -> AuthentikClient:
        return AuthentikClient("http://authentik.test", AUTHENTIK_TOKEN, transport=fake_authentik.transport)

    def npm(conn) -> NPMClient:
        return NPMClient(conn.base_url, verify_tls=conn.verify_tls, transport=fake_npm.transport)

    async with get_sessionmaker()() as db:
        found = await run_checks(db, get_settings(), authentik_factory=ak, npm_factory=npm, **kw)
    return {f.check: f for f in found}, found


async def test_doctor_all_ok_then_failures(admin, fake_npm, fake_authentik):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    assert r.status_code == 201, r.text

    by, found = await _checks(fake_npm, fake_authentik)
    assert by["database"].level == OK and by["migraties"].level == OK
    assert by["authentik"].level == OK and "outpost" in by["authentik"].message
    assert by["npm NPM"].level == OK
    assert by["instellingen"].level in (OK, WARN)  # testinstellingen (http) geven een waarschuwing
    assert exit_code(found) == 0
    assert "npm-secret" not in render(found) and AUTHENTIK_TOKEN not in render(found)

    # NPM plat en een verkeerd wachtwoord: fout per koppeling, exitcode 1.
    fake_npm.down = True
    by, found = await _checks(fake_npm, fake_authentik)
    assert by["npm NPM"].level == FAIL and exit_code(found) == 1
    fake_npm.down = False
    fake_npm.secret = "ander"
    by, _ = await _checks(fake_npm, fake_authentik)
    assert by["npm NPM"].level == FAIL

    # Schema achter op de code.
    by, found = await _checks(fake_npm, fake_authentik, heads={"9999"})
    assert by["migraties"].level == FAIL and "alembic upgrade head" in by["migraties"].message


async def test_doctor_secret_key_mismatch_and_heads(admin, fake_npm, fake_authentik):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    async with get_sessionmaker()() as db:
        await db.execute(text("UPDATE npm_connections SET secret_ciphertext = 'kapot'::bytea"))
        await db.commit()
    by, _ = await _checks(fake_npm, fake_authentik)
    assert by["npm NPM"].level == FAIL and "VAULTX_SECRET_KEY" in by["npm NPM"].message

    assert len(migration_heads()) == 1, "precies één head in de migratieketen"


async def test_health_details_endpoint(admin, make_client, fake_npm, fake_authentik):
    """Backlog 12: ClusterForge leest de controles per node als JSON, met een API-sleutel."""
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "ClusterForge"})).json()["token"]

    bot = await make_client()  # geen sessie: enkel de API-sleutel
    assert (await bot.get("/api/v1/health/details")).status_code == 401
    r = await bot.get("/api/v1/health/details", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ready"] is True and out["status"] in ("ok", "warn")
    assert out["version"] and out["node"] and out["migrations"]["expected"] == sorted(migration_heads())
    checks = {f["check"]: f["level"] for f in out["findings"]}
    assert checks["database"] == "ok" and checks["migraties"] == "ok" and checks["npm NPM"] == "ok"
    assert out["counts"]["fail"] == 0
    assert "npm-secret" not in r.text and AUTHENTIK_TOKEN not in r.text and token not in r.text
    assert r.headers["cache-control"] == "no-store, no-transform"

    # NPM plat: 503 met de fout, zodat een `curl -f` in ClusterForge stopt.
    fake_npm.down = True
    r = await bot.get("/api/v1/health/details", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 503 and r.json()["ready"] is False and r.json()["status"] == "fail"

    # Een gewone gebruiker, ook met een eigen sleutel, krijgt niets te zien.
    user = await make_client()
    await user.login("bob")
    assert (await user.get("/api/v1/health/details")).status_code == 403
    bob_key = (await user.post_json("/api/v1/me/api-keys", {"name": "x"})).json()["token"]
    r = await bot.get("/api/v1/health/details", headers={"Authorization": f"Bearer {bob_key}"})
    assert r.status_code == 403


async def test_doctor_db_ahead_is_a_warning(admin, fake_npm, fake_authentik):
    """Rollende update: de database is al nieuwer dan de code van deze node. Geen fout."""
    async with get_sessionmaker()() as db:
        (cur,) = (await db.execute(text("SELECT version_num FROM alembic_version"))).one()
        await db.execute(text("UPDATE alembic_version SET version_num = '9999_toekomst'"))
        await db.commit()
    try:
        by, found = await _checks(fake_npm, fake_authentik)
        assert by["migraties"].level == WARN and "nieuwer" in by["migraties"].message
        assert exit_code(found) == 0
    finally:
        async with get_sessionmaker()() as db:
            await db.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": cur})
            await db.commit()


def test_doctor_cli_json(monkeypatch, capsys):
    import json

    from app import cli
    from app.services import doctor as doc

    async def fake_run(db, settings, **kw):
        return [doc.Finding("database", OK, "Bereikbaar"), doc.Finding("instellingen", WARN, "http")]

    monkeypatch.setattr(doc, "run_checks", fake_run)
    assert cli.main(["doctor", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "warn" and out["ready"] is True and out["counts"]["warn"] == 1
    assert [f["check"] for f in out["findings"]] == ["database", "instellingen"]


async def test_doctor_flags_forward_auth_in_front_of_vaultx(admin, fake_npm, fake_authentik):
    """Forward-auth voor VaultX zelf breekt de extensie en het ontgrendelen ('Failed to fetch')."""
    from tests.fake_npm import proxy_host

    org = (await admin.post_json("/api/v1/organizations", {"slug": "fa", "name": "FA"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    fake_npm.hosts.append(
        proxy_host(
            50,
            ["testserver"],
            advanced_config="location / {\n  auth_request /outpost.goauthentik.io/auth/nginx;\n}\n",
        )
    )
    fake_npm.hosts.append(
        proxy_host(
            51, ["grafana.example.com"], advanced_config="auth_request /outpost.goauthentik.io/auth/nginx;"
        )
    )
    by, found = await _checks(fake_npm, fake_authentik)
    f = by["npm NPM forward-auth"]
    assert f.level == FAIL and "testserver" in f.message and "grafana" not in f.message
    assert exit_code(found) == 1


def test_protect_refuses_vaultx_itself():
    from app.services.npm_protect import make_plan, own_hosts
    from tests.fake_npm import proxy_host

    own = own_hosts(get_settings())
    assert "testserver" in own
    plan = make_plan("protect", proxy_host(7, ["testserver"]), "http://outpost:9000", own)
    assert plan.blocked and any(c.code == "vaultx_self" for c in plan.checks)
    other = make_plan("protect", proxy_host(8, ["grafana.example.com"]), "http://outpost:9000", own)
    assert not any(c.code == "vaultx_self" for c in other.checks)


async def test_doctor_lists_disabled_and_waiting_plugins(admin):
    from app.core.config import get_settings
    from app.core.db import get_sessionmaker
    from app.services import doctor

    async with get_sessionmaker()() as db:
        found = await doctor._plugins(db, get_settings())
    assert [f.level for f in found] == [doctor.OK]
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"authentik": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    async with get_sessionmaker()() as db:
        found = await doctor._plugins(db, get_settings())
    assert all(f.level == doctor.INFO for f in found)
    text = " | ".join(f.message for f in found)
    # De naam van de plugin is die uit PLUGINS (Engels); de webinterface vertaalt namen enkel op Plugins.
    assert "LDAP outpost staat aan maar werkt niet: wacht op authentik" in text
    assert "Uitgeschakeld: authentik" in text


async def test_doctor_only_runs_the_chosen_checks(admin, make_client, fake_npm, fake_authentik):
    """Backlog 100: `doctor --only media-sync` voor een timer of ClusterForge; NPM plat telt dan niet."""
    from app.services.doctor import CHECKS, parse_only

    assert parse_only(None) is None and parse_only([]) is None
    assert parse_only(["npm,authentik", " plugins "]) == {"npm", "authentik", "plugins"}
    try:
        parse_only("bestaat-niet")
    except ValueError as exc:
        assert "bestaat-niet" in str(exc) and "media-sync" in str(exc)
    else:
        raise AssertionError("onbekende controle aanvaard")
    assert "npm" in CHECKS and "media-sync" in CHECKS

    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {"name": "NPM", "base_url": "http://npm.lan:81", "identity": "a@example.com", "secret": "s"}
    await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    fake_npm.down = True

    by, found = await _checks(fake_npm, fake_authentik, only={"authentik"})
    assert set(by) == {"authentik"} and exit_code(found) == 0
    by, found = await _checks(fake_npm, fake_authentik, only={"npm", "migraties"})
    assert set(by) == {"npm NPM", "migraties"} and exit_code(found) == 1
    assert render([]) and "Geen meldingen" in render([])

    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "CF"})).json()["token"]
    bot = await make_client()
    auth = {"Authorization": f"Bearer {token}"}
    r = await bot.get("/api/v1/health/details?only=authentik,plugins", headers=auth)
    assert r.status_code == 200, r.text
    assert {f["check"] for f in r.json()["findings"]} <= {"authentik", "plugins"}
    assert (await bot.get("/api/v1/health/details?only=npm", headers=auth)).status_code == 503
    assert (await bot.get("/api/v1/health/details?only=xyz", headers=auth)).status_code == 422


def test_doctor_cli_only(monkeypatch, capsys):
    from app import cli
    from app.services import doctor as doc

    seen = {}

    async def fake_run(db, settings, **kw):
        seen.update(kw)
        return [doc.Finding("media-sync", OK, "Snapshot gecontroleerd")]

    monkeypatch.setattr(doc, "run_checks", fake_run)
    assert cli.main(["doctor", "--only", "media-sync", "--only", "plugins"]) == 0
    assert seen["only"] == {"media-sync", "plugins"} and "media-sync" in capsys.readouterr().out
    assert cli.main(["doctor", "--only", "geen"]) == 2
    assert "Onbekende controle" in capsys.readouterr().err


async def test_doctor_names_old_bitwarden_apps(make_client, monkeypatch):
    """Backlog 132: doctor zegt (info) welke Bitwarden-apps ouder zijn dan de versie die CI test,
    met de naam van het toestel; VaultX Sync, afgemelde en lang niet geziene toestellen tellen niet."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.core.config import get_settings
    from app.models import VaultDevice
    from app.services import doctor
    from app.services.vault_auth import BITWARDEN_TESTED
    from tests.test_vault import enroll

    async def found() -> list:
        async with get_sessionmaker()() as db:
            return await doctor._bitwarden(db, get_settings())

    assert await found() == []  # nog geen enkele app
    c = await make_client()
    account = await enroll(c, "doctor-bw", "doctor-bw@example.com")
    apps = (
        ("Edge thuis", "2024.6.0", "browser", "2"),
        ("Laptop", "2099.1.0", "desktop", "7"),
        ("Obsidian", None, None, "8"),  # VaultX Sync meldt zijn eigen versie bij de notitie-API
        ("Oude gsm", "2023.1.0", "mobile", "0"),
    )
    for name, version, client, dtype in apps:
        r = await c.post(
            "/identity/connect/token",
            data={
                "grant_type": "password",
                "username": account.email,
                "password": account.password_hash,
                "scope": "api offline_access",
                "client_id": client or "desktop",
                "deviceType": dtype,
                "deviceIdentifier": f"id-{name}",
                "deviceName": name,
            },
            headers={"Bitwarden-Client-Version": version, "Bitwarden-Client-Name": client} if client else {},
        )
        assert r.status_code == 200, r.text
        if client is None:
            notes = await c.get(
                "/api/v1/me/notes",
                headers={
                    "Authorization": f"Bearer {r.json()['access_token']}",
                    "X-VaultX-Sync-Version": "0.2.1",
                },
            )
            assert notes.status_code == 200, notes.text
    # De oude gsm werd al twee maanden niet meer gezien.
    async with get_sessionmaker()() as db:
        await db.execute(
            update(VaultDevice)
            .where(VaultDevice.name == "Oude gsm")
            .values(last_seen_at=datetime.now(UTC) - timedelta(days=60))
        )
        await db.commit()

    [f] = await found()
    assert f.check == "bitwarden" and f.level == doctor.INFO
    head = f"1 Bitwarden-app(s) ouder dan de geteste versie {BITWARDEN_TESTED}: Edge thuis ("
    assert f.message.startswith(head)
    assert "2024.6.0, van doctor-bw@example.com" in f.message
    assert "Laptop" not in f.message and "Obsidian" not in f.message and "Oude gsm" not in f.message

    # Afgemeld telt niet meer: dan is alles in orde.
    async with get_sessionmaker()() as db:
        await db.execute(
            update(VaultDevice).where(VaultDevice.name == "Edge thuis").values(revoked_at=datetime.now(UTC))
        )
        await db.commit()
    [f] = await found()
    assert f.level == doctor.OK and f.message.startswith("1 Bitwarden-app(s) actief")

    # Met de kluis uit zegt de controle niets.
    monkeypatch.setattr(get_settings(), "vault_enabled", False)
    assert await found() == []


async def test_doctor_database_size_names_the_biggest_tables(make_client, fake_npm, fake_authentik):
    """Backlog 245: hoe groot de database is, de grootste tabellen in gewone woorden, en bij de archieven
    van Links wat er per soort in zit. Altijd info: nooit een reden om een node te weigeren."""
    import os

    from app.models import Link, LinkArchive, User
    from app.services.doctor import INFO, _size

    assert [_size(n) for n in (0, 512, 1536, 5 * 1024**2, 3 * 1024**3, 2 * 1024**4)] == [
        "0 B",
        "512 B",
        "1,5 kB",
        "5,0 MB",
        "3,0 GB",
        "2,0 TB",
    ]
    c = await make_client()
    await c.login("jonas")
    async with get_sessionmaker()() as db:
        user = (await db.execute(text("SELECT id FROM users WHERE username = 'jonas'"))).scalar_one()
        assert await db.get(User, user)
        link = Link(user_id=user, url="https://a.example.org/groot", name="Groot")
        db.add(link)
        await db.flush()
        for kind, size in (("pdf", 3_000_000), ("page", 1_000_000)):
            data = os.urandom(size)  # niet te comprimeren, zoals een echte pdf
            db.add(
                LinkArchive(
                    link_id=link.id, kind=kind, media_type="application/pdf", data=data, size=len(data)
                )
            )
        await db.commit()

    by, found = await _checks(fake_npm, fake_authentik, only={"databasegrootte"})
    assert set(by) == {"databasegrootte"} and exit_code(found) == 0
    size = by["databasegrootte"]
    assert size.level == INFO
    assert " in totaal. Grootste tabellen: link_archives (kopieën en archieven van Links) " in size.message
    assert "waarvan pdf 2,9 MB, volledige pagina 976,6 kB" in size.message
    assert size.message.count(";") <= 4  # de vijf grootste

    # Zonder rechten op de catalogus van PostgreSQL: info, en de rest van doctor draait verder.
    from app.services import doctor

    class Broken:
        async def scalar(self, *_a, **_k):
            raise RuntimeError("geen rechten")

        async def rollback(self):
            pass

    assert [(f.check, f.level) for f in await doctor._database_size(Broken())] == [("databasegrootte", INFO)]
