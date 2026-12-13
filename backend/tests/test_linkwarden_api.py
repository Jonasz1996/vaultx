"""Backlog 262 (plugin links-linkwarden): de Linkwarden-extensie bewaart in Links, met een eigen sleutel.

De verzoeken hieronder zijn die van de officiële extensie (apps/extension in de repo van Linkwarden):
collecties, tags (met /config voor de versie), /search?searchQueryString=url:..., POST /links met
collection {id, ownerId, name} of enkel {name}, en POST /archives/{id}?format=0 met een screenshot.
"""

from __future__ import annotations

import base64
from uuid import UUID

from app.services.linkwarden_api import num, uuid_range
from tests.test_link_archive import _plugins

LW = "/api/linkwarden/api/v1"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


async def _key(c, name: str = "Linkwarden-extensie") -> str:
    r = await c.post_json("/api/v1/links/linkwarden/keys", {"name": name, "expires_in_days": 365})
    assert r.status_code == 201, r.text
    assert r.json()["token"].startswith("vxl_")
    return r.json()["token"]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_numbers_fit_javascript_and_find_back_their_uuid():
    u = UUID("12345678-9abc-4def-8123-456789abcdef")
    n = num(u)
    assert n == 0x123456789ABC and n < 2**53
    lo, hi = uuid_range(n)
    assert lo <= u <= hi and str(lo).startswith("12345678-9abc-0000")


async def test_extension_saves_links_with_its_own_key(admin, make_client):
    # Uit (standaard): 404, ook zonder sleutel.
    assert (await admin.get(f"{LW}/collections")).status_code == 404
    assert (await admin.get("/api/v1/links/linkwarden/keys")).status_code == 404
    await _plugins(admin, links_linkwarden=True)

    # Een collectie en een tag in VaultX.
    work = (await admin.post_json("/api/v1/links/collections", {"name": "Werk"})).json()
    docs = (
        await admin.post_json("/api/v1/links/collections", {"name": "Docs", "parent_id": work["id"]})
    ).json()
    await admin.post_json("/api/v1/links", {"url": "https://example.com/oud", "tags": ["lezen"]})

    token = await _key(admin)
    ext = await make_client()  # de extensie: geen sessie, enkel de sleutel

    # Zonder (geldige) sleutel: 401 in de vorm van Linkwarden.
    r = await ext.get(f"{LW}/collections")
    assert r.status_code == 401 and "Linkwarden-extensie" in r.json()["response"]
    r = await ext.get(f"{LW}/collections", headers=_auth("vxl_fout"))
    assert r.status_code == 401 and "response" in r.json()
    # Een dashboardsleutel werkt hier niet, en een extensiesleutel niet op /api/v1/stats.
    dash = (await admin.post_json("/api/v1/me/api-keys", {"name": "Dashboard"})).json()["token"]
    assert (await ext.get(f"{LW}/collections", headers=_auth(dash))).status_code == 401
    assert (await ext.get("/api/v1/stats", headers=_auth(token))).status_code == 401
    # Aanmelden met wachtwoord kan niet: de extensie toont de tekst.
    r = await ext.post(f"{LW}/session", json={"username": "admin", "password": "x", "sessionName": "Browser"})
    assert r.status_code == 401 and "API Key" in r.json()["response"]

    h = _auth(token)
    cols = (await ext.get(f"{LW}/collections", headers=h)).json()["response"]
    by_name = {c["name"]: c for c in cols}
    assert set(by_name) == {"Werk", "Docs"}
    assert (
        by_name["Docs"]["parentId"] == by_name["Werk"]["id"] and by_name["Docs"]["parent"]["name"] == "Werk"
    )
    assert isinstance(by_name["Werk"]["id"], int) and by_name["Werk"]["ownerId"] == by_name["Docs"]["ownerId"]
    me = (await ext.get(f"{LW}/users/me", headers=h)).json()["response"]
    assert me["id"] == by_name["Werk"]["ownerId"] and me["username"] == "admin"
    config = (await ext.get(f"{LW}/config", headers=h)).json()["response"]
    assert config["INSTANCE_VERSION"] is None  # de extensie haalt de tags dan zonder pagina's op
    tags = (await ext.get(f"{LW}/tags", params={"sort": 2}, headers=h)).json()["response"]
    assert [(t["name"], t["_count"]["links"]) for t in tags] == [("lezen", 1)]

    # Bestaat deze pagina al? (zo zet de extensie haar badge)
    found = await ext.get(
        f"{LW}/search", params={"sort": 0, "searchQueryString": "url:https://example.com/oud/"}, headers=h
    )
    assert found.status_code == 200 and len(found.json()["data"]["links"]) == 1
    none = await ext.get(
        f"{LW}/search", params={"searchQueryString": "url:https://example.com/nieuw"}, headers=h
    )
    assert none.json()["data"]["links"] == []

    # Bewaren in een gekozen collectie, met een bestaande en een nieuwe tag.
    body = {
        "url": "https://example.com/nieuw",
        "name": "Nieuw",
        "description": "uit de extensie",
        "collection": {"id": by_name["Docs"]["id"], "ownerId": by_name["Docs"]["ownerId"], "name": "Docs"},
        "tags": [{"id": tags[0]["id"], "name": "lezen"}, {"name": "later"}],
    }
    r = await ext.post(f"{LW}/links", json=body, headers=h)
    assert r.status_code == 200, r.text
    made = r.json()["response"]
    assert made["collectionId"] == by_name["Docs"]["id"] and made["collection"]["name"] == "Docs"
    assert sorted(t["name"] for t in made["tags"]) == ["later", "lezen"] and isinstance(made["id"], int)
    link = (await admin.get("/api/v1/links", params={"q": "Nieuw"})).json()["items"][0]
    assert link["collection_id"] == docs["id"] and link["description"] == "uit de extensie"
    assert num(UUID(link["id"])) == made["id"]

    # Enkel een naam: "Unorganized" (de standaard van de extensie) = zonder collectie, een andere naam die
    # nog niet bestaat = een nieuwe collectie, een bestaande naam = die collectie.
    r = await ext.post(
        f"{LW}/links",
        json={
            "url": "https://example.com/a",
            "name": "A",
            "description": "",
            "collection": {"name": "Unorganized"},
            "tags": [],
        },
        headers=h,
    )
    assert r.status_code == 200 and r.json()["response"]["collectionId"] is None
    a_id = r.json()["response"]["id"]
    r = await ext.post(
        f"{LW}/links",
        json={
            "url": "https://example.com/b",
            "name": "B",
            "description": "",
            "collection": {"name": "Recepten"},
            "tags": [],
        },
        headers=h,
    )
    recepten = r.json()["response"]["collection"]
    assert recepten["name"] == "Recepten" and recepten["parentId"] is None
    r = await ext.post(
        f"{LW}/links",
        json={
            "url": "https://example.com/c",
            "name": "C",
            "description": "",
            "collection": {"name": "werk"},
            "tags": [],
        },
        headers=h,
    )
    assert r.json()["response"]["collectionId"] == by_name["Werk"]["id"]
    # Een collectie die niet (meer) bestaat, of een adres dat geen http(s) is: de fout als tekst.
    r = await ext.post(
        f"{LW}/links",
        json={
            "url": "https://example.com/d",
            "name": "D",
            "description": "",
            "collection": {"id": 1, "name": "Weg"},
        },
        headers=h,
    )
    assert r.status_code == 422 and "bestaat niet" in r.json()["response"]
    r = await ext.post(
        f"{LW}/links", json={"url": "javascript:alert(1)", "name": "", "description": ""}, headers=h
    )
    assert r.status_code == 422 and "http" in r.json()["response"]

    # Een screenshot uit de browser bij de link (format 0 = png).
    r = await ext.post(
        f"{LW}/archives/{made['id']}",
        params={"format": 0},
        files={"file": ("screenshot.png", PNG, "image/png")},
        headers=h,
    )
    assert r.status_code == 200, r.text
    shot = await admin.get(f"/api/v1/links/{link['id']}/archives/screenshot")
    assert shot.status_code == 200 and shot.content == PNG
    r = await ext.post(
        f"{LW}/archives/{made['id']}",
        params={"format": 0},
        files={"file": ("x.png", b"<svg/>", "image/png")},
        headers=h,
    )
    assert r.status_code == 422
    r = await ext.post(
        f"{LW}/archives/{made['id']}",
        params={"format": 4},
        files={"file": ("x.html", b"<html>", "text/html")},
        headers=h,
    )
    assert r.status_code == 422

    # Wijzigen en verwijderen (bladwijzers synchroniseren in de extensie).
    r = await ext.put(
        f"{LW}/links/{made['id']}", json={"name": "Nieuwe naam", "tags": [{"name": "x"}]}, headers=h
    )
    assert r.status_code == 200 and r.json()["response"]["name"] == "Nieuwe naam"
    assert [t["name"] for t in r.json()["response"]["tags"]] == ["x"]
    r = await ext.delete(f"{LW}/links/{made['id']}", headers=h)
    assert r.status_code == 200 and r.json()["response"]["id"] == made["id"]
    assert (await ext.delete(f"{LW}/links/{made['id']}", headers=h)).status_code == 404

    # Iemand anders ziet niets van admin, ook niet met een eigen sleutel.
    bob = await make_client()
    await bob.login("bob")
    bob_token = await _key(bob)
    assert (await ext.get(f"{LW}/collections", headers=_auth(bob_token))).json()["response"] == []
    r = await ext.put(f"{LW}/links/{a_id}", json={"name": "x"}, headers=_auth(bob_token))
    assert r.status_code == 404
    assert (await ext.delete(f"{LW}/links/{a_id}", headers=_auth(bob_token))).status_code == 404

    # Afmelden in de extensie laat de sleutel geldig; intrekken in VaultX niet.
    assert (await ext.delete(f"{LW}/session", headers=h)).status_code == 200
    assert (await ext.get(f"{LW}/collections", headers=h)).status_code == 200
    keys = (await admin.get("/api/v1/links/linkwarden/keys")).json()
    assert [k["name"] for k in keys] == ["Linkwarden-extensie"] and keys[0]["prefix"].startswith("vxl_")
    # De lijst met dashboardsleutels toont enkel die soort.
    assert [k["name"] for k in (await admin.get("/api/v1/me/api-keys")).json()] == ["Dashboard"]
    assert (await admin.delete_(f"/api/v1/links/linkwarden/keys/{keys[0]['id']}")).status_code == 204
    assert (await ext.get(f"{LW}/collections", headers=h)).status_code == 401

    # Auditlog: via de extensie, met de soort van het archief.
    audit = (await admin.get("/api/v1/audit", params={"action": "links.link.", "limit": 50})).json()["items"]
    actions = [(a["action"], a["details"].get("via"), a["details"].get("soort")) for a in audit]
    assert ("links.link.create", "linkwarden", None) in actions
    assert ("links.link.upload", None, "screenshot") in actions
    assert token not in str(audit)

    # Plugin uit: weer 404, ook met een sleutel.
    await _plugins(admin, links_linkwarden=False)
    assert (await ext.get(f"{LW}/collections", headers=_auth(bob_token))).status_code == 404
