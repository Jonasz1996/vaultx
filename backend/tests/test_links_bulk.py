"""Backlog 210: meerdere links tegelijk (Links > Selecteren).

Eén API-oproep voor een selectie: verplaatsen, tags toevoegen of weghalen, vastpinnen of losmaken,
verwijderen. Alles of niets (een link van iemand anders maakt de hele oproep ongeldig) en één regel in
de auditlog.
"""

from __future__ import annotations

from uuid import uuid4

import psycopg

from tests.conftest import TEST_DB

DSN = TEST_DB.replace("postgresql+psycopg://", "postgresql://")


async def _col(c, name: str) -> dict:
    r = await c.post_json("/api/v1/links/collections", {"name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def _link(c, url: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links", {"url": url, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _bulk(c, ids: list[str], action: str, **extra):
    return await c.post_json("/api/v1/links/bulk", {"ids": ids, "action": action, **extra})


async def _get(c, link_id: str) -> dict:
    r = await c.get(f"/api/v1/links/{link_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def _bulk_audit(admin) -> list[dict]:
    return (await admin.get("/api/v1/audit", params={"action": "links.bulk", "limit": 50})).json()["items"]


async def test_move_tag_pin_and_count_only_real_changes(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    homelab = await _col(c, "Homelab")
    a = await _link(c, "https://a.example.com/", name="A", tags=["oud"])
    b = await _link(c, "https://b.example.com/", name="B", collection_id=homelab["id"])
    d = await _link(c, "https://d.example.com/", name="D")
    ids = [a["id"], b["id"], d["id"]]

    # Verplaatsen: B stond er al, dus 2 echte wijzigingen.
    r = await _bulk(c, ids, "move", collection_id=homelab["id"])
    assert r.status_code == 200, r.text
    assert r.json() == {"changed": 2}
    assert {(await _get(c, i))["collection_id"] for i in ids} == {homelab["id"]}
    # Terug naar "zonder collectie" (collection_id leeg).
    r = await _bulk(c, [a["id"], b["id"]], "move")
    assert r.json() == {"changed": 2}
    assert (await _get(c, a["id"]))["collection_id"] is None
    assert (await _get(c, d["id"]))["collection_id"] == homelab["id"]

    # Tags toevoegen: een nieuwe tag ontstaat, een bestaande wordt hergebruikt, # en spaties vallen weg.
    r = await _bulk(c, ids, "tag", tags=["#nieuw", " oud "])
    assert r.json() == {"changed": 3}
    assert (await _get(c, a["id"]))["tags"] == ["nieuw", "oud"]
    assert (await _get(c, b["id"]))["tags"] == ["nieuw", "oud"]
    r = await _bulk(c, ids, "tag", tags=["nieuw"])
    assert r.json() == {"changed": 0}  # had iedereen al
    tags = {t["name"]: t["link_count"] for t in (await c.get("/api/v1/links/tags")).json()}
    assert tags == {"nieuw": 3, "oud": 3}

    # Tags weghalen: enkel wie de tag had, telt.
    r = await _bulk(c, [a["id"], b["id"]], "untag", tags=["oud", "bestaat-niet"])
    assert r.json() == {"changed": 2}
    assert (await _get(c, a["id"]))["tags"] == ["nieuw"]
    assert (await _get(c, d["id"]))["tags"] == ["nieuw", "oud"]

    # Vastpinnen en losmaken.
    r = await _bulk(c, ids, "pin")
    assert r.json() == {"changed": 3}
    pinned = (await c.get("/api/v1/links", params={"pinned": True})).json()["items"]
    assert {i["id"] for i in pinned} == set(ids)
    r = await _bulk(c, [a["id"], a["id"]], "unpin")  # dubbele id's tellen één keer
    assert r.json() == {"changed": 1}

    entries = await _bulk_audit(admin)
    acts = [(e["details"]["actie"], e["details"]["aantal"], e["details"]["gewijzigd"]) for e in entries]
    assert acts[::-1] == [
        ("move", 3, 2),
        ("move", 2, 2),
        ("tag", 3, 3),
        ("tag", 3, 0),
        ("untag", 2, 2),
        ("pin", 3, 3),
        ("unpin", 1, 1),
    ]
    first_move = entries[-1]["details"]
    assert first_move["collectie"] == "Homelab"
    assert entries[-2]["details"]["collectie"] is None
    assert entries[-3]["details"]["tags"] == ["nieuw", "oud"]


async def test_delete_removes_links_archives_and_tags_map(make_client, admin):
    c = await make_client()
    await c.login("jonas")
    keep = await _link(c, "https://blijft.example.com/", tags=["x"])
    gone = [
        await _link(c, f"https://site{i}.example.org/pagina?id={i}", tags=["x"], name=f"Weg {i}")
        for i in range(3)
    ]
    # Een archief bij een van de te verwijderen links: verdwijnt mee (ON DELETE CASCADE).
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO link_archives (id, link_id, kind, media_type, size, data, created_at) "
            "VALUES (%s, %s, 'readable', 'application/json', 2, %s, now())",
            (uuid4(), gone[0]["id"], b"{}"),
        )
    r = await _bulk(c, [g["id"] for g in gone], "delete")
    assert r.status_code == 200, r.text
    assert r.json() == {"changed": 3}
    for g in gone:
        assert (await c.get(f"/api/v1/links/{g['id']}")).status_code == 404
    assert (await _get(c, keep["id"]))["tags"] == ["x"]
    with psycopg.connect(DSN, autocommit=True) as conn:
        left = conn.execute(
            "SELECT count(*) FROM link_archives WHERE link_id = %s", (gone[0]["id"],)
        ).fetchone()[0]
        mapped = conn.execute(
            "SELECT count(*) FROM link_tag_map WHERE link_id = ANY(%s::uuid[])", ([g["id"] for g in gone],)
        ).fetchone()[0]
    assert (left, mapped) == (0, 0)

    entry = (await _bulk_audit(admin))[0]
    # Enkel de hosts, niet het volledige adres (met ?id=...).
    assert entry["details"]["hosts"] == [f"site{i}.example.org" for i in range(3)]
    assert "pagina" not in str(entry["details"])


async def test_all_or_nothing_and_validation(make_client):
    c = await make_client()
    await c.login("jonas")
    other = await make_client()
    await other.login("bob")
    mine = await _link(c, "https://mijn.example.com/")
    theirs = await _link(other, "https://van-bob.example.com/")
    foreign_col = await _col(other, "Van Bob")

    # Een link van iemand anders in de selectie: 404 en er verandert niets, ook niet aan de mijne.
    r = await _bulk(c, [mine["id"], theirs["id"]], "pin")
    assert r.status_code == 404
    assert "1 van de 2" in r.json()["detail"]
    assert (await _get(c, mine["id"]))["pinned"] is False
    r = await _bulk(c, [mine["id"], theirs["id"]], "delete")
    assert r.status_code == 404
    assert (await _get(other, theirs["id"]))["url"] == "https://van-bob.example.com/"
    # Naar een collectie van iemand anders: 404.
    r = await _bulk(c, [mine["id"]], "move", collection_id=foreign_col["id"])
    assert r.status_code == 404
    assert (await _get(c, mine["id"]))["collection_id"] is None

    # Validatie.
    assert (await _bulk(c, [], "pin")).status_code == 422
    assert (await _bulk(c, [mine["id"]], "tag")).status_code == 422  # geen tag
    assert (await _bulk(c, [mine["id"]], "untag", tags=["#", "  "])).status_code == 422  # leeg na opschonen
    assert (await _bulk(c, [mine["id"]], "archiveren")).status_code == 422
    too_many = [str(uuid4()) for _ in range(1001)]
    assert (await _bulk(c, too_many, "pin")).status_code == 422


async def test_tag_limit_per_link(make_client):
    c = await make_client()
    await c.login("jonas")
    full = await _link(c, "https://vol.example.com/", tags=[f"t{i}" for i in range(50)])
    light = await _link(c, "https://licht.example.com/")
    r = await _bulk(c, [light["id"], full["id"]], "tag", tags=["extra"])
    assert r.status_code == 422
    assert "hoogstens 50 tags" in r.json()["detail"]
    # Alles of niets: ook de link met ruimte kreeg de tag niet.
    assert (await _get(c, light["id"]))["tags"] == []
