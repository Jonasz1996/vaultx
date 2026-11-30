"""Backlog 24: noodtoegang, een vertrouwd persoon kan na een wachttijd je kluis bekijken."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.db import get_sessionmaker
from app.models import VaultEmergencyAccess
from tests.bw_crypto import decrypt, encrypt, unwrap_with, wrap_for
from tests.test_vault_orgs import _person

BASE = "/api/v1/me/vault/emergency"


async def _grant(owner, owner_account, grantee_email: str, wait_days: int = 7):
    cand = (await owner.get(f"{BASE}/lookup", params={"email": grantee_email})).json()
    body = {
        "grantee_id": cand["user_id"],
        "wait_days": wait_days,
        "key_encrypted": wrap_for(cand["public_key"], owner_account.user_key),
        "fingerprint": cand["fingerprint"],
    }
    r = await owner.post_json(BASE, body)
    assert r.status_code == 201, r.text
    return r.json()["id"], cand


async def test_emergency_access_flow(make_client):
    jonas, jonas_acc, _, jonas_bw = await _person(make_client, "jonas", [])
    bob, bob_acc, bob_pl, _ = await _person(make_client, "bob", [])
    carl, _, _, _ = await _person(make_client, "carl", [])
    secret = encrypt(b"pve-root-geheim", jonas_acc.user_key[:32], jonas_acc.user_key[32:])
    r = await jonas.post(
        "/api/ciphers",
        json={"type": 1, "name": secret, "login": {"password": secret}},
        headers=jonas_bw,
    )
    assert r.status_code == 200, r.text

    # Zoeken: enkel bestaande kluizen, niet jezelf.
    assert (await jonas.get(f"{BASE}/lookup", params={"email": "niemand@example.com"})).status_code == 404
    assert (await jonas.get(f"{BASE}/lookup", params={"email": "jonas@example.com"})).status_code == 422

    # Verkeerde vingerafdruk of wachttijd: geweigerd.
    cand = (await jonas.get(f"{BASE}/lookup", params={"email": "bob@example.com"})).json()
    assert len(cand["phrase"]) == 24
    bad = {
        "grantee_id": cand["user_id"],
        "wait_days": 7,
        "key_encrypted": "4.xxxxxxxxxx",
        "fingerprint": "0" * 64,
    }
    assert (await jonas.post_json(BASE, bad)).status_code == 422
    assert (
        await jonas.post_json(BASE, {**bad, "fingerprint": cand["fingerprint"], "wait_days": 0})
    ).status_code == 422

    row_id, _ = await _grant(jonas, jonas_acc, "bob@example.com", wait_days=2)
    mine = (await jonas.get(BASE)).json()
    assert [g["email"] for g in mine["granted"]] == ["bob@example.com"] and mine["trusted"] == []
    theirs = (await bob.get(BASE)).json()
    assert theirs["trusted"][0]["status"] == "confirmed" and theirs["trusted"][0]["key_valid"]

    # Zonder aanvraag of tijdens de wachttijd: niets te zien.
    assert (await bob.get(f"{BASE}/{row_id}/vault")).status_code == 403
    assert (await bob.post_json(f"{BASE}/{row_id}/request", {})).status_code == 200
    r = await bob.get(f"{BASE}/{row_id}/vault")
    assert r.status_code == 403 and "Nog niet goedgekeurd" in r.text
    granted = (await jonas.get(BASE)).json()["granted"][0]
    assert granted["status"] == "requested" and granted["auto_approve_at"]

    # Jonas weigert; bob vraagt opnieuw, Jonas keurt goed.
    assert (await jonas.post_json(f"{BASE}/{row_id}/decision", {"approve": False})).status_code == 200
    assert (await bob.get(BASE)).json()["trusted"][0]["status"] == "confirmed"
    await bob.post_json(f"{BASE}/{row_id}/request", {})
    # Enkel de eigenaar beslist.
    assert (await bob.post_json(f"{BASE}/{row_id}/decision", {"approve": True})).status_code == 404
    assert (await jonas.post_json(f"{BASE}/{row_id}/decision", {"approve": True})).status_code == 200

    r = await bob.get(f"{BASE}/{row_id}/vault")
    assert r.status_code == 200, r.text
    data = r.json()
    user_key = unwrap_with(bob_acc, bob_pl["private_key"], data["key_encrypted"])
    assert user_key == jonas_acc.user_key
    [item] = data["ciphers"]
    assert decrypt(item["login"]["password"], user_key[:32], user_key[32:]) == b"pve-root-geheim"

    # Een derde ziet niets.
    assert (await carl.get(f"{BASE}/{row_id}/vault")).status_code == 404

    # Intrekken: weg voor bob.
    assert (await jonas.delete_(f"{BASE}/{row_id}")).status_code == 204
    assert (await bob.get(f"{BASE}/{row_id}/vault")).status_code == 404
    assert (await bob.get(BASE)).json()["trusted"] == []


async def test_emergency_access_after_wait(make_client):
    jonas, jonas_acc, _, _ = await _person(make_client, "jonas", [])
    bob, _, _, _ = await _person(make_client, "bob", [])
    row_id, _ = await _grant(jonas, jonas_acc, "bob@example.com", wait_days=3)
    await bob.post_json(f"{BASE}/{row_id}/request", {})
    async with get_sessionmaker()() as db:
        row = await db.get(VaultEmergencyAccess, row_id)
        row.requested_at = datetime.now(UTC) - timedelta(days=3, minutes=1)
        await db.commit()
    assert (await jonas.get(BASE)).json()["granted"][0]["status"] == "approved"
    assert (await bob.get(f"{BASE}/{row_id}/vault")).status_code == 200
    # Ook daarna kan de eigenaar de deur weer dichtdoen.
    assert (await jonas.post_json(f"{BASE}/{row_id}/decision", {"approve": False})).status_code == 200
    assert (await bob.get(f"{BASE}/{row_id}/vault")).status_code == 403

    # Nieuw sleutelpaar bij de vertrouwde persoon: opnieuw bevestigen nodig.
    async with get_sessionmaker()() as db:
        row = await db.get(VaultEmergencyAccess, row_id)
        row.grantee_key_fingerprint = "f" * 64
        row.status = "approved"
        await db.commit()
    assert (await jonas.get(BASE)).json()["granted"][0]["key_valid"] is False
    assert (await bob.get(f"{BASE}/{row_id}/vault")).status_code == 422
    # Opnieuw bevestigen (zelfde persoon) werkt de sleutel bij.
    await _grant(jonas, jonas_acc, "bob@example.com", wait_days=3)
    assert (await jonas.get(BASE)).json()["granted"][0]["key_valid"] is True
