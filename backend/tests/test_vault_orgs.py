"""Gedeelde kluizen (idee 1, deel 1): aanzetten, leden bevestigen, collecties per team en wat de
Bitwarden-clients bij een sync krijgen."""

from __future__ import annotations

import os

from app.core.db import get_sessionmaker
from app.models import VaultCipher, VaultCipherCollection
from tests.bw_crypto import encrypt, new_enrollment, unwrap_with, wrap_for
from tests.test_vault import token

BASE = "/api/v1/me/vault/orgs"
PASSWORD = "correct horse battery staple"


async def _person(make_client, sub: str, groups: list[str]):
    c = await make_client()
    await c.login(sub, groups=groups)
    account, payload = new_enrollment(f"{sub}@example.com", PASSWORD)
    assert (await c.post_json("/api/v1/me/vault", payload)).status_code == 201
    r = await token(c, account.email, account.password_hash, f"dev-{sub}")
    assert r.status_code == 200, r.text
    bw = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return c, account, payload, bw


def _enc(org_key: bytes, text: str) -> str:
    return encrypt(text.encode(), org_key[:32], org_key[32:])


async def _org_cipher(org_id: str, org_key: bytes, name: str, collection_ids: list[str]) -> str:
    async with get_sessionmaker()() as db:
        c = VaultCipher(organization_id=org_id, type=1, data={"name": _enc(org_key, name), "login": {}})
        db.add(c)
        await db.flush()
        for col in collection_ids:
            db.add(VaultCipherCollection(cipher_id=c.id, collection_id=col))
        await db.commit()
        return str(c.id)


async def test_shared_vault_per_team(admin, make_client):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    team = (
        await admin.post_json(f"/api/v1/organizations/{org['id']}/teams", {"slug": "ops", "name": "Ops"})
    ).json()
    olga, olga_acc, olga_pl, olga_bw = await _person(make_client, "olga", ["vaultx:acme:admin"])
    bob, bob_acc, bob_pl, bob_bw = await _person(make_client, "bob", ["vaultx:acme/ops"])
    carl, carl_acc, carl_pl, carl_bw = await _person(make_client, "carl", ["vaultx:acme"])

    [view] = (await olga.get(BASE)).json()
    assert view["enabled"] is False and view["can_manage"] and not view["has_key"]

    # Aanzetten: de organisatiesleutel komt versleuteld voor olga zelf uit de browser.
    org_key = os.urandom(64)
    body = {"key": wrap_for(olga_pl["public_key"], org_key), "collection_name": _enc(org_key, "Algemeen")}
    assert (await bob.post_json(f"{BASE}/{org['id']}", body)).status_code == 403
    assert (await olga.post_json(f"{BASE}/{org['id']}", {**body, "key": "2.a|b|c"})).status_code == 422
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 204
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 422

    [view] = (await olga.get(BASE)).json()
    assert view["enabled"] and view["has_key"]
    assert unwrap_with(olga_acc, olga_pl["private_key"], view["key"]) == org_key
    members = {m["name"].lower(): m for m in view["members"]}
    assert members["bob"]["public_key"] == bob_pl["public_key"] and not members["bob"]["confirmed"]
    assert members["olga"]["confirmed"]
    assert {t["name"] for t in view["teams"]} == {"Ops"}
    [general] = view["collections"]

    # Bob ziet niets tot hij bevestigd is; een lid kan niet bevestigen.
    sync = (await bob.get("/api/sync", headers=bob_bw)).json()
    assert sync["profile"]["organizations"] == [] and sync["collections"] == []
    for who, pl in (("bob", bob_pl), ("carl", carl_pl)):
        uid = members[who]["user_id"]
        r = await bob.post_json(
            f"{BASE}/{org['id']}/members/{uid}/confirm", {"key": wrap_for(pl["public_key"], org_key)}
        )
        assert r.status_code == 403
        r = await olga.post_json(
            f"{BASE}/{org['id']}/members/{uid}/confirm", {"key": wrap_for(pl["public_key"], org_key)}
        )
        assert r.status_code == 204, r.text

    # Collectie "Servers" enkel voor team Ops, alleen lezen.
    r = await olga.post_json(
        f"{BASE}/{org['id']}/collections",
        {"name": _enc(org_key, "Servers"), "access": [{"team_id": team["id"], "read_only": True}]},
    )
    assert r.status_code == 201, r.text
    servers = r.json()["id"]
    bad = {
        "name": _enc(org_key, "x"),
        "access": [{"team_id": team["id"], "user_id": members["bob"]["user_id"]}],
    }
    assert (await olga.post_json(f"{BASE}/{org['id']}/collections", bad)).status_code == 422

    in_servers = await _org_cipher(org["id"], org_key, "pve root", [servers])
    in_general = await _org_cipher(org["id"], org_key, "wifi", [general["id"]])

    # Bob (team Ops): de organisatie met zijn eigen versleutelde sleutel, enkel Servers, alleen lezen.
    sync = (await bob.get("/api/sync", headers=bob_bw)).json()
    [o] = sync["profile"]["organizations"]
    assert o["id"] == org["id"] and o["type"] == 2 and o["status"] == 2
    assert unwrap_with(bob_acc, bob_pl["private_key"], o["key"]) == org_key
    assert [c["id"] for c in sync["collections"]] == [servers]
    assert sync["collections"][0]["readOnly"] is True
    [item] = [x for x in sync["ciphers"] if x["organizationId"]]
    assert item["id"] == in_servers and item["collectionIds"] == [servers]
    assert item["edit"] is False and item["viewPassword"] is True
    cols = (await bob.get("/api/collections", headers=bob_bw)).json()["data"]
    assert [c["id"] for c in cols] == [servers]

    # Carl (lid zonder team): de organisatie, maar geen collecties of items.
    sync = (await carl.get("/api/sync", headers=carl_bw)).json()
    assert len(sync["profile"]["organizations"]) == 1
    assert sync["collections"] == [] and not [x for x in sync["ciphers"] if x["organizationId"]]

    # Olga (beheerder): alles, mag bewerken.
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    assert sync["profile"]["organizations"][0]["type"] == 1
    assert {c["id"] for c in sync["collections"]} == {servers, general["id"]}
    org_items = {x["id"]: x for x in sync["ciphers"] if x["organizationId"]}
    assert set(org_items) == {in_servers, in_general} and all(x["edit"] for x in org_items.values())

    # Bob uit het team (Authentik-groep weg): Servers en het item verdwijnen bij de volgende login.
    await bob.login("bob", groups=["vaultx:acme"])
    sync = (await bob.get("/api/sync", headers=bob_bw)).json()
    assert sync["collections"] == [] and not [x for x in sync["ciphers"] if x["organizationId"]]

    # Collectie verwijderen: het item blijft voor beheerders.
    assert (
        await olga.delete(f"{BASE}/{org['id']}/collections/{servers}", headers=olga.mutating_headers())
    ).status_code == 204
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    assert {x["id"] for x in sync["ciphers"] if x["organizationId"]} == {in_servers, in_general}


async def test_personal_vault_unaffected_and_not_a_member(admin, make_client):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    olga, _, olga_pl, olga_bw = await _person(make_client, "olga", ["vaultx:acme:owner"])
    org_key = os.urandom(64)
    body = {"key": wrap_for(olga_pl["public_key"], org_key), "collection_name": _enc(org_key, "Algemeen")}
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 204

    # Een buitenstaander met een kluis kan niet bevestigd worden en ziet niets.
    eve, _, eve_pl, eve_bw = await _person(make_client, "eve", [])
    me = (await eve.get("/api/v1/me")).json()
    r = await olga.post_json(
        f"{BASE}/{org['id']}/members/{me['id']}/confirm", {"key": wrap_for(eve_pl["public_key"], org_key)}
    )
    assert r.status_code == 422
    assert (await eve.get(BASE)).json() == []
    assert (await eve.get("/api/sync", headers=eve_bw)).json()["profile"]["organizations"] == []

    # Het eigen persoonlijke item blijft persoonlijk.
    r = await olga.post(
        "/api/ciphers",
        json={"type": 2, "name": encrypt(b"n", os.urandom(32), os.urandom(32)), "secureNote": {"type": 0}},
        headers=olga_bw,
    )
    assert r.status_code == 200, r.text
    assert r.json()["organizationId"] is None


async def test_plugin_off_hides_shared_vaults_without_deleting(admin, make_client):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    olga, olga_acc, olga_pl, olga_bw = await _person(make_client, "olga", ["vaultx:acme:admin"])
    org_key = os.urandom(64)
    body = {"key": wrap_for(olga_pl["public_key"], org_key), "collection_name": _enc(org_key, "Algemeen")}
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 204
    [view] = (await olga.get(BASE)).json()
    item = await _org_cipher(org["id"], org_key, "wifi", [view["collections"][0]["id"]])

    def org_items(sync):
        return [x["id"] for x in sync["ciphers"] if x["organizationId"]]

    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    assert org_items(sync) == [item]

    changes = {"changes": {"gedeelde-kluizen": False}}
    r = await admin.request("PUT", "/api/v1/plugins", json=changes, headers=admin.mutating_headers())
    assert r.status_code == 200, r.text
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    assert sync["profile"]["organizations"] == [] and sync["collections"] == [] and org_items(sync) == []
    assert (await olga.get(BASE)).status_code == 404
    assert (await olga.get("/api/collections", headers=olga_bw)).json()["data"] == []

    changes = {"changes": {"gedeelde-kluizen": None}}
    await admin.request("PUT", "/api/v1/plugins", json=changes, headers=admin.mutating_headers())
    sync = (await olga.get("/api/sync", headers=olga_bw)).json()
    assert org_items(sync) == [item] and len(sync["profile"]["organizations"]) == 1


async def test_removed_member_must_be_confirmed_again(admin, make_client):
    """Backlog 156: wie een beheerder uit de organisatie haalt, verliest ook de bewaarde sleutel en
    zijn eigen toegang tot collecties, zoals bij Bitwarden. Een groepssync uit Authentik laat de
    sleutel staan."""
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    olga, olga_acc, olga_pl, olga_bw = await _person(make_client, "olga", ["vaultx:acme:admin"])
    bob, bob_acc, bob_pl, bob_bw = await _person(make_client, "bob", ["vaultx:acme"])
    carl, carl_acc, carl_pl, carl_bw = await _person(make_client, "carl", [])
    carl_id = (await carl.get("/api/v1/me")).json()["id"]
    members_url = f"/api/v1/organizations/{org['id']}/members"
    r = await admin.post_json(members_url, {"user_id": carl_id, "role": "member"})
    assert r.status_code == 201, r.text
    carl_membership = r.json()["id"]

    org_key = os.urandom(64)
    body = {"key": wrap_for(olga_pl["public_key"], org_key), "collection_name": _enc(org_key, "Algemeen")}
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 204
    [view] = (await olga.get(BASE)).json()
    ids = {m["name"].lower(): m["user_id"] for m in view["members"]}
    for who, pl in (("bob", bob_pl), ("carl", carl_pl)):
        r = await olga.post_json(
            f"{BASE}/{org['id']}/members/{ids[who]}/confirm", {"key": wrap_for(pl["public_key"], org_key)}
        )
        assert r.status_code == 204, r.text
    r = await olga.post_json(
        f"{BASE}/{org['id']}/collections",
        {"name": _enc(org_key, "Carl"), "access": [{"user_id": carl_id, "read_only": False}]},
    )
    assert r.status_code == 201, r.text
    carls = r.json()["id"]
    sync = (await carl.get("/api/sync", headers=carl_bw)).json()
    assert len(sync["profile"]["organizations"]) == 1 and [c["id"] for c in sync["collections"]] == [carls]
    before = (await carl.get("/api/accounts/revision-date", headers=carl_bw)).json()

    # Weg uit de organisatie: geen sleutel meer, geen eigen collectietoegang, de apps synchroniseren.
    r = await olga.request("DELETE", f"{members_url}/{carl_membership}", headers=olga.mutating_headers())
    assert r.status_code == 204, r.text
    assert (await carl.get("/api/accounts/revision-date", headers=carl_bw)).json() > before
    sync = (await carl.get("/api/sync", headers=carl_bw)).json()
    assert sync["profile"]["organizations"] == [] and sync["collections"] == []
    [view] = (await olga.get(BASE)).json()
    [col] = [c for c in view["collections"] if c["id"] == carls]
    assert col["access"] == []

    async def audit(action: str) -> list[dict]:
        params = {"organization_id": org["id"], "action": action}
        return (await admin.get("/api/v1/audit", params=params)).json()["items"]

    revoked = await audit("vault.org_key")
    assert [(e["action"], e["target_id"]) for e in revoked] == [("vault.org_key_revoke", carl_id)]
    assert (await audit("membership.deleted"))[0]["details"]["vault_key_removed"] is True

    # Terug in de organisatie: eerst opnieuw bevestigen, zoals bij Bitwarden.
    assert (await admin.post_json(members_url, {"user_id": carl_id, "role": "member"})).status_code == 201
    [view] = (await olga.get(BASE)).json()
    assert {m["name"].lower(): m["confirmed"] for m in view["members"]}["carl"] is False
    assert (await carl.get("/api/sync", headers=carl_bw)).json()["profile"]["organizations"] == []
    r = await olga.post_json(
        f"{BASE}/{org['id']}/members/{carl_id}/confirm", {"key": wrap_for(carl_pl["public_key"], org_key)}
    )
    assert r.status_code == 204, r.text
    assert len((await carl.get("/api/sync", headers=carl_bw)).json()["profile"]["organizations"]) == 1

    # Bob valt even uit zijn Authentik-groep: geen toegang, maar de sleutel blijft staan.
    await bob.login("bob", groups=[])
    assert (await bob.get("/api/sync", headers=bob_bw)).json()["profile"]["organizations"] == []
    await bob.login("bob", groups=["vaultx:acme"])
    [o] = (await bob.get("/api/sync", headers=bob_bw)).json()["profile"]["organizations"]
    assert unwrap_with(bob_acc, bob_pl["private_key"], o["key"]) == org_key
