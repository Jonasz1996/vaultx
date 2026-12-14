"""Backlog 223: notities incrementeel ophalen (ETag/304 op de lijsten, GET /me/notes/changes)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.db import get_sessionmaker
from app.services import notes as notes_service
from tests.test_notes import enc_file, note, upload
from tests.test_vault import enroll


async def _changes(c, since: str | None = None) -> dict:
    r = await c.get("/api/v1/me/notes/changes", params={"since": since} if since else None)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def no_overlap(monkeypatch):
    """Zonder overlap is precies te zien wat meekomt (met overlap komt een recente wijziging nog eens mee)."""
    monkeypatch.setattr(notes_service, "CHANGES_OVERLAP", timedelta(0))


async def test_list_etag_and_304(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    a = (await c.post_json("/api/v1/me/notes", note(account, "A", "a"))).json()

    r = await c.get("/api/v1/me/notes")
    tag = r.headers["etag"]
    assert tag.startswith('W/"') and r.headers["cache-control"] == "no-store, no-transform"
    r = await c.get("/api/v1/me/notes", headers={"If-None-Match": tag})
    assert r.status_code == 304 and r.content == b"" and r.headers["etag"] == tag
    # Ook in een lijst en zonder W/ (zwakke vergelijking).
    r = await c.get("/api/v1/me/notes", headers={"If-None-Match": f'"x", {tag[2:]}'})
    assert r.status_code == 304

    # Elke soort wijziging geeft een nieuwe ETag.
    seen = {tag}
    body = {**note(account, "A", "nieuw"), "base_revision": a["revision"]}
    steps = [
        lambda: c.put(f"/api/v1/me/notes/{a['id']}", json=body, headers=c.mutating_headers()),
        lambda: c.post_json(f"/api/v1/me/notes/{a['id']}/trash", {}),
        lambda: c.post_json(f"/api/v1/me/notes/{a['id']}/restore", {}),
        lambda: c.post_json("/api/v1/me/notes", note(account, "B", "b")),
        lambda: c.delete_(f"/api/v1/me/notes/{a['id']}"),
    ]
    for step in steps:
        assert (await step()).status_code in (200, 201, 204)
        r = await c.get("/api/v1/me/notes", headers={"If-None-Match": ", ".join(seen)})
        assert r.status_code == 200, "na een wijziging nooit 304"
        assert r.headers["etag"] not in seen
        seen.add(r.headers["etag"])


async def test_files_etag_and_304(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    r = await c.get("/api/v1/me/notes/files")
    empty = r.headers["etag"]
    assert (await c.get("/api/v1/me/notes/files", headers={"If-None-Match": empty})).status_code == 304
    f = (await upload(c, account, "foto.png", enc_file(account, b"png"))).json()
    r = await c.get("/api/v1/me/notes/files", headers={"If-None-Match": empty})
    assert r.status_code == 200 and [x["id"] for x in r.json()["files"]] == [f["id"]]
    full = r.headers["etag"]
    assert (await c.get("/api/v1/me/notes/files", headers={"If-None-Match": full})).status_code == 304
    assert (await c.delete_(f"/api/v1/me/notes/files/{f['id']}")).status_code == 204
    assert (await c.get("/api/v1/me/notes/files", headers={"If-None-Match": full})).status_code == 200


async def test_changes_returns_only_what_changed(make_client, no_overlap):
    c = await make_client()
    account = await enroll(c, "jonas")
    ids = {}
    for name in ("blijft", "bewerkt", "prullenbak", "weg"):
        ids[name] = (await c.post_json("/api/v1/me/notes", note(account, name, name))).json()

    first = await _changes(c)
    assert first["full"] is True and first["deleted"] == []
    assert {n["id"] for n in first["notes"]} == {n["id"] for n in ids.values()}
    datetime.fromisoformat(first["cursor"])  # een tijdstip met tijdzone

    edited = ids["bewerkt"]
    body = {**note(account, "bewerkt", "nieuw"), "base_revision": edited["revision"]}
    assert (
        await c.put(f"/api/v1/me/notes/{edited['id']}", json=body, headers=c.mutating_headers())
    ).is_success
    assert (await c.post_json(f"/api/v1/me/notes/{ids['prullenbak']['id']}/trash", {})).is_success
    assert (await c.delete_(f"/api/v1/me/notes/{ids['weg']['id']}")).status_code == 204
    new = (await c.post_json("/api/v1/me/notes", note(account, "nieuw", "n"))).json()

    second = await _changes(c, first["cursor"])
    assert second["full"] is False
    got = {n["id"]: n for n in second["notes"]}
    assert set(got) == {edited["id"], ids["prullenbak"]["id"], new["id"]}, "blijft komt niet mee"
    assert got[edited["id"]]["revision"] == edited["revision"] + 1
    assert got[ids["prullenbak"]["id"]]["deleted_at"] is not None
    assert second["deleted"] == [ids["weg"]["id"]]

    # Niets meer veranderd: leeg.
    third = await _changes(c, second["cursor"])
    assert third == {"cursor": third["cursor"], "full": False, "notes": [], "deleted": []}

    # Een wijziging buiten de service om (zoals een sleutelrotatie, die enkel de revisie ophoogt): de
    # trigger zet changed_at toch.
    async with get_sessionmaker()() as db:
        await db.execute(
            text("UPDATE vault_notes SET revision = revision + 1 WHERE id = :id"), {"id": ids["blijft"]["id"]}
        )
        await db.commit()
    fourth = await _changes(c, third["cursor"])
    assert [n["id"] for n in fourth["notes"]] == [ids["blijft"]["id"]]


async def test_changes_overlap_full_list_and_same_id_again(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    own_id = str(uuid.uuid4())
    created = await c.post_json("/api/v1/me/notes", {**note(account, "eigen id", "x"), "id": own_id})
    assert created.status_code == 201, created.text
    first = await _changes(c)

    # Met de overlap komt een recente wijziging nog eens mee: dubbel, nooit te weinig.
    again = await _changes(c, first["cursor"])
    assert again["full"] is False and [n["id"] for n in again["notes"]] == [own_id]

    # Weg en met hetzelfde id opnieuw aangemaakt: staat bij notes, niet bij deleted.
    assert (await c.delete_(f"/api/v1/me/notes/{own_id}")).status_code == 204
    assert (await _changes(c, first["cursor"]))["deleted"] == [own_id]
    again = await c.post_json("/api/v1/me/notes", {**note(account, "terug", "y"), "id": own_id})
    assert again.status_code == 201, again.text
    later = await _changes(c, first["cursor"])
    assert [n["id"] for n in later["notes"]] == [own_id] and later["deleted"] == []

    # Te oud (de tombstones gaan maar 90 dagen mee) of in de toekomst: de hele lijst.
    old = (datetime.now(UTC) - timedelta(days=91)).isoformat()
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    for since in (old, future):
        r = await _changes(c, since)
        assert r["full"] is True and [n["id"] for n in r["notes"]] == [own_id]
    # Rommel of geen tijdzone: 422.
    for bad in ("gisteren", "2026-12-09T10:00:00"):
        r = await c.get("/api/v1/me/notes/changes", params={"since": bad})
        assert r.status_code == 422, r.text


async def test_tombstones_are_pruned_and_survive_a_vault_reset(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    a = (await c.post_json("/api/v1/me/notes", note(account, "a", "a"))).json()
    b = (await c.post_json("/api/v1/me/notes", note(account, "b", "b"))).json()
    cursor = (await _changes(c))["cursor"]
    assert (await c.delete_(f"/api/v1/me/notes/{a['id']}")).status_code == 204
    # Een tombstone van meer dan 90 dagen oud verdwijnt bij de volgende verwijdering.
    async with get_sessionmaker()() as db:
        await db.execute(text("UPDATE vault_note_tombstones SET deleted_at = now() - interval '91 days'"))
        await db.commit()
    assert (await c.delete_(f"/api/v1/me/notes/{b['id']}")).status_code == 204
    async with get_sessionmaker()() as db:
        left = (await db.execute(text("SELECT note_id::text FROM vault_note_tombstones"))).scalars().all()
    assert left == [b["id"]]

    # Kluis gereset (alle notities weg via het account): het verwijderen lukt, ook zonder foreign key.
    c2 = await make_client()
    other = await enroll(c2, "bob")
    n = (await c2.post_json("/api/v1/me/notes", note(other, "x", "x"))).json()
    assert (await c2.post_json("/api/v1/me/vault/reset", {})).status_code == 204
    other = await enroll(c2, "bob")
    assert n["id"] in (await _changes(c2, cursor))["deleted"]


async def test_changes_is_gzipped(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    notes = [note(account, f"Notitie {i}", "tekst " * 50) for i in range(20)]
    assert (await c.post_json("/api/v1/me/notes/import", {"notes": notes})).status_code == 201
    r = await c.get("/api/v1/me/notes/changes", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    assert len(r.json()["notes"]) == 20
