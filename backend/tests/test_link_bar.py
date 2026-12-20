"""Plugin links-bladwijzerbalk: de bladwijzerbalk van de browser als collectie in Links, in beide richtingen.

De Invuller haalt de balk op (GET /api/vaultx/links/bar), voegt samen en schrijft terug met de revisie die
hij kreeg. Wat in de webinterface verandert, verandert de revisie: een browser met een oude revisie krijgt
409 en voegt opnieuw samen. Een link die blijft (ook hernoemd of verhuisd), houdt zijn tags.
"""

from __future__ import annotations

from tests.test_vault import bearer, enroll

BAR = "/api/vaultx/links/bar"


async def _get(ext, bw) -> dict:
    r = await ext.get(BAR, headers=bw)
    assert r.status_code == 200, r.text
    return r.json()


async def _put(ext, bw, base: str, tree: list) -> dict:
    r = await ext.put(BAR, json={"base_revision": base, "tree": tree}, headers=bw)
    assert r.status_code == 200, r.text
    return r.json()


def L(t: str, u: str) -> dict:  # noqa: N802 - zoals in extension/test/profile.test.js
    return {"t": t, "u": u}


def D(t: str, *c: dict) -> dict:  # noqa: N802
    return {"t": t, "c": list(c)}


async def _setup(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    bw = await bearer(c, account)
    ext = await make_client()  # de extensie: enkel het token
    return c, ext, bw


async def test_first_put_creates_the_collection_with_folders_and_order(make_client, admin):
    c, ext, bw = await _setup(make_client)
    empty = await _get(ext, bw)
    assert empty["collection_id"] is None and empty["tree"] == []

    tree = [
        L("Wiki", "https://wiki.example.com/"),
        D("Werk", L("Mail", "https://mail.example.com/"), D("Diep", L("Git", "https://git.example.com/"))),
        L("Nieuws", "https://news.example.com/"),
    ]
    out = await _put(ext, bw, empty["revision"], tree)
    assert out["tree"] == tree and out["name"] in ("Bladwijzerbalk", "Bookmarks bar")
    assert out["revision"] != empty["revision"]
    assert await _get(ext, bw) == out

    # In de webinterface: een gewone collectie met subcollecties en links.
    cols = (await c.get("/api/v1/links/collections")).json()
    cols = cols["items"] if isinstance(cols, dict) else cols
    by_name = {x["name"]: x for x in cols}
    assert by_name["Werk"]["parent_id"] == out["collection_id"]
    assert by_name["Diep"]["parent_id"] == by_name["Werk"]["id"]
    links = (await c.get("/api/v1/links", params={"collection_id": by_name["Diep"]["id"]})).json()["items"]
    assert [x["url"] for x in links] == ["https://git.example.com/"]

    audit = (await admin.get("/api/v1/audit", params={"action": "links.bar.sync"})).json()["items"]
    assert audit and audit[0]["details"]["added"] == 4
    assert "url" not in audit[0]["details"]


async def test_web_edits_change_revision_and_reach_the_bar(make_client):
    c, ext, bw = await _setup(make_client)
    first = await _put(ext, bw, (await _get(ext, bw))["revision"], [L("A", "https://a.example.com/")])
    bar_id = first["collection_id"]

    # In Links een link toevoegen aan de balkcollectie: achteraan op de balk.
    r = await c.post_json(
        "/api/v1/links", {"url": "https://b.example.com/", "name": "B", "collection_id": bar_id}
    )
    assert r.status_code == 201, r.text
    now = await _get(ext, bw)
    assert now["tree"] == [L("A", "https://a.example.com/"), L("B", "https://b.example.com/")]
    assert now["revision"] != first["revision"]

    # Een browser met de oude revisie: 409 en niets veranderd.
    r = await ext.put(BAR, json={"base_revision": first["revision"], "tree": []}, headers=bw)
    assert r.status_code == 409, r.text
    assert (await _get(ext, bw))["tree"] == now["tree"]


async def test_moved_or_renamed_bookmark_keeps_its_tags(make_client):
    c, ext, bw = await _setup(make_client)
    s = await _put(
        ext,
        bw,
        (await _get(ext, bw))["revision"],
        [L("Docs", "https://docs.example.com/"), D("Map", L("X", "https://x.example.com/"))],
    )
    bar_id = s["collection_id"]
    links = (await c.get("/api/v1/links", params={"collection_id": bar_id})).json()["items"]
    docs = next(x for x in links if x["url"] == "https://docs.example.com/")
    r = await c.patch_json(f"/api/v1/links/{docs['id']}", {"tags": ["handig"], "description": "Uitleg"})
    assert r.status_code == 200, r.text

    # Hernoemd en naar de map verplaatst, de map hernoemd: dezelfde link, met zijn tags en beschrijving.
    s = await _put(
        ext,
        bw,
        s["revision"],
        [D("Andere naam", L("X", "https://x.example.com/"), L("Documentatie", "https://docs.example.com/"))],
    )
    assert s["tree"] == [
        D("Andere naam", L("X", "https://x.example.com/"), L("Documentatie", "https://docs.example.com/"))
    ]
    web = (await c.get(f"/api/v1/links/{docs['id']}")).json()
    assert (web["name"], web["tags"], web["description"]) == ("Documentatie", ["handig"], "Uitleg")

    # Weg van de balk = weg uit Links; een lege balk laat de collectie zelf staan.
    s = await _put(ext, bw, s["revision"], [])
    assert s["tree"] == [] and s["collection_id"] == bar_id
    assert (await c.get(f"/api/v1/links/{docs['id']}")).status_code == 404


async def test_duplicates_and_order_within_a_folder(make_client):
    _c, ext, bw = await _setup(make_client)
    tree = [
        L("Z", "https://z.example.com/"),
        L("Z", "https://z.example.com/"),
        D("M"),
        L("A", "https://a.example.com/"),
    ]
    s = await _put(ext, bw, (await _get(ext, bw))["revision"], tree)
    assert s["tree"] == tree
    tree = [L("A", "https://a.example.com/"), D("M"), L("Z", "https://z.example.com/")]
    s = await _put(ext, bw, s["revision"], tree)
    assert s["tree"] == tree


async def test_validation_plugin_and_isolation(make_client, admin):
    c, ext, bw = await _setup(make_client)
    base = (await _get(ext, bw))["revision"]
    for bad in (
        [{"t": "x", "u": "javascript:alert(1)"}],
        [{"t": "x"}],
        [{"t": "x", "u": "https://x.example.com/", "c": []}],
        [{"t": "", "c": []}],
    ):
        r = await ext.put(BAR, json={"base_revision": base, "tree": bad}, headers=bw)
        assert r.status_code == 400, (bad, r.text)
    assert (await ext.get(BAR)).status_code == 401

    s = await _put(ext, bw, base, [L("Mijn", "https://mine.example.com/")])
    other_c = await make_client()
    other_bw = await bearer(other_c, await enroll(other_c, "ander"))
    theirs = await _get(ext, other_bw)
    assert theirs["tree"] == [] and theirs["collection_id"] is None

    # Collectie in de webinterface verwijderd: de balk is leeg, met een andere revisie en zonder collectie.
    assert (await c.delete_(f"/api/v1/links/collections/{s['collection_id']}")).status_code == 204
    gone = await _get(ext, bw)
    assert gone["collection_id"] is None and gone["tree"] == []

    r = await admin.request(
        "PUT",
        "/api/v1/plugins",
        json={"changes": {"links-bladwijzerbalk": False}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    assert (await ext.get(BAR, headers=bw)).status_code == 404
