"""Backlog 174: websockets voor de live sync in NPM herstellen met één klik op Systeemstatus.

Het herstel (live_sync.plan_hub_fix) is een pure functie; het uitvoeren gaat via NPM beheren met
voorbeeld, journaal en terugzetten, enkel voor instantiebeheerders en enkel voor de host van VaultX.
"""

from __future__ import annotations

from app.services.live_sync import FIX_BLOCK, npm_gap, plan_hub_fix
from tests.fake_npm import proxy_host
from tests.test_live_sync_check import THEMED_ROOT, host


def _codes(fix) -> list[str]:
    return [c.code for c in fix.checks]


def test_plan_turns_on_the_switch_when_that_is_enough():
    assert _codes(plan_hub_fix(host())) == ["no_gap"]
    fix = plan_hub_fix(host(websockets=False))
    assert fix.how == "toggle" and fix.data == {"allow_websocket_upgrade": True} and not fix.blocked
    assert npm_gap({**host(websockets=False), **fix.data}) is None
    # Een custom location krijgt de upgrade ook van de schakelaar.
    custom = [{"path": "/notifications", "advanced_config": "", "forward_host": "app", "forward_port": 80}]
    fix = plan_hub_fix(host(websockets=False, locations=custom))
    assert fix.how == "toggle"


def test_plan_adds_the_managed_block_next_to_the_theme():
    themed = host(THEMED_ROOT)
    fix = plan_hub_fix(themed)
    assert fix.how == "block" and not fix.blocked, fix.checks
    cfg = fix.data["advanced_config"]
    assert cfg == THEMED_ROOT + FIX_BLOCK and "location ^~ /notifications/hub {" in cfg
    assert "vaultx:websockets" in fix.steps[0] and "thema" in fix.steps[0]
    fixed = {**themed, **fix.data}
    assert npm_gap(fixed) is None and _codes(plan_hub_fix(fixed)) == ["no_gap"]
    # Met de schakelaar ook uit helpt die niet (de eigen location / zet zelf headers): ook het blok.
    assert plan_hub_fix(host(THEMED_ROOT, websockets=False)).how == "block"

    # Een oud of aangepast blok wordt vervangen, niet verdubbeld.
    broken = FIX_BLOCK.replace("    proxy_set_header Connection $http_connection;\n", "")
    fix = plan_hub_fix(host(THEMED_ROOT + broken))
    assert fix.data["advanced_config"].count("# >>> vaultx:websockets") == 1
    assert fix.data["advanced_config"].endswith(FIX_BLOCK)


def test_plan_beats_a_regex_location_and_refuses_what_nginx_would_not_take():
    # ^~ wint van een regex-location in Advanced die de hub ook zou vangen.
    regex = (
        "location ~ ^/(api|notifications)/ {\n  proxy_set_header Host $host;\n  proxy_pass http://app;\n}\n"
    )
    fix = plan_hub_fix(host(regex))
    assert fix.how == "block" and npm_gap({**host(regex), **fix.data}) is None

    # Een eigen location met hetzelfde pad: nginx aanvaardt geen tweede, dus uitleg in plaats van herstel.
    own = "location /notifications/hub {\n  proxy_set_header Host $host;\n  proxy_pass http://app;\n}\n"
    fix = plan_hub_fix(host(own))
    assert fix.blocked and _codes(fix) == ["hub_location_exists"] and "Upgrade" in fix.checks[0].message

    # Een exacte location gaat altijd voor: ook met het blok kiest nginx die.
    exact = "location = /notifications/hub {\n  proxy_set_header X-Hub 1;\n  proxy_pass http://app;\n}\n"
    fix = plan_hub_fix(host(exact))
    assert fix.blocked and _codes(fix) == ["still_gap"]


def test_plan_warns_about_access_lists_and_forward_auth():
    themed = host(THEMED_ROOT)
    themed["access_list_id"] = 3
    assert "access_list_hub" in _codes(plan_hub_fix(themed))
    auth = "    auth_request /outpost.goauthentik.io/auth/nginx;\n    include"
    forward = host(THEMED_ROOT.replace("    include", auth, 1))
    assert "forward_auth" in _codes(plan_hub_fix(forward))


async def _connection(admin, fake_npm, *, write: bool = True) -> tuple[str, dict]:
    org = (await admin.post_json("/api/v1/organizations", {"slug": "ws", "name": "WS"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
        "write_enabled": write,
    }
    r = await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    assert r.status_code == 201, r.text
    return org["id"], r.json()


async def test_fix_from_the_system_page(admin, make_client, fake_npm):
    vaultx = proxy_host(60, ["testserver"], advanced_config=THEMED_ROOT)
    other = proxy_host(61, ["grafana.example.com"], advanced_config=THEMED_ROOT)
    fake_npm.hosts = [vaultx, other]
    _, conn = await _connection(admin, fake_npm)

    [row] = (await admin.get("/api/v1/system/live-sync/npm")).json()
    assert row["npm_id"] == 60 and row["check"] == "npm NPM websockets" and row["how"] == "block"
    assert row["domains"] == ["testserver"] and row["write_enabled"] and row["blocked"] == []
    assert "helpt daar niet" in row["gap"]

    url = f"/api/v1/system/live-sync/npm/{conn['id']}/60"
    plan = (await admin.post_json(f"{url}/preview", {})).json()
    assert plan["can_apply"], [c for c in plan["checks"] if c["level"] == "block"]
    assert "vaultx:websockets" in plan["steps"][0]
    assert plan["after"]["advanced_config"] == THEMED_ROOT + FIX_BLOCK
    assert fake_npm.host(60)["advanced_config"] == THEMED_ROOT  # een voorbeeld schrijft niets

    change = (await admin.post_json(f"{url}/apply", {})).json()
    assert change["status"] == "applied", change
    assert fake_npm.host(60)["advanced_config"] == THEMED_ROOT + FIX_BLOCK
    assert fake_npm.host(61)["advanced_config"] == THEMED_ROOT
    assert (await admin.get("/api/v1/system/live-sync/npm")).json() == []
    r = await admin.post_json(f"{url}/preview", {})
    assert r.status_code == 422 and "Niets te herstellen" in r.json()["detail"]
    audit = (await admin.get("/api/v1/audit", params={"action": "npm_host.websockets"})).json()["items"]
    assert [e["details"]["how"] for e in audit] == ["block"] and audit[0]["outcome"] == "success"

    # Enkel de host van VaultX zelf.
    r = await admin.post_json(f"/api/v1/system/live-sync/npm/{conn['id']}/61/preview", {})
    assert r.status_code == 422 and "bedient VaultX niet" in r.json()["detail"]

    # NPM beheren mag het blok daarna aanpassen of weghalen (geen beschermd VaultX-blok).
    org_base = f"/api/v1/organizations/{conn['organization_id']}/npm-connections/{conn['id']}"
    body = {"action": "update", "npm_id": 60, "data": {"advanced_config": THEMED_ROOT}}
    plan = (await admin.post_json(f"{org_base}/manage/proxy_host/preview", body)).json()
    assert "managed_block_changed" not in [c["code"] for c in plan["checks"]]

    # Websockets Support uit bij NPM's eigen location /: de schakelaar aanzetten volstaat.
    vaultx["advanced_config"] = ""
    vaultx["allow_websocket_upgrade"] = False
    [row] = (await admin.get("/api/v1/system/live-sync/npm")).json()
    assert row["how"] == "toggle"
    change = (await admin.post_json(f"{url}/apply", {})).json()
    assert change["status"] == "applied" and fake_npm.host(60)["allow_websocket_upgrade"] is True
    assert fake_npm.host(60)["advanced_config"] == ""

    # Enkel instantiebeheerders.
    user = await make_client()
    await user.login("jonas")
    assert (await user.get("/api/v1/system/live-sync/npm")).status_code == 403
    assert (await user.post_json(f"{url}/preview", {})).status_code == 403


async def test_fix_needs_write_access_and_the_npm_plugin(admin, fake_npm):
    fake_npm.hosts = [proxy_host(60, ["testserver"], advanced_config=THEMED_ROOT)]
    _, conn = await _connection(admin, fake_npm, write=False)
    [row] = (await admin.get("/api/v1/system/live-sync/npm")).json()
    assert row["write_enabled"] is False
    url = f"/api/v1/system/live-sync/npm/{conn['id']}/60"
    plan = (await admin.post_json(f"{url}/preview", {})).json()
    assert not plan["can_apply"] and "write_disabled" in [c["code"] for c in plan["checks"]]
    r = await admin.post_json(f"{url}/apply", {})
    assert r.status_code == 422 and "Schrijven naar deze NPM staat uit" in r.json()["detail"]

    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"npm": False}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    assert (await admin.get("/api/v1/system/live-sync/npm")).status_code == 404
    assert (await admin.get("/api/v1/system/nodes")).status_code == 200
