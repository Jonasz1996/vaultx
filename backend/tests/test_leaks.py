"""Backlog 117: gelekte wachtwoorden onthouden (enkel item-ids) en melden via ntfy."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import VaultLeakCheck, VaultLeakMark
from app.services import leaks
from tests.bw_crypto import new_enrollment
from tests.test_plugins import _put
from tests.test_sso_migration import _cipher, _vault
from tests.test_vault import PASSWORD, bearer


async def _report(client, items: list[str], passwords: int = 3):
    return await client.request(
        "PUT",
        "/api/v1/password-health/leaks",
        json={"items": items, "passwords": passwords},
        headers=client.mutating_headers(),
    )


async def test_leaks_are_remembered_per_user_and_notified_once(admin, make_client, ntfy_box):
    account, h = await _vault(admin)
    nas = await _cipher(admin, account, h, name="NAS")
    router = await _cipher(admin, account, h, name="Router")
    bob = await make_client()
    await bob.login("bob")
    bob_account, bob_payload = new_enrollment("bob@example.com", PASSWORD)
    assert (await bob.post_json("/api/v1/me/vault", bob_payload)).status_code == 201
    theirs = await _cipher(bob, bob_account, await bearer(bob, bob_account), name="Van bob")

    # Nog nooit gecontroleerd: de webkluis mag meteen.
    state = (await admin.get("/api/v1/password-health/leaks")).json()
    assert state == {
        "checked_at": None,
        "passwords": 0,
        "enabled": True,
        "unreachable": None,
        "due": True,
        "items": [],
    }

    # Eerste controle: twee gelekt (en een item van iemand anders telt niet).
    r = await _report(admin, [nas, router, theirs])
    assert r.status_code == 200, r.text
    body = r.json()
    assert {i["cipher_id"] for i in body["items"]} == {nas, router}
    assert body["new"] == 2 and body["due"] is False and body["passwords"] == 3
    await ntfy_box.drain()
    [msg] = [m for m in ntfy_box.sent if m["title"] == "Gelekt wachtwoord in je kluis"]
    assert msg["priority"] == 3 and msg["click"].endswith("/vault")
    assert "2 nieuw gelekte wachtwoorden" in msg["message"] and "NAS" not in msg["message"]

    # Dezelfde stand opnieuw: niets nieuws, geen tweede melding.
    assert (await _report(admin, [router, nas])).json()["new"] == 0
    await ntfy_box.drain()
    assert ntfy_box.titles().count("Gelekt wachtwoord in je kluis") == 1

    # Router gewijzigd: niet meer gelekt. Een item in de prullenbak telt niet mee.
    body = (await _report(admin, [nas])).json()
    assert [i["cipher_id"] for i in body["items"]] == [nas] and body["resolved"] == 1
    assert (await admin.put(f"/api/ciphers/{nas}/delete", headers=h)).status_code in (200, 204)
    assert (await admin.get("/api/v1/password-health/leaks")).json()["items"] == []

    # Alles opgelost: één keer Opgelost.
    assert (await _report(admin, [])).json()["resolved"] == 1
    await ntfy_box.drain()
    assert "Opgelost: Gelekt wachtwoord in je kluis" in ntfy_box.titles()

    # Bob ziet enkel zijn eigen stand, en zijn lekken gaan niet naar ntfy (geen beheerder).
    assert (await bob.get("/api/v1/password-health/leaks")).json()["checked_at"] is None
    assert (await _report(bob, [theirs])).json()["new"] == 1
    await ntfy_box.drain()
    assert ntfy_box.titles().count("Gelekt wachtwoord in je kluis") == 1


async def test_check_due_after_a_day_and_bad_input(admin):
    account, h = await _vault(admin)
    nas = await _cipher(admin, account, h, name="NAS")
    assert (await _report(admin, [nas])).status_code == 200
    async with get_sessionmaker()() as db:
        assert [str(m.cipher_id) for m in (await db.scalars(select(VaultLeakMark))).all()] == [nas]
        old = datetime.now(UTC) - leaks.CHECK_EVERY - timedelta(minutes=1)
        await db.execute(update(VaultLeakCheck).values(checked_at=old))
        await db.commit()
    assert (await admin.get("/api/v1/password-health/leaks")).json()["due"] is True

    # Geen wachtwoorden of hashes: enkel ids.
    r = await admin.request(
        "PUT",
        "/api/v1/password-health/leaks",
        json={"items": ["geheim123"]},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 422


async def test_leaks_need_the_plugin_and_hibp(admin, monkeypatch):
    account, h = await _vault(admin)
    nas = await _cipher(admin, account, h, name="NAS")
    monkeypatch.setattr(get_settings(), "hibp_enabled", False)
    assert (await _report(admin, [nas])).status_code == 422
    # Uit: de webkluis controleert ook niet vanzelf.
    state = (await admin.get("/api/v1/password-health/leaks")).json()
    assert state["enabled"] is False and state["due"] is False
    monkeypatch.setattr(get_settings(), "hibp_enabled", True)
    assert (await _put(admin, {"wachtwoordgezondheid": False})).status_code == 200
    assert (await admin.get("/api/v1/password-health/leaks")).status_code == 404
    assert (await _report(admin, [nas])).status_code == 404


async def test_invuller_reads_leaked_items_with_its_token(admin, make_client):
    """De Invuller leest met het kluis-token welke items gelekt zijn (enkel ids), om te waarschuwen."""
    account, h = await _vault(admin)
    nas = await _cipher(admin, account, h, name="NAS")
    ext = await make_client()
    r = await ext.get("/api/vaultx/password-health/leaks", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"enabled": True, "checked_at": None, "items": []}

    assert (await _report(admin, [nas])).status_code == 200
    out = (await ext.get("/api/vaultx/password-health/leaks", headers=h)).json()
    assert out["items"] == [nas] and out["checked_at"]

    # Zonder token: niets.
    assert (await ext.get("/api/vaultx/password-health/leaks")).status_code == 401
    # Plugin uit: weg.
    await _put(admin, {"wachtwoordgezondheid": False})
    assert (await ext.get("/api/vaultx/password-health/leaks", headers=h)).status_code == 404
    await _put(admin, {"wachtwoordgezondheid": True})
