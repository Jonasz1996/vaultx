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


async def test_notice_and_ntfy_for_a_new_unlock_passkey(admin, make_client, ntfy_box):
    """Backlog 265: een passkey om te ontgrendelen opent de kluis zonder master password. Bovenaan Mijn
    kluis met naam en adres; via ntfy enkel wat er gebeurde, niet wie of de naam van de passkey."""
    from tests.soft_webauthn import SoftKey
    from tests.test_link_archive import _plugins
    from tests.test_passkey_unlock import BASE, add_passkey
    from tests.test_vault import enroll

    await _plugins(admin, kluis_passkey=True)
    c = await make_client()
    account = await enroll(c, "jonas")
    # Een fout master password bij het koppelen is geen gekoppelde passkey.
    r = await c.post_json(
        f"{BASE}/options", {"master_password_hash": "d3Jvbmd3cm9uZ3dyb25nd3Jvbmd3cm9uZ3dyb25nIQ=="}
    )
    assert r.status_code == 422
    assert await _kinds(c) == []

    added = await add_passkey(c, account, SoftKey(uv=True), name="iPhone van Jonas")
    [n] = (await c.get(NOTICES)).json()["notices"]
    assert n["kind"] == "passkey" and n["level"] == "warn"
    assert n["title"] == "Passkey om te ontgrendelen gekoppeld: iPhone van Jonas"
    assert "zonder master password" in n["detail"] and "Ontgrendelen met een passkey" in n["detail"]

    await ntfy_box.drain()
    [msg] = [m for m in ntfy_box.sent if m["title"].startswith("Passkey")]
    assert msg["title"] == "Passkey om een kluis te ontgrendelen gekoppeld" and msg["priority"] == 3
    assert msg["click"] == "http://testserver/vault/settings"
    assert msg["sequence_id"] == "vaultx-passkey-ontgrendelen" and "melding" in msg["tags"]
    assert "iPhone" not in msg["message"] and "jonas" not in msg["message"].lower()

    # Weer verwijderd: de melding blijft, maar zegt dat het in orde is.
    assert (await c.delete_(f"{BASE}/{added['id']}")).status_code == 204
    [n] = (await c.get(NOTICES)).json()["notices"]
    assert n["level"] == "info" and n["detail"].endswith("Intussen weer verwijderd.")

    assert (await c.post(f"{NOTICES}/dismiss", headers={"x-vaultx-csrf": "1"})).status_code == 204
    assert await _kinds(c) == []
    other = await make_client()
    await enroll(other, "carol")
    await add_passkey(c, account, SoftKey(uv=True), name="Laptop")
    assert await _kinds(c) == ["passkey"] and await _kinds(other) == []
