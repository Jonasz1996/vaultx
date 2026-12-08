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
    # De vingerafdrukzin rekent de webkluis zelf uit (backlog 187): de server stuurt er geen mee.
    assert "phrase" not in cand and len(cand["fingerprint"]) == 64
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


async def test_emergency_takeover(make_client):
    """Backlog 37: overnemen zet een nieuw master password, enkel als de eigenaar dat toestond."""
    from sqlalchemy import select

    from app.models import AuditLog, VaultAccount
    from tests.bw_crypto import master_key, master_password_hash, unwrap_user_key, wrap_user_key
    from tests.test_vault import token

    jonas, jonas_acc, _, jonas_bw = await _person(make_client, "jonas", [])
    bob, bob_acc, bob_pl, _ = await _person(make_client, "bob", [])
    carl, _, _, _ = await _person(make_client, "carl", [])
    row_id, cand = await _grant(jonas, jonas_acc, "bob@example.com", wait_days=1)
    await bob.post_json(f"{BASE}/{row_id}/request", {})
    await jonas.post_json(f"{BASE}/{row_id}/decision", {"approve": True})

    # Enkel bekijken toegestaan: overnemen geweigerd.
    assert (await bob.get(BASE)).json()["trusted"][0]["access_type"] == "view"
    r = await bob.get(f"{BASE}/{row_id}/takeover")
    assert r.status_code == 403 and "enkel om te bekijken" in r.text

    # Jonas staat overnemen toe: een lopende goedkeuring vervalt, bob moet opnieuw aanvragen.
    body = {
        "grantee_id": cand["user_id"],
        "wait_days": 1,
        "key_encrypted": wrap_for(cand["public_key"], jonas_acc.user_key),
        "fingerprint": cand["fingerprint"],
        "access_type": "takeover",
    }
    assert (await jonas.post_json(BASE, body)).status_code == 201
    trusted = (await bob.get(BASE)).json()["trusted"][0]
    assert trusted["access_type"] == "takeover" and trusted["status"] == "confirmed"
    assert (await bob.get(f"{BASE}/{row_id}/takeover")).status_code == 403
    await bob.post_json(f"{BASE}/{row_id}/request", {})
    await jonas.post_json(f"{BASE}/{row_id}/decision", {"approve": True})

    # Jonas had tweestapsverificatie op zijn kluis.
    async with get_sessionmaker()() as db:
        acc = await db.scalar(select(VaultAccount).where(VaultAccount.email == "jonas@example.com"))
        acc.two_factor_enabled_at = datetime.now(UTC)
        await db.commit()

    params = (await bob.get(f"{BASE}/{row_id}/takeover")).json()
    assert params["salt"] == "jonas@example.com" and params["kdf"] == 0
    user_key = unwrap_with(bob_acc, bob_pl["private_key"], params["key_encrypted"])
    assert user_key == jonas_acc.user_key
    new_pw = "nieuw wachtwoord voor jonas"
    mkey = master_key(new_pw, params["salt"], params["iterations"])
    takeover = {
        "master_password_hash": master_password_hash(mkey, new_pw),
        "user_key": wrap_user_key(mkey, user_key),
    }

    # Een derde of een kapotte sleutel: geweigerd.
    assert (await carl.post_json(f"{BASE}/{row_id}/takeover", takeover)).status_code == 404
    assert (
        await bob.post_json(f"{BASE}/{row_id}/takeover", {**takeover, "user_key": "geen-sleutel"})
    ).status_code == 422

    r = await bob.post_json(f"{BASE}/{row_id}/takeover", takeover)
    assert r.status_code == 200, r.text
    assert r.json()["email"] == "jonas@example.com"

    # Oude wachtwoord en oude sessies werken niet meer; het nieuwe wel, zonder tweede stap.
    assert (await jonas.get("/api/sync", headers=jonas_bw)).status_code == 401
    old = await token(jonas, "jonas@example.com", jonas_acc.password_hash, "dev-jonas-2")
    assert old.status_code == 400
    new = await token(bob, "jonas@example.com", master_password_hash(mkey, new_pw), "dev-bob-als-jonas")
    assert new.status_code == 200, new.text
    assert unwrap_user_key(mkey, new.json()["Key"]) == jonas_acc.user_key

    async with get_sessionmaker()() as db:
        acc = await db.scalar(select(VaultAccount).where(VaultAccount.email == "jonas@example.com"))
        assert acc.two_factor_enabled_at is None
        row = await db.get(VaultEmergencyAccess, row_id)
        assert row.taken_over_at is not None
        log = await db.scalar(select(AuditLog).where(AuditLog.action == "vault.emergency.takeover"))
        assert log is not None and log.details["two_factor_disabled"] is True
    granted = (await jonas.get(BASE)).json()["granted"][0]
    assert granted["taken_over_at"]
