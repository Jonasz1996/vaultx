"""Backlog 228: vraagt de aanmeldflow per app in Authentik een tweede factor? Enkel lezen, beheerders."""

from __future__ import annotations

import uuid

URL = "/api/v1/authentik-mfa/apps"


def _oauth2(ak, slug: str, **flows: str) -> dict:
    """Een OIDC-app met (optioneel) een eigen aanmeld- of autorisatieflow (op slug)."""
    body = {"name": f"Provider for {slug}"}
    for key, flow_slug in flows.items():
        body[key] = ak.flows[flow_slug]
    p = ak.add_oauth2_provider(body)
    ak.add_app(slug, p["pk"])
    return p


def _ldap(ak, slug: str, bind_flow: str, *, mfa_support: bool = True) -> dict:
    pk = ak._next_pk
    ak._next_pk += 1
    p = {
        "pk": pk,
        "type": "ldap",
        "name": f"LDAP {slug}",
        "authorization_flow": ak.flows[bind_flow],
        "mfa_support": mfa_support,
        "assigned_application_slug": None,
    }
    ak.providers[pk] = p
    ak.add_app(slug, pk)
    return p


async def test_apps_where_a_password_suffices_come_first(admin, make_client, fake_authentik):
    ak = fake_authentik
    # De standaardflow van Authentik: MFA-stap die overslaat zonder toestel (optioneel).
    ak.add_provider("https://wiki.example.com", app="wiki")
    ak.add_flow("strict-login", mfa="deny")
    _oauth2(ak, "grafana", authentication_flow="strict-login")
    ak.add_flow("step-up", "authorization", mfa="configure", classes=("webauthn",))
    _oauth2(ak, "nas", authorization_flow="step-up")
    ak.add_flow("ldap-bind")  # bindflow zonder MFA-stap
    _ldap(ak, "printer", "ldap-bind")
    ak.add_app("bookmarks", None)  # enkel een link, geen provider: telt niet mee

    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["authentik"] and data["error"] is None and data["missing_rights"] == []
    assert data["default_flow"] == {
        "slug": "default-authentication-flow",
        "name": "Default Authentication Flow",
        "verdict": "optional",
        "classes": ["duo", "static", "totp", "webauthn"],
        "fallback": False,
    }
    assert data["weakest_flow"] is None
    apps = {a["slug"]: a for a in data["apps"]}
    # Wachtwoord volstaat eerst, dan optioneel (op naam), verplicht laatst.
    assert [a["slug"] for a in data["apps"]] == ["printer", "grafana", "wiki", "nas"]
    assert data["counts"] == {"none": 1, "optional": 2, "required": 1}

    printer = apps["printer"]
    assert printer["kind"] == "ldap" and printer["kind_label"] == "LDAP"
    assert printer["verdict"] == "none" and printer["flow"] == "ldap-bind" and printer["notes"] == []

    wiki = apps["wiki"]
    assert wiki["kind_label"] == "Proxy" and wiki["flow"] == "default-authentication-flow"
    assert wiki["verdict"] == "optional" and not wiki["own_flow"] and not wiki["every_visit"]
    assert wiki["link"].endswith("/if/admin/#/core/applications/wiki")

    # Een strengere eigen aanmeldflow helpt niet: wie al aangemeld is, slaat die over.
    grafana = apps["grafana"]
    assert grafana["own_flow"] and grafana["flow"] == "strict-login" and grafana["verdict"] == "optional"
    assert "strict-login vraagt meer" in grafana["notes"][0]
    assert "default-authentication-flow" in grafana["notes"][0]

    # Een MFA-stap in de autorisatieflow loopt bij elke toegang, ook met een sessie.
    nas = apps["nas"]
    assert nas["kind_label"] == "OIDC" and nas["every_visit"] and nas["verdict"] == "required"
    assert nas["notes"] == ["Bij elke toegang vraagt de autorisatieflow step-up een tweede factor."]
    assert "webauthn" in nas["classes"]

    # Een gewone gebruiker ziet dit niet; de weigering staat in het auditlog.
    member = await make_client()
    await member.login("bob")
    assert (await member.get(URL)).status_code == 403
    audit = await admin.get("/api/v1/audit", params={"action": "authentik_app_mfa.view"})
    assert [a["outcome"] for a in audit.json()["items"]] == ["denied"]


async def test_the_weakest_login_flow_counts_for_every_web_app(admin, fake_authentik):
    ak = fake_authentik
    binding, stage = ak.default_mfa()
    stage["not_configured_action"] = "deny"  # standaardflow: verplicht
    ak.add_provider("https://wiki.example.com", app="wiki")
    data = (await admin.get(URL)).json()
    assert data["default_flow"]["verdict"] == "required"
    assert [(a["slug"], a["verdict"]) for a in data["apps"]] == [("wiki", "required")]

    # Een beleid op de MFA-stap (bv. enkel voor beheerders, of niet op het LAN): een beleid beslist. Echte
    # Authentik toont het doel als de pk van de flow-binding (fsb_uuid); policybindingmodel_ptr_id telt ook.
    for key in ("pk", "policybindingmodel_ptr_id"):
        ak.bindings.append({"pk": str(uuid.uuid4()), "target": binding[key], "enabled": True, "group": "x"})
        data = (await admin.get(URL)).json()
        assert data["default_flow"]["verdict"] == "conditional", key
        assert data["apps"][0]["verdict"] == "conditional", key
        ak.bindings[-1]["enabled"] = False  # een uitgeschakeld beleid telt niet
        assert (await admin.get(URL)).json()["apps"][0]["verdict"] == "required", key

    # Een oude app met een eigen flow zonder MFA: wie zich daar aanmeldt, heeft een sessie voor alles.
    ak.add_flow("pw-only")
    _oauth2(ak, "legacy", authentication_flow="pw-only")
    data = (await admin.get(URL)).json()
    assert data["weakest_flow"] == {
        "slug": "pw-only",
        "name": "Pw Only",
        "verdict": "none",
        "classes": [],
        "apps": ["Legacy"],
    }
    apps = {a["slug"]: a for a in data["apps"]}
    assert apps["legacy"]["verdict"] == "none" and apps["legacy"]["notes"] == []
    assert apps["wiki"]["verdict"] == "none"
    assert "default-authentication-flow vraagt meer" in apps["wiki"]["notes"][0]
    assert "via pw-only" in apps["wiki"]["notes"][0]

    # Zonder aanmeldflow in de brand neemt Authentik de eerste aanmeldflow op slug.
    ak.authentication_flow = None
    data = (await admin.get(URL)).json()
    assert data["default_flow"]["slug"] == "default-authentication-flow" and data["default_flow"]["fallback"]


async def test_ldap_notes_and_missing_rights(admin, fake_authentik):
    ak = fake_authentik
    ak.add_flow("ldap-mfa", mfa="deny", classes=("totp", "static"))
    _ldap(ak, "nas", "ldap-mfa", mfa_support=False)
    ak.add_flow("ldap-webauthn", mfa="skip", classes=("webauthn",))
    _ldap(ak, "printer", "ldap-webauthn")
    data = (await admin.get(URL)).json()
    apps = {a["slug"]: a for a in data["apps"]}
    assert apps["nas"]["verdict"] == "required"
    assert apps["nas"]["notes"] == [
        "MFA-ondersteuning staat uit op de provider: codes achter het wachtwoord werken niet."
    ]
    assert apps["printer"]["verdict"] == "optional"
    assert "kent geen code of Duo-push" in apps["printer"]["notes"][0]

    # Zonder leesrecht op de LDAP-providers: de lijst blijft, met een opmerking.
    ak.forbidden = {"GET /providers/ldap/"}
    apps = {a["slug"]: a for a in (await admin.get(URL)).json()["apps"]}
    assert "authentik_providers_ldap.view_ldapprovider" in apps["nas"]["notes"][0]

    # Zonder leesrecht op flows, stappen of beleid: geen lijst, wel de rechten die ontbreken.
    ak.forbidden = {"GET /flows/bindings/", "GET /policies/bindings/"}
    data = (await admin.get(URL)).json()
    assert data["missing_rights"] == [
        "authentik_flows.view_flowstagebinding",
        "authentik_policies.view_policybinding",
    ]
    assert data["apps"] == [] and "sterker of zwakker" in data["error"]

    ak.forbidden = set()
    ak.down = True
    data = (await admin.get(URL)).json()
    assert not data["authentik"] and "niet bereikbaar" in data["error"]
