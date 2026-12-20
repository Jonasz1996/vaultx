"""Backlog 226: een collectie in Links delen via een geheime link (plugin links-delen, standaard uit)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import select, update

from app.core.db import get_sessionmaker
from app.core.i18n import translate
from app.models import LinkShare, User
from app.services import link_shares
from tests.conftest import PUBLIC_URL
from tests.test_link_archive import _plugins


async def _col(c, name: str, parent: str | None = None, **extra) -> dict:
    r = await c.post_json("/api/v1/links/collections", {"name": name, "parent_id": parent, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _link(c, url: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links", {"url": url, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _share(c, collection_id: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links/shares", {"collection_id": collection_id, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _token(url: str) -> str:
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}" == PUBLIC_URL
    assert parts.path == "/gedeeld" and not parts.query
    return parts.fragment


async def _open(anon, token: str):
    return await anon.post("/api/v1/gedeeld", json={"token": token})


async def _audit(admin, action: str) -> list[dict]:
    r = await admin.get("/api/v1/audit", params={"action": action, "limit": 50})
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def _set_share(share_id: str, **values) -> None:
    async with get_sessionmaker()() as db:
        await db.execute(update(LinkShare).where(LinkShare.id == share_id).values(**values))
        await db.commit()


async def test_off_by_default(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    col = await _col(c, "Leeslijst")
    r = await c.post_json("/api/v1/links/shares", {"collection_id": col["id"]})
    assert r.status_code == 404
    assert (await c.get("/api/v1/links/shares")).status_code == 404
    anon = await make_client()
    assert (await _open(anon, "a" * 43)).status_code == 404


async def test_share_shows_only_titles_addresses_descriptions_and_tags(make_client, admin):
    await _plugins(admin, links_delen=True)
    c = await make_client()
    await c.login("jonas")
    col = await _col(c, "Leeslijst", description="Om te lezen", color="#22c55e")
    other = await _col(c, "Werk")
    sub = await _col(c, "Later", parent=col["id"])
    await _link(
        c,
        "https://blog.example.org/a",
        name="Artikel A",
        description="Over back-ups",
        tags=["backup", "lezen"],
        collection_id=col["id"],
    )
    await _link(c, "https://docs.example.org/b", name="Handleiding B", collection_id=col["id"])
    await _link(c, "https://intern.example.org/geheim", name="Werkding", collection_id=other["id"])
    await _link(c, "https://later.example.org/c", name="Later lezen", collection_id=sub["id"])

    created = await _share(c, col["id"], label="  Voor   Jan ", days=7)
    share = created["share"]
    assert share["collection_name"] == "Leeslijst"
    assert share["label"] == "Voor Jan"
    assert share["include_subcollections"] is False
    assert share["expired"] is False and share["open_count"] == 0 and share["last_opened_at"] is None
    expires = datetime.fromisoformat(share["expires_at"])
    assert abs(expires - (datetime.now(UTC) + timedelta(days=7))) < timedelta(minutes=1)
    token = _token(created["url"])
    assert len(token) >= 40

    # Enkel een hash in de database; het token staat nergens, ook niet in de auditlog.
    async with get_sessionmaker()() as db:
        row = await db.scalar(select(LinkShare))
        assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in repr(vars(row))
    [entry] = await _audit(admin, "links.share.create")
    assert entry["details"] == {"name": "Leeslijst", "dagen": 7, "subcollecties": False}
    assert token not in str(entry)

    anon = await make_client()
    r = await _open(anon, token)
    assert r.status_code == 200, r.text
    assert "noindex" in r.headers["x-robots-tag"]
    assert r.headers["cache-control"] == "no-store, no-transform"
    assert r.headers["referrer-policy"] == "no-referrer"
    body = r.json()
    assert body["name"] == "Leeslijst" and body["description"] == "Om te lezen" and body["color"] == "#22c55e"
    assert body["total"] == 2 and body["truncated"] is False
    by_name = {link["name"]: link for link in body["links"]}
    assert set(by_name) == {"Artikel A", "Handleiding B"}  # niet uit Werk, niet uit de subcollectie
    a = by_name["Artikel A"]
    assert a["url"] == "https://blog.example.org/a"
    assert a["description"] == "Over back-ups"
    assert a["tags"] == ["backup", "lezen"]
    assert a["collection"] == ""
    assert set(a) == {"name", "url", "description", "tags", "collection", "created_at"}
    assert "Voor Jan" not in r.text and "jonas" not in r.text.lower()

    [listed] = (await c.get("/api/v1/links/shares", params={"collection_id": col["id"]})).json()
    assert listed["open_count"] == 1 and listed["last_opened_at"] is not None
    assert (await c.get("/api/v1/links/shares", params={"collection_id": other["id"]})).json() == []


async def test_subcollections_when_asked(make_client, admin):
    await _plugins(admin, links_delen=True)
    c = await make_client()
    await c.login("jonas")
    root = await _col(c, "Homelab")
    docker = await _col(c, "Docker", parent=root["id"])
    compose = await _col(c, "Compose", parent=docker["id"])
    await _col(c, "Elders")
    await _link(c, "https://a.example.org/", name="Bovenaan", collection_id=root["id"])
    await _link(c, "https://b.example.org/", name="In Docker", collection_id=docker["id"])
    await _link(c, "https://c.example.org/", name="In Compose", collection_id=compose["id"])

    token = _token((await _share(c, root["id"], include_subcollections=True))["url"])
    anon = await make_client()
    body = (await _open(anon, token)).json()
    assert {link["name"]: link["collection"] for link in body["links"]} == {
        "Bovenaan": "",
        "In Docker": "Docker",
        "In Compose": "Docker / Compose",
    }
    # Een subcollectie die er later bijkomt, doet ook mee.
    later = await _col(c, "Nieuw", parent=root["id"])
    await _link(c, "https://d.example.org/", name="Later erbij", collection_id=later["id"])
    assert (await _open(anon, token)).json()["total"] == 4


async def test_expired_revoked_and_unknown_links(make_client, admin):
    await _plugins(admin, links_delen=True)
    c = await make_client()
    await c.login("jonas")
    col = await _col(c, "Leeslijst")
    await _link(c, "https://blog.example.org/a", collection_id=col["id"])
    created = await _share(c, col["id"])
    token = _token(created["url"])
    anon = await make_client()

    assert datetime.fromisoformat(created["share"]["expires_at"]) - datetime.now(UTC) > timedelta(days=29)
    for wrong in ("a" * 43, "kort", "met spatie " * 4, token + "x" * 60):
        r = await _open(anon, wrong)
        assert r.status_code in (404, 422), (wrong, r.text)
    assert (await _open(anon, "a" * 43)).json()["detail"] == translate("nl", link_shares.UNKNOWN)

    await _set_share(created["share"]["id"], expires_at=datetime.now(UTC) - timedelta(minutes=1))
    r = await _open(anon, token)
    assert r.status_code == 410 and r.json()["detail"] == "Deze link is verlopen."
    [listed] = (await c.get("/api/v1/links/shares")).json()
    assert listed["expired"] is True

    # Iemand anders kan hem niet intrekken; de eigenaar wel (met een regel in de auditlog).
    other = await make_client()
    await other.login("piet")
    assert (await other.delete_(f"/api/v1/links/shares/{listed['id']}")).status_code == 404
    assert (await other.get("/api/v1/links/shares")).json() == []
    assert (await c.delete_(f"/api/v1/links/shares/{listed['id']}")).status_code == 204
    [entry] = await _audit(admin, "links.share.revoke")
    assert entry["details"] == {"name": "Leeslijst", "geopend": 0, "verlopen": True}
    assert (await _open(anon, token)).status_code == 404
    assert (await c.get("/api/v1/links/shares")).json() == []


async def test_only_own_collections_and_cleanup(make_client, admin):
    await _plugins(admin, links_delen=True)
    c = await make_client()
    await c.login("jonas")
    other = await make_client()
    await other.login("piet")
    theirs = await _col(other, "Van Piet")
    r = await c.post_json("/api/v1/links/shares", {"collection_id": theirs["id"]})
    assert r.status_code == 404
    mine = await _col(c, "Leeslijst")
    for days in (0, 2, 3650):
        r = await c.post_json("/api/v1/links/shares", {"collection_id": mine["id"], "days": days})
        assert r.status_code == 422, (days, r.text)
    anon = await make_client()

    # Collectie weg = deellink weg.
    token = _token((await _share(c, mine["id"]))["url"])
    assert (await _open(anon, token)).status_code == 200
    assert (await c.delete_(f"/api/v1/links/collections/{mine['id']}")).status_code == 204
    assert (await _open(anon, token)).status_code == 404
    assert (await c.get("/api/v1/links/shares")).json() == []

    # Een gedeactiveerd account deelt niets meer.
    col = await _col(c, "Nog een")
    token = _token((await _share(c, col["id"]))["url"])
    async with get_sessionmaker()() as db:
        await db.execute(update(User).where(User.email == "jonas@example.com").values(is_active=False))
        await db.commit()
    assert (await _open(anon, token)).status_code == 404
    async with get_sessionmaker()() as db:
        await db.execute(update(User).where(User.email == "jonas@example.com").values(is_active=True))
        await db.commit()
    assert (await _open(anon, token)).status_code == 200

    # Plugin uit: geen enkele deellink werkt nog (en terug aan: weer wel, tot hij verloopt).
    await _plugins(admin, links_delen=False)
    assert (await _open(anon, token)).status_code == 404
    await _plugins(admin, links_delen=True)
    assert (await _open(anon, token)).status_code == 200


async def test_limits(make_client, admin, monkeypatch):
    await _plugins(admin, links_delen=True)
    c = await make_client()
    await c.login("jonas")
    col = await _col(c, "Veel")
    for n in range(3):
        await _link(c, f"https://site{n}.example.org/", name=f"Link {n}", collection_id=col["id"])
    monkeypatch.setattr(link_shares, "MAX_LINKS", 2)
    monkeypatch.setattr(link_shares, "MAX_SHARES", 2)
    token = _token((await _share(c, col["id"]))["url"])
    anon = await make_client()
    body = (await _open(anon, token)).json()
    assert body["total"] == 3 and body["truncated"] is True
    assert [link["name"] for link in body["links"]] == ["Link 2", "Link 1"]  # de nieuwste eerst
    await _share(c, col["id"])
    r = await c.post_json("/api/v1/links/shares", {"collection_id": col["id"]})
    assert r.status_code == 422 and "2 deellinks" in r.json()["detail"]
