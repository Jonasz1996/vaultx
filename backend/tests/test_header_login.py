"""N4: de Authentik-gebruiker als header aan de app doorgeven, en dezelfde header van buitenaf weigeren."""

from app.services.header_login import plan_header_login, read_state
from app.services.npm_protect import plan_protect, plan_unprotect
from tests.fake_npm import proxy_host
from tests.test_npm_write import OUTPOST, _protect, _setup


def _protected_host() -> dict:
    host = proxy_host(1, ["grafana.domain.be"], advanced_config="# eigen\n")
    plan = plan_protect(host, OUTPOST)
    return {**host, **plan.after}


def test_plan_and_state():
    host = _protected_host()
    assert read_state(host).protected and not read_state(host).enabled

    plan = plan_header_login(host, "X-WEBAUTH-USER", "username", True)
    assert not plan.blocked, plan.checks
    root = plan.data["locations"][0]["advanced_config"]
    assert "proxy_set_header X-WEBAUTH-USER $authentik_username;" in root
    assert "if ($http_x_webauth_user) {\n    return 400;\n}" in plan.data["advanced_config"]
    assert plan.data["advanced_config"].startswith("# eigen\n")
    on = {**host, **plan.data}
    state = read_state(on)
    assert (state.enabled, state.header, state.field, state.guarded) == (
        True,
        "X-WEBAUTH-USER",
        "username",
        True,
    )

    # Andere header: de oude blokken gaan weg, niet dubbel.
    plan = plan_header_login(on, "Remote-User", "email", True)
    cfg = plan.data["locations"][0]["advanced_config"] + plan.data["advanced_config"]
    assert "X-WEBAUTH-USER" not in cfg and cfg.count("vaultx:header-login (") == 2

    # Uitzetten: geen doorgifte meer, de weigering blijft.
    off = {**on, **plan_header_login(on, "X-WEBAUTH-USER", "username", False).data}
    state = read_state(off)
    assert not state.enabled and state.guarded and state.header == "X-Webauth-User"

    # Bescherming weghalen neemt de doorgifte mee ($authentik_* bestaat dan niet meer).
    unprotect = plan_unprotect(on)
    assert "header-login" not in str(unprotect.after["locations"])

    for bad, code in (
        ("Host", "header_reserved"),
        ("X-authentik-username", "header_reserved"),
        ("a b", "header_invalid"),
    ):
        assert code in [c.code for c in plan_header_login(host, bad, "username", True).checks]
    assert plan_header_login(proxy_host(2, ["x.be"]), "Remote-User", "username", True).blocked


async def test_header_login_through_npm(admin, make_client, fake_npm):
    _, _, base, hosts = await _setup(admin, fake_npm)
    fake_npm.certificates = [
        {"id": 1, "provider": "other", "nice_name": "wild", "domain_names": ["*.domain.be"]}
    ]
    url = f"{base}/hosts/1/header-login"
    r = await admin.get(url)
    assert r.status_code == 200 and not r.json()["protected"]
    r = await admin.post_json(f"{url}/preview", {"header": "Remote-User"})
    assert r.status_code == 422 and "Bescherm hem eerst" in r.json()["detail"]

    _, r = await _protect(admin, base, hosts[1]["id"])
    assert r.json()["status"] == "applied"
    plan = (await admin.post_json(f"{url}/preview", {"header": "Remote-User", "field": "email"})).json()
    assert plan["can_apply"], [c for c in plan["checks"] if c["level"] == "block"]
    assert "app_reachable_directly" in [c["code"] for c in plan["checks"]]
    assert any("Remote-User" in s for s in plan["steps"])

    change = (await admin.post_json(f"{url}/apply", {"header": "Remote-User", "field": "email"})).json()
    assert change["status"] == "applied", change
    host = fake_npm.host(1)
    assert "proxy_set_header Remote-User $authentik_email;" in host["locations"][0]["advanced_config"]
    assert "if ($http_remote_user)" in host["advanced_config"]
    state = (await admin.get(url)).json()
    assert (
        state["enabled"]
        and state["guarded"]
        and state["header"] == "Remote-User"
        and state["field"] == "email"
    )

    change = (await admin.post_json(f"{url}/apply", {"header": "Remote-User", "enabled": False})).json()
    assert change["status"] == "applied", change
    state = (await admin.get(url)).json()
    assert not state["enabled"] and state["guarded"]

    # Bescherming weghalen lukt nog, ook met het blok erin.
    _, r = await _protect(admin, base, hosts[1]["id"], "unprotect")
    assert r.json()["status"] == "applied", r.json()

    audit = (await admin.get("/api/v1/audit", params={"action": "npm_host.header_login"})).json()["items"]
    assert len(audit) == 2

    member = await make_client()
    await member.login("bob", groups=["vaultx:acme"])
    assert (await member.get(url)).status_code == 403
