"""Backlog 218: 5000 notities en 5000 links blijven vlot, zoals 5000 items in de kluis (208).

Notities: de lijst (wat de webinterface en VaultX Sync voor Obsidian bij elke start ophalen) en de
bijlagen blijven onder een vaste tijd en een vast aantal query's, en wat de server per notitie toevoegt
aan de versleutelde inhoud blijft klein, ook gecomprimeerd. Links: de eerste bladzijde, de snelkiezer
(alles compact), tags en collecties met hun aantallen, en zoeken: in titel en adres, en in de tekst van
bewaarde pagina's (full-text met de GIN-index van migratie 0068), met het stukje tekst rond de treffer.
"""

from __future__ import annotations

import json
import random
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import event, insert, select

from app.core.db import get_engine, get_sessionmaker
from app.models import Link, LinkCollection, LinkTag, User, VaultNote, VaultNoteFile, link_tag_map
from tests.test_sync_large_vault import _enc
from tests.test_vault_orgs import _person

NOTES = 5000
FILES = 500
LINKS = 5000
WITH_TEXT = 2000  # links met een bewaarde pagina (leesbare kopie, Linkwarden-import of RSS)
COLLECTIONS = 30
TAGS = 50
# Wat de server per notitie hoogstens toevoegt aan de versleutelde inhoud (id, revisie, datums).
OVERHEAD_PER_NOTE = 250
# Per link in de snelkiezer, bovenop titel en adres (id, tags, collectie, vastgepind).
OVERHEAD_PER_QUICK = 200
# Ruim boven wat het lokaal duurt, zodat een trage CI-runner niet rood kleurt, maar een query per notitie
# of link wel. Lokaal: de notities 0,5 s (13 MB, gzip inbegrepen), de snelkiezer 0,05 tot 0,2 s, een
# bladzijde, de zijbalk of een zoekopdracht (ook full-text) 0,01 tot 0,1 s, telkens 6 tot 11 query's.
LIST_SECONDS = 4.0
PAGE_SECONDS = 2.0
MAX_QUERIES = 20

WORDS = [f"woord{i}" for i in range(3000)]


def _text(rng: random.Random, i: int) -> str:
    """Een bewaarde pagina van ongeveer 5 kB: gewone woorden (Zipf), met hier en daar een zoekterm."""
    words = [WORDS[int(len(WORDS) * rng.random() ** 3)] for _ in range(700)]
    if i % 50 == 0:
        words[rng.randrange(len(words))] = "proxmox"
    if i == 1234:
        words[350] = "zeldzaamwoord"
    return " ".join(words)


async def _fill_notes(username: str) -> int:
    """5000 notities (de meeste een paar kB, elke 50ste een lange) en 500 bijlagen; geeft het totaal aan
    versleutelde inhoud terug."""
    async with get_sessionmaker()() as db:
        user_id = (await db.scalars(select(User.id).where(User.username == username))).one()
        start = datetime.now(UTC) - timedelta(days=NOTES)
        contents = [_enc(20_000 if i % 50 == 0 else 1_500) for i in range(NOTES)]
        rows = [
            {
                "user_id": user_id,
                "content": content,
                "revision": 1 + i % 7,
                "created_at": start + timedelta(days=i),
                "updated_at": start + timedelta(days=i, hours=1),
                "deleted_at": start if i % 100 == 0 else None,
            }
            for i, content in enumerate(contents)
        ]
        await db.execute(insert(VaultNote), rows)
        files = [{"user_id": user_id, "name": _enc(20), "size": 1000, "data": b"x"} for _ in range(FILES)]
        await db.execute(insert(VaultNoteFile), files)
        await db.commit()
    return sum(len(json.dumps(c)) for c in contents)


async def _fill_links(username: str) -> int:
    """5000 links in 30 collecties (een kwart zonder), 0 tot 2 van 50 tags elk, 2000 met een bewaarde
    pagina; geeft het aantal koppelingen link-tag terug."""
    rng = random.Random(218)
    async with get_sessionmaker()() as db:
        user_id = (await db.scalars(select(User.id).where(User.username == username))).one()
        cols = (
            await db.scalars(
                insert(LinkCollection).returning(LinkCollection.id),
                [{"user_id": user_id, "name": f"Collectie {i}"} for i in range(COLLECTIONS)],
            )
        ).all()
        tags = (
            await db.scalars(
                insert(LinkTag).returning(LinkTag.id),
                [{"user_id": user_id, "name": f"tag{i}"} for i in range(TAGS)],
            )
        ).all()
        start = datetime.now(UTC) - timedelta(days=LINKS)
        rows = [
            {
                "user_id": user_id,
                "collection_id": cols[i % COLLECTIONS] if i % 4 else None,
                "url": f"https://site{i % 400}.example/pad/{i}/artikel-over-iets",
                "name": f"Artikel {i} over homelab en netwerken",
                "description": "Een beschrijving van een paar woorden." if i % 3 == 0 else "",
                "pinned": i % 100 == 0,
                "text_content": _text(rng, i) if i < WITH_TEXT else None,
                "source": "linkwarden" if i < WITH_TEXT else "manual",
                "created_at": start + timedelta(days=i),
                "updated_at": start + timedelta(days=i),
            }
            for i in range(LINKS)
        ]
        ids = (await db.scalars(insert(Link).returning(Link.id), rows)).all()
        pairs = {(ids[i], tags[(i * k) % TAGS]) for i in range(LINKS) for k in range(1, 1 + i % 3)}
        await db.execute(insert(link_tag_map), [{"link_id": a, "tag_id": b} for a, b in pairs])
        await db.commit()
    return len(pairs)


async def _timed(client, path: str, params: dict | None = None) -> tuple[float, object]:
    queries: list[str] = []

    def count(conn, cursor, statement, *rest) -> None:  # noqa: ANN001
        queries.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        start = time.perf_counter()
        r = await client.get(path, params=params, headers={"Accept-Encoding": "gzip"})
        took = time.perf_counter() - start
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert r.status_code == 200, r.text
    assert len(queries) <= MAX_QUERIES, f"{path} {params}: {len(queries)} query's"
    print(f"{path} {params or ''}: {took:.3f} s, {len(queries)} query's, {len(r.content)} B")
    return took, r


async def test_notes_list_of_5000_stays_fast_and_small(make_client):
    client, _, _, _ = await _person(make_client, "notities", [])
    payload = await _fill_notes("notities")

    took, r = await _timed(client, "/api/v1/me/notes")
    notes = r.json()
    assert len(notes) == NOTES and sum(1 for n in notes if n["deleted_at"]) == NOTES // 100
    assert took < LIST_SECONDS, f"lijst met {NOTES} notities duurde {took:.2f} s"
    raw = len(r.content)
    assert raw < payload + NOTES * OVERHEAD_PER_NOTE, (raw, payload)
    # Gecomprimeerd: de veldnamen vallen weg, de versleutelde inhoud niet (base64 van willekeurige bytes).
    assert r.headers.get("content-encoding") == "gzip"
    assert int(r.headers["content-length"]) < raw * 0.85, (r.headers["content-length"], raw)

    took, r = await _timed(client, "/api/v1/me/notes/files")
    assert len(r.json()["files"]) == FILES
    assert took < PAGE_SECONDS, f"lijst met {FILES} bijlagen duurde {took:.2f} s"


async def test_links_of_5000_stay_fast(make_client):
    client = await make_client()
    await client.login("links")
    tagged = await _fill_links("links")

    # De eerste bladzijde van Links, zoals de webinterface ze opent.
    took, r = await _timed(client, "/api/v1/links", {"limit": 50})
    page = r.json()
    assert page["total"] == LINKS and len(page["items"]) == 50
    assert page["items"][0]["url"].endswith(f"/{LINKS - 1}/artikel-over-iets")  # nieuwste eerst
    assert took < PAGE_SECONDS, f"eerste bladzijde duurde {took:.2f} s"
    took, r = await _timed(client, "/api/v1/links", {"limit": 50, "sort": "name", "offset": 4000})
    assert len(r.json()["items"]) == 50 and took < PAGE_SECONDS, took

    # De snelkiezer (Ctrl+O): alles compact, in één keer.
    took, r = await _timed(client, "/api/v1/links/quick")
    quick = r.json()["items"]
    assert len(quick) == LINKS and r.json()["truncated"] is False
    assert took < LIST_SECONDS, f"snelkiezer met {LINKS} links duurde {took:.2f} s"
    names = sum(len(q["name"]) + len(q["url"]) for q in quick)
    assert len(r.content) < names + LINKS * OVERHEAD_PER_QUICK, (len(r.content), names)

    # Tags en collecties met hun aantal links (de zijbalk).
    took, r = await _timed(client, "/api/v1/links/tags")
    assert len(r.json()) == TAGS and sum(t["link_count"] for t in r.json()) == tagged
    assert took < PAGE_SECONDS, took
    took, r = await _timed(client, "/api/v1/links/collections")
    assert len(r.json()) == COLLECTIONS and took < PAGE_SECONDS, took

    # Zoeken in titel en adres (een stuk van een woord).
    took, r = await _timed(client, "/api/v1/links", {"q": "site7.example", "limit": 50})
    assert r.json()["total"] == len(range(7, LINKS, 400)) and took < PAGE_SECONDS, (r.json()["total"], took)

    # Zoeken in de tekst van bewaarde pagina's: elke 50ste pagina noemt proxmox, met het stukje tekst.
    took, r = await _timed(client, "/api/v1/links", {"q": "proxmox", "limit": 50})
    found = r.json()
    assert found["total"] == WITH_TEXT // 50, found["total"]
    assert all(any(part["hit"] for part in item["snippet"] or []) for item in found["items"])
    assert took < PAGE_SECONDS, f"zoeken in {WITH_TEXT} pagina's duurde {took:.2f} s"
    took, r = await _timed(client, "/api/v1/links", {"q": "zeldzaamwoord"})
    [hit] = r.json()["items"]
    assert hit["url"].endswith("/1234/artikel-over-iets") and took < PAGE_SECONDS, took
    # Een woord dat in bijna elke pagina staat: nog altijd via de index, niet de tekst van elke link.
    took, r = await _timed(client, "/api/v1/links", {"q": "woord0", "limit": 50})
    assert r.json()["total"] > WITH_TEXT // 2 and took < PAGE_SECONDS, (r.json()["total"], took)
