"""ESSO (punt 3, 30/11): VaultX Invuller hoort op welke hosts je Authentik-login via LDAP mag."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import Membership, SsoMigration, User
from tests.test_vault import bearer, enroll


async def _app(admin, org_id: str, name: str, url: str) -> str:
    body = {"name": name, "url": url, "auth_method": "app"}
    r = await admin.post_json(f"/api/v1/organizations/{org_id}/applications", body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_ldap_hosts_only_for_ldap_apps_in_my_orgs(admin, make_client):
    thuis = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    ander = (await admin.post_json("/api/v1/organizations", {"slug": "ander", "name": "Ander"})).json()
    fw = await _app(admin, thuis["id"], "OPNsense", "https://fw.jbogaert.be")
    nas = await _app(admin, thuis["id"], "TrueNAS", "https://nas.lan:8443/ui")
    graf = await _app(admin, thuis["id"], "Grafana", "https://grafana.lan")
    vreemd = await _app(admin, ander["id"], "Vreemd", "https://vreemd.lan")

    c = await make_client()
    account = await enroll(c, "jonas")
    bw = await bearer(c, account)
    async with get_sessionmaker()() as db:
        user = await db.scalar(select(User).where(User.oidc_subject == "jonas"))
        db.add(Membership(user_id=user.id, organization_id=uuid.UUID(thuis["id"]), role="member"))
        rows = [
            (fw, thuis, {"applied_method": "ldap", "status": "sso_active"}),
            (nas, thuis, {"target_method": "ldap", "status": "local_disabled"}),
            (graf, thuis, {"target_method": "ldap", "status": "local"}),  # nog niet omgezet
            (vreemd, ander, {"applied_method": "ldap", "status": "sso_active"}),  # geen lid
        ]
        for app_id, org, values in rows:
            db.add(
                SsoMigration(application_id=uuid.UUID(app_id), organization_id=uuid.UUID(org["id"]), **values)
            )
        await db.commit()

    r = await c.get("/api/vaultx/ldap-hosts", headers=bw)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["username"] == "jonas"
    assert body["apps"] == [
        {"app": "OPNsense", "hosts": ["fw.jbogaert.be"]},
        {"app": "TrueNAS", "hosts": ["nas.lan:8443"]},
    ]

    # Zonder kluis-token niets.
    anon = await make_client()
    assert (await anon.get("/api/vaultx/ldap-hosts")).status_code == 401
