"""Backlog 189: controle ``ldap`` in ``doctor`` en *Systeemstatus* (LDAP-login via de outpost).

Nooit FOUT: inloggen via Authentik (OIDC) en met e-mail en master password werkt ook als de outpost
plat ligt. Geen finding als de plugin ldap uit staat; INFO als LDAP-login niet gebruikt wordt.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker
from app.services.authentik_client import AuthentikClient
from app.services.doctor import CHECKS, FAIL, INFO, OK, WARN, Finding, parse_only, run_checks
from app.services.ldap_probe import bind_test, reachable
from tests.conftest import AUTHENTIK_TOKEN
from tests.fake_authentik import FakeAuthentik
from tests.fake_ldap import FakeLdap
from tests.test_ldap_outpost import _setup


async def _ldap(fake_authentik: FakeAuthentik, factory, settings=None) -> list[Finding]:
    def ak() -> AuthentikClient:
        return AuthentikClient("http://authentik.test", AUTHENTIK_TOKEN, transport=fake_authentik.transport)

    async with get_sessionmaker()() as db:
        found = await run_checks(
            db, settings or get_settings(), authentik_factory=ak, ldap_factory=factory, only={"ldap"}
        )
    out = [f for f in found if f.check == "ldap"]
    assert not [f for f in out if f.level == FAIL], out  # nooit een fout
    return out


def _levels(found: list[Finding]) -> list[tuple[str, str]]:
    return [(f.level, f.message) for f in found]


async def _tested(admin, fake_authentik: FakeAuthentik, fake_ldap: FakeLdap) -> dict:
    """Outpost opgezet op de SSO-migratiepagina en *Bind testen* gelukt: dan gebruikt de login hem."""
    _, base, setup = await _setup(admin, fake_authentik, fake_ldap)
    assert (await admin.post_json(f"{base}/test", {})).json()["ok"]
    return setup


def _state(**over: Any) -> dict[str, Any]:
    return {
        "uid": "abc",
        "last_seen": datetime.now(UTC).isoformat(),
        "version": "2026.10.2",
        "version_should": "2026.10.2",
        "version_outdated": False,
        "hostname": "authentik-ldap-1",
        **over,
    }


def test_name_is_known():
    assert "ldap" in CHECKS and parse_only("ldap") == {"ldap"}


async def test_not_used_without_outpost_or_url(fake_authentik, fake_ldap, monkeypatch):
    [f] = await _ldap(fake_authentik, fake_ldap.factory)
    assert f.level == INFO and "niet gebruikt" in f.message
    assert fake_ldap.calls == [], "zonder outpost geen verkeer"

    monkeypatch.setattr(get_settings(), "ldap_login_enabled", False)
    [f] = await _ldap(fake_authentik, fake_ldap.factory)
    assert f.level == INFO and "staat uit" in f.message


async def test_plugin_off_gives_nothing(admin, fake_authentik, fake_ldap):
    await _tested(admin, fake_authentik, fake_ldap)
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"ldap": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert await _ldap(fake_authentik, fake_ldap.factory) == []


async def test_outpost_from_sso_page_bind_search_and_health(admin, fake_authentik, fake_ldap):
    setup = await _tested(admin, fake_authentik, fake_ldap)
    pk = setup["outpost_pk"]
    bind_dn = setup["bind_dn"]

    # De outpost antwoordt, maar Authentik ziet geen draaiende instantie (de fake meldt er nog geen).
    found = await _ldap(fake_authentik, fake_ldap.factory)
    [bound, health] = found
    assert bound.level == OK and "ldaps://192.168.115.162:636" in bound.message
    assert "2 gebruikers" in bound.message and "dc=jbogaert,dc=be" in bound.message
    assert health.level == WARN and "geen draaiende instantie" in health.message
    assert "VaultX LDAP-outpost" in health.message and "runbook-ldap-login.md" in health.message
    assert fake_ldap.calls[-1] == ("ldaps://192.168.115.162:636", bind_dn)

    # Gezond: één instantie, net gemeld, juiste versie.
    fake_authentik.outpost_states[pk] = [_state()]
    [_, health] = await _ldap(fake_authentik, fake_ldap.factory)
    assert health.level == OK and "1 draaiende instantie(s)" in health.message
    assert "authentik-ldap-1" in health.message and "2026.10.2" in health.message

    # Oud image: info met de versie die Authentik verwacht.
    fake_authentik.outpost_states[pk] = [
        _state(version="2026.8.1", version_should="2026.10.2", version_outdated=True)
    ]
    [_, health] = await _ldap(fake_authentik, fake_ldap.factory)
    assert health.level == INFO and "2026.8.1" in health.message and "2026.10.2" in health.message

    # Lang niet gemeld: let op met het tijdstip.
    old = datetime.now(UTC) - timedelta(hours=2)
    fake_authentik.outpost_states[pk] = [_state(last_seen=old.isoformat().replace("+00:00", "Z"))]
    [_, health] = await _ldap(fake_authentik, fake_ldap.factory)
    assert health.level == WARN and f"{old:%Y-%m-%d %H:%M} UTC" in health.message

    # Outpost plat: let op, met wat nog werkt; nooit een fout.
    fake_authentik.outpost_states[pk] = [_state()]
    fake_ldap.up = False
    [down, health] = await _ldap(fake_authentik, fake_ldap.factory)
    assert down.level == WARN and "niet bereikbaar" in down.message
    assert "e-mail en master password" in down.message and "runbook-ldap-login.md" in down.message
    assert health.level == OK

    # Verkeerd bindwachtwoord (bv. het app-wachtwoord van het bind-account verliep in Authentik).
    fake_ldap.up = True
    async with get_engine().begin() as conn:
        await conn.execute(
            text("UPDATE ldap_setups SET bind_username = 'iemand-anders'"),
        )
    [refused, _] = await _ldap(fake_authentik, fake_ldap.factory)
    assert refused.level == WARN and "geweigerd" in refused.message

    # De outpost is in Authentik weggehaald.
    del fake_authentik.outposts[pk]
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert found[-1].level == WARN and "bestaat niet meer" in found[-1].message


async def test_secret_never_in_output(admin, fake_authentik, fake_ldap):
    await _tested(admin, fake_authentik, fake_ldap)
    [user] = fake_authentik.users.values()
    text_out = " ".join(f.message for f in await _ldap(fake_authentik, fake_ldap.factory))
    assert user["token"] not in text_out and AUTHENTIK_TOKEN not in text_out


async def test_plain_ldap_and_unchecked_certificate(admin, fake_authentik, fake_ldap):
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    r = await admin.patch_json(base, {"ldap_url": "ldap://192.168.115.162:389", "verify_tls": True})
    assert r.status_code == 200, r.text
    assert (await admin.post_json(f"{base}/test", {})).json()["ok"]
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert any(f.level == INFO and "ldap:// zonder TLS" in f.message for f in found), _levels(found)

    r = await admin.patch_json(base, {"ldap_url": "ldaps://192.168.115.162:636", "verify_tls": False})
    assert r.status_code == 200, r.text
    assert (await admin.post_json(f"{base}/test", {})).json()["ok"]  # een nieuw adres wist de test
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert any(f.level == INFO and "niet gecontroleerd" in f.message for f in found), _levels(found)
    assert not any("ldap:// zonder TLS" in f.message for f in found)


async def test_bind_password_that_cannot_be_decrypted(admin, fake_authentik, fake_ldap):
    await _tested(admin, fake_authentik, fake_ldap)
    async with get_engine().begin() as conn:
        await conn.execute(text("UPDATE ldap_setups SET bind_secret_ciphertext = '\\x00ff00ff'::bytea"))
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert found[0].level == OK and "antwoordt" in found[0].message  # verbinden lukt nog
    assert any(f.level == WARN and "niet te ontsleutelen" in f.message for f in found), _levels(found)


async def test_url_from_settings_without_bind_account(fake_authentik, fake_ldap, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ldap_url", "ldaps://ldap.lan:636")
    monkeypatch.setattr(s, "ldap_base_dn", "dc=jbogaert,dc=be")
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert (found[0].level, found[0].message) == (OK, "LDAP-outpost antwoordt op ldaps://ldap.lan:636")
    assert found[1].level == INFO and "enkel met de gebruikersnaam" in found[1].message
    # Zonder outpost van de SSO-pagina kijkt VaultX naar elke LDAP-outpost in Authentik: er is er geen.
    assert found[2].level == INFO and "geen LDAP-outpost" in found[2].message
    assert fake_ldap.calls == [("ldaps://ldap.lan:636", "")], "enkel verbinden, niet binden"

    fake_authentik.outposts["o1"] = {"pk": "o1", "name": "LDAP thuis", "type": "ldap", "providers": []}
    fake_authentik.outpost_states["o1"] = [_state()]
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert found[-1].level == OK and "LDAP thuis" in found[-1].message

    fake_ldap.up = False
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert found[0].level == WARN and "niet bereikbaar op ldaps://ldap.lan:636" in found[0].message

    # Een ongeldig adres wordt genegeerd, en dat zegt de controle.
    monkeypatch.setattr(s, "ldap_url", "https://ldap.lan")
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert found[0].level == WARN and "wordt genegeerd" in found[0].message
    assert found[1].level == INFO and "niet gebruikt" in found[1].message
    monkeypatch.setattr(s, "ldap_url", "ldaps://ldap.lan:636")
    monkeypatch.setattr(s, "ldap_base_dn", None)
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert "VAULTX_LDAP_BASE_DN ontbreekt" in found[0].message


async def test_without_authentik_api_token(admin, fake_authentik, fake_ldap, monkeypatch):
    await _tested(admin, fake_authentik, fake_ldap)
    monkeypatch.setattr(get_settings(), "authentik_api_token", None)
    found = await _ldap(fake_authentik, fake_ldap.factory)
    assert found[0].level == OK
    assert found[-1].level == INFO and "geen API-token" in found[-1].message


async def test_via_system_status_page(admin, fake_authentik, fake_ldap):
    """Systeemstatus gebruikt dezelfde LDAP-verbinding als de login (app.state)."""
    await _tested(admin, fake_authentik, fake_ldap)
    r = await admin.get("/api/v1/system/checks", params={"only": "ldap"})
    assert r.status_code == 200, r.text
    found = r.json()["findings"]
    assert found[0]["check"] == "ldap" and found[0]["level"] == "ok", found


class _NoSearchConn:
    """Een outpost waar het bind-account bindt maar niets mag zien (geen zoekrechten)."""

    response: list = []
    result: dict = {}

    def bind(self) -> bool:
        return True

    def search(self, *a: Any, **kw: Any) -> bool:
        self.response = []
        return True

    def open(self) -> None:
        return None

    def unbind(self) -> bool:
        return True


def test_bind_without_search_rights_is_marked_bound():
    res = bind_test(lambda *a: _NoSearchConn(), "ldaps://x:636", True, "cn=b,ou=users,dc=x", "pw", "dc=x")
    assert res.ok is False and res.bound is True and "zoekrechten" in res.message
    assert reachable(lambda *a: _NoSearchConn(), "ldaps://x:636", True) == (
        True,
        "LDAP-outpost antwoordt op ldaps://x:636",
    )


async def test_bound_but_blind_bind_account(admin, fake_authentik, fake_ldap):
    await _tested(admin, fake_authentik, fake_ldap)
    found = await _ldap(fake_authentik, lambda *a: _NoSearchConn())
    assert found[0].level == WARN and "ziet geen gebruikers" in found[0].message
    assert "met de gebruikersnaam van Authentik wel" in found[0].message
