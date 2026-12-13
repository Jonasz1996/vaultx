"""Backlog 218 en 242: 5000 notities en 10.000 links blijven vlot, zoals 5000 items in de kluis (208).

Notities: de lijst (wat de webinterface en VaultX Sync voor Obsidian bij elke start ophalen) en de
bijlagen blijven onder een vaste tijd en een vast aantal query's, en wat de server per notitie toevoegt
aan de versleutelde inhoud blijft klein, ook gecomprimeerd. Links (10.000, backlog 242): de eerste
bladzijde, de snelkiezer (de nieuwste 5000 compact), tags en collecties met hun aantallen, elke filter
(tag, collectie, zonder collectie, vastgepind, kapot) en combinaties met een zoekterm, zoeken in titel en
adres en in de tekst van bewaarde pagina's (full-text met de GIN-index van migratie 0068), exporteren,
1000 links tegelijk taggen en een ronde van links-controle.
"""

from __future__ import annotations

import json
import random
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import event, insert, select

from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker
from app.models import Link, LinkCheck, LinkCollection, LinkTag, User, VaultNote, VaultNoteFile, link_tag_map
from app.services import link_check
from app.services.links import QUICK_MAX
from tests.test_link_archive import _plugins
from tests.test_link_check import FakeProber
from tests.test_sync_large_vault import _enc
from tests.test_vault_orgs import _person

NOTES = 5000
FILES = 500
LINKS = 10_000
WITH_TEXT = 2000  # links met een bewaarde pagina (leesbare kopie, Linkwarden-import of RSS)
COLLECTIONS = 30
TAGS = 50
BROKEN_EVERY = 100  # elke 100ste link is kapot (plugin links-controle)
# Wat de server per notitie hoogstens toevoegt aan de versleutelde inhoud (id, revisie, datums).
OVERHEAD_PER_NOTE = 250
# Per link in de snelkiezer, bovenop titel en adres (id, tags, collectie, vastgepind).
OVERHEAD_PER_QUICK = 200
# Ruim boven wat het lokaal duurt, zodat een trage CI-runner niet rood kleurt, maar een query per notitie
# of link wel. Lokaal: de notities 0,5 s (13 MB, gzip inbegrepen), de snelkiezer 0,05 tot 0,3 s, een
# bladzijde, de zijbalk, een filter of een zoekopdracht (ook full-text) 0,01 tot 0,1 s, telkens 6 tot 11
# query's; 10.000 links exporteren 0,3 s (8 query's), 1000 links taggen 0,7 s (18 query's).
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


async def _fill_links(username: str) -> dict[str, Any]:
    """10.000 links in 30 collecties (een kwart zonder), 0 tot 2 van 50 tags elk, 2000 met een bewaarde
    pagina, elke 100ste kapot; geeft de collecties, het aantal links per tag en per collectie."""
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
        # In de volgorde van rows: link i krijgt de tags en de tekst van i.
        ids = (await db.scalars(insert(Link).returning(Link.id, sort_by_parameter_order=True), rows)).all()
        pairs = {(ids[i], tags[(i * k) % TAGS]) for i in range(LINKS) for k in range(1, 1 + i % 3)}
        await db.execute(insert(link_tag_map), [{"link_id": a, "tag_id": b} for a, b in pairs])
        broken = ids[7::BROKEN_EVERY]
        await db.execute(
            insert(LinkCheck),
            [{"link_id": i, "status": "kapot", "reason": "HTTP 404", "broken_since": start} for i in broken],
        )
        await db.commit()
    per_tag = Counter(tag for _, tag in pairs)
    per_col = Counter(r["collection_id"] for r in rows)
    return {
        "tagged": len(pairs),
        "tags": tags,
        "per_tag": per_tag,
        "cols": cols,
        "per_col": per_col,
        "ids": ids,
    }


class _Queries:
    """Telt de query's naar PostgreSQL zolang het blok loopt."""

    def __enter__(self) -> list[str]:
        self.queries: list[str] = []
        self.engine = get_engine().sync_engine
        event.listen(self.engine, "before_cursor_execute", self._count)
        return self.queries

    def _count(self, conn, cursor, statement, *rest) -> None:  # noqa: ANN001
        self.queries.append(statement)

    def __exit__(self, *exc: object) -> None:
        event.remove(self.engine, "before_cursor_execute", self._count)


async def _timed(
    client, path: str, params: dict | None = None, *, body: dict | None = None
) -> tuple[float, Any]:
    with _Queries() as queries:
        start = time.perf_counter()
        if body is None:
            r = await client.get(path, params=params, headers={"Accept-Encoding": "gzip"})
        else:
            r = await client.post_json(path, body)
        took = time.perf_counter() - start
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


async def test_links_of_10000_stay_fast(make_client, admin, app):
    client = await make_client()
    await client.login("links")
    data = await _fill_links("links")

    # De eerste bladzijde van Links, zoals de webinterface ze opent.
    took, r = await _timed(client, "/api/v1/links", {"limit": 50})
    page = r.json()
    assert page["total"] == LINKS and len(page["items"]) == 50
    assert page["items"][0]["url"].endswith(f"/{LINKS - 1}/artikel-over-iets")  # nieuwste eerst
    assert took < PAGE_SECONDS, f"eerste bladzijde duurde {took:.2f} s"
    took, r = await _timed(client, "/api/v1/links", {"limit": 50, "sort": "name", "offset": LINKS - 1000})
    assert len(r.json()["items"]) == 50 and took < PAGE_SECONDS, took

    # De snelkiezer (Ctrl+O): de nieuwste 5000 compact, in één keer; de zoekbalk zoekt in alles.
    took, r = await _timed(client, "/api/v1/links/quick")
    quick = r.json()["items"]
    assert len(quick) == QUICK_MAX and r.json()["truncated"] is True
    assert quick[0]["url"].endswith(f"/{LINKS - 1}/artikel-over-iets")
    assert took < LIST_SECONDS, f"snelkiezer met {QUICK_MAX} links duurde {took:.2f} s"
    names = sum(len(q["name"]) + len(q["url"]) for q in quick)
    assert len(r.content) < names + QUICK_MAX * OVERHEAD_PER_QUICK, (len(r.content), names)

    # Tags en collecties met hun aantal links (de zijbalk).
    took, r = await _timed(client, "/api/v1/links/tags")
    assert len(r.json()) == TAGS and sum(t["link_count"] for t in r.json()) == data["tagged"]
    assert took < PAGE_SECONDS, took
    took, r = await _timed(client, "/api/v1/links/collections")
    assert len(r.json()) == COLLECTIONS and took < PAGE_SECONDS, took

    # Elke filter van de zijbalk, en een filter met een zoekterm erbij (backlog 242).
    tag3, col5 = data["tags"][3], data["cols"][5]
    filters: list[tuple[dict[str, Any], int]] = [
        ({"tag": "tag3"}, data["per_tag"][tag3]),
        ({"collection_id": str(col5)}, data["per_col"][col5]),
        ({"unsorted": "true"}, data["per_col"][None]),
        ({"pinned": "true"}, LINKS // 100),
        ({"q": "homelab", "pinned": "true"}, LINKS // 100),  # het woord staat in elke titel
        ({"q": "site8.example", "unsorted": "true"}, len(range(8, LINKS, 400))),  # i deelbaar door 4
        # Full-text en een tag samen: de pagina's met proxmox (i = 0, 50, ...) hebben enkel tag0, als i
        # niet deelbaar is door 3.
        ({"q": "proxmox", "tag": "tag0"}, len([i for i in range(0, WITH_TEXT, 50) if i % 3])),
    ]
    for params, want in filters:
        took, r = await _timed(client, "/api/v1/links", {**params, "limit": 50})
        assert r.json()["total"] == want and want > 0, (params, r.json()["total"], want)
        assert took < PAGE_SECONDS, f"{params} duurde {took:.2f} s"
    assert data["per_col"][None] == LINKS // 4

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

    # Alles exporteren (JSON met collecties en links, zonder de tekst van bewaarde pagina's).
    took, r = await _timed(client, "/api/v1/links/export")
    assert len(r.json()["links"]) == LINKS and took < LIST_SECONDS, took

    # 1000 links tegelijk een tag geven (Selecteren, backlog 210): één keer, niet per link.
    body = {"ids": [str(i) for i in data["ids"][:1000]], "action": "tag", "tags": ["groot"]}
    took, r = await _timed(client, "/api/v1/links/bulk", body=body)
    assert r.json()["changed"] == 1000 and took < LIST_SECONDS, took
    took, r = await _timed(client, "/api/v1/links", {"tag": "groot", "limit": 50})
    assert r.json()["total"] == 1000

    # Kapotte links (plugin links-controle): de filter en een ronde van de controle.
    await _plugins(admin, links_controle=True)
    took, r = await _timed(client, "/api/v1/links", {"broken": "true", "limit": 50})
    assert r.json()["total"] == LINKS // BROKEN_EVERY and took < PAGE_SECONDS, (r.json()["total"], took)
    assert all(
        item["check_status"] == "kapot" and item["check_reason"] == "HTTP 404" for item in r.json()["items"]
    )
    fake = FakeProber()
    with _Queries() as queries:
        start = time.perf_counter()
        checked = await link_check.check_round(get_settings(), fake)
        took = time.perf_counter() - start
    print(f"links-controle: {checked} nagekeken in {took:.3f} s, {len(queries)} query's")
    assert 0 < checked <= 20 and took < PAGE_SECONDS and len(queries) <= MAX_QUERIES, (
        checked,
        took,
        len(queries),
    )

    # Dubbels (backlog 248, plugin links-dubbels): 250 links komen nog eens binnen met een volgcode, zoals na
    # een tweede import. Alle adressen groeperen en de eerste 200 groepen in één keer samenvoegen: een vast
    # aantal query's, niet een per link of per groep.
    async with get_sessionmaker()() as db:
        user_id = (await db.scalars(select(User.id).where(User.username == "links"))).one()
        urls = (await db.scalars(select(Link.url).where(Link.id.in_(data["ids"][:250])))).all()
        await db.execute(
            insert(Link),
            [
                {"user_id": user_id, "url": f"{url}?utm_source=import", "name": "", "source": "bookmarks"}
                for url in urls
            ],
        )
        await db.commit()
    took, r = await _timed(client, "/api/v1/links/duplicates")
    found = r.json()
    assert (found["total_groups"], len(found["groups"]), found["truncated"]) == (250, 200, True), found
    assert took < LIST_SECONDS, f"dubbels in {LINKS + 250} links zoeken duurde {took:.2f} s"
    took, r = await _timed(client, "/api/v1/links/duplicates/merge-all", body={})
    merged = r.json()
    assert (merged["groups"], merged["removed"], merged["remaining"]) == (200, 200, 50), merged
    assert took < LIST_SECONDS, f"200 groepen samenvoegen duurde {took:.2f} s"
