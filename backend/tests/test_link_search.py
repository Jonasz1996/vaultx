"""Backlog 206: zoeken in de tekst van bewaarde pagina's (PostgreSQL full-text) met het stukje tekst
rond de treffer, en dat zonder elke tekst bij elke zoekopdracht opnieuw te ontleden."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import text, update

from app.core.db import get_sessionmaker
from app.models import Link
from app.repositories.links import TEXT_SEARCH_CHARS
from app.services.links import snippet_parts

FILLER = (
    "Een homelab draait vaak op een paar kleine servers in de kelder, met een NAS voor de bestanden "
    "en een router die alles aan elkaar knoopt. Wie daar back-ups van maakt, wil weten wat er gebeurt. "
)
RESTIC = (
    FILLER
    * 3
    + "Restic maakt versleutelde back-ups naar een NAS, met deduplicatie, zodat elke nacht een back-up "
    "klaar staat zonder dat de schijf volloopt.\n\nHerstellen kan per bestand. " + FILLER * 3
)
PBS = (
    "Proxmox Backup Server supports incremental, fully deduplicated backups of virtual machines and "
    "containers. Verify jobs check every chunk. Log in at vaultx.example.com with your account, "
    "or send an e-mail to the admin. Option x enables compression."
)


async def _link(c, url: str, **extra) -> dict:
    r = await c.post_json("/api/v1/links", {"url": url, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _text(link: dict, body: str) -> None:
    """De tekst van de pagina, zoals een leesbare kopie, Linkwarden-import of RSS-item hem zet."""
    async with get_sessionmaker()() as db:
        await db.execute(update(Link).where(Link.id == UUID(link["id"])).values(text_content=body))
        await db.commit()


async def _search(c, q: str) -> dict[str, list[dict] | None]:
    r = await c.get("/api/v1/links", params={"q": q, "sort": "name"})
    assert r.status_code == 200, r.text
    return {item["name"]: item["snippet"] for item in r.json()["items"]}


def _plain(snippet: list[dict]) -> str:
    return "".join(part["text"] for part in snippet)


def _hits(snippet: list[dict]) -> list[str]:
    return [part["text"] for part in snippet if part["hit"]]


async def test_page_text_is_searched_from_the_start_of_words_with_a_snippet(make_client):
    c = await make_client()
    await c.login("jonas")
    restic = await _link(c, "https://restic.net/", name="Restic")
    pbs = await _link(c, "https://pbs.example/", name="Proxmox Backup Server")
    await _link(c, "https://uitleg.example/", name="Deduplicatie uitgelegd")  # zonder tekst
    await _text(restic, RESTIC)
    await _text(pbs, PBS)

    found = await _search(c, "dedup")
    assert list(found) == ["Deduplicatie uitgelegd", "Proxmox Backup Server", "Restic"]
    assert found["Deduplicatie uitgelegd"] is None  # gevonden op de titel: geen stukje tekst
    snippet = found["Restic"]
    assert _hits(snippet) == ["deduplicatie"]
    plain = _plain(snippet)
    assert "versleutelde back-ups naar een NAS, met deduplicatie, zodat" in plain
    assert "\n" not in plain and "\x02" not in plain and "\x03" not in plain
    assert len(plain) <= 330 and plain.startswith("… ") and plain.endswith(" …")  # midden in de tekst
    assert _hits(found["Proxmox Backup Server"]) == ["deduplicated"]

    # Elk woord moet ergens staan: de titel en de tekst tellen samen.
    assert list(await _search(c, "restic nacht")) == ["Restic"]
    assert list(await _search(c, "DEDUP verify")) == ["Proxmox Backup Server"]
    assert _hits((await _search(c, "verify dedup"))["Proxmox Backup Server"]) == ["deduplicated", "Verify"]
    # In de tekst telt het begin van een woord; in titel, adres, beschrijving en tags elk stuk.
    assert list(await _search(c, "plicatie")) == ["Deduplicatie uitgelegd"]
    assert list(await _search(c, "kelder")) == ["Restic"]
    # Een adres of e-mailadres blijft één woord, zoals in de index; een koppelteken niet.
    assert list(await _search(c, "vaultx.example")) == ["Proxmox Backup Server"]
    assert list(await _search(c, "e-mail")) == ["Proxmox Backup Server"]
    # Eén letter enkel als heel woord (als begin van een woord zou ze bijna alles vinden).
    assert _hits((await _search(c, "x"))["Proxmox Backup Server"]) == ["x"]


async def test_odd_search_terms_never_break_the_query(make_client):
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://pbs.example/", name="PBS")
    await _text(link, PBS)
    for q in ["c++", "'", "a'b", "\\", "don't", ":*", "& | ! ( ) <->", "100%", "_", "x" * 400, "🙂", "é"]:
        r = await c.get("/api/v1/links", params={"q": q})
        assert r.status_code == 200, (q, r.text)
    # Andermans links blijven buiten beeld, ook via de tekst.
    other = await make_client()
    await other.login("anna")
    assert await _search(other, "deduplicated") == {}


async def test_only_the_start_of_a_long_page_is_searched(make_client):
    c = await make_client()
    await c.login("jonas")
    link = await _link(c, "https://lang.example/", name="Lang")
    await _text(link, "begin " + "woord " * (TEXT_SEARCH_CHARS // 6) + " helemaalachteraan")
    assert list(await _search(c, "begin")) == ["Lang"]
    assert await _search(c, "helemaalachteraan") == {}


async def test_text_search_always_uses_the_index(make_client):
    """De index en de functie van migratie 0068 gebruiken dezelfde uitdrukking als TEXT_SEARCH_CHARS,
    en de functie neemt de index ook als PostgreSQL een sequentiele scan goedkoper zou schatten."""
    c = await make_client()
    await c.login("jonas")
    await _text(await _link(c, "https://pbs.example/", name="PBS"), PBS)
    expr = f"left(text_content, {TEXT_SEARCH_CHARS})"
    async with get_sessionmaker()() as db:
        index = await db.scalar(text("SELECT pg_get_indexdef('ix_links_text_fts'::regclass)"))
        assert expr in index.replace('"left"', "left"), index
        function = "SELECT prosrc, proconfig FROM pg_proc WHERE proname = 'vaultx_links_with_text'"
        body, config = (await db.execute(text(function))).one()
        assert expr in body and config == ["enable_seqscan=off"]
        await db.execute(text("SET LOCAL enable_seqscan = off"))  # zoals in de functie
        query = body.replace("$1", "to_tsquery('simple', 'dedup:*')")
        plan = "\n".join(row[0] for row in await db.execute(text("EXPLAIN " + query)))
        assert "ix_links_text_fts" in plan, plan


def test_snippet_parts():
    whole = "Een back-up\n\n met deduplicatie"
    assert snippet_parts("  Een \x02back\x03-up\n\n met \x02dedup\x03licatie ", whole, whole) == [
        ("Een ", False),
        ("back", True),
        ("-up met ", False),
        ("dedup", True),
        ("licatie", False),
    ]
    # Midden in de tekst: "…" vooraan en achteraan; twee stukken met " … " ertussen (zoals ts_headline).
    head, tail = "Begin van de tekst. " + whole, "Nog veel meer. Einde."
    expected = [("… Een ", False), ("back", True), ("-up …", False)]
    assert snippet_parts("Een \x02back\x03-up", head, tail) == expected
    assert snippet_parts("Begin \x02van\x03 … \x02Einde\x03.", head, tail) == [
        ("Begin ", False),
        ("van", True),
        (" … ", False),
        ("Einde", True),
        (".", False),
    ]
    text = "woord " * 100 + "treffer"
    parts = snippet_parts("woord " * 100 + "\x02treffer\x03", text[:400], text[-400:], limit=50)
    assert parts == [(("woord " * 8).rstrip() + "…", False)]  # tussen twee woorden afgekapt
    assert snippet_parts("\x02\x03") == [] and snippet_parts("") == []
