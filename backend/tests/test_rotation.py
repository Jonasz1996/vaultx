"""Wachtwoorden roteren via de API van NPM, Proxmox en OPNsense (met nagebootste apps)."""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.services import rotation


class FakeApps:
    def __init__(self) -> None:
        self.npm = {"admin@thuis": "oud-npm"}
        self.pve = {"jonas@pve": "oud-pve"}
        self.opn = {"jonas": "oud-opn"}
        self.npm_refuse_new_login = False
        self.requests: list[httpx.Request] = []

    def handle(self, r: httpx.Request) -> httpx.Response:
        self.requests.append(r)
        host, path = r.url.host, r.url.path
        if host == "npm.thuis":
            if path == "/api/tokens":
                b = json.loads(r.content)
                ok = self.npm.get(b["identity"]) == b["secret"]
                if ok and self.npm_refuse_new_login and b["secret"] != "oud-npm":
                    ok = False
                return (
                    httpx.Response(200, json={"token": "t-" + b["identity"]}) if ok else httpx.Response(401)
                )
            if path == "/api/users/me":
                return httpx.Response(200, json={"id": 1, "email": "admin@thuis"})
            if path == "/api/users/1/auth" and r.method == "PUT":
                b = json.loads(r.content)
                if self.npm["admin@thuis"] != b["current"]:
                    return httpx.Response(400, json={"error": {"message": "Invalid current password"}})
                self.npm["admin@thuis"] = b["secret"]
                return httpx.Response(200, json=True)
        if host == "pve.thuis":
            form = {k: v[0] for k, v in parse_qs(r.content.decode()).items()}
            if path == "/api2/json/access/ticket":
                if self.pve.get(form["username"]) != form["password"]:
                    return httpx.Response(401)
                return httpx.Response(200, json={"data": {"ticket": "PVE:x", "CSRFPreventionToken": "c"}})
            if path == "/api2/json/access/password" and r.method == "PUT":
                assert (
                    r.headers["CSRFPreventionToken"] == "c" and "PVEAuthCookie=PVE:x" in r.headers["cookie"]
                )
                if self.pve[form["userid"]] != form["confirmation-password"]:
                    return httpx.Response(401)
                self.pve[form["userid"]] = form["password"]
                return httpx.Response(200, json={"data": None})
        if host == "opn.thuis":
            if r.headers.get("authorization") != httpx.BasicAuth("k", "s")._auth_header:
                return httpx.Response(401)
            if path == "/api/auth/user/search":
                return httpx.Response(200, json={"rows": [{"uuid": "u-1", "name": "jonas"}]})
            if path == "/api/auth/user/set/u-1":
                self.opn["jonas"] = json.loads(r.content)["user"]["password"]
                return httpx.Response(200, json={"result": "saved"})
        return httpx.Response(404)


@pytest.fixture
def apps(monkeypatch):
    fake = FakeApps()
    monkeypatch.setattr(rotation, "TRANSPORT", httpx.MockTransport(fake.handle))
    return fake


def body(kind: str, url: str, user: str, current: str, new: str | None = None, **kw) -> dict:
    return {"kind": kind, "url": url, "username": user, "current": current, "new": new, **kw}


async def test_npm_check_apply_and_verify(admin, apps):
    r = await admin.post_json(
        "/api/v1/rotation/check", body("npm", "https://npm.thuis/", "admin@thuis", "oud-npm")
    )
    assert r.json()["ok"], r.text
    bad = await admin.post_json(
        "/api/v1/rotation/check", body("npm", "https://npm.thuis", "admin@thuis", "fout")
    )
    assert not bad.json()["ok"] and "huidige wachtwoord" in bad.json()["message"]
    r = await admin.post_json(
        "/api/v1/rotation/apply", body("npm", "https://npm.thuis", "admin@thuis", "oud-npm", "nieuw-npm")
    )
    out = r.json()
    assert out["ok"] and out["changed"] and out["verified"], out
    assert apps.npm["admin@thuis"] == "nieuw-npm"
    audit = (await admin.get("/api/v1/audit", params={"action": "vault.rotate"})).text
    assert "nieuw-npm" not in audit and "oud-npm" not in audit


async def test_npm_rotation_updates_matching_vaultx_connection(admin, apps, fake_npm):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    conn = {"name": "NPM", "base_url": "https://npm.thuis", "identity": "admin@thuis", "secret": "oud-npm"}
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", conn)
    assert r.status_code == 201, r.text
    r = await admin.post_json(
        "/api/v1/rotation/apply", body("npm", "https://npm.thuis", "admin@thuis", "oud-npm", "nieuw-npm")
    )
    assert any("NPM-koppeling 'NPM'" in s for s in r.json()["steps"]), r.text
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.core.db import get_sessionmaker
    from app.core.security import open_secret
    from app.models.catalog import NpmConnection

    async with get_sessionmaker()() as db:
        c = (await db.execute(select(NpmConnection))).scalar_one()
        key = get_settings().secret_key.get_secret_value()
        assert open_secret(key, c.secret_ciphertext, f"npm:{c.id}") == "nieuw-npm"


async def test_npm_rolls_back_when_new_login_fails(admin, apps):
    apps.npm_refuse_new_login = True
    r = await admin.post_json(
        "/api/v1/rotation/apply", body("npm", "https://npm.thuis", "admin@thuis", "oud-npm", "nieuw-npm")
    )
    out = r.json()
    assert not out["ok"] and not out["changed"] and "oude staat terug" in out["message"]
    assert apps.npm["admin@thuis"] == "oud-npm"


async def test_proxmox_pve_realm_only(admin, apps):
    r = await admin.post_json(
        "/api/v1/rotation/apply", body("proxmox", "https://pve.thuis:8006", "jonas", "oud-pve", "nieuw-pve")
    )
    assert r.json()["verified"], r.text
    assert apps.pve["jonas@pve"] == "nieuw-pve"
    r = await admin.post_json(
        "/api/v1/rotation/check", body("proxmox", "https://pve.thuis:8006", "root@pam", "x")
    )
    assert r.status_code == 422 and "break-glass" in r.text


async def test_opnsense_needs_api_key_and_spares_root(admin, apps):
    url = "https://opn.thuis"
    r = await admin.post_json("/api/v1/rotation/check", body("opnsense", url, "jonas", "oud-opn"))
    assert r.status_code == 422 and "vx:opnsense-key" in r.text
    r = await admin.post_json(
        "/api/v1/rotation/check", body("opnsense", url, "root", "x", api_key="k", api_secret="s")
    )
    assert r.status_code == 422
    r = await admin.post_json(
        "/api/v1/rotation/apply",
        body("opnsense", url, "jonas", "oud-opn", "nieuw-opn", api_key="k", api_secret="s"),
    )
    out = r.json()
    assert out["ok"] and out["changed"] and not out["verified"], out
    assert apps.opn["jonas"] == "nieuw-opn"


async def test_admin_only_and_url_checks(admin, make_client, apps):
    r = await admin.post_json("/api/v1/rotation/check", body("npm", "ftp://npm.thuis", "a", "b"))
    assert r.status_code == 422
    r = await admin.post_json("/api/v1/rotation/check", body("npm", "https://u:p@npm.thuis", "a", "b"))
    assert r.status_code == 422
    user = await make_client()
    await user.login("bob")
    r = await user.post_json(
        "/api/v1/rotation/check", body("npm", "https://npm.thuis", "admin@thuis", "oud-npm")
    )
    assert r.status_code == 403
    assert not apps.requests
