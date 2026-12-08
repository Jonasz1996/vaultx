"""Backlog 201: opruimlijst voor Authentik op SSO-migratie (enkel lezen, enkel beheerders)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.fake_npm import proxy_host

URL = "/api/v1/sso-migration/opruimen"


def _ago(days: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat().replace("+00:00", "Z")


def _login(ak, app: dict, days: float) -> None:
    """Een aanmelding zoals Authentik ze bewaart: de pk van de app als hex zonder streepjes."""
    ak.events.append(
        {
            "pk": f"ev-{len(ak.events)}",
            "action": "authorize_application",
            "created": _ago(days),
            "user": {"pk": 1, "username": "jonas"},
            "context": {"authorized_application": {"pk": app["pk"].replace("-", ""), "name": app["name"]}},
        }
    )


async def _npm(admin, fake_npm, domains_now: list[list[str]], gone: list[list[str]]) -> None:
    """NPM met hosts die er nu staan, en hosts die er stonden maar bij de volgende sync weg zijn."""
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    now_hosts = [proxy_host(i + 1, d) for i, d in enumerate(domains_now)]
    fake_npm.hosts = now_hosts + [proxy_host(100 + i, d) for i, d in enumerate(gone)]
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    conn = (await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)).json()
    nbase = f"/api/v1/organizations/{org['id']}/npm-connections/{conn['id']}"
    assert (await admin.post_json(f"{nbase}/sync", {})).status_code == 200
    fake_npm.hosts = now_hosts
    assert (await admin.post_json(f"{nbase}/sync", {})).status_code == 200


def _oauth2(ak, slug: str, redirect: str, **app) -> dict:
    p = ak.add_oauth2_provider({"name": f"{slug}-provider", "redirect_uris": [{"url": redirect}]})
    return ak.add_app(slug, p["pk"], **app)


async def test_cleanup_list(admin, make_client, fake_npm, fake_authentik):
    ak = fake_authentik
    await _npm(admin, fake_npm, [["grafana.domain.be"], ["*.lab.domain.be"]], [["plex.domain.be"]])
    grafana = _oauth2(ak, "grafana", "https://grafana.domain.be/login/generic_oauth")
    _login(ak, grafana, days=5)
    ak.add_provider("https://plex.domain.be", app="plex")  # host weg uit NPM, nooit aangemeld
    wiki = ak.add_app("wiki", ak.add_provider("https://wiki.lab.domain.be")["pk"])  # wildcard staat er nog
    _login(ak, wiki, days=120)
    # LDAP: geen authorize_application-events, dus geen "geen aanmelding"; nooit in NPM, dus geen "host weg".
    ldap_pk = 900
    ak.providers[ldap_pk] = {
        "pk": ldap_pk,
        "type": "ldap",
        "name": "nas-ldap",
        "assigned_application_slug": None,
    }
    ak.add_app("nas", ldap_pk, launch="https://nas.domain.be")
    # Nooit in de lijst: de app waarmee je in VaultX aanmeldt (slug uit de issuer) en wat van Authentik is.
    _oauth2(ak, "vaultx", "https://vaultx.domain.be/auth/callback")
    ak.add_oauth2_provider({"name": "authentik ingebouwd"})
    orphan = ak.add_oauth2_provider({"name": "oude-app"})  # provider zonder applicatie
    backchannel = ak.add_oauth2_provider({"name": "scim"})
    backchannel["assigned_backchannel_application_slug"] = "grafana"

    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["authentik"] and data["error"] is None and data["warnings"] == [], data
    by = {i["name"]: i for i in data["items"]}
    assert set(by) == {"Plex", "Wiki", "oude-app"}, by
    assert [x["code"] for x in by["Plex"]["reasons"]] == ["host_weg", "geen_aanmelding"]
    assert by["Plex"]["reasons"][0]["message"] == "plex.domain.be staat niet meer in NPM"
    assert by["Plex"]["reasons"][0]["since"] and by["Plex"]["reasons"][1]["since"] is None
    assert by["Plex"]["link"].endswith("/if/admin/#/core/applications/plex")
    assert by["Plex"]["method_label"] == "forward-auth"
    [idle] = by["Wiki"]["reasons"]
    assert (
        idle["code"] == "geen_aanmelding"
        and idle["message"] == "Geen aanmelding in 90 dagen"
        and idle["since"]
    )
    assert by["oude-app"]["type"] == "provider" and by["oude-app"]["provider_pk"] == orphan["pk"]
    assert by["oude-app"]["link"].endswith(f"/if/admin/#/core/providers/{orphan['pk']}")
    assert by["oude-app"]["reasons"][0]["code"] == "zonder_app"
    # grafana, plex, wiki en nas (vaultx telt niet); grafana, plex en wiki hebben aanmeldingen.
    assert data["checked"] == {"applications": 4, "with_events": 3}
    assert data["retention_days"] == 365

    member = await make_client()
    await member.login("bob")
    assert (await member.get(URL)).status_code == 403


async def test_short_retention_and_missing_rights_are_warnings(admin, fake_npm, fake_authentik):
    ak = fake_authentik
    await _npm(admin, fake_npm, [["grafana.domain.be"]], [])
    _oauth2(ak, "grafana", "https://grafana.domain.be/login/generic_oauth")
    ak.add_oauth2_provider({"name": "oude-app"})
    ak.admin_settings = {"event_retention": "weeks=4;days=2"}
    data = (await admin.get(URL)).json()
    assert data["retention_days"] == 30
    assert any("maar 30 dagen" in w for w in data["warnings"]), data["warnings"]

    ak.forbidden = {"GET /events/events/", "GET /providers/all/", "GET /admin/settings/"}
    data = (await admin.get(URL)).json()
    assert data["retention_days"] is None and data["items"] == [], data
    assert any("authentik_events.view_event" in w for w in data["warnings"]), data["warnings"]
    assert any("authentik_core.view_provider" in w for w in data["warnings"]), data["warnings"]


async def test_authentik_not_reachable(admin, fake_authentik):
    fake_authentik.down = True
    data = (await admin.get(URL)).json()
    assert not data["authentik"] and "niet bereikbaar" in data["error"]


def test_helpers():
    from app.services.authentik_cleanup import covered, own_slug, retention_days

    assert (
        own_slug("https://auth.example.com/application/o/vaultx-o-auth2-open-id/") == "vaultx-o-auth2-open-id"
    )
    assert own_slug("https://auth.example.com/application/o/vaultx") == "vaultx"
    assert own_slug("https://auth.example.com/") is None
    assert retention_days("days=365") == 365
    assert retention_days("weeks=3;days=2;hours=12") == 23.5
    assert retention_days("") is None
    assert covered("wiki.lab.example.com", {"*.lab.example.com"})
    assert not covered("a.wiki.lab.example.com", {"*.lab.example.com"})
    assert covered("grafana.example.com", {"grafana.example.com"})
