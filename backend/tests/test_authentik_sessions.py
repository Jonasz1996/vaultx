"""Backlog 212: actieve sessies in Authentik bekijken en afmelden (Toegang, enkel beheerders)."""

from __future__ import annotations

from uuid import UUID, uuid4

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import UserIdentity
from app.services.authentik_sessions import is_default_admin

NO_PERMISSION = "You do not have permission to perform this action."


def _people(ak) -> dict[str, int]:
    pk = {name: ak.add_person(name) for name in ("jonas", "bob", "carol")}
    ak.users[pk["jonas"]].update(name="Jonas", is_superuser=True)
    return pk


async def _audit(admin) -> list[dict]:
    r = await admin.get("/api/v1/audit", params={"action": "authentik.session.logout", "limit": 50})
    return r.json()["items"]


async def test_sessions_per_user_newest_first(admin, make_client, fake_authentik):
    ak = fake_authentik
    pk = _people(ak)
    old = ak.add_session(pk["jonas"], ip="192.0.2.10", last_used="2026-12-01T08:00:00Z")
    new = ak.add_session(
        pk["jonas"],
        ip="198.51.100.7",
        ua="Mobile Safari",
        last_used="2026-12-09T07:59:00Z",
        geo_ip={"city": "Gent", "country": "BE", "continent": "EU", "lat": 51.0, "long": 3.7},
        asn={"asn": 6848, "as_org": "Telenet BV", "network": "198.51.100.0/24"},
    )
    ak.sessions[new]["user_agent"]["device"] = {"brand": "Apple", "family": "iPhone", "model": "iPhone"}
    ak.sessions[new]["user_agent"]["os"] = {"family": "iOS", "major": "18", "minor": "1"}
    ak.add_session(pk["carol"], last_used=None, expires=None)

    r = await admin.get("/api/v1/authentik-sessions")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["authentik"] and d["error"] is None and d["missing_rights"] == [] and d["hint"] is None
    assert d["total"] == 3 and not d["truncated"]
    # Op gebruikersnaam; bob heeft geen sessie en staat er niet in.
    assert [u["username"] for u in d["users"]] == ["carol", "jonas"]
    jonas = d["users"][1]
    assert jonas["is_superuser"] and jonas["name"] == "Jonas"
    assert jonas["link"].endswith(f"/if/admin/#/identity/users/{pk['jonas']}")
    # Laatst gebruikt eerst; plaats, netwerk, browser, systeem en toestel uit wat Authentik ontleedde.
    assert [s["uuid"] for s in jonas["sessions"]] == [new, old]
    phone = jonas["sessions"][0]
    assert (phone["last_ip"], phone["place"], phone["network"]) == ("198.51.100.7", "Gent, BE", "Telenet BV")
    assert (phone["browser"], phone["os"], phone["device"]) == ("Mobile Safari 133", "iOS 18", "iPhone")
    pc = jonas["sessions"][1]
    assert (pc["browser"], pc["os"], pc["device"], pc["place"]) == ("Firefox 133", "Windows 10", None, None)
    assert pc["expires"].startswith("2026-12-23")
    carol = d["users"][0]["sessions"][0]
    assert carol["last_used"] is None and carol["expires"] is None

    # Een gewone gebruiker ziet dit niet en mag niemand afmelden (geweigerd in de auditlog).
    member = await make_client()
    await member.login("bob")
    assert (await member.get("/api/v1/authentik-sessions")).status_code == 403
    r = await member.delete(f"/api/v1/authentik-sessions/{old}", headers=member.mutating_headers())
    assert r.status_code == 403
    r = await member.post(
        f"/api/v1/authentik-sessions/users/{pk['jonas']}/logout", headers=member.mutating_headers()
    )
    assert r.status_code == 403
    assert len(ak.sessions) == 3
    denied = [a for a in await _audit(admin) if a["outcome"] == "denied"]
    assert len(denied) == 2


async def test_end_one_session_or_all_of_a_user(admin, fake_authentik):
    ak = fake_authentik
    pk = _people(ak)
    a = ak.add_session(pk["bob"])
    b = ak.add_session(pk["bob"], ip="192.0.2.11")
    c = ak.add_session(pk["bob"], ip="192.0.2.12")
    keep = ak.add_session(pk["carol"])

    r = await admin.delete(f"/api/v1/authentik-sessions/{a}", headers=admin.mutating_headers())
    assert r.status_code == 200, r.text
    assert r.json() == {"ended": 1}
    assert set(ak.sessions) == {b, c, keep}
    # Al weg: 404 met uitleg.
    r = await admin.delete(f"/api/v1/authentik-sessions/{a}", headers=admin.mutating_headers())
    assert r.status_code == 404 and "bestaat niet meer" in r.json()["detail"]

    # Alles van bob: enkel zijn sessies; carol blijft aangemeld.
    r = await admin.post(
        f"/api/v1/authentik-sessions/users/{pk['bob']}/logout", headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"ended": 2}
    assert set(ak.sessions) == {keep}
    r = await admin.post(
        f"/api/v1/authentik-sessions/users/{pk['bob']}/logout", headers=admin.mutating_headers()
    )
    assert r.json() == {"ended": 0}
    r = await admin.post("/api/v1/authentik-sessions/users/999/logout", headers=admin.mutating_headers())
    assert r.status_code == 404

    # Auditlog: gebruikersnaam en aantal, geen IP-adressen.
    rows = [x for x in await _audit(admin) if x["outcome"] == "success"]
    assert [
        (x["details"]["gebruiker"], x["details"]["sessies"], x["details"].get("alles")) for x in rows
    ] == [
        ("bob", 0, True),
        ("bob", 2, True),
        ("bob", 1, None),
    ]
    assert all("192.0.2" not in str(x) for x in rows)
    assert {x["target_id"] for x in rows} == {str(pk["bob"])}


async def test_missing_rights_are_named(admin, fake_authentik):
    ak = fake_authentik
    pk = _people(ak)
    sid = ak.add_session(pk["bob"])

    # Zonder leesrecht op sessies geeft Authentik geen fout maar enkel de sessies van het token zelf
    # (owner_field), voor een serviceaccount dus geen: de kaart zegt dat het recht kan ontbreken.
    ak.own_only = {"/core/authenticated_sessions/"}
    d = (await admin.get("/api/v1/authentik-sessions")).json()
    assert d["users"] == [] and d["total"] == 0 and d["missing_rights"] == []
    assert "authentik_core.view_authenticatedsession" in d["hint"] and "zonder foutmelding" in d["hint"]
    own = ak.add_session(ak.me["pk"])
    d = (await admin.get("/api/v1/authentik-sessions")).json()
    assert d["total"] == 1 and d["hint"]
    del ak.sessions[own]
    # Met het recht en anderen aangemeld: geen opmerking.
    ak.own_only = set()
    d = (await admin.get("/api/v1/authentik-sessions")).json()
    assert d["total"] == 1 and d["hint"] is None
    # Een token van een superuser ziet alles: een lege lijst is dan echt leeg.
    ak.me["is_superuser"] = True
    saved = dict(ak.sessions)
    ak.sessions.clear()
    d = (await admin.get("/api/v1/authentik-sessions")).json()
    assert d["users"] == [] and d["hint"] is None
    ak.sessions.update(saved)
    ak.me["is_superuser"] = False

    # Een 403 (oudere versies, of zonder recht op gebruikers): het recht dat ontbreekt, geen lijst.
    ak.forbidden = {"GET /core/authenticated_sessions/"}
    d = (await admin.get("/api/v1/authentik-sessions")).json()
    assert d["missing_rights"] == ["authentik_core.view_authenticatedsession"]
    assert d["users"] == [] and "mag niet alles lezen" in d["error"]
    ak.forbidden = {"GET /core/users/"}
    d = (await admin.get("/api/v1/authentik-sessions")).json()
    assert d["missing_rights"] == ["authentik_core.view_user"]
    ak.forbidden = set()

    # Afmelden zonder het recht om te verwijderen: een duidelijke fout, niets veranderd.
    ak.fail["DELETE /core/authenticated_sessions/"] = (403, {"detail": NO_PERMISSION})
    r = await admin.delete(f"/api/v1/authentik-sessions/{sid}", headers=admin.mutating_headers())
    assert r.status_code == 422 and "authentik_core.delete_authenticatedsession" in r.json()["detail"]
    r = await admin.post(
        f"/api/v1/authentik-sessions/users/{pk['bob']}/logout", headers=admin.mutating_headers()
    )
    assert r.status_code == 422 and "authentik_core.delete_authenticatedsession" in r.json()["detail"]
    assert sid in ak.sessions
    assert await _audit(admin) == []


async def test_authentik_down_or_not_set(admin, fake_authentik):
    fake_authentik.down = True
    d = (await admin.get("/api/v1/authentik-sessions")).json()
    assert not d["authentik"] and "niet bereikbaar" in d["error"]
    r = await admin.delete(f"/api/v1/authentik-sessions/{uuid4()}", headers=admin.mutating_headers())
    assert r.status_code == 502 and "niet bereikbaar" in r.json()["detail"]
    r = await admin.delete("/api/v1/authentik-sessions/geen-uuid", headers=admin.mutating_headers())
    assert r.status_code == 422


async def test_half_done_is_still_in_the_audit_log(admin, fake_authentik):
    ak = fake_authentik
    pk = _people(ak)
    first = ak.add_session(pk["bob"])
    broken = ak.add_session(pk["bob"], ip="192.0.2.11")
    ak.add_session(pk["bob"], ip="192.0.2.12")
    # Authentik valt weg bij de tweede sessie: de eerste is al beëindigd en dat staat in de auditlog.
    ak.fail[f"DELETE /core/authenticated_sessions/{broken}/"] = (500, {"detail": "boom"})
    r = await admin.post(
        f"/api/v1/authentik-sessions/users/{pk['bob']}/logout", headers=admin.mutating_headers()
    )
    assert r.status_code == 502, r.text
    assert first not in ak.sessions and broken in ak.sessions
    rows = [x for x in await _audit(admin) if x["outcome"] == "success"]
    assert [x["details"] for x in rows] == [
        {"gebruiker": "bob", "sessies": 1, "alles": True, "onvolledig": True}
    ]
    # Mislukt de enige sessie, dan is er niets gebeurd en komt er niets bij.
    r = await admin.delete(f"/api/v1/authentik-sessions/{broken}", headers=admin.mutating_headers())
    assert r.status_code == 502
    assert len([x for x in await _audit(admin) if x["outcome"] == "success"]) == 1


async def _user_id(c) -> str:
    r = await c.get("/api/v1/me")
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def _link(user_id: str, subject: str, issuer: str | None = None) -> None:
    async with get_sessionmaker()() as s:
        s.add(
            UserIdentity(
                user_id=UUID(user_id),
                issuer=issuer or get_settings().oidc_issuer,
                subject=subject,
                username=subject,
            )
        )
        await s.commit()


async def test_deactivate_and_sign_out_everywhere_in_authentik(admin, make_client, fake_authentik):
    """Backlog 269: de eigen en gekoppelde Authentik-identiteiten, nooit de authentik Default Admin."""
    ak = fake_authentik
    bob_pk = ak.add_person("bob")
    akadmin = ak.add_person("akadmin")
    ak.users[akadmin]["name"] = "authentik Default Admin"
    carol_pk = ak.add_person("carol", uid="hash-carol")
    bob_tab = ak.add_session(bob_pk)
    ak.add_session(bob_pk, ip="192.0.2.11")
    keep_admin = ak.add_session(akadmin)
    keep_carol = ak.add_session(carol_pk)

    bob = await make_client()
    await bob.login("bob")
    bob_id = await _user_id(bob)
    carol = await make_client()
    await carol.login("hash-carol")  # subject = de uid (standaard bij Authentik)
    carol_id = await _user_id(carol)
    # Bob koppelde akadmin aan zijn account, een identiteit die intussen weg is in Authentik, en een van
    # een andere Authentik (telt niet mee).
    await _link(bob_id, "akadmin")
    await _link(bob_id, "verwijderd")
    await _link(bob_id, "bob", issuer="https://ander.example.com/application/o/vaultx/")
    assert (await admin.get(f"/api/v1/users/{bob_id}")).json()["linked_identities"] == 3

    # Een gewone gebruiker mag niemand afmelden.
    r = await carol.post(f"/api/v1/users/{bob_id}/authentik-logout", headers=carol.mutating_headers())
    assert r.status_code == 403
    assert len(ak.sessions) == 4

    r = await admin.patch_json(f"/api/v1/users/{bob_id}", {"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    # Deactiveren alleen raakt Authentik niet.
    assert len(ak.sessions) == 4
    r = await admin.post(f"/api/v1/users/{bob_id}/authentik-logout", headers=admin.mutating_headers())
    assert r.status_code == 200, r.text
    assert r.json() == {"ended": 2, "accounts": ["bob"], "skipped": ["akadmin"], "not_found": 1}
    assert set(ak.sessions) == {keep_admin, keep_carol}
    assert bob_tab not in ak.sessions

    # Auditlog: per Authentik-gebruiker, met de VaultX-gebruiker erbij; niets voor akadmin.
    rows = [x for x in await _audit(admin) if x["outcome"] == "success"]
    assert [x["details"] for x in rows] == [
        {"gebruiker": "bob", "sessies": 2, "alles": True, "vaultx_gebruiker": "bob"}
    ]
    assert rows[0]["target_id"] == str(bob_pk)
    denied = [x for x in await _audit(admin) if x["outcome"] == "denied"]
    assert len(denied) == 1

    # Carol via haar uid; is akadmin haar eigen identiteit, dan blijft hij aangemeld.
    r = await admin.post(f"/api/v1/users/{carol_id}/authentik-logout", headers=admin.mutating_headers())
    assert r.json() == {"ended": 1, "accounts": ["carol"], "skipped": [], "not_found": 0}
    assert set(ak.sessions) == {keep_admin}

    # Jezelf: niet hier. Een gewoon account (enkel een VaultX-wachtwoord): niets om af te melden.
    admin_id = await _user_id(admin)
    r = await admin.post(f"/api/v1/users/{admin_id}/authentik-logout", headers=admin.mutating_headers())
    assert r.status_code == 422 and "eigen account" in r.json()["detail"]
    r = await admin.post_json(
        "/api/v1/users",
        {"username": "dave", "email": "dave@example.com", "password": "een lang genoeg wachtwoord 1"},
    )
    assert r.status_code == 201, r.text
    dave = r.json()["id"]
    assert r.json()["linked_identities"] == 0
    r = await admin.post(f"/api/v1/users/{dave}/authentik-logout", headers=admin.mutating_headers())
    assert r.status_code == 422 and "logt niet in via Authentik" in r.json()["detail"]
    r = await admin.post(f"/api/v1/users/{uuid4()}/authentik-logout", headers=admin.mutating_headers())
    assert r.status_code == 404
    assert set(ak.sessions) == {keep_admin}


async def test_sign_out_in_authentik_errors(admin, make_client, fake_authentik, monkeypatch):
    ak = fake_authentik
    pk = ak.add_person("bob")
    sid = ak.add_session(pk)
    bob = await make_client()
    await bob.login("bob")
    bob_id = await _user_id(bob)

    # Het token mag geen sessies beëindigen: de uitleg met het recht, en niets in de auditlog.
    ak.fail[f"DELETE /core/authenticated_sessions/{sid}/"] = (403, {"detail": NO_PERMISSION})
    r = await admin.post(f"/api/v1/users/{bob_id}/authentik-logout", headers=admin.mutating_headers())
    assert r.status_code == 422 and "authentik_core.delete_authenticatedsession" in r.json()["detail"]
    assert sid in ak.sessions
    assert [x for x in await _audit(admin) if x["outcome"] == "success"] == []
    del ak.fail[f"DELETE /core/authenticated_sessions/{sid}/"]

    ak.down = True
    r = await admin.post(f"/api/v1/users/{bob_id}/authentik-logout", headers=admin.mutating_headers())
    assert r.status_code == 502 and "niet bereikbaar" in r.json()["detail"]
    ak.down = False

    monkeypatch.setattr(get_settings(), "authentik_api_token", None)
    r = await admin.post(f"/api/v1/users/{bob_id}/authentik-logout", headers=admin.mutating_headers())
    assert r.status_code == 422 and "Integraties" in r.json()["detail"]
    assert sid in ak.sessions


def test_default_admin_by_username_or_name():
    assert is_default_admin({"username": "akadmin", "name": "Jonas"})
    assert is_default_admin({"username": "root", "name": " authentik Default Admin "})
    assert not is_default_admin({"username": "akadmin2", "name": "Admin"})
    assert not is_default_admin({})
