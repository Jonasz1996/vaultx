"""SSO-inventaris (punt 2, 30/11): een aanbeveling voor elke app, ook buiten de vaste afspraken."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.i18n import translate
from app.services.sso_capabilities import APPS, CAPABILITY_LABELS, info_for
from app.services.sso_recipes import RECIPES, app_kind, capability_labels, kind_label, recipe_for


def _app(name: str, url: str | None = None, app_type: str | None = None, auth: str = "unknown"):
    return SimpleNamespace(name=name, url=url, app_type=app_type, hosts=[], auth_method=auth)


@pytest.mark.parametrize(
    ("name", "url", "app_type", "kind", "method"),
    [
        ("Jellyfin", "https://jellyfin.example.com", "jellyfin", "jellyfin", "ldap"),
        ("Zabbix", "https://zabbix.example.com", None, "zabbix", "ldap"),
        ("BookStack", "https://wiki.example.com", None, "bookstack", "oidc"),
        ("Linkwarden", "https://links.example.com", None, "linkwarden", "oidc"),
        ("Sonarr", "https://sonarr.example.com", "sonarr", "sonarr", "forward_auth"),
        ("Prometheus", "https://prom.example.com", "prometheus", "prometheus", "forward_auth"),
        ("Plex", "https://plex.example.com", "plex", "plex", "keep_local"),
        # OIDC via de custom integratie sso_login (SSO-plugin), niet forward-auth: dat blokkeert de app.
        ("Home Assistant", "https://ha.example.com", "home-assistant", "home-assistant", "oidc"),
        ("Pi-hole", "https://dns.example.com", "pihole", "pihole", "forward_auth"),
        ("Keycloak", "https://kc.example.com", "keycloak", "keycloak", "keep_local"),
    ],
)
def test_every_known_app_gets_a_recommendation(name, url, app_type, kind, method):
    a = _app(name, url, app_type)
    assert app_kind(a) == kind
    assert recipe_for(a)[1].method == method


def test_reasons_and_capabilities():
    ha = recipe_for(_app("Home Assistant", app_type="home-assistant"))[1]
    # De reden is een N_()-constante (Engels), vertaald waar ze getoond wordt.
    assert "API-clients" in translate("nl", ha.reason)
    sonar = recipe_for(_app("SonarQube", "https://sonar.lan"))[1]
    assert sonar.method == "ldap"
    open_app = recipe_for(_app("Iets eigens", "https://iets.lan", auth="none"))[1]
    assert "geen login" in open_app.reason
    assert capability_labels("gitlab") == ["OIDC", "SAML", "LDAP"]
    assert capability_labels("proxmox") == ["OIDC", "LDAP"] and kind_label("pbs") == "Proxmox Backup Server"
    assert capability_labels(None) == [] and kind_label("iets") is None
    # Grafana kent OIDC: de redirect komt uit de kennisbank.
    assert recipe_for(_app("Grafana", "https://grafana.lan", "grafana"))[1].redirect_templates


def test_knowledge_base_is_consistent():
    for key, info in APPS.items():
        assert info.label and set(info.methods) <= set(CAPABILITY_LABELS), key
    # Elke vaste afspraak staat ook in het overzicht.
    for key in RECIPES:
        assert info_for(key) is not None, key


async def test_overview_lists_capabilities(admin):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {"name": "GitLab", "url": "https://gitlab.lan", "app_type": "gitlab", "auth_method": "app"}
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/applications", body)
    assert r.status_code == 201, r.text
    items = (await admin.get("/api/v1/sso-migration")).json()["items"]
    gl = next(i for i in items if i["name"] == "GitLab")
    assert gl["kind_label"] == "GitLab" and gl["capabilities"] == ["OIDC", "SAML", "LDAP"]
    assert gl["recommended_method"] == "oidc"
