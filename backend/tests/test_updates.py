"""Backlog 184: is er een nieuwere VaultX op GitHub? (plugin updates, standaard uit)"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx

from app.core.config import PUBLIC_REPO, get_settings
from app.services import preflight, releases, updates
from tests.test_system import _plugin

RUNNING = "1" * 40
MAIN = "2" * 40

CHANGELOG = """# Wijzigingen

## Nieuw sinds `77b2065`

| PR | Wat | Migratie | Bij de update |
|----|-----|----------|---------------|
| #9 | **Negen**: met een migratie | 0062 | Zet in *Integraties* `X` aan |
| #8 | **Acht** | geen | niets (de plugin staat uit) |
| #7 | **Zeven** | geen | niets |
"""


def github(
    sha: str = MAIN, calls: list[str] | None = None, changelog: str = CHANGELOG, repo: str = PUBLIC_REPO
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(f"{request.url.host}{request.url.path}")
        assert "authorization" not in request.headers  # VaultX stuurt niets mee
        if request.url.host == "api.github.com" and request.url.path == f"/repos/{repo}/commits/main":
            return httpx.Response(
                200, json={"sha": sha, "commit": {"committer": {"date": "2026-12-08T18:00:00Z"}}}
            )
        if (
            request.url.host == "raw.githubusercontent.com"
            and request.url.path == f"/{repo}/{sha}/CHANGELOG.md"
        ):
            return httpx.Response(200, text=changelog)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def running(monkeypatch, sha: str | None = RUNNING) -> None:
    monkeypatch.setattr(updates, "commit", lambda: sha)
    monkeypatch.setattr(
        releases,
        "running_changelog",
        lambda: ({"pr": 7, "title": "Zeven", "migration": "geen", "on_update": "niets"},),
    )


async def _updates(admin, on: bool | None):
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"updates": on}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text


async def test_off_by_default_admins_only_and_needs_systeemstatus(admin, make_client, monkeypatch):
    running(monkeypatch)
    updates.TRANSPORT = github()
    assert (await admin.get("/api/v1/system/updates")).status_code == 404
    await _updates(admin, True)
    assert (await admin.get("/api/v1/system/updates")).status_code == 200
    user = await make_client()
    await user.login("jonas")
    assert (await user.get("/api/v1/system/updates")).status_code == 403
    await _plugin(admin, False)
    assert (await admin.get("/api/v1/system/updates")).status_code == 404


async def test_newer_version_lists_the_new_prs_and_the_commit(admin, monkeypatch):
    running(monkeypatch)
    calls: list[str] = []
    updates.TRANSPORT = github(calls=calls)
    await _updates(admin, True)
    r = await admin.get("/api/v1/system/updates")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "nieuwer" and body["cached"] is False and body["message"] is None
    assert body["running"]["commit_short"] == "1111111"
    assert body["latest"] == {
        "commit": MAIN,
        "commit_short": "2222222",
        "date": "2026-12-08T18:00:00Z",
        "url": f"https://github.com/{PUBLIC_REPO}/commit/{MAIN}",
    }
    assert [(i["pr"], i["title"], i["kind"], i["migration"]) for i in body["items"]] == [
        (9, "Negen", "doen", "0062"),
        (8, "Acht", "weten", "geen"),
    ]
    # De publieke repo krijgt enkel releases: de PR-nummers horen bij de ontwikkelrepo, geen link.
    assert body["items"][0]["url"] is None
    assert body["counts"] == {"prs": 2, "doen": 1, "weten": 1, "migrations": 1}
    assert calls == [
        f"api.github.com/repos/{PUBLIC_REPO}/commits/main",
        f"raw.githubusercontent.com/{PUBLIC_REPO}/{MAIN}/CHANGELOG.md",
    ]


async def test_a_development_repo_links_its_prs(admin, monkeypatch):
    """Volgt een installatie de ontwikkelrepo (VAULTX_UPDATES_REPO), dan linken de PR's daarheen."""
    running(monkeypatch)
    monkeypatch.setattr(get_settings(), "updates_repo", "example/vaultx")
    updates.TRANSPORT = github(repo="example/vaultx")
    await _updates(admin, True)
    body = (await admin.get("/api/v1/system/updates")).json()
    assert body["status"] == "nieuwer", body
    assert body["latest"]["url"] == f"https://github.com/example/vaultx/commit/{MAIN}"
    assert [i["url"] for i in body["items"]] == [
        "https://github.com/example/vaultx/pull/9",
        "https://github.com/example/vaultx/pull/8",
    ]


async def test_same_commit_is_current_without_reading_the_changelog(monkeypatch):
    running(monkeypatch, MAIN[:7])  # VAULTX_COMMIT mag ook kort zijn
    calls: list[str] = []
    updates.TRANSPORT = github(calls=calls)
    body = await updates.check(get_settings())
    assert body["status"] == "actueel" and body["items"] == [] and len(calls) == 1
    # Andere commit, maar niets nieuws in CHANGELOG.md: ook actueel, met uitleg.
    updates.forget()
    running(monkeypatch)
    updates.TRANSPORT = github(
        changelog="| PR | Wat | Migratie | Bij de update |\n|--|--|--|--|\n| #7 | Zeven | geen | niets |\n"
    )
    body = await updates.check(get_settings())
    assert body["status"] == "actueel" and "zonder PR's die hier nog niet draaien" in body["message"]


async def test_an_hour_in_the_cache_and_refresh_at_most_once_a_minute(monkeypatch):
    running(monkeypatch)
    calls: list[str] = []
    updates.TRANSPORT = github(calls=calls)
    t = datetime(2026, 12, 8, 18, 0, tzinfo=UTC)
    settings = get_settings()
    assert (await updates.check(settings, now=t))["cached"] is False
    assert (await updates.check(settings, now=t + timedelta(minutes=59)))["cached"] is True
    assert (await updates.check(settings, refresh=True, now=t + timedelta(seconds=30)))["cached"] is True
    assert len(calls) == 2
    assert (await updates.check(settings, refresh=True, now=t + timedelta(minutes=2)))["cached"] is False
    # 59 minuten na Opnieuw kijken: nog uit de cache.
    assert (await updates.check(settings, now=t + timedelta(minutes=61)))["cached"] is True
    assert len(calls) == 4
    assert (await updates.check(settings, now=t + timedelta(minutes=63)))["cached"] is False


async def test_github_down_limited_or_odd_is_unknown_never_an_error(admin, monkeypatch):
    running(monkeypatch)
    await _updates(admin, True)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("weg", request=request)

    cases = [
        (httpx.MockTransport(down), "GitHub niet bereikbaar (ConnectError)"),
        (
            httpx.MockTransport(lambda r: httpx.Response(403, headers={"x-ratelimit-remaining": "0"})),
            "60 per uur",
        ),
        (httpx.MockTransport(lambda r: httpx.Response(404)), "bestaat niet"),
        (httpx.MockTransport(lambda r: httpx.Response(200, text="geen json")), "GitHub niet bereikbaar"),
        (httpx.MockTransport(lambda r: httpx.Response(200, json={"sha": "<script>"})), "geen commit"),
    ]
    for transport, why in cases:
        updates.forget()
        updates.TRANSPORT = transport
        r = await admin.get("/api/v1/system/updates")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "onbekend" and why in body["message"], body


def test_changelog_text_parses_like_the_file():
    text = (preflight.ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert preflight.parse_changelog(text) == preflight.changelog(preflight.ROOT)
    assert [r["pr"] for r in preflight.parse_changelog(CHANGELOG)] == [9, 8, 7]
