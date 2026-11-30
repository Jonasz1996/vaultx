"""Backlog 44: beveiligingsmeldingen bovenaan Mijn kluis."""

from __future__ import annotations

from app.core.db import get_sessionmaker
from app.services.audit import AuditService
from app.services.principal import Actor
from tests.test_vault import token
from tests.test_vault_orgs import _person

NOTICES = "/api/v1/me/vault/notices"


async def _kinds(c) -> list[str]:
    r = await c.get(NOTICES)
    assert r.status_code == 200, r.text
    return [n["kind"] for n in r.json()["notices"]]


async def test_notices_device_failed_logins_emergency_and_dismiss(make_client):
    c, account, _payload, _bw = await _person(make_client, "alice", [])
    # Het eerste apparaat (bij het instellen) geeft geen melding.
    assert await _kinds(c) == []

    # Een tweede apparaat wel, met type en naam.
    assert (await token(c, account.email, account.password_hash, "dev-tweede")).status_code == 200
    r = (await c.get(NOTICES)).json()
    [n] = r["notices"]
    assert n["kind"] == "device" and n["title"] == "Nieuw apparaat aangemeld: linux"
    assert "CLI" in n["detail"] or "cli" in n["detail"].lower()

    # Drie mislukte pogingen met het master password.
    for _ in range(3):
        assert (await token(c, account.email, "fout-wachtwoord", "dev-x")).status_code == 400
    kinds = await _kinds(c)
    assert set(kinds) == {"device", "failed_logins"}
    failed = next(n for n in (await c.get(NOTICES)).json()["notices"] if n["kind"] == "failed_logins")
    assert failed["title"].startswith("3 mislukte") and failed["level"] == "warn"

    # Noodtoegang tot mijn kluis overgenomen (door iemand anders).
    me = (await c.get("/api/v1/me")).json()["id"]
    async with get_sessionmaker()() as db:
        await AuditService(db).record(
            "vault.emergency.takeover",
            Actor(type="user", label="bob@example.com"),
            target_type="vault_emergency_access",
            target_id="x",
            details={"grantor": me, "grantee": "iemand"},
        )
        await db.commit()
    first = (await c.get(NOTICES)).json()["notices"][0]
    assert first["kind"] == "emergency" and first["level"] == "bad" and "bob@example.com" in first["detail"]

    # Gezien: alles weg; een nieuw apparaat daarna komt weer boven.
    assert (await c.post(f"{NOTICES}/dismiss", headers={"x-vaultx-csrf": "1"})).status_code == 204
    assert await _kinds(c) == []
    assert (await token(c, account.email, account.password_hash, "dev-derde")).status_code == 200
    assert await _kinds(c) == ["device"]

    # Andermans meldingen zie je niet.
    other, *_ = await _person(make_client, "bob", [])
    assert await _kinds(other) == []


async def test_notices_need_a_vault(make_client):
    c = await make_client()
    await c.login("zonderkluis")
    assert (await c.get(NOTICES)).status_code == 404
