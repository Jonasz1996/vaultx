"""Backlog 260: collecties van Links delen met gebruikers en teams (plugin links-samenwerken)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select

from app.core.db import get_sessionmaker
from app.models import LinkArchive, LinkCollectionMember, User
from tests.test_link_archive import _plugins

L = "/api/v1/links"


async def _org(admin, slug: str = "acme") -> dict:
    r = await admin.post_json("/api/v1/organizations", {"slug": slug, "name": slug.title()})
    assert r.status_code == 201, r.text
    org = r.json()
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/teams", {"slug": "ops", "name": "Ops"})
    assert r.status_code == 201, r.text
    return {**org, "team": r.json()}


async def _user(make_client, sub: str, groups: list[str]):
    c = await make_client()
    await c.login(sub, groups=groups, name=sub.title())
    c.uid = (await c.get("/api/v1/me")).json()["id"]
    return c


async def _collection(c, name: str, parent: str | None = None) -> str:
    r = await c.post_json(f"{L}/collections", {"name": name, "parent_id": parent})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _link(c, url: str, collection: str | None, **extra) -> dict:
    r = await c.post_json(L, {"url": url, "collection_id": collection, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _shared(c) -> dict[str, dict]:
    r = await c.get(f"{L}/shared")
    assert r.status_code == 200, r.text
    return {x["name"]: x for x in r.json()}


async def test_share_with_a_user_view_then_edit(admin, make_client):
    await _org(admin)
    jonas = await _user(make_client, "jonas", ["vaultx:acme"])
    bob = await _user(make_client, "bob", ["vaultx:acme"])
    eve = await _user(make_client, "eve", [])
    homelab = await _collection(jonas, "Homelab")
    docs = await _collection(jonas, "Docs", homelab)
    prive = await _collection(jonas, "Privé")
    grafana = await _link(
        jonas, "https://grafana.example.com/", homelab, name="Grafana", pinned=True, tags=["ops"]
    )
    await _link(jonas, "https://docs.example.com/", docs)
    secret = await _link(jonas, "https://prive.example.com/", prive)

    cands = (await jonas.get(f"{L}/collections/{homelab}/members/candidates")).json()
    labels = {(c["kind"], c["label"]) for c in cands}
    assert ("user", "Bob") in labels and ("team", "Ops") in labels
    assert ("user", "Eve") not in labels and ("user", "Jonas") not in labels
    assert [
        c["label"]
        for c in (await jonas.get(f"{L}/collections/{homelab}/members/candidates", params={"q": "bo"})).json()
    ] == ["Bob"]

    assert await _shared(bob) == {}
    assert (await bob.get(f"{L}/shared/{homelab}/links")).status_code == 404

    r = await jonas.post_json(f"{L}/collections/{homelab}/members", {"user_id": bob.uid, "role": "view"})
    assert r.status_code == 201, r.text
    member = r.json()
    assert (member["kind"], member["label"], member["detail"], member["role"]) == (
        "user",
        "Bob",
        "bob@example.com",
        "view",
    )
    assert (
        await jonas.post_json(f"{L}/collections/{homelab}/members", {"user_id": bob.uid})
    ).status_code == 409
    r = await jonas.post_json(f"{L}/collections/{homelab}/members", {"user_id": eve.uid})
    assert r.status_code == 404 and "organisaties" in r.json()["detail"]
    assert (
        await jonas.post_json(f"{L}/collections/{homelab}/members", {"user_id": jonas.uid})
    ).status_code == 422
    assert (await jonas.get(f"{L}/sharing")).json()["members"] == {homelab: 1}

    shared = await _shared(bob)
    assert set(shared) == {"Homelab", "Docs"}
    assert shared["Homelab"]["parent_id"] is None and shared["Docs"]["parent_id"] == homelab
    assert shared["Homelab"]["role"] == "view" and shared["Homelab"]["owner"] == "Jonas"
    assert shared["Homelab"]["owner_id"] == jonas.uid
    assert shared["Homelab"]["link_count"] == 1 and shared["Docs"]["link_count"] == 1
    assert (await bob.get(f"{L}/sharing")).json()["shared_with_me"] == 2

    page = (await bob.get(f"{L}/shared/{homelab}/links")).json()
    assert page["role"] == "view" and page["total"] == 1
    item = page["items"][0]
    assert item["name"] == "Grafana" and item["tags"] == ["ops"]
    assert "pinned" not in item and "read_later_at" not in item
    # Wat niet gedeeld is, en de eigen routes van Links, blijven dicht.
    assert (await bob.get(f"{L}/shared/{prive}/links")).status_code == 404
    assert (await bob.get(f"{L}/{grafana['id']}")).status_code == 404
    assert (await bob.get(f"{L}/shared/links/{secret['id']}/archives/readable")).status_code == 404
    assert (await bob.get(L)).json()["total"] == 0

    # Een bewaarde kopie bekijken mag; wijzigen niet met Bekijken.
    async with get_sessionmaker()() as db:
        db.add(
            LinkArchive(
                link_id=UUID(grafana["id"]),
                kind="screenshot",
                media_type="image/png",
                size=4,
                data=b"\x89PNG",
                created_at=datetime.now(UTC),
            )
        )
        await db.commit()
    r = await bob.get(f"{L}/shared/links/{grafana['id']}/archives/screenshot")
    assert r.status_code == 200 and r.content == b"\x89PNG" and r.headers["content-type"] == "image/png"
    assert (
        await bob.post_json(f"{L}/shared/{homelab}/links", {"url": "https://x.example.com/"})
    ).status_code == 403
    assert (await bob.patch_json(f"{L}/shared/links/{grafana['id']}", {"name": "x"})).status_code == 403
    assert (await bob.delete_(f"{L}/shared/links/{grafana['id']}")).status_code == 403

    # Bewerken: toevoegen (de link en de tag zijn van de eigenaar), wijzigen, verplaatsen, verwijderen.
    r = await jonas.patch_json(f"{L}/collections/{homelab}/members/{member['id']}", {"role": "edit"})
    assert r.status_code == 200 and r.json()["role"] == "edit"
    r = await bob.post_json(
        f"{L}/shared/{docs}/links", {"url": "https://wiki.example.com/", "tags": ["gedeeld"]}
    )
    assert r.status_code == 201, r.text
    added = r.json()
    mine = (await jonas.get(L, params={"collection_id": docs})).json()["items"]
    assert added["id"] in [x["id"] for x in mine]
    assert "gedeeld" in [t["name"] for t in (await jonas.get(f"{L}/tags")).json()]
    r = await bob.patch_json(f"{L}/shared/links/{added['id']}", {"name": "Wiki", "collection_id": homelab})
    assert r.status_code == 200 and r.json()["name"] == "Wiki" and r.json()["collection_id"] == homelab
    assert (
        await bob.patch_json(f"{L}/shared/links/{added['id']}", {"collection_id": prive})
    ).status_code == 404
    assert (
        await bob.patch_json(f"{L}/shared/links/{added['id']}", {"collection_id": None})
    ).status_code == 422
    assert (await bob.delete_(f"{L}/shared/links/{added['id']}")).status_code == 204
    assert added["id"] not in [x["id"] for x in (await jonas.get(L)).json()["items"]]
    audit = (await admin.get("/api/v1/audit", params={"action": "links.link.create"})).json()["items"]
    assert any(a["details"].get("via") == "gedeeld" for a in audit)

    # Enkel de eigenaar beheert de leden en de collectie.
    assert (await bob.get(f"{L}/collections/{homelab}/members")).status_code == 404
    assert (
        await bob.post_json(f"{L}/collections/{homelab}/members", {"user_id": eve.uid})
    ).status_code == 404
    assert (await bob.patch_json(f"{L}/collections/{homelab}", {"name": "Weg"})).status_code == 404
    assert (await bob.delete_(f"{L}/collections/{homelab}")).status_code == 404

    # Zelf weggaan.
    assert (await bob.delete_(f"{L}/collections/{homelab}/members/{member['id']}")).status_code == 204
    assert await _shared(bob) == {}
    actions = [
        a["action"]
        for a in (await admin.get("/api/v1/audit", params={"q": "links.collection.member"})).json()["items"]
    ]
    assert {
        "links.collection.member_add",
        "links.collection.member_role",
        "links.collection.member_leave",
    } <= set(actions)


async def test_share_with_a_team_and_the_widest_role(admin, make_client):
    acme = await _org(admin)
    jonas = await _user(make_client, "jonas", ["vaultx:acme"])
    carol = await _user(make_client, "carol", ["vaultx:acme", "vaultx:acme/ops:member"])
    homelab = await _collection(jonas, "Homelab")
    await _link(jonas, "https://grafana.example.com/", homelab)

    team = (
        await jonas.post_json(
            f"{L}/collections/{homelab}/members", {"team_id": acme["team"]["id"], "role": "edit"}
        )
    ).json()
    direct = (
        await jonas.post_json(f"{L}/collections/{homelab}/members", {"user_id": carol.uid, "role": "view"})
    ).json()
    members = (await jonas.get(f"{L}/collections/{homelab}/members")).json()
    assert {(m["kind"], m["label"], m["detail"]) for m in members} == {
        ("team", "Ops", "Acme"),
        ("user", "Carol", "carol@example.com"),
    }
    assert (await _shared(carol))["Homelab"]["role"] == "edit"  # de ruimste rol telt

    # Carol haalt het team niet weg, enkel zichzelf.
    assert (await carol.delete_(f"{L}/collections/{homelab}/members/{team['id']}")).status_code == 404
    assert (await carol.delete_(f"{L}/collections/{homelab}/members/{direct['id']}")).status_code == 204
    assert (await _shared(carol))["Homelab"]["role"] == "edit"

    # Uit het team in Authentik: bij de volgende aanmelding ziet ze niets meer.
    again = await make_client()
    await again.login("carol", groups=["vaultx:acme"], name="Carol")
    assert await _shared(again) == {}
    assert (await again.get(f"{L}/shared/{homelab}/links")).status_code == 404

    # Een team van een andere organisatie kan niet.
    other = await _org(admin, "beta")
    r = await jonas.post_json(f"{L}/collections/{homelab}/members", {"team_id": other["team"]["id"]})
    assert r.status_code == 404


async def test_plugin_off_and_deleting_the_collection(admin, make_client):
    await _org(admin)
    jonas = await _user(make_client, "jonas", ["vaultx:acme"])
    bob = await _user(make_client, "bob", ["vaultx:acme"])
    homelab = await _collection(jonas, "Homelab")
    sub = await _collection(jonas, "Sub", homelab)
    assert (
        await jonas.post_json(f"{L}/collections/{homelab}/members", {"user_id": bob.uid})
    ).status_code == 201

    await _plugins(admin, links_samenwerken=False)
    assert (await bob.get(f"{L}/shared")).status_code == 404
    assert (await jonas.get(f"{L}/collections/{homelab}/members")).status_code == 404
    await _plugins(admin, links_samenwerken=True)
    assert set(await _shared(bob)) == {"Homelab", "Sub"}

    # Een gedeactiveerd account deelt niets meer.
    async with get_sessionmaker()() as db:
        (await db.get(User, UUID(jonas.uid))).is_active = False
        await db.commit()
    assert await _shared(bob) == {}
    async with get_sessionmaker()() as db:
        (await db.get(User, UUID(jonas.uid))).is_active = True
        await db.commit()
    assert set(await _shared(bob)) == {"Homelab", "Sub"}

    # Een subcollectie verplaatsen naar buiten de gedeelde collectie: niet meer gedeeld.
    assert (await jonas.patch_json(f"{L}/collections/{sub}", {"parent_id": None})).status_code == 200
    assert set(await _shared(bob)) == {"Homelab"}

    assert (await jonas.delete_(f"{L}/collections/{homelab}")).status_code == 204
    assert await _shared(bob) == {}
    async with get_sessionmaker()() as db:
        assert await db.scalar(select(func.count()).select_from(LinkCollectionMember)) == 0
