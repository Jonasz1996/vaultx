"""Backlog 227: een herstellink van Authentik voor een gebruiker (Toegang, enkel beheerders)."""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.i18n import translate
from app.services import authentik_recovery

URL = "/api/v1/authentik-recovery"


def _people(ak) -> dict[str, int]:
    pk = {name: ak.add_person(name) for name in ("an", "bob", "svc-backup", "oud")}
    ak.users[pk["an"]].update(name="An Peeters", email="an.peeters@example.com", is_superuser=True)
    ak.users[pk["svc-backup"]].update(type="service_account", name="Back-up van An")
    ak.users[pk["oud"]].update(is_active=False, name="Oud account van An")
    return pk


async def _audit(admin, outcome: str | None = None) -> list[dict]:
    r = await admin.get("/api/v1/audit", params={"action": "authentik.recovery_link", "limit": 50})
    assert r.status_code == 200, r.text
    return [a for a in r.json()["items"] if outcome is None or a["outcome"] == outcome]


async def _create(admin, pk: int):
    return await admin.post(f"{URL}/users/{pk}", headers=admin.mutating_headers())


async def test_link_once_never_stored_or_logged(admin, fake_authentik, ntfy_box, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    ak = fake_authentik
    pk = _people(ak)
    monkeypatch.setattr(get_settings(), "authentik_public_url", "https://auth.example.com")

    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "authentik": True,
        "error": None,
        "flow": "default-recovery-flow",
        "domain": "authentik.example.com",
    }

    # Zoeken op naam: geen serviceaccounts en geen uitgeschakelde accounts.
    r = await admin.get(f"{URL}/users", params={"search": "an"})
    assert r.status_code == 200, r.text
    [an] = r.json()
    assert an["username"] == "an" and an["name"] == "An Peeters" and an["is_superuser"]
    assert an["email"] == "an.peeters@example.com"
    assert an["link"] == f"https://auth.example.com/if/admin/#/identity/users/{pk['an']}"
    assert (await admin.get(f"{URL}/users", params={"search": "niemand"})).json() == []
    assert (await admin.get(f"{URL}/users", params={"search": ""})).status_code == 422

    r = await _create(admin, pk["an"])
    assert r.status_code == 200, r.text
    token = ak.recovery_tokens[pk["an"]]
    # Authentik bouwde de link met het interne adres van de API; VaultX zet het publieke ervoor.
    assert r.json() == {
        "username": "an",
        "link": f"https://auth.example.com/if/flow/default-recovery-flow/?flow_token={token}",
    }
    assert r.headers["cache-control"] == "no-store, no-transform"

    # Nergens bewaard of gelogd: niet in de auditlog, niet in de database, niet in een log of melding.
    [entry] = await _audit(admin, "success")
    assert entry["details"] == {"gebruiker": "an"} and entry["target_id"] == str(pk["an"])
    async with get_sessionmaker()() as db:
        dump = (await db.execute(text("SELECT details::text, target_id FROM audit_logs"))).all()
    assert token not in str(dump)
    assert token not in caplog.text
    await ntfy_box.drain()
    assert ntfy_box.titles() == ["Herstellink gemaakt"]
    sent = str(ntfy_box.sent)
    assert token not in sent and "Peeters" not in sent and "@" not in sent
    assert ntfy_box.sent[0]["priority"] == 3

    # Zijn de interne en publieke adressen dezelfde, dan blijft de link zoals Authentik hem gaf.
    monkeypatch.setattr(get_settings(), "authentik_public_url", "http://authentik.test")
    r = await _create(admin, pk["an"])
    assert r.json()["link"] == f"http://authentik.test/if/flow/default-recovery-flow/?flow_token={token}"


async def test_explains_what_is_missing(admin, fake_authentik):
    ak = fake_authentik
    pk = _people(ak)
    an = pk["an"]

    # Geen herstelflow op de brand: de kaart zegt het vooraf, en Authentik weigert de link.
    ak.recovery_flow = None
    d = (await admin.get(URL)).json()
    assert d["authentik"] and d["flow"] is None
    assert "geen herstelflow voor de brand die VaultX gebruikt (authentik.example.com)" in d["error"]
    assert "Recovery flow" in d["error"]
    r = await _create(admin, an)
    assert r.status_code == 422 and "geen herstelflow" in r.json()["detail"], r.text

    # Oudere Authentik: tenants in plaats van brands, GET in plaats van POST, 404 zonder flow.
    ak.old_api = True
    assert (await admin.get(URL)).json()["flow"] is None
    r = await _create(admin, an)
    assert r.status_code == 422 and "geen herstelflow" in r.json()["detail"], r.text
    ak.recovery_flow = "default-recovery-flow"
    assert (await admin.get(URL)).json()["flow"] == "default-recovery-flow"
    r = await _create(admin, an)
    assert r.status_code == 200 and "/if/flow/default-recovery-flow/?flow_token=" in r.json()["link"]
    ak.old_api = False

    # Het token mag geen herstellink maken, of de flow past niet bij de gebruiker.
    ak.forbidden.add(f"POST /core/users/{an}/recovery/")
    r = await _create(admin, an)
    assert r.status_code == 422 and authentik_recovery.RESET_RIGHT in r.json()["detail"], r.text
    ak.forbidden.clear()
    refused = {"non_field_errors": ["Recovery flow not applicable"]}
    ak.fail[f"POST /core/users/{an}/recovery/"] = (400, refused)
    r = await _create(admin, an)
    assert r.status_code == 422 and "Recovery flow not applicable" in r.json()["detail"], r.text
    ak.fail.clear()
    failed = [a["details"]["fout"] for a in await _audit(admin, "failure")]
    assert sorted(failed) == ["geen herstelflow", "geen herstelflow", "geen recht", "weigert"]

    # Geen gewone gebruiker: bestaat niet, serviceaccount, uitgeschakeld.
    assert (await _create(admin, 999)).status_code == 404
    r = await _create(admin, pk["svc-backup"])
    assert r.status_code == 422 and "serviceaccount" in r.json()["detail"]
    r = await _create(admin, pk["oud"])
    assert r.status_code == 422 and "uitgeschakeld" in r.json()["detail"]
    assert ak.recovery_tokens.keys() == {an}

    # Zonder leesrecht op gebruikers.
    ak.forbidden.add("GET /core/users/")
    r = await admin.get(f"{URL}/users", params={"search": "an"})
    assert r.status_code == 422 and authentik_recovery.USER_RIGHT in r.json()["detail"]
    ak.forbidden.clear()

    # Authentik plat.
    ak.down = True
    d = (await admin.get(URL)).json()
    assert not d["authentik"] and "niet bereikbaar" in d["error"]
    assert (await _create(admin, an)).status_code == 502


async def test_only_instance_admins(admin, make_client, fake_authentik, monkeypatch):
    pk = _people(fake_authentik)
    member = await make_client()
    await member.login("bob")
    assert (await member.get(URL)).status_code == 403
    assert (await member.get(f"{URL}/users", params={"search": "an"})).status_code == 403
    r = await member.post(f"{URL}/users/{pk['an']}", headers=member.mutating_headers())
    assert r.status_code == 403
    assert fake_authentik.recovery_tokens == {}
    denied = await _audit(admin, "denied")
    assert len(denied) == 1

    # Zonder Authentik-API.
    monkeypatch.setattr(get_settings(), "authentik_api_token", None)
    d = (await admin.get(URL)).json()
    assert d == {
        "authentik": False,
        "error": translate("nl", authentik_recovery.NOT_SET),
        "flow": None,
        "domain": None,
    }
    assert (await _create(admin, pk["an"])).status_code == 422
