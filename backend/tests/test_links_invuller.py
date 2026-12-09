"""Backlog 211: VaultX Invuller bewaart een pagina in Links, met het kluis-token van de extensie.

De Invuller vraagt pas of een pagina al in Links staat als je zelf *Bewaren in Links* kiest (POST, zodat
het adres niet in de logs van de webserver komt), krijgt er de collecties en tags voor het formulier
bij, en bewaart of werkt bij. Zonder sessie van de browser: enkel het token, zoals bij de lokale login.
"""

from __future__ import annotations

from uuid import uuid4

from app.services.links import url_variants
from tests.test_vault import bearer, enroll

LOOKUP = "/api/vaultx/links/lookup"


async def _col(c, name: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links/collections", {"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _link(c, url: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links", {"url": url, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _lookup(ext, bw, url: str) -> dict:
    r = await ext.post(LOOKUP, json={"url": url}, headers=bw)
    assert r.status_code == 200, r.text
    return r.json()


def test_url_variants():
    assert url_variants("https://example.com") == ["https://example.com", "https://example.com/"]
    assert url_variants(" https://example.com/a/b/?x=1#top ") == [
        "https://example.com/a/b/?x=1",
        "https://example.com/a/b?x=1",
    ]
    assert url_variants("https://example.com/a#frag") == ["https://example.com/a", "https://example.com/a/"]
    # Geen andere hoofdletters, host of schema; wat urlsplit niet leest, blijft zoals het is.
    assert url_variants("https://Example.com/A") == ["https://Example.com/A", "https://Example.com/A/"]
    assert url_variants("mailto:jonas@example.com") == ["mailto:jonas@example.com"]
    assert url_variants("http://[::1") == ["http://[::1"]


async def test_lookup_save_and_update_with_the_extension_token(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")
    bw = await bearer(c, account)
    ext = await make_client()  # de extensie: enkel het token, geen sessie van de browser
    homelab = await _col(c, "Homelab")
    proxmox = await _col(c, "Proxmox", parent_id=homelab["id"])
    await _link(
        c,
        "https://wiki.example.com/start/",
        name="Wiki",
        tags=["docs", "homelab"],
        collection_id=homelab["id"],
    )
    await _link(c, "https://wiki.example.com/start#install", name="Wiki installeren")
    await _link(c, "https://other.example.com/", name="Ander", tags=["docs"])

    # Nog niet in Links: geen treffers, wel de collecties en de tags (meest gebruikt eerst).
    d = await _lookup(ext, bw, "https://new.example.com/page")
    assert d["items"] == []
    assert [(x["name"], x["parent_id"]) for x in d["collections"]] == [
        ("Homelab", None),
        ("Proxmox", homelab["id"]),
    ]
    assert d["tags"] == ["docs", "homelab"]

    # Al in Links: het exacte adres eerst, dan wat enkel in de / op het einde of het #-deel verschilt.
    items = (await _lookup(ext, bw, "https://wiki.example.com/start/"))["items"]
    assert [(i["name"], i["exact"]) for i in items] == [("Wiki", True), ("Wiki installeren", False)]
    assert items[0]["collection_id"] == homelab["id"]
    assert items[0]["tags"] == ["docs", "homelab"]
    items = (await _lookup(ext, bw, "https://wiki.example.com/start#faq"))["items"]
    assert sorted((i["name"], i["exact"]) for i in items) == [("Wiki", False), ("Wiki installeren", False)]
    # Andere hoofdletters in het pad, een andere host of een ander schema: niet dezelfde pagina.
    for url in (
        "https://wiki.example.com/Start/",
        "https://wiki2.example.com/start/",
        "http://wiki.example.com/start/",
    ):
        assert (await _lookup(ext, bw, url))["items"] == [], url

    # Bewaren: met collectie en tags, zichtbaar in de webinterface, auditregel met "via invuller".
    r = await ext.post(
        "/api/vaultx/links",
        json={
            "url": "https://new.example.com/page",
            "name": "Nieuwe pagina",
            "description": "Gemarkeerde tekst",
            "collection_id": proxmox["id"],
            "tags": ["#lezen", "docs"],
        },
        headers=bw,
    )
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["tags"] == ["docs", "lezen"] and new["exact"] is True
    web = (await c.get(f"/api/v1/links/{new['id']}")).json()
    assert (web["name"], web["description"], web["collection_id"]) == (
        "Nieuwe pagina",
        "Gemarkeerde tekst",
        proxmox["id"],
    )
    assert [i["id"] for i in (await _lookup(ext, bw, "https://new.example.com/page"))["items"]] == [new["id"]]
    audit = (await admin.get("/api/v1/audit", params={"action": "links.link.create", "limit": 50})).json()
    mine = [a for a in audit["items"] if a["target_id"] == new["id"]]
    assert len(mine) == 1 and mine[0]["details"]["via"] == "invuller", mine

    # Bijwerken: zonder collectie (expliciet leeg), andere tags, vastgepind; de rest blijft.
    r = await ext.patch(
        f"/api/vaultx/links/{new['id']}",
        json={"collection_id": None, "tags": ["later"], "pinned": True},
        headers=bw,
    )
    assert r.status_code == 200, r.text
    assert (r.json()["collection_id"], r.json()["tags"], r.json()["pinned"]) == (None, ["later"], True)
    web = (await c.get(f"/api/v1/links/{new['id']}")).json()
    assert (web["name"], web["collection_id"], web["tags"]) == ("Nieuwe pagina", None, ["later"])


async def test_own_links_only_token_and_plugin(make_client, admin):
    c = await make_client()
    account = await enroll(c, "jonas")
    bw = await bearer(c, account)
    mine = await _link(c, "https://wiki.example.com/", name="Wiki")
    ext = await make_client()

    other_c = await make_client()
    other = await enroll(other_c, "ander")
    other_bw = await bearer(other_c, other)
    theirs = await _col(other_c, "Van ander")

    # Iemand anders ziet de links van jonas niet en kan ze niet wijzigen; ook niet in zijn collectie.
    assert (await _lookup(ext, other_bw, "https://wiki.example.com/"))["items"] == []
    r = await ext.patch(f"/api/vaultx/links/{mine['id']}", json={"name": "Overgenomen"}, headers=other_bw)
    assert r.status_code == 404, r.text
    r = await ext.post(
        "/api/vaultx/links", json={"url": "https://x.example.com/", "collection_id": theirs["id"]}, headers=bw
    )
    assert r.status_code == 404, r.text
    r = await ext.patch(f"/api/vaultx/links/{uuid4()}", json={"name": "x"}, headers=bw)
    assert r.status_code == 404

    # Zonder token niets (ook niet met enkel de sessie van de browser); geen javascript:-links.
    assert (await ext.post(LOOKUP, json={"url": "https://wiki.example.com/"})).status_code == 401
    r = await c.post(LOOKUP, json={"url": "https://wiki.example.com/"}, headers=c.mutating_headers())
    assert r.status_code == 401
    r = await ext.post("/api/vaultx/links", json={"url": "javascript:alert(1)"}, headers=bw)
    assert r.status_code == 400 and "http" in r.json()["message"]
    assert (await ext.post(LOOKUP, json={"url": ""}, headers=bw)).status_code == 400

    # Plugin links uit: 404 met de reden, zoals de rest van Links.
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"links": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    r = await ext.post(LOOKUP, json={"url": "https://wiki.example.com/"}, headers=bw)
    assert r.status_code == 404 and "staat uit" in r.json()["message"]
    r = await ext.post("/api/vaultx/links", json={"url": "https://y.example.com/"}, headers=bw)
    assert r.status_code == 404
