"""Backlog 270: welke versie van Authentik en NPM draait, en is er een nieuwere? (plugin updates)"""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest

from app.core.config import get_settings
from app.services import component_updates, updates
from app.services.component_updates import clean, parse_version, status
from tests.test_updates import _updates

URL = "/api/v1/system/updates/components"


def github(calls: list[str], *, authentik: str | None = "version/2026.8.3", npm: str | None = "v2.13.0"):
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers  # VaultX stuurt niets mee
        calls.append(request.url.path)
        tags = {
            "/repos/goauthentik/authentik/releases/latest": authentik,
            "/repos/NginxProxyManager/nginx-proxy-manager/releases/latest": npm,
        }
        tag = tags.get(request.url.path)
        if request.url.host != "api.github.com" or tag is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json={"tag_name": tag, "name": tag, "prerelease": False})

    return httpx.MockTransport(handler)


async def _npm(admin, name: str = "NPM") -> None:
    orgs = (await admin.get("/api/v1/organizations")).json()["items"]
    org = (
        orgs[0]
        if orgs
        else (await admin.post_json("/api/v1/organizations", {"slug": "ws", "name": "WS"})).json()
    )
    body = {
        "name": name,
        "base_url": f"http://{name.lower().replace(' ', '-')}.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    assert r.status_code == 201, r.text


def _by(d: dict) -> dict[str, dict]:
    return {f"{c['name']} {c['connection'] or ''}".strip(): c for c in d["components"]}


async def test_off_by_default_and_admins_only(admin, make_client):
    assert (await admin.get(URL)).status_code == 404
    await _updates(admin, True)
    assert (await admin.get(URL)).status_code == 200
    user = await make_client()
    await user.login("jonas")
    assert (await user.get(URL)).status_code == 403


async def test_authentik_says_it_itself_npm_from_github(admin, fake_authentik, fake_npm):
    calls: list[str] = []
    updates.TRANSPORT = github(calls)
    fake_authentik.version_info = {
        "version_current": "2026.8.3",
        "version_latest": "2026.10.1",
        "version_latest_valid": True,
        "outdated": True,
    }
    fake_npm.version = {"major": 2, "minor": 12, "revision": 3}
    await _npm(admin, "NPM")
    await _npm(admin, "NPM DMZ")
    await _updates(admin, True)

    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    d = r.json()
    assert not d["cached"] and "waar het draait" in d["how"]
    rows = _by(d)
    assert list(rows) == ["Authentik", "Nginx Proxy Manager NPM", "Nginx Proxy Manager NPM DMZ"]
    ak = rows["Authentik"]
    assert (ak["running"], ak["latest"], ak["status"], ak["source"]) == (
        "2026.8.3",
        "2026.10.1",
        "nieuwer",
        "authentik",
    )
    assert ak["url"] == "https://docs.goauthentik.io/releases/2026.10"
    npm = rows["Nginx Proxy Manager NPM"]
    assert (npm["running"], npm["latest"], npm["status"], npm["source"]) == (
        "2.12.3",
        "2.13.0",
        "nieuwer",
        "github",
    )
    assert npm["url"] == "https://github.com/NginxProxyManager/nginx-proxy-manager/releases/tag/v2.13.0"
    # Authentik wist de nieuwste zelf; GitHub enkel voor NPM, één keer voor twee koppelingen.
    assert calls == ["/repos/NginxProxyManager/nginx-proxy-manager/releases/latest"]

    # Een uur onthouden; Opnieuw kijken hoogstens één keer per minuut.
    assert (await admin.get(URL)).json()["cached"]
    assert (await admin.get(URL, params={"vernieuwen": "true"})).json()["cached"]
    assert len(calls) == 1


async def test_without_authentiks_own_check_github_decides(admin, fake_authentik, fake_npm, monkeypatch):
    calls: list[str] = []
    updates.TRANSPORT = github(calls)
    # Uit met AUTHENTIK_DISABLE_UPDATE_CHECK: version_latest_valid is dan false.
    fake_authentik.version_info = {
        "version_current": "2026.8.3",
        "version_latest": "0.0.0",
        "version_latest_valid": False,
    }
    fake_npm.version = {"major": 2, "minor": 13, "revision": 0}
    await _npm(admin)
    await _updates(admin, True)
    rows = _by((await admin.get(URL)).json())
    ak, npm = rows["Authentik"], rows["Nginx Proxy Manager NPM"]
    assert (ak["latest"], ak["status"], ak["source"], ak["url"]) == ("2026.8.3", "actueel", "github", None)
    assert (npm["status"], npm["url"]) == ("actueel", None)
    assert sorted(calls) == [
        "/repos/NginxProxyManager/nginx-proxy-manager/releases/latest",
        "/repos/goauthentik/authentik/releases/latest",
    ]

    # Opnieuw kijken na een minuut: meteen opnieuw gevraagd.
    monkeypatch.setattr(updates, "MIN_REFRESH", timedelta(0))
    fake_npm.version = {"major": 2, "minor": 12, "revision": 9}
    d = (await admin.get(URL, params={"vernieuwen": "true"})).json()
    assert not d["cached"] and _by(d)["Nginx Proxy Manager NPM"]["status"] == "nieuwer"


async def test_down_or_not_set_is_unknown_never_an_error(admin, fake_authentik, fake_npm, monkeypatch):
    await _npm(admin)
    await _updates(admin, True)
    # GitHub plat (503 in de tests): de versie die draait staat er wel, de nieuwste niet.
    rows = _by((await admin.get(URL)).json())
    ak, npm = rows["Authentik"], rows["Nginx Proxy Manager NPM"]
    assert (ak["running"], ak["latest"], ak["status"]) == ("2026.8.3", None, "onbekend")
    assert "GitHub antwoordde 503" in ak["message"]
    assert (npm["running"], npm["status"]) == ("2.16.0", "onbekend") and "503" in npm["message"]

    # Authentik en NPM plat.
    component_updates.forget()
    fake_authentik.down = True
    fake_npm.down = True
    rows = _by((await admin.get(URL)).json())
    assert rows["Authentik"]["status"] == "onbekend" and "niet bereikbaar" in rows["Authentik"]["message"]
    assert rows["Nginx Proxy Manager NPM"]["running"] is None
    assert rows["Nginx Proxy Manager NPM"]["message"].startswith("NPM: ")

    # Zonder Authentik-API.
    component_updates.forget()
    monkeypatch.setattr(get_settings(), "authentik_api_token", None)
    ak = _by((await admin.get(URL)).json())["Authentik"]
    assert ak["status"] == "niet ingesteld" and "Integraties" in ak["message"]


async def test_no_release_on_github(admin, fake_authentik):
    calls: list[str] = []
    updates.TRANSPORT = github(calls, authentik=None)
    await _updates(admin, True)
    ak = _by((await admin.get(URL)).json())["Authentik"]
    assert ak["status"] == "onbekend" and "Geen release gevonden" in ak["message"]


@pytest.mark.parametrize(
    ("raw", "cleaned", "parsed"),
    [
        ("version/2026.8.3", "2026.8.3", (2026, 8, 3)),
        ("v2.12.6", "2.12.6", (2, 12, 6)),
        ("2.12", "2.12", (2, 12, 0)),
        ("2026.10.0-rc1", "2026.10.0-rc1", (2026, 10, 0)),
        ("latest", None, None),
        (None, None, None),
        ("", None, None),
    ],
)
def test_versions(raw, cleaned, parsed):
    assert clean(raw) == cleaned
    assert parse_version(raw) == parsed


def test_status():
    assert status("2026.8.3", "2026.10.1") == "nieuwer"
    assert status("2026.10.1", "2026.8.3") == "actueel"  # bv. een voorlopige versie die al nieuwer is
    assert status("2.12.3", "2.12.3") == "actueel"
    assert status("2.12.3", None) == "onbekend"
    assert status(None, "2.13.0") == "onbekend"
