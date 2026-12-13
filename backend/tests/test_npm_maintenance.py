"""Backlog 259: onderhoudspagina voor een host (503 met Retry-After) via NPM beheren."""

import ipaddress
import re

from app.core.config import get_settings
from app.services import app_monitor
from app.services.npm_maintenance import (
    lan_regex,
    maintenance_block,
    page_html,
    plan_maintenance,
    read_state,
)
from app.services.npm_manage import _judge
from app.services.npm_manage_plan import MaintenanceExpect, ManagePlan, expect_maintenance
from app.services.npm_probe import ProbeResult
from app.services.npm_protect import balanced, own_hosts
from tests.fake_npm import proxy_host
from tests.test_npm_write import _setup

DEFAULT_LAN = [
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "127.0.0.0/8",
    "::1/128",
    "fc00::/7",
    "fe80::/10",
]
TRICKY = 'Back "soon" $host ${x} \\n {a;b} #tag <b>&amp; it\'s'


def test_page_escapes_everything_nginx_or_html_would_read():
    html = page_html(TRICKY, "Line 1\nLine 2 $request_uri", "nl")
    body = re.sub(r"&#\d+;|&[a-z]+;", "", html.split("</style>", 1)[1])
    for raw in ('"', "'", "$", "\\", "{", "}", ";", "#", "<b>"):
        assert raw not in body, raw
    assert "<br>" in body and html.startswith("<!doctype html><html lang='nl'>")
    assert '"' not in html  # de pagina staat in de config tussen dubbele aanhalingstekens

    block = maintenance_block(TRICKY, "Line 1\nLine 2 $request_uri", 900, None, "nl")
    assert balanced(block) and block.count("{") == block.count("}")
    state = read_state({"advanced_config": "# eigen\n" + block})
    assert state.active and state.title == TRICKY and state.text == "Line 1\nLine 2 $request_uri"
    assert (state.retry_after, state.lan, state.lang) == (900, False, "nl")
    assert "acme-challenge" in block and "return 503;" in block


def _inside_and_outside(net: ipaddress._BaseNetwork) -> tuple[list[str], list[str]]:
    first, last = net.network_address, net.broadcast_address
    inside = [first, last, first + (net.num_addresses // 2)]
    outside = []
    if int(first) > 0:
        outside.append(first - 1)
    if int(last) < (2**32 - 1 if net.version == 4 else 2**128 - 1):
        outside.append(last + 1)
    return [str(a) for a in inside], [str(a) for a in outside]


def test_lan_regex_matches_exactly_the_networks():
    pattern, skipped = lan_regex(DEFAULT_LAN)
    assert pattern and skipped == []
    rx = re.compile(pattern)
    nets = [ipaddress.ip_network(n) for n in DEFAULT_LAN]
    for net in nets:
        inside, outside = _inside_and_outside(net)
        for addr in inside:
            assert rx.match(addr), (net, addr)
        for addr in outside:
            if not any(ipaddress.ip_address(addr) in n for n in nets):
                assert not rx.match(addr), (net, addr)
    for addr in ("8.8.8.8", "100.64.0.1", "172.32.0.1", "192.169.0.1", "2001:db8::1", "fec0::1", "1.10.0.1"):
        assert not rx.match(addr), addr
    # Een getal mag niet half matchen: 10.x is LAN, 100.x en 1.10.x niet.
    assert rx.match("10.255.255.255") and not rx.match("101.0.0.1")

    # Smallere netwerken, ook met een stuk van een octet.
    for raw in ("192.168.10.0/24", "203.0.113.64/26", "198.51.100.7/32", "172.20.0.0/14"):
        pattern, _ = lan_regex([raw])
        rx, net = re.compile(pattern), ipaddress.ip_network(raw)
        inside, outside = _inside_and_outside(net)
        assert all(rx.match(a) for a in inside), raw
        assert not any(rx.match(a) for a in outside), raw

    pattern, skipped = lan_regex(["fd12:3456:789a::/48", "0.0.0.0/0", "nonsense"])
    assert pattern is None and skipped == ["fd12:3456:789a::/48", "0.0.0.0/0", "nonsense"]


def test_plan_on_update_and_off():
    own = own_hosts(get_settings())
    host = proxy_host(1, ["wiki.example.com"], advanced_config="# eigen\nadd_header X-Frame-Options DENY;")
    plan = plan_maintenance(host, enabled=True, title="Onderhoud", text="Tot straks.", own=own)
    assert not plan.blocked and plan.expect_page
    cfg = plan.data["advanced_config"]
    assert cfg.startswith("# eigen\nadd_header X-Frame-Options DENY;\n# >>> vaultx:onderhoud")
    assert "$remote_addr" not in cfg and "Retry-After 3600" in cfg

    on = {**host, **plan.data}
    again = plan_maintenance(
        on, enabled=True, title="Nog even", retry_after=900, lan=True, lan_networks=DEFAULT_LAN
    )
    assert not again.blocked and not again.expect_page
    assert again.data["advanced_config"].count("# >>> vaultx:onderhoud") == 1
    assert "bijwerken" in again.steps[0] and "$remote_addr" in again.data["advanced_config"]
    state = read_state({**on, **again.data})
    assert (state.title, state.retry_after, state.lan) == ("Nog even", 900, True)

    off = plan_maintenance(on, enabled=False)
    assert off.data["advanced_config"] == "# eigen\nadd_header X-Frame-Options DENY;\n"
    assert plan_maintenance(host, enabled=False).blocked

    def codes(**kw):
        return {c.code for c in plan_maintenance(host, **{"enabled": True, "title": "x", **kw}).checks}

    assert "title_invalid" in codes(title="  ")
    assert "title_invalid" in codes(title="x" * 121)
    assert "text_too_long" in codes(text="x" * 2001)
    assert "retry_after_invalid" in codes(retry_after=60)
    assert "no_lan" in codes(lan=True, lan_networks=[])
    assert "lan_skipped" in codes(lan=True, lan_networks=["10.0.0.0/8", "fd12:3456:789a::/48"])
    assert "host_disabled" in {
        c.code for c in plan_maintenance({**host, "enabled": False}, enabled=True, title="x").checks
    }
    self_plan = plan_maintenance(proxy_host(7, ["testserver"]), enabled=True, title="x", own=own)
    assert "vaultx_self" in {c.code for c in self_plan.checks}


def test_judge_and_monitor_know_the_maintenance_page():
    page = ProbeResult(url="u", status=503, retry_after="3600")
    assert page.maintenance_page and "onderhoudspagina" in page.summary()
    assert not ProbeResult(url="u", status=503).maintenance_page

    plan = ManagePlan(kind="proxy_host", action="update", npm_id=1, label="wiki")
    expect_maintenance(plan, MaintenanceExpect(3600))
    assert _judge(plan, None, page, {}) == (None, None)
    reason, _ = _judge(plan, None, ProbeResult(url="u", status=200), {})
    assert reason and "onderhoudspagina" in reason
    reason, _ = _judge(plan, None, ProbeResult(url="u", status=503, retry_after="900"), {})
    assert reason  # een andere Retry-After is niet de onze

    lan = ManagePlan(kind="proxy_host", action="update", npm_id=1, label="wiki")
    expect_maintenance(lan, MaintenanceExpect(3600, strict=False))
    assert _judge(lan, None, ProbeResult(url="u", status=200), {}) == (None, None)
    assert _judge(lan, None, page, {}) == (None, None)
    assert _judge(lan, None, ProbeResult(url="u", status=502), {})[0]

    assert app_monitor.judge(page, True)[0] == "maintenance"
    assert app_monitor.judge(ProbeResult(url="u", status=503), False)[0] == "error"
    assert "maintenance" in app_monitor.OK_KINDS


async def test_maintenance_through_npm(admin, make_client, fake_npm):
    _, _, base, _ = await _setup(admin, fake_npm)
    fake_npm.certificates = [
        {"id": 1, "provider": "other", "nice_name": "wild", "domain_names": ["*.domain.be"]}
    ]
    url = f"{base}/hosts/1/maintenance"
    state = (await admin.get(url)).json()
    assert not state["active"] and not state["vaultx_self"] and state["lan_possible"]
    assert [d["seconds"] for d in state["durations"]] == [900, 3600, 14400, 86400]

    body = {"title": "Back soon", "text": "We are updating Grafana.\nTry again in an hour."}
    plan = (await admin.post_json(f"{url}/preview", body)).json()
    assert plan["can_apply"], [c for c in plan["checks"] if c["level"] == "block"]
    assert "503 met Retry-After 3600" in plan["expect"]
    assert any("onderhoudspagina" in s for s in plan["steps"])

    change = (await admin.post_json(f"{url}/apply", body)).json()
    assert change["status"] == "applied", change
    assert change["probe_after"]["retry_after"] == "3600"
    cfg = fake_npm.host(1)["advanced_config"]
    assert cfg.startswith("# vaultx.tags = monitoring\n") and "# >>> vaultx:onderhoud" in cfg
    state = (await admin.get(url)).json()
    assert state["active"] and state["title"] == "Back soon" and state["text"] == body["text"]

    # NPM laadt het blok niet: de controle ziet de app, VaultX zet terug.
    fake_npm.ignore_maintenance = True
    change = (await admin.post_json(f"{url}/apply", {**body, "retry_after": 900})).json()
    assert change["status"] == "rolled_back" and "onderhoudspagina" in change["message"], change
    assert "Retry-After 3600" in fake_npm.host(1)["advanced_config"]
    fake_npm.ignore_maintenance = False

    # Met je LAN erdoor ziet VaultX (op je LAN) de app zelf: ook goed.
    fake_npm.probe_from_lan = True
    change = (await admin.post_json(f"{url}/apply", {**body, "lan": True})).json()
    assert change["status"] == "applied", change
    assert (await admin.get(url)).json()["lan"]
    fake_npm.probe_from_lan = False

    # Uitzetten haalt ook de add_header-regels van het blok weg, zonder "beschermde regels"-weigering.
    change = (await admin.post_json(f"{url}/apply", {"enabled": False})).json()
    assert change["status"] == "applied", change
    assert fake_npm.host(1)["advanced_config"] == "# vaultx.tags = monitoring\n"
    r = await admin.post_json(f"{url}/preview", {"enabled": False})
    assert r.status_code == 422 and "geen onderhoudspagina" in r.json()["detail"]

    r = await admin.post_json(f"{url}/preview", {"title": "x", "retry_after": 60})
    assert r.status_code == 422

    audit = (await admin.get("/api/v1/audit", params={"action": "npm_host.maintenance"})).json()["items"]
    assert len(audit) == 4 and "Back soon" not in str(audit)

    member = await make_client()
    await member.login("bob", groups=["vaultx:acme"])
    assert (await member.get(url)).status_code == 403
