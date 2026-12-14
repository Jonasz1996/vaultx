"""Backlog 183: Nieuw in deze versie (Systeemstatus en dashboard, plugin systeemstatus)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import VaultxRelease
from app.services import nodes, preflight, releases
from tests.test_system import _plugin

A = "a" * 40
B = "b" * 40
C = "c" * 40


def row(pr: int, title: str, on_update: str = "niets", migration: str = "geen") -> dict:
    return {"pr": pr, "title": title, "migration": migration, "on_update": on_update}


V1 = [row(2, "Twee"), row(1, "Een")]
V2 = [
    row(4, "Vier", "Zet in *Integraties* de prioriteit op 2", "0061"),
    row(3, "Drie", "niets (de plugin staat uit)"),
    *V1,
]
V3 = [row(5, "Vijf"), *V2]


async def _observe(rows, sha: str, ago: timedelta = timedelta(0)) -> VaultxRelease | None:
    async with get_sessionmaker()() as db:
        rel = await releases.observe(db, rows=rows, sha=sha, now=datetime.now(UTC) - ago)
        await db.commit()
        return rel


async def _count() -> int:
    async with get_sessionmaker()() as db:
        return await db.scalar(select(func.count()).select_from(VaultxRelease)) or 0


async def test_first_start_is_the_baseline_then_only_new_prs_count():
    base = await _observe(V1, A, ago=timedelta(days=1))
    assert base is not None and base.baseline and base.prs == [] and base.known_prs == [1, 2]
    assert await _observe(V1, A) is None  # elke heartbeat: niets nieuw
    rel = await _observe(V2, B)
    assert rel is not None and not rel.baseline
    assert rel.prs == [4, 3] and rel.known_prs == [1, 2, 3, 4] and rel.commit_sha == B
    # Tijdens een rollende update draait een node nog de oude code: die voegt niets toe.
    assert await _observe(V1, A) is None
    # Een PR die verdween uit CHANGELOG.md blijft gekend.
    rel = await _observe([row(5, "Vijf"), row(4, "Vier")], C)
    assert rel is not None and rel.prs == [5] and rel.known_prs == [1, 2, 3, 4, 5]
    assert await _count() == 3
    # Zonder CHANGELOG.md naast de code (kleine bundel): niets.
    assert await _observe([], C) is None


async def test_nodes_that_start_together_make_one_release():
    await _observe(V1, A)
    results = await asyncio.gather(*(_observe(V2, B) for _ in range(3)))
    assert sum(r is not None for r in results) == 1
    assert await _count() == 2


async def test_overview_unseen_per_admin_and_seen_only_moves_forward(admin, make_client, monkeypatch):
    monkeypatch.setattr(releases, "running_changelog", lambda: tuple(V3))  # de code die nu draait
    await _observe(V1, A, ago=timedelta(days=2))
    r = await admin.get("/api/v1/system/releases")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["unseen"] is False and body["releases"] == [] and body["latest_id"] is None
    assert body["since"] is not None  # vanaf hier houdt VaultX bij

    await _observe(V2, B, ago=timedelta(days=1))
    await _observe(V3, C)
    body = (await admin.get("/api/v1/system/releases")).json()
    assert body["unseen"] is True
    assert [rel["commit_short"] for rel in body["releases"]] == ["ccccccc", "bbbbbbb"]
    items = [i for rel in body["releases"] for i in rel["items"]]
    assert [i["pr"] for i in items] == [5, 4, 3]
    four = items[1]
    assert four["title"] == "Vier" and four["migration"] == "0061" and four["kind"] == "doen"
    assert four["url"] is None  # de publieke repo (standaard) krijgt enkel releases, geen PR's
    assert items[2]["kind"] == "weten" and items[0]["kind"] == "niets"
    assert body["counts"] == {"prs": 3, "doen": 1, "weten": 1, "migrations": 1}
    latest = body["latest_id"]

    # Gezien tot de oudste van de twee: de nieuwste blijft ongezien.
    older = body["releases"][1]["id"]
    r = await admin.post_json("/api/v1/system/releases/seen", {"release_id": older})
    assert r.status_code == 204, r.text
    body = (await admin.get("/api/v1/system/releases")).json()
    assert body["unseen"] is True and [rel["id"] for rel in body["releases"]] == [latest]

    r = await admin.post_json("/api/v1/system/releases/seen", {"release_id": latest})
    assert r.status_code == 204
    body = (await admin.get("/api/v1/system/releases")).json()
    # Alles gezien: de laatste update blijft te bekijken, zonder melding.
    assert body["unseen"] is False and [rel["id"] for rel in body["releases"]] == [latest]
    # Nooit terug naar een oudere.
    assert (await admin.post_json("/api/v1/system/releases/seen", {"release_id": older})).status_code == 204
    assert (await admin.get("/api/v1/system/releases")).json()["unseen"] is False
    assert (await admin.post_json("/api/v1/system/releases/seen", {"release_id": 999_999})).status_code == 404
    assert (await admin.post_json("/api/v1/system/releases/seen", {"release_id": 0})).status_code == 422

    # Een tweede beheerder heeft zijn eigen Gezien.
    other = await make_client()
    await other.login("tweede", groups=["vaultx-admins"])
    assert (await other.get("/api/v1/system/releases")).json()["unseen"] is True


async def test_pr_no_longer_in_the_changelog_still_shows_its_number(admin, monkeypatch):
    await _observe(V1, A)
    await _observe(V2, B)
    monkeypatch.setattr(releases, "running_changelog", lambda: tuple(V1))
    items = (await admin.get("/api/v1/system/releases")).json()["releases"][0]["items"]
    assert [(i["pr"], i["title"], i["kind"]) for i in items] == [(4, None, "niets"), (3, None, "niets")]


async def test_only_admins_and_plugin_off_gives_404(admin, make_client):
    user = await make_client()
    await user.login("jonas")
    assert (await user.get("/api/v1/system/releases")).status_code == 403
    assert (await user.post_json("/api/v1/system/releases/seen", {"release_id": 1})).status_code == 403
    await _plugin(admin, False)
    assert (await admin.get("/api/v1/system/releases")).status_code == 404
    await _plugin(admin, None)
    assert (await admin.get("/api/v1/system/releases")).status_code == 200


async def test_heartbeat_observes_only_with_the_plugin_on(admin, monkeypatch):
    monkeypatch.setattr(releases, "running_changelog", lambda: tuple(V1))
    await _plugin(admin, False)
    await nodes.observe_release()
    assert await _count() == 0
    await _plugin(admin, None)
    await nodes.observe_release()
    assert await _count() == 1


def test_the_running_changelog_is_this_repo():
    rows = releases.running_changelog()
    assert rows and rows[0]["pr"] > 300
    assert rows == tuple(preflight.changelog(preflight.ROOT))
    assert releases.running_changelog() is rows  # één keer gelezen per proces


def test_pr_links_only_for_a_development_repo(monkeypatch):
    """De publieke repo (standaard) krijgt enkel releases: geen link naar een PR van de ontwikkelrepo."""
    assert releases.pull_url(4) is None
    assert releases.pull_url(4, "https://github.com/JBogaert-Labs/VaultX/") is None
    monkeypatch.setattr(get_settings(), "updates_repo", "example/vaultx")
    assert releases.pull_url(4) == "https://github.com/example/vaultx/pull/4"
