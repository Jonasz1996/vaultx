"""Over & updates (plugin over-updates): versie, releases, wie bijwerkt, zelfupdate; en de taal."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app import __version__
from app.core.config import get_settings
from app.services import about
from tests.test_nodes import A, B, _beat

TAG_SHA = "3" * 40
MAIN_SHA = "4" * 40


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Geen echte markers of mappen van deze machine; GitHub enkel via een mock."""
    s = get_settings()
    monkeypatch.setattr(s, "selfupdate_request_dir", str(tmp_path / "req"))
    monkeypatch.setattr(s, "selfupdate_state_dir", str(tmp_path / "state"))
    monkeypatch.setattr(s, "managed_by", None)
    monkeypatch.setattr(s, "releases_url", None)
    monkeypatch.setattr(s, "sponsor_url", None)
    monkeypatch.setattr(s, "coffee_url", None)
    monkeypatch.setattr(s, "docs_url", None)
    monkeypatch.setattr(about, "CLUSTERFORGE_MARKERS", (str(tmp_path / "cf-vaultx.service"),))
    monkeypatch.setattr(about, "DOCKER_MARKERS", (str(tmp_path / ".dockerenv"),))
    about.TRANSPORT = httpx.MockTransport(lambda request: httpx.Response(503))
    about.forget()
    yield tmp_path
    about.TRANSPORT = None
    about.forget()


def helper_installed(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    (state / "helper.json").write_text(
        json.dumps({"version": 1, "origin": "https://github.com/o/vaultx.git"})
    )


def github(releases: list[dict], calls: list[str] | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        if calls is not None:
            calls.append(request.url.path)
        if request.url.path == "/repos/org/vaultx/releases":
            return httpx.Response(200, json=releases)
        if request.url.path == "/repos/org/vaultx/commits/v99.0.0":
            return httpx.Response(200, json={"sha": TAG_SHA})
        if request.url.path == "/repos/org/vaultx/commits/main":
            return httpx.Response(200, json={"sha": MAIN_SHA})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


RELEASES = [
    {"tag_name": "v99.1.0-rc.1", "name": "RC", "body": "rc", "prerelease": True, "draft": False},
    {
        "tag_name": "v99.0.0",
        "name": "VaultX 99",
        "body": "## Nieuw\n- alles",
        "prerelease": False,
        "draft": False,
        "target_commitish": "main",
        "published_at": "2026-12-13T10:00:00Z",
    },
    {"tag_name": "v0.0.1", "name": "Oud", "body": "", "prerelease": False, "draft": False},
    {"tag_name": "v100.0.0", "name": "Concept", "body": "", "prerelease": False, "draft": True},
]


async def _plugin(admin, on: bool | None) -> None:
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"over-updates": on}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text


async def test_admins_only_and_plugin_switch(admin, make_client):
    r = await admin.get("/api/v1/about")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == __version__
    assert body["links"]["sponsor"] is None and body["links"]["coffee"] is None  # leeg = geen knop
    user = await make_client()
    await user.login("jonas")
    assert (await user.get("/api/v1/about")).status_code == 403
    await _plugin(admin, False)
    assert (await admin.get("/api/v1/about")).status_code == 404


async def test_links_follow_settings(admin, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "releases_url", "https://github.com/org/vaultx")
    monkeypatch.setattr(s, "coffee_url", "https://buymeacoffee.com/iemand")
    monkeypatch.setattr(s, "sponsor_url", "https://github.com/sponsors/iemand")
    links = (await admin.get("/api/v1/about")).json()["links"]
    assert links["releases"] == "https://github.com/org/vaultx/releases"
    assert links["docs"] == "https://github.com/org/vaultx/tree/main/docs"
    assert links["coffee"] == "https://buymeacoffee.com/iemand"
    assert links["sponsor"] == "https://github.com/sponsors/iemand"
    monkeypatch.setattr(s, "docs_url", "https://org.github.io/vaultx")
    monkeypatch.setattr(s, "coffee_url", "javascript:alert(1)")
    monkeypatch.setattr(s, "sponsor_url", "")
    links = (await admin.get("/api/v1/about")).json()["links"]
    assert links["docs"] == "https://org.github.io/vaultx"
    assert links["coffee"] is None
    assert links["sponsor"] is None


def test_support_links_default_to_the_project():
    """Jonas 14/12: de knoppen Sponsor on GitHub en Buy me a coffee staan er standaard."""
    from app.core.config import Settings

    assert Settings.model_fields["sponsor_url"].default == "https://github.com/sponsors/Jonasz1996"
    assert Settings.model_fields["coffee_url"].default == "https://buymeacoffee.com/jbogaertlabs"


def test_repo_parsing(monkeypatch):
    s = get_settings()
    for raw, want in [
        ("https://github.com/org/vaultx", "org/vaultx"),
        ("https://github.com/org/vaultx.git", "org/vaultx"),
        ("https://github.com/org/vaultx/releases", "org/vaultx"),
        ("org/vaultx", "org/vaultx"),
        ("https://gitlab.com/org/vaultx", None),
        ("http://github.com/org/vaultx", None),
    ]:
        monkeypatch.setattr(s, "releases_url", raw)
        assert about.repo(s) == want, raw


def test_versions_sort_like_semver():
    assert about.parse_version("v1.2.10") > about.parse_version("1.2.9")
    assert about.parse_version("1.3.0-rc.1") < about.parse_version("1.3.0")
    assert about.parse_version("main") is None


async def test_releases_only_after_controleren(admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "releases_url", "https://github.com/org/vaultx")
    calls: list[str] = []
    about.TRANSPORT = github(RELEASES, calls)
    r = (await admin.get("/api/v1/about/releases")).json()
    assert r["status"] == "niet-gecontroleerd" and calls == []
    r = (await admin.get("/api/v1/about/releases", params={"vernieuwen": "true"})).json()
    assert r["status"] == "nieuwer"
    assert r["latest"]["tag"] == "v99.0.0" and r["latest"]["notes"].startswith("## Nieuw")
    assert [x["tag"] for x in r["releases"]] == ["v99.1.0-rc.1", "v99.0.0", "v0.0.1"]  # geen concept
    assert r["target"] == {
        "tag": "v99.0.0",
        "branch": "main",
        "commit": TAG_SHA,
        "commit_short": TAG_SHA[:7],
        "url": f"https://github.com/org/vaultx/commit/{TAG_SHA}",
    }
    # Daarna uit het geheugen, ook zonder vernieuwen.
    n = len(calls)
    assert (await admin.get("/api/v1/about/releases")).json()["cached"] is True
    assert len(calls) == n


async def test_no_releases_falls_back_to_branch_commit(admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "releases_url", "https://github.com/org/vaultx")
    about.TRANSPORT = github([])
    r = (await admin.get("/api/v1/about/releases", params={"vernieuwen": "true"})).json()
    assert r["status"] == "geen-releases"
    assert (
        r["target"]["tag"] is None and r["target"]["commit"] == MAIN_SHA and r["target"]["branch"] == "main"
    )


async def test_github_down_is_not_an_error(admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "releases_url", "https://github.com/org/vaultx")
    r = await admin.get("/api/v1/about/releases", params={"vernieuwen": "true"})
    assert r.status_code == 200
    assert r.json()["status"] == "onbekend"


async def test_clusterforge_blocks_the_button(admin, isolated, monkeypatch):
    helper_installed(isolated)
    (isolated / "cf-vaultx.service").write_text("[Unit]\n")
    m = (await admin.get("/api/v1/about")).json()["management"]
    assert m["mode"] == "clusterforge" and m["selfupdate"] is False
    r = await admin.request(
        "POST", "/api/v1/about/selfupdate", json={"tag": "v99.0.0"}, headers=admin.mutating_headers()
    )
    assert r.status_code == 422
    assert not (isolated / "req" / "request").exists()
    audit = (await admin.get("/api/v1/audit", params={"action": "system.selfupdate"})).json()["items"]
    assert audit and audit[0]["outcome"] == "denied"


async def test_managed_by_env_wins(admin, isolated, monkeypatch):
    helper_installed(isolated)
    monkeypatch.setattr(get_settings(), "managed_by", "clusterforge")
    assert (await admin.get("/api/v1/about")).json()["management"]["mode"] == "clusterforge"
    monkeypatch.setattr(get_settings(), "managed_by", "ansible")
    m = (await admin.get("/api/v1/about")).json()["management"]
    assert m["mode"] == "extern" and "ansible" in m["label"]


async def test_docker_and_cluster_have_no_button(admin, isolated):
    helper_installed(isolated)
    (isolated / ".dockerenv").write_text("")
    assert (await admin.get("/api/v1/about")).json()["management"]["mode"] == "docker"
    (isolated / ".dockerenv").unlink()
    await _beat("vaultx-1", A)
    await _beat("vaultx-2", B)
    m = (await admin.get("/api/v1/about")).json()["management"]
    assert m["mode"] == "cluster" and m["selfupdate"] is False


async def test_selfupdate_writes_only_a_request(admin, isolated):
    m = (await admin.get("/api/v1/about")).json()["management"]
    assert m["mode"] == "niet-ingericht" and m["selfupdate"] is False
    helper_installed(isolated)
    m = (await admin.get("/api/v1/about")).json()["management"]
    assert m["mode"] == "zelfupdate" and m["selfupdate"] is True
    assert m["origin"] == "https://github.com/o/vaultx.git"
    for bad in ("main", "v1.2.3; rm -rf /", "../v1.2.3", "1234567"):
        r = await admin.request(
            "POST", "/api/v1/about/selfupdate", json={"tag": bad}, headers=admin.mutating_headers()
        )
        assert r.status_code in (400, 422), bad
    r = await admin.request(
        "POST", "/api/v1/about/selfupdate", json={"tag": "v99.0.0"}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert (isolated / "req" / "request").read_text() == "v99.0.0\n"
    assert r.json()["pending"] == "v99.0.0"
    again = await admin.request(
        "POST", "/api/v1/about/selfupdate", json={"tag": "v99.0.0"}, headers=admin.mutating_headers()
    )
    assert again.status_code == 422
    audit = (await admin.get("/api/v1/audit", params={"action": "system.selfupdate"})).json()["items"]
    assert audit[0]["outcome"] == "success"


async def test_status_from_helper(admin, isolated):
    helper_installed(isolated)
    (isolated / "state" / "status.json").write_text(
        json.dumps(
            {"state": "teruggezet", "step": "klaar", "to": "v99.0.0", "message": "x", "log": "a" * 9000}
        )
    )
    st = (await admin.get("/api/v1/about/selfupdate")).json()["selfupdate"]
    assert st["state"] == "teruggezet" and len(st["log"]) == 8000
    # Een lopende update blokkeert een tweede verzoek.
    (isolated / "state" / "status.json").write_text(json.dumps({"state": "bezig", "step": "Frontend bouwen"}))
    r = await admin.request(
        "POST", "/api/v1/about/selfupdate", json={"tag": "v99.0.0"}, headers=admin.mutating_headers()
    )
    assert r.status_code == 422


async def test_locale_per_user_and_default(admin, make_client):
    me = (await admin.get("/api/v1/me")).json()
    assert me["locale"] is None and me["default_locale"] == get_settings().default_locale
    r = await admin.request(
        "PUT", "/api/v1/me/locale", json={"locale": "nl"}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert (await admin.get("/api/v1/me")).json()["locale"] == "nl"
    bad = await admin.request(
        "PUT", "/api/v1/me/locale", json={"locale": "<script>"}, headers=admin.mutating_headers()
    )
    assert bad.status_code == 422
    r = await admin.request(
        "PUT", "/api/v1/me/locale", json={"locale": None}, headers=admin.mutating_headers()
    )
    assert (await admin.get("/api/v1/me")).json()["locale"] is None
    # Standaardtaal per installatie, ook voor de loginpagina.
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"default_locale": "fr"}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    assert (await admin.get("/api/v1/me")).json()["default_locale"] == "fr"
    anon = await make_client()
    assert (await anon.get("/auth/methods")).json()["default_locale"] == "fr"
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"default_locale": "Nederlands"}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 422


async def test_live_log_from_update_log(admin, isolated):
    helper_installed(isolated)
    state = isolated / "state"
    (state / "status.json").write_text(
        json.dumps({"state": "bezig", "step": "Frontend bouwen", "log": "oud"})
    )
    (state / "update.log").write_text("==> Back-up\n" + "x" * 9000 + "\n==> Frontend bouwen\nnpm run build\n")
    st = (await admin.get("/api/v1/about/selfupdate")).json()["selfupdate"]
    assert st["log"].endswith("==> Frontend bouwen\nnpm run build\n") and len(st["log"]) == 8000
    # Een link naar een ander bestand leest VaultX niet.
    (state / "update.log").unlink()
    (state / "update.log").symlink_to(state / "status.json")
    st = (await admin.get("/api/v1/about/selfupdate")).json()["selfupdate"]
    assert st["log"] == "oud"
