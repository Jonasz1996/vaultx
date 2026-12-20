"""Punt 7 (30/11): lege catalogus vullen met één formulier (NPM koppelen en meteen synchroniseren)."""

from __future__ import annotations

from tests.fake_npm import proxy_host

BODY = {"base_url": "http://npm.lan:81", "identity": "admin@example.com", "secret": "npm-secret"}


async def test_quick_setup_fills_the_empty_catalog(admin, make_client, fake_npm):
    fake_npm.hosts = [
        proxy_host(1, ["grafana.domain.be"], forward_host="grafana", forward_port=3000),
        proxy_host(2, ["nas.domain.be"], forward_host="10.0.0.9", forward_port=5000),
    ]
    s = (await admin.get("/api/v1/setup/status")).json()
    assert s == {"organizations": 0, "npm_connections": 0, "applications": 0, "can_setup": True}

    # Fout wachtwoord: 422 en er blijft niets achter (geen organisatie, geen koppeling).
    r = await admin.post_json("/api/v1/setup/npm", {**BODY, "secret": "fout"})
    assert r.status_code == 422 and "aanvaardt" in r.json()["detail"]
    assert (await admin.get("/api/v1/setup/status")).json()["organizations"] == 0

    r = await admin.post_json("/api/v1/setup/npm", BODY)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["organization_created"] is True
    # De nieuwe organisatie heet zoals in de taal van de beheerder (hier Nederlands, zoals de foutmelding).
    assert out["organization_name"] == "Thuis"
    assert out["sync"]["hosts_total"] == 2 and out["sync"]["applications_created"] == 2
    s = (await admin.get("/api/v1/setup/status")).json()
    assert s == {"organizations": 1, "npm_connections": 1, "applications": 2, "can_setup": True}
    names = {a["name"].lower() for a in (await admin.get("/api/v1/catalog")).json()}
    assert len(names) == 2
    assert "npm-secret" not in r.text

    # Tweede keer: geen dubbele koppeling.
    r = await admin.post_json("/api/v1/setup/npm", BODY)
    assert r.status_code == 409

    # Een gewone gebruiker mag dit niet.
    user = await make_client()
    await user.login("bob")
    assert (await user.get("/api/v1/setup/status")).json()["can_setup"] is False
    assert (await user.post_json("/api/v1/setup/npm", BODY)).status_code == 403
