"""Backlog 164: paden die de Bitwarden-apps van 2026 aanroepen en VaultX eerst niet kende."""

from __future__ import annotations

import base64
import os
import uuid
from datetime import UTC, datetime

from app.core.db import get_sessionmaker
from app.models import VaultCipher
from tests.bw_crypto import wrap_for
from tests.test_vault import bearer, enroll
from tests.test_vault_orgs import BASE, _enc, _org_cipher, _person


async def test_verify_password_counts_like_a_login(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account)

    r = await c.post(
        "/api/accounts/verify-password", json={"masterPasswordHash": account.password_hash}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"object": "masterPasswordPolicy"}

    wrong = base64.b64encode(os.urandom(32)).decode()
    r = await c.post("/api/accounts/verify-password", json={"masterPasswordHash": wrong}, headers=h)
    assert r.status_code == 400
    assert r.json()["message"] == "Master password is onjuist"
    assert (
        await c.post("/api/accounts/verify-password", json={"masterPasswordHash": wrong})
    ).status_code == 401

    audit = (await admin.get("/api/v1/audit", params={"action": "vault.password.verify"})).json()["items"]
    assert sorted(e["outcome"] for e in audit) == ["failure", "success"]


async def test_password_hint_says_the_same_for_every_address(make_client):
    c = await make_client()
    await enroll(c, "jonas")
    answers = []
    for email in ("jonas@example.com", "nobody@example.com"):
        r = await c.post("/api/accounts/password-hint", json={"email": email})
        assert r.status_code == 400
        answers.append(r.json()["message"])
    assert answers[0] == answers[1] and "geen hint" in answers[0]


async def test_push_token_is_accepted_and_known_device_is_always_no(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    h = await bearer(c, account, identifier="dev-9")
    for path in ("token", "clear-token"):
        for method in ("PUT", "POST"):
            r = await c.request(
                method, f"/api/devices/identifier/dev-9/{path}", json={"pushToken": "x"}, headers=h
            )
            assert r.status_code == 200, (path, method, r.text)
            assert r.content == b""
    r = await c.request("PUT", "/api/devices/identifier/dev-9/token", json={"pushToken": "x"})
    assert r.status_code == 401

    r = await c.get("/api/notifications", params={"pageSize": 50}, headers=h)
    assert r.status_code == 200 and r.json()["data"] == [] and r.json()["object"] == "list"

    # Een bekend toestel: zonder de plugin inloggen-met-apparaat toch "nee", zodat de apps die knop
    # niet tonen.
    email = base64.urlsafe_b64encode(account.email.encode()).decode().rstrip("=")
    r = await c.get(
        "/api/devices/knowndevice", headers={"X-Request-Email": email, "X-Device-Identifier": "dev-9"}
    )
    assert r.status_code == 200 and r.json() is False


async def test_organization_export_for_managers_only(admin, make_client):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    olga, olga_acc, olga_pl, olga_bw = await _person(make_client, "olga", ["vaultx:acme:admin"])
    bob, bob_acc, bob_pl, bob_bw = await _person(make_client, "bob", ["vaultx:acme"])
    org_key = os.urandom(64)
    body = {"key": wrap_for(olga_pl["public_key"], org_key), "collection_name": _enc(org_key, "Algemeen")}
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 204
    [view] = (await olga.get(BASE)).json()
    bob_id = next(m["user_id"] for m in view["members"] if m["name"].lower() == "bob")
    r = await olga.post_json(
        f"{BASE}/{org['id']}/members/{bob_id}/confirm", {"key": wrap_for(bob_pl["public_key"], org_key)}
    )
    assert r.status_code == 204, r.text
    general = view["collections"][0]["id"]
    kept = await _org_cipher(org["id"], org_key, "wifi", [general])
    trashed = await _org_cipher(org["id"], org_key, "oud", [])
    async with get_sessionmaker()() as db:
        cipher = await db.get(VaultCipher, trashed)
        cipher.deleted_at = datetime.now(UTC)
        await db.commit()

    r = await olga.get(f"/api/organizations/{org['id']}/export", headers=olga_bw)
    assert r.status_code == 200, r.text
    data = r.json()
    assert [c["id"] for c in data["collections"]] == [general]
    by_id = {x["id"]: x for x in data["ciphers"]}
    assert set(by_id) == {kept, trashed}
    assert by_id[kept]["collectionIds"] == [general] and by_id[kept]["deletedDate"] is None
    assert by_id[trashed]["deletedDate"] is not None  # de app laat die zelf weg
    assert all(x["organizationId"] == org["id"] for x in data["ciphers"])

    # Een gewoon lid mag de hele gedeelde kluis niet exporteren; een vreemde organisatie bestaat niet.
    r = await bob.get(f"/api/organizations/{org['id']}/export", headers=bob_bw)
    assert r.status_code == 403
    r = await olga.get(f"/api/organizations/{uuid.uuid4()}/export", headers=olga_bw)
    assert r.status_code == 404

    audit = (await admin.get("/api/v1/audit", params={"action": "vault.org_export"})).json()["items"]
    assert len(audit) == 1 and audit[0]["details"] == {"items": 1, "collections": 1}
