"""N3: toegangsoverzicht "wie kan waar in", uit de Authentik-bindings en NPM."""

from __future__ import annotations

from tests.fake_npm import proxy_host

FA = "location / {\n  auth_request /outpost.goauthentik.io/auth/nginx;\n}\n"


async def _setup(admin, fake_npm, fake_authentik) -> str:
    fake_npm.hosts = [
        proxy_host(1, ["pve.domain.be"], forward_host="pve", forward_port=8006, advanced_config=FA),
        proxy_host(2, ["status.domain.be"], forward_host="kuma", forward_port=3001),
        proxy_host(3, ["wiki.domain.be"], forward_host="wiki", forward_port=80, advanced_config=FA),
    ]
    jonas = fake_authentik.add_person("jonas")
    eva = fake_authentik.add_person("eva")
    fake_authentik.add_person("gast")
    admins = fake_authentik.add_group("admins", users=[jonas])
    fake_authentik.add_group("oudste", users=[eva], parent=admins["pk"])
    fake_authentik.add_provider("https://pve.domain.be", app="pve")
    fake_authentik.bind("pve", group=admins["pk"])
    fake_authentik.add_provider(
        "https://domain.be", mode="forward_domain", cookie_domain="domain.be", app="domein"
    )

    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    conn = (await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)).json()
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections/{conn['id']}/sync", {})
    assert r.status_code == 200, r.text
    return f"/api/v1/organizations/{org['id']}/access-overview"


async def test_who_can_get_in_where(admin, fake_npm, fake_authentik):
    base = await _setup(admin, fake_npm, fake_authentik)
    r = await admin.get(base)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["authentik"] and out["error"] is None
    assert "gast" in out["users"] and not any(u.startswith("vaultx-") for u in out["users"])
    apps = {a["doors"][0]["label"]: a for a in out["apps"]}

    pve = apps["pve.domain.be"]
    assert pve["access"] == "authentik" and pve["doors"][0]["authentik_slug"] == "pve"
    assert pve["doors"][0]["groups"] == ["admins"]
    assert pve["members"] == ["eva", "jonas"], "leden van subgroepen tellen mee"

    status = apps["status.domain.be"]
    assert status["access"] == "open" and status["doors"][0]["kind"] == "open"

    wiki = apps["wiki.domain.be"]
    assert wiki["doors"][0]["authentik_slug"] == "domein", "domain-level provider via het cookie-domein"
    assert wiki["doors"][0]["everyone"] and wiki["members"] == ["eva", "gast", "jonas"]


async def test_policies_and_mode_all(admin, fake_npm, fake_authentik):
    base = await _setup(admin, fake_npm, fake_authentik)
    fake_authentik.applications["pve"]["policy_engine_mode"] = "all"
    jonas = next(pk for pk, u in fake_authentik.users.items() if u["username"] == "jonas")
    fake_authentik.bind("pve", user=jonas)
    fake_authentik.bind("pve", policy="p-1", policy_obj={"name": "Enkel thuis"})
    pve = next(a for a in (await admin.get(base)).json()["apps"] if a["doors"][0]["label"] == "pve.domain.be")
    door = pve["doors"][0]
    assert door["mode"] == "all" and door["policies"] == ["Enkel thuis"] and door["users"] == ["jonas"]
    assert pve["members"] == ["jonas"] and pve["uncertain"], "mode all: in admins én jonas; policy onzeker"


async def test_authentik_down_still_shows_npm(admin, fake_npm, fake_authentik):
    base = await _setup(admin, fake_npm, fake_authentik)
    fake_authentik.down = True
    out = (await admin.get(base)).json()
    assert not out["authentik"] and out["error"]
    pve = next(a for a in out["apps"] if a["doors"][0]["label"] == "pve.domain.be")
    assert pve["uncertain"] and pve["doors"][0]["note"]


async def test_only_org_managers(make_client, admin, fake_npm, fake_authentik):
    base = await _setup(admin, fake_npm, fake_authentik)
    user = await make_client()
    await user.login("jonas")
    assert (await user.get(base)).status_code == 404


# ---------------------------------------------------------------- F3: mijn apps


async def test_my_apps_shows_only_apps_authentik_lets_me_into(admin, make_client, fake_npm, fake_authentik):
    await _setup(admin, fake_npm, fake_authentik)
    # De OIDC-subject van de testlogin is de gebruikersnaam; in Authentik is dat de uid.
    for u in fake_authentik.users.values():
        u["uid"] = u["username"]

    eva = await make_client()
    await eva.login("eva", groups=["vaultx:thuis"])
    out = (await eva.get("/api/v1/me/apps")).json()
    assert out["authentik"] and out["linked"]
    apps = {a["domain"]: a for a in out["apps"]}
    assert apps["pve.domain.be"]["login"] == "authentik", "eva zit in een subgroep van admins"
    assert apps["wiki.domain.be"]["login"] == "authentik"
    assert apps["status.domain.be"]["login"] == "own"
    assert out["apps"][-1]["domain"] == "status.domain.be", "eerst de apps via Authentik"

    gast = await make_client()
    await gast.login("gast", groups=["vaultx:thuis"])
    domains = {a["domain"] for a in (await gast.get("/api/v1/me/apps")).json()["apps"]}
    assert domains == {"wiki.domain.be", "status.domain.be"}, "pve enkel voor admins"

    # Zonder lidmaatschap van de organisatie: niets. Authentik plat: alles met 'onzeker'.
    other = await make_client()
    await other.login("vreemde")
    assert (await other.get("/api/v1/me/apps")).json()["apps"] == []
    fake_authentik.down = True
    out = (await gast.get("/api/v1/me/apps")).json()
    assert out["error"] and {a["login"] for a in out["apps"]} == {"unknown", "own"}
