"""N2: netwerkwissel-assistent, forward-adressen in NPM naar een nieuw subnet."""

from __future__ import annotations

import ipaddress

import pytest

from app.core.errors import InvalidOperationError
from app.services.network_change import parse_networks, remap
from tests.fake_npm import proxy_host

OLD, NEW = "192.168.0.0/24", "192.168.10.0/24"


def test_remap_keeps_host_bits():
    old, new = parse_networks(OLD, NEW)
    assert remap("192.168.0.12", old, new) == "192.168.10.12"
    assert remap("192.168.1.12", old, new) is None
    assert remap("kuma", old, new) is None
    a, b = parse_networks("10.1.0.0/16", "10.2.0.0/16")
    assert remap("10.1.4.7", a, b) == "10.2.4.7" and isinstance(b, ipaddress.IPv4Network)
    with pytest.raises(InvalidOperationError):
        parse_networks("192.168.0.0/24", "192.168.10.0/16")
    with pytest.raises(InvalidOperationError):
        parse_networks("192.168.0.0/24", "nope")


async def _setup(admin, fake_npm) -> str:
    fake_npm.hosts = [
        proxy_host(
            1,
            ["pve.domain.be"],
            forward_host="192.168.0.12",
            forward_port=8006,
            locations=[
                {"path": "/api", "forward_scheme": "http", "forward_host": "192.168.0.13", "forward_port": 81}
            ],
        ),
        proxy_host(2, ["status.domain.be"], forward_host="kuma", forward_port=3001),
        proxy_host(
            3,
            ["wiki.domain.be"],
            forward_host="192.168.0.20",
            forward_port=80,
            advanced_config="location /x { proxy_pass http://192.168.0.21:9000; }",
        ),
    ]
    fake_npm.objects["streams"] = [
        {
            "id": 7,
            "incoming_port": 2222,
            "forwarding_host": "192.168.0.30",
            "forwarding_port": 22,
            "tcp_forwarding": True,
            "udp_forwarding": False,
            "enabled": True,
            "modified_on": "2026-10-05 10:00:00",
            "meta": {"nginx_online": True},
        }
    ]
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://192.168.0.5:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
        "write_enabled": True,
    }
    conn = (await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)).json()
    return f"/api/v1/organizations/{org['id']}/npm-connections/{conn['id']}/network-change"


async def test_preview_then_apply(admin, fake_npm):
    base = await _setup(admin, fake_npm)
    r = await admin.post_json(f"{base}/preview", {"old": OLD, "new": NEW})
    assert r.status_code == 200, r.text
    scan = r.json()
    moves = {(m["kind"], m["npm_id"]): m for m in scan["moves"]}
    assert set(moves) == {("proxy_host", 1), ("proxy_host", 3), ("stream", 7)}
    assert moves[("proxy_host", 1)]["changes"] == [
        {"where": "doelhost", "from": "192.168.0.12", "to": "192.168.10.12"},
        {"where": "location /api", "from": "192.168.0.13", "to": "192.168.10.13"},
    ]
    hints = " ".join(h["message"] for h in scan["hints"])
    assert "192.168.0.21" in hints and "192.168.0.5" in hints
    assert fake_npm.hosts[0]["forward_host"] == "192.168.0.12", "voorbeeld schrijft niets"

    items = [
        {"kind": m["kind"], "npm_id": m["npm_id"], "modified_on": m["modified_on"]} for m in scan["moves"]
    ]
    r = await admin.post_json(f"{base}/apply", {"old": OLD, "new": NEW, "items": items})
    assert r.status_code == 200, r.text
    assert [x["status"] for x in r.json()] == ["applied"] * 3, r.json()
    assert fake_npm.hosts[0]["forward_host"] == "192.168.10.12"
    assert fake_npm.hosts[0]["locations"][0]["forward_host"] == "192.168.10.13"
    assert fake_npm.hosts[2]["forward_host"] == "192.168.10.20"
    assert fake_npm.hosts[2]["advanced_config"].count("192.168.0.21") == 1, "Advanced blijft ongemoeid"
    assert fake_npm.objects["streams"][0]["forwarding_host"] == "192.168.10.30"

    again = (await admin.post_json(f"{base}/preview", {"old": OLD, "new": NEW})).json()
    assert again["moves"] == []
    actions = [e["action"] for e in (await admin.get("/api/v1/audit")).json()["items"]]
    assert "npm.network_change" in actions


async def test_stale_preview_is_refused(admin, fake_npm):
    base = await _setup(admin, fake_npm)
    scan = (await admin.post_json(f"{base}/preview", {"old": OLD, "new": NEW})).json()
    fake_npm.hosts[0]["modified_on"] = "2026-11-30 09:00:00"
    items = [
        {"kind": m["kind"], "npm_id": m["npm_id"], "modified_on": m["modified_on"]} for m in scan["moves"]
    ]
    out = (await admin.post_json(f"{base}/apply", {"old": OLD, "new": NEW, "items": items})).json()
    assert out[0]["status"] == "refused" and {x["status"] for x in out[1:]} == {"skipped"}, out
    assert fake_npm.hosts[0]["forward_host"] == "192.168.0.12"


async def test_bad_subnets(admin, fake_npm):
    base = await _setup(admin, fake_npm)
    r = await admin.post_json(f"{base}/preview", {"old": OLD, "new": "192.168.10.0/16"})
    assert r.status_code in (400, 422) and "even groot" in r.text
