"""Verloopoverzicht (plugin verloopoverzicht, backlog 121): wat verloopt, en herinneringen via ntfy."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import ApiKey, ExpiryReminder, VaultEmergencyAccess, VaultExpiryMark
from app.services import ntfy, verloop
from app.services.authentik_client import AuthentikClient
from tests.bw_crypto import new_enrollment
from tests.fake_authentik import TOKEN, FakeAuthentik
from tests.fake_npm import proxy_host
from tests.test_app_publish import _cert, _setup
from tests.test_plugins import _put
from tests.test_sso_migration import _cipher, _vault
from tests.test_vault import PASSWORD, bearer


@pytest.fixture(autouse=True)
def _fresh():
    verloop.reset_cache()
    yield
    verloop.reset_cache()


def _iso(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat().replace("+00:00", "Z")


def _factory(fake: FakeAuthentik):
    return lambda: AuthentikClient("http://authentik.test", TOKEN, transport=fake.transport)


def _authentik_like_jonas(fake: FakeAuthentik, *, token_days: float | None = 200) -> None:
    """Het standaardcertificaat ondertekent een OIDC-provider; een tweede certificaat gebruikt niemand;
    het API-token van VaultX verloopt (of niet)."""
    used = fake.keypairs[0]
    used["cert_expiry"] = _iso(20)
    fake.keypairs.append({"pk": "kp-unused", "name": "Oud certificaat", "cert_expiry": _iso(3)})
    fake.add_oauth2_provider({"name": "Proxmox", "signing_key": used["pk"]})
    fake.tokens["vaultx-api"] = TOKEN
    fake.token_list = [
        {
            "identifier": "vaultx-api",
            "intent": "api",
            "expiring": token_days is not None,
            "expires": _iso(token_days or 0),
            "user_obj": {"username": "vaultx-api"},
        }
    ]


async def test_own_authentik_token_without_needless_view_key(fake_authentik):
    """view_key maakt in Authentik een event: niet nodig bij één token, en daarna onthouden."""
    _authentik_like_jonas(fake_authentik)
    s = get_settings()

    def view_keys() -> int:
        return sum(1 for r in fake_authentik.requests if r.url.path.endswith("/view_key/"))

    out = verloop.Collected()
    await verloop._authentik(s, out, _factory(fake_authentik), refresh=True)
    [token] = [i for i in out.items if i.kind == "authentik-token"]
    assert token.expires_at is not None and view_keys() == 0
    # Twee tokens: de sleutels vergelijken, één keer.
    fake_authentik.tokens["ander"] = "andere-sleutel"
    fake_authentik.token_list.insert(
        0, {**fake_authentik.token_list[0], "identifier": "ander", "expires": _iso(1)}
    )
    verloop.reset_cache()
    out = verloop.Collected()
    await verloop._authentik(s, out, _factory(fake_authentik), refresh=True)
    [token] = [i for i in out.items if i.kind == "authentik-token"]
    assert "vaultx-api" in token.detail and verloop.days_left(token.expires_at, datetime.now(UTC)) > 100
    seen = view_keys()
    assert seen == 2
    out = verloop.Collected()
    await verloop._authentik(s, out, _factory(fake_authentik), refresh=True)
    assert view_keys() == seen  # onthouden
    # Niet gevonden (andere sleutels): geen herinneringen, wel uitleg.
    verloop.reset_cache()
    fake_authentik.tokens["vaultx-api"] = "niet-dit-token"
    out = verloop.Collected()
    await verloop._authentik(s, out, _factory(fake_authentik), refresh=True)
    [token] = [i for i in out.items if i.kind == "authentik-token"]
    assert token.expires_at is None and not token.remind and "niet gevonden" in token.detail


async def _api_key(client, name: str, days: int) -> dict:
    r = await client.post_json("/api/v1/me/api-keys", {"name": name, "expires_in_days": days})
    assert r.status_code == 201, r.text
    return r.json()["key"]


def test_stages_and_priorities():
    now = datetime(2026, 12, 8, 12, tzinfo=UTC)
    at = lambda d: now + timedelta(days=d)  # noqa: E731
    assert verloop.stage_for(at(40), now) is None
    assert verloop.stage_for(at(30), now) == 30 and verloop.stage_for(at(20), now) == 30
    assert verloop.stage_for(at(7), now) == 7 and verloop.stage_for(at(2), now) == 7
    assert verloop.stage_for(at(0.5), now) == 1 and verloop.stage_for(at(-3), now) == 0
    # Let's Encrypt: NPM vernieuwt zelf rond 30 dagen, dus pas vanaf 14 dagen.
    assert verloop.stage_for(at(20), now, verloop.LE_STAGES) is None
    assert verloop.stage_for(at(10), now, verloop.LE_STAGES) == 14
    item = verloop.Expiring("k", "api-sleutel", "x", "", at(5), "/")
    # Vaste prioriteitentabel: 30 dagen info, 7 en 1 dag waarschuwing, verlopen degraded.
    assert verloop.priority_for(item, 30) == ntfy.INFO
    assert verloop.priority_for(item, 7) == verloop.priority_for(item, 1) == ntfy.WAARSCHUWING
    assert verloop.priority_for(item, 0) == ntfy.DEGRADED
    item.urgent_when_expired = True  # een site met een verlopen certificaat ligt plat
    assert verloop.priority_for(item, 0) == ntfy.PLAT
    assert verloop.days_left(at(0.2), now) == 1 and verloop.days_left(at(-0.2), now) == 0
    assert [verloop.status(d) for d in (None, 0, 5, 20, 60)] == [
        "nooit",
        "verlopen",
        "dringend",
        "binnenkort",
        "ok",
    ]
    title, text = verloop.message(item, 7, now)
    assert title == "API-sleutel verloopt: x" and "nog 5 dagen" in text


async def test_overview_admin_sees_everything_a_user_only_his_own(
    admin, make_client, fake_npm, fake_authentik
):
    _, conn, base = await _setup(admin, fake_npm, fake_authentik)
    fake_npm.certificates = [_cert(3, ["*.domain.be"], 5), _cert(4, ["other.be"], 200)]
    fake_npm.hosts = [
        proxy_host(1, ["wiki.domain.be"], certificate_id=3),
        proxy_host(2, ["git.domain.be"], certificate_id=3),
        proxy_host(7, ["other.be"], certificate_id=4),
    ]
    assert (await admin.post_json(f"{base}/sync", {})).status_code == 200
    _authentik_like_jonas(fake_authentik)
    await _api_key(admin, "Dashboard", 20)
    account, h = await _vault(admin)
    cid = await _cipher(admin, account, h, name="Paspoort")
    r = await admin.request(
        "PUT",
        "/api/v1/verloop/kluis",
        json={"items": [{"cipher_id": cid, "expires_on": "2027-01-31", "source": "veld"}]},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200 and r.json() == {"saved": 1}

    data = (await admin.get("/api/v1/verloop")).json()
    assert data["is_admin"] and data["errors"] == []
    rows = {(i["kind"], i["name"]): i for i in data["items"]}
    wild = rows[("npm-certificaat", "*.domain.be")]
    assert wild["status"] == "dringend" and "wiki.domain.be, git.domain.be" in wild["detail"]
    # Certificaten zijn infra: de herinneringen komen van ClusterForge (rolverdeling 8/12).
    assert wild["link"].endswith(f"/{conn['id']}/beheer?tab=certificate") and not wild["reminders"]
    assert wild["reminders_by"] == "clusterforge"
    assert rows[("npm-certificaat", "other.be")]["status"] == "ok"
    kp = rows[("authentik-certificaat", "authentik Self-signed Certificate")]
    assert kp["reminders_by"] == "clusterforge" and "Proxmox" in kp["detail"]
    unused = rows[("authentik-certificaat", "Oud certificaat")]
    assert not unused["reminders"] and "Geen provider" in unused["detail"]
    token = rows[("authentik-token", "")]
    assert token["status"] == "ok" and "vaultx-api" in token["detail"] and token["reminders"]
    key = next(i for i in data["items"] if i["kind"] == "api-sleutel")
    assert key["name"].startswith("Dashboard (vxk_") and key["status"] == "binnenkort"
    mark = next(i for i in data["items"] if i["kind"] == "kluisitem")
    assert mark["cipher_id"] == cid and mark["source"] == "veld" and mark["name"] == ""
    assert mark["expires_at"].startswith("2027-01-31T23:59:59")
    # Gesorteerd op vervaldatum: het oude certificaat (3 dagen) eerst.
    assert data["items"][0]["name"] == "Oud certificaat"
    assert data["vault_marks_updated_at"] is not None

    # Een gewone gebruiker ziet enkel zijn eigen API-sleutels en kluisitems.
    bob = await make_client()
    await bob.login("bob")
    await _api_key(bob, "Eigen", 10)
    data = (await bob.get("/api/v1/verloop")).json()
    assert not data["is_admin"] and not data["reminders"]
    assert [(i["kind"], i["name"][:5]) for i in data["items"]] == [("api-sleutel", "Eigen")]

    # Authentik plat: de rest blijft werken, met een foutmelding (vernieuwen leest opnieuw).
    fake_authentik.down = True
    data = (await admin.get("/api/v1/verloop?vernieuwen=true")).json()
    assert data["errors"] and data["errors"][0].startswith("Authentik:")
    assert {i["kind"] for i in data["items"]} == {"npm-certificaat", "api-sleutel", "kluisitem"}

    # Plugin uit: 404.
    await _put(admin, {"verloopoverzicht": False})
    assert (await admin.get("/api/v1/verloop")).status_code == 404


async def test_vault_marks_only_for_items_you_see(admin, make_client):
    account, h = await _vault(admin)
    mine = await _cipher(admin, account, h, name="Kaart")
    other = await _cipher(admin, account, h, name="Tweede")
    bob = await make_client()
    await bob.login("bob")
    bob_account, bob_payload = new_enrollment("bob@example.com", PASSWORD)
    assert (await bob.post_json("/api/v1/me/vault", bob_payload)).status_code == 201
    bob_h = await bearer(bob, bob_account)
    theirs = await _cipher(bob, bob_account, bob_h, name="Van bob")

    async def put(client, items):
        r = await client.request(
            "PUT", "/api/v1/verloop/kluis", json={"items": items}, headers=client.mutating_headers()
        )
        assert r.status_code == 200, r.text
        return r.json()["saved"]

    items = [
        {"cipher_id": mine, "expires_on": "2027-05-31", "source": "kaart"},
        {"cipher_id": mine, "expires_on": "2027-03-01", "source": "veld"},  # de vroegste telt
        {"cipher_id": theirs, "expires_on": "2027-01-01", "source": "veld"},  # niet van mij
    ]
    assert await put(admin, items) == 1
    async with get_sessionmaker()() as db:
        [m] = (await db.scalars(select(VaultExpiryMark))).all()
    assert (str(m.cipher_id), m.expires_on, m.source) == (mine, date(2027, 3, 1), "veld")

    # Vervangen: wat er niet meer bij zit, verdwijnt.
    assert await put(admin, [{"cipher_id": other, "expires_on": "2027-02-01", "source": "veld"}]) == 1
    async with get_sessionmaker()() as db:
        assert [str(x.cipher_id) for x in (await db.scalars(select(VaultExpiryMark))).all()] == [other]
    # Een item in de prullenbak telt niet meer mee.
    assert (await admin.put(f"/api/ciphers/{other}/delete", headers=h)).status_code in (200, 204)
    data = (await admin.get("/api/v1/verloop")).json()
    assert not [i for i in data["items"] if i["kind"] == "kluisitem"]
    assert await put(admin, []) == 0
    # Ongeldige bron of datum: 422.
    r = await admin.request(
        "PUT",
        "/api/v1/verloop/kluis",
        json={"items": [{"cipher_id": mine, "expires_on": "morgen", "source": "veld"}]},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 422


async def _expire_key_in(key_id: str, days: float) -> None:
    async with get_sessionmaker()() as db:
        await db.execute(
            update(ApiKey)
            .where(ApiKey.id == key_id)
            .values(expires_at=datetime.now(UTC) + timedelta(days=days))
        )
        await db.commit()


async def test_reminders_once_per_stage_then_resolved(admin, ntfy_box, fake_authentik, monkeypatch):
    monkeypatch.setattr(ntfy, "REPEAT", timedelta(0))  # de stappen liggen hier seconden uit elkaar
    s = get_settings()
    key = await _api_key(admin, "Dashboard", 20)
    run = lambda: verloop.reminder_round(s, authentik_factory=_factory(fake_authentik))  # noqa: E731

    assert (await run())["sent"] == 1
    [msg] = ntfy_box.sent
    assert msg["title"] == "API-sleutel verloopt: " + key["name"] + f" ({key['prefix']}…)"
    assert msg["priority"] == ntfy.INFO and "nog 20 dagen" in msg["message"]
    assert "/users/" in msg["click"]
    assert (await run())["sent"] == 0  # dezelfde stap niet opnieuw

    await _expire_key_in(key["id"], 5)
    assert (await run())["sent"] == 1
    last = ntfy_box.sent[-1]
    assert last["priority"] == ntfy.WAARSCHUWING and "nog 5 dagen" in last["message"]
    await _expire_key_in(key["id"], 0.5)
    assert (await run())["sent"] == 1 and "nog 1 dag)" in ntfy_box.sent[-1]["message"]
    await _expire_key_in(key["id"], -0.1)
    assert (await run())["sent"] == 1
    assert ntfy_box.sent[-1]["title"].startswith("API-sleutel verlopen:")
    assert (await run())["sent"] == 0

    # Vernieuwd (hier: de vervaldatum ver vooruit): één keer Opgelost.
    await _expire_key_in(key["id"], 300)
    assert (await run())["resolved"] == 1
    done = ntfy_box.sent[-1]
    assert (
        done["title"].startswith("Opgelost: API-sleutel verlopen")
        and "Vernieuwd: verloopt nu op" in done["message"]
    )
    n = len(ntfy_box.sent)
    assert await run() == {"items": 1, "sent": 0, "resolved": 0}
    assert len(ntfy_box.sent) == n

    # Opnieuw dichtbij, dan ingetrokken: Opgelost met "staat niet meer in de lijst".
    await _expire_key_in(key["id"], 3)
    assert (await run())["sent"] == 1
    r = await admin.request("DELETE", f"/api/v1/me/api-keys/{key['id']}", headers=admin.mutating_headers())
    assert r.status_code in (200, 204), r.text
    assert (await run())["resolved"] == 1
    assert "Staat niet meer in de lijst" in ntfy_box.sent[-1]["message"]
    async with get_sessionmaker()() as db:
        assert not (await db.scalars(select(ExpiryReminder))).all()


async def test_reminders_for_certificates_and_authentik(
    admin, ntfy_box, fake_npm, fake_authentik, monkeypatch
):
    monkeypatch.setattr(ntfy, "REPEAT", timedelta(0))
    s = get_settings()
    monkeypatch.setattr(s, "ntfy_infra", True)  # certificaten zijn infra: enkel zonder ClusterForge
    _, _, base = await _setup(admin, fake_npm, fake_authentik)
    le = {**_cert(3, ["*.domain.be"], 20), "provider": "letsencrypt"}
    fake_npm.certificates = [le, _cert(4, ["eigen.be"], 20), _cert(5, ["kapot.be"], -1)]
    fake_npm.hosts = [
        proxy_host(1, ["wiki.domain.be"], certificate_id=3),
        proxy_host(7, ["eigen.be"], certificate_id=4),
        proxy_host(8, ["kapot.be"], certificate_id=5),
    ]
    assert (await admin.post_json(f"{base}/sync", {})).status_code == 200
    _authentik_like_jonas(fake_authentik, token_days=5)
    run = lambda: verloop.reminder_round(s, authentik_factory=_factory(fake_authentik))  # noqa: E731

    await run()
    by_title = {m["title"]: m for m in ntfy_box.sent}
    # Let's Encrypt op 20 dagen: nog niets (NPM vernieuwt zelf). Zelf opgeladen: standaard.
    assert not [t for t in by_title if "domain.be" in t]
    assert by_title["Certificaat (NPM) verloopt: eigen.be"]["priority"] == ntfy.INFO
    # Verlopen certificaat van een site: dringend.
    assert by_title["Certificaat (NPM) verlopen: kapot.be"]["priority"] == ntfy.PLAT
    # Authentik: enkel het gebruikte certificaat, en het token van VaultX.
    assert "Certificaat in Authentik verloopt: authentik Self-signed Certificate" in by_title
    assert not [t for t in by_title if "Oud certificaat" in t]
    token = by_title["Authentik-token van VaultX verloopt"]
    assert token["priority"] == ntfy.WAARSCHUWING and "vaultx-api" in token["message"]
    assert "vaultx-api" not in token["title"]

    # Let's Encrypt liep mis: op 10 dagen wel, meteen hoog.
    fake_npm.certificates[0] = {**_cert(3, ["*.domain.be"], 10), "provider": "letsencrypt"}
    assert (await admin.post_json(f"{base}/sync", {})).status_code == 200
    await run()
    assert ntfy_box.sent[-1]["title"] == "Certificaat (NPM) verloopt: *.domain.be"
    assert ntfy_box.sent[-1]["priority"] == ntfy.WAARSCHUWING

    # Authentik plat: niets besluiten over Authentik (geen Opgelost), de rest gaat door.
    n = len(ntfy_box.sent)
    fake_authentik.down = True
    result = await run()
    assert result["resolved"] == 0 and len(ntfy_box.sent) == n
    async with get_sessionmaker()() as db:
        keys = {r.key for r in (await db.scalars(select(ExpiryReminder))).all()}
    assert "authentik-token" in keys


async def test_reminders_need_plugin_and_ntfy(admin, ntfy_box, fake_authentik, monkeypatch):
    s = get_settings()
    await _api_key(admin, "Dashboard", 3)
    run = lambda: verloop.reminder_round(s, authentik_factory=_factory(fake_authentik))  # noqa: E731
    await _put(admin, {"verloopoverzicht": False})
    assert await run() == {}
    await _put(admin, {"verloopoverzicht": True})
    monkeypatch.setattr(s, "ntfy_token", None)  # ntfy niet ingesteld: niets, en de stand blijft leeg
    assert await run() == {}
    async with get_sessionmaker()() as db:
        assert not (await db.scalars(select(ExpiryReminder))).all()
    assert ntfy_box.sent == []


async def test_dashboard_watcher_leaves_certificates_to_the_overview(
    admin, ntfy_box, fake_npm, fake_authentik, monkeypatch
):
    s = get_settings()
    monkeypatch.setattr(s, "ntfy_infra", True)  # certificaten zijn infra: enkel zonder ClusterForge
    _, _, base = await _setup(admin, fake_npm, fake_authentik)
    fake_npm.certificates = [_cert(3, ["*.domain.be"], 5)]
    fake_npm.hosts = [proxy_host(1, ["wiki.domain.be"], certificate_id=3)]
    assert (await admin.post_json(f"{base}/sync", {})).status_code == 200
    await ntfy.watch_round(s)
    assert not [m for m in ntfy_box.sent if m["title"] == "Certificaat verloopt"]
    await _put(admin, {"verloopoverzicht": False})
    await ntfy.watch_round(s)
    assert [m for m in ntfy_box.sent if m["title"] == "Certificaat verloopt"]


async def test_emergency_access_reminders_during_the_wait(make_client, ntfy_box, fake_authentik, monkeypatch):
    """Backlog 120: de aanvraag zelf meldt vault_emergency; daarna 1 dag vooraf en als ze open is, en
    Opgelost als ze afgehandeld is. Enkel voor een eigenaar die instantiebeheerder is."""
    from tests.test_vault_emergency import BASE, _grant
    from tests.test_vault_orgs import _person

    monkeypatch.setattr(ntfy, "REPEAT", timedelta(0))
    s = get_settings()
    jonas, jonas_acc, _, _ = await _person(make_client, "jonas", ["vaultx-admins"])
    bob, _, _, _ = await _person(make_client, "bob", [])
    row_id, _ = await _grant(jonas, jonas_acc, "bob@example.com", wait_days=2)
    start = datetime.now(UTC)
    assert (await bob.post_json(f"{BASE}/{row_id}/request", {})).status_code == 200
    await ntfy.drain()
    n = len(ntfy_box.sent)  # "Noodtoegang aangevraagd" van de aanvraag zelf

    async def run(later: timedelta) -> dict:
        return await verloop.reminder_round(s, authentik_factory=_factory(fake_authentik), now=start + later)

    # Nog 2 dagen: niets extra. Het overzicht van de eigenaar toont wanneer ze opengaat.
    assert (await run(timedelta(minutes=1)))["sent"] == 0 and len(ntfy_box.sent) == n
    rows = [i for i in (await jonas.get("/api/v1/verloop")).json()["items"] if i["kind"] == "noodtoegang"]
    assert rows[0]["days_left"] == 2 and "bekijken" in rows[0]["detail"]
    # Nog minder dan een dag: herinnering, hoog, zonder naam.
    assert (await run(timedelta(days=1, hours=6)))["sent"] == 1
    msg = ntfy_box.sent[-1]
    assert msg["title"] == "Noodtoegang gaat open" and msg["priority"] == ntfy.WAARSCHUWING
    assert "Gaat open op" in msg["message"] and "bob" not in msg["message"]
    # Wachttijd voorbij: open.
    assert (await run(timedelta(days=2, hours=1)))["sent"] == 1
    assert ntfy_box.sent[-1]["title"] == "Noodtoegang is open"
    assert (await run(timedelta(days=2, hours=2)))["sent"] == 0
    # Geweigerd: Opgelost.
    r = await jonas.post_json(f"{BASE}/{row_id}/decision", {"approve": False})
    assert r.status_code == 200, r.text
    assert (await run(timedelta(days=2, hours=3)))["resolved"] == 1
    assert ntfy_box.sent[-1]["title"] == "Opgelost: Noodtoegang is open"
    assert "afgehandeld" in ntfy_box.sent[-1]["message"]

    # Wachttijd van 1 dag: die stap valt samen met de aanvraag, dus geen dubbele melding.
    # Overnemen en open = dringend.
    async with get_sessionmaker()() as db:
        await db.execute(
            update(VaultEmergencyAccess)
            .where(VaultEmergencyAccess.id == row_id)
            .values(access_type="takeover", wait_days=1)
        )
        await db.commit()
    start = datetime.now(UTC)
    assert (await bob.post_json(f"{BASE}/{row_id}/request", {})).status_code == 200
    await ntfy.drain()
    n = len(ntfy_box.sent)
    assert (await run(timedelta(minutes=1)))["sent"] == 0 and len(ntfy_box.sent) == n
    assert (await run(timedelta(days=1, minutes=5)))["sent"] == 1
    last = ntfy_box.sent[-1]
    assert last["title"] == "Noodtoegang is open" and last["priority"] == ntfy.PLAT
    assert "overnemen" in last["message"]


async def test_certificates_are_clusterforge_domain(admin, ntfy_box, fake_npm, fake_authentik, monkeypatch):
    """Rolverdeling 8/12: certificaten van hosts meldt ClusterForge. De pagina toont ze wel; een
    herinnering die nog openstond, sluit VaultX één keer."""
    monkeypatch.setattr(ntfy, "REPEAT", timedelta(0))
    s = get_settings()
    monkeypatch.setattr(s, "ntfy_infra", True)
    _, _, base = await _setup(admin, fake_npm, fake_authentik)
    fake_npm.certificates = [_cert(4, ["eigen.be"], 20)]
    fake_npm.hosts = [proxy_host(7, ["eigen.be"], certificate_id=4)]
    assert (await admin.post_json(f"{base}/sync", {})).status_code == 200
    run = lambda: verloop.reminder_round(s, authentik_factory=_factory(fake_authentik))  # noqa: E731
    await run()
    assert "Certificaat (NPM) verloopt: eigen.be" in ntfy_box.titles()
    first = next(m for m in ntfy_box.sent if m["title"] == "Certificaat (NPM) verloopt: eigen.be")
    monkeypatch.setattr(s, "ntfy_infra", False)
    n = len(ntfy_box.sent)
    await run()
    done = [m for m in ntfy_box.sent[n:] if "eigen.be" in m["title"]]
    assert [m["title"] for m in done] == ["Opgelost: Certificaat (NPM) verloopt: eigen.be"]
    assert "ClusterForge" in done[0]["message"] and done[0]["sequence_id"] == first["sequence_id"]
    n = len(ntfy_box.sent)
    await run()
    assert not [m for m in ntfy_box.sent[n:] if "eigen.be" in m["title"]]
    rows = (await admin.get("/api/v1/verloop")).json()["items"]
    cert = next(r for r in rows if r["kind"] == "npm-certificaat")
    assert cert["reminders"] is False and cert["reminders_by"] == "clusterforge"
