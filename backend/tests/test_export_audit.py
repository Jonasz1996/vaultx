"""Backlog 136: noodkit en notities (export, import) in de auditlog, met enkel aantallen."""

from __future__ import annotations

import json

from tests.test_vault import enroll


async def test_notes_and_noodkit_reports_are_counts_only(make_client, admin):
    c = await make_client()
    await enroll(c, "jonas")
    notes = "/api/v1/me/notes/report"
    vault = "/api/v1/me/vault/report"
    assert (await c.post_json(notes, {"event": "export", "notes": 12, "attachments": 3})).status_code == 204
    r = await c.post_json(notes, {"event": "import", "notes": 5, "attachments": 1, "skipped": 2})
    assert r.status_code == 204, r.text
    r = await c.post_json(vault, {"format": "noodkit", "items": 40, "notes": 12, "titel": "Geheim plan"})
    assert r.status_code == 204, r.text

    for url, bad in (
        (notes, {"event": "wissen", "notes": 1}),
        (notes, {"event": "export", "notes": -1}),
        (notes, {"event": "export"}),
        (vault, {"format": "csv", "items": 1}),
        (vault, {"items": -5}),
    ):
        assert (await c.post_json(url, bad)).status_code == 422, (url, bad)

    # Zonder kluis kan je niets melden.
    other = await make_client()
    await other.login("eve")
    assert (await other.post_json(notes, {"event": "export", "notes": 1})).status_code == 404
    assert (await other.post_json(vault, {"items": 1})).status_code == 404

    items = (await admin.get("/api/v1/audit", params={"action": "vault."})).json()["items"]
    got = {
        e["action"]: e["details"]
        for e in items
        if e["action"] in {"vault.note.export", "vault.note.import.done", "vault.export"}
    }
    assert got == {
        "vault.note.export": {"notes": 12, "attachments": 3},
        "vault.note.import.done": {"notes": 5, "attachments": 1, "skipped": 2},
        "vault.export": {"format": "noodkit", "items": 40, "notes": 12},
    }
    assert "Geheim plan" not in json.dumps(items)
