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
    # Backlog 207: een .zip met bijlagen, zonder wachtwoord.
    r = await c.post_json(vault, {"format": "zip", "items": 9, "attachments": 3, "encrypted": False})
    assert r.status_code == 204, r.text

    for url, bad in (
        (notes, {"event": "wissen", "notes": 1}),
        (notes, {"event": "export", "notes": -1}),
        (notes, {"event": "export"}),
        (vault, {"format": "csv", "items": 1}),
        (vault, {"items": -5}),
        (vault, {"format": "zip", "items": 1, "attachments": -1}),
    ):
        assert (await c.post_json(url, bad)).status_code == 422, (url, bad)

    # Zonder kluis kan je niets melden.
    other = await make_client()
    await other.login("eve")
    assert (await other.post_json(notes, {"event": "export", "notes": 1})).status_code == 404
    assert (await other.post_json(vault, {"items": 1})).status_code == 404

    items = (await admin.get("/api/v1/audit", params={"action": "vault."})).json()["items"]
    notes_actions = {"vault.note.export", "vault.note.import.done"}
    got = {e["action"]: e["details"] for e in items if e["action"] in notes_actions}
    assert got == {
        "vault.note.export": {"notes": 12, "attachments": 3},
        "vault.note.import.done": {"notes": 5, "attachments": 1, "skipped": 2},
    }
    exports = [e["details"] for e in items if e["action"] == "vault.export"]
    assert exports == [  # nieuwste eerst
        {"format": "zip", "items": 9, "notes": 0, "attachments": 3, "versleuteld": False},
        {"format": "noodkit", "items": 40, "notes": 12, "attachments": 0, "versleuteld": True},
    ]
    assert "Geheim plan" not in json.dumps(items)


async def test_export_report_follows_the_plugin(make_client):
    """Plugin kluis-export uit: enkel de noodkit kan nog gemeld worden."""
    from app.core.config import get_settings

    c = await make_client()
    await enroll(c, "jonas")
    settings = get_settings()
    old = settings.plugins_disabled
    try:
        settings.plugins_disabled = ["kluis-export"]
        vault = "/api/v1/me/vault/report"
        assert (await c.post_json(vault, {"format": "zip", "items": 1})).status_code == 404
        assert (await c.post_json(vault, {"format": "noodkit", "items": 1})).status_code == 204
    finally:
        settings.plugins_disabled = old


async def test_full_exports_trip_an_ntfy_alert_without_names(make_client, ntfy_box, monkeypatch):
    """Backlog 137: een volledige export (hele Configs-kluis, alle notities, noodkit) geeft een
    melding met prioriteit 3, zonder naam of inhoud; een map exporteren niet."""
    from app.core.config import get_settings
    from app.services import ntfy

    c = await make_client()
    await c.login("jonas", email="jonas.export@example.com")
    await enroll(c, "jonas", email="jonas.export@example.com")
    await c.post_json("/api/v1/me/configs/report", {"event": "export", "files": 3, "whole": False})
    await c.post_json("/api/v1/me/configs/report", {"event": "import", "files": 3})
    await c.post_json("/api/v1/me/notes/report", {"event": "import", "notes": 2})
    await ntfy.drain()
    assert ntfy_box.sent == []

    await c.post_json("/api/v1/me/configs/report", {"event": "export", "files": 8, "whole": True})
    await c.post_json("/api/v1/me/notes/report", {"event": "export", "notes": 12, "attachments": 3})
    await c.post_json("/api/v1/me/vault/report", {"format": "noodkit", "items": 40, "notes": 12})
    report = {"format": "zip", "items": 9, "attachments": 3, "encrypted": False}
    await c.post_json("/api/v1/me/vault/report", report)
    await ntfy.drain()
    titles = {m["title"]: m for m in ntfy_box.sent}
    assert set(titles) == {
        "Hele Configs-kluis geëxporteerd",
        "Alle notities geëxporteerd",
        "Noodkit gemaakt",
        "Kluis geëxporteerd",
    }
    assert all(m["priority"] == 3 for m in ntfy_box.sent)
    assert "(8 bestanden)" in titles["Hele Configs-kluis geëxporteerd"]["message"]
    assert "(9 items, 3 bijlagen, ONVERSLEUTELD)" in titles["Kluis geëxporteerd"]["message"]
    assert titles["Noodkit gemaakt"]["click"].endswith("/audit?action=vault.export")
    raw = json.dumps(ntfy_box.sent)
    assert "jonas" not in raw and "example.com" not in raw

    # Uit te zetten (Integraties > Melding bij een volledige export).
    monkeypatch.setattr(get_settings(), "ntfy_exports", False)
    ntfy.reset()
    before = len(ntfy_box.sent)
    await c.post_json("/api/v1/me/vault/report", {"format": "noodkit", "items": 41})
    await ntfy.drain()
    assert len(ntfy_box.sent) == before
