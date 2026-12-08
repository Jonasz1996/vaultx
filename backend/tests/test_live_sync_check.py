"""Backlog 160: doctor en Systeemstatus kijken na of de live sync via de proxy werkt.

Drie lagen: de config van de proxy host in NPM (pure functie), de proef via de publieke URL (met een
nagebootst antwoord), en een echte uvicorn met een proxy die de upgrade laat vallen, zoals NPM zonder
Websockets Support: VaultX logt dan 404 op GET /notifications/hub.
"""

from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
import uvicorn

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.services import live_sync
from app.services.doctor import INFO, OK, WARN, run_checks
from app.services.live_sync import HUB_HEADER, SNIPPET, npm_gap, probe
from tests.fake_npm import proxy_host

# Wat Jonas' host had (memory): een eigen location / in Advanced voor het CSS-thema. sub_filter vraagt
# een ongecomprimeerd antwoord, dus zet ze zelf proxy_set_header, en erft de upgrade niet meer.
THEMED_ROOT = """
location / {
    proxy_set_header Accept-Encoding "";
    sub_filter '</head>' '<link rel="stylesheet" href="https://css.example/thema.css"></head>';
    sub_filter_once on;
    include conf.d/include/proxy.conf;
}
"""


def host(advanced: str = "", *, websockets: bool = True, locations: list | None = None) -> dict:
    h = proxy_host(1, ["vaultx.example.com"], advanced_config=advanced, locations=locations)
    h["allow_websocket_upgrade"] = websockets
    return h


def test_npm_gap_reads_the_host_like_nginx():
    # NPM's eigen location /: enkel de schakelaar telt.
    assert npm_gap(host()) is None
    gap = npm_gap(host(websockets=False))
    assert gap and gap.startswith("*Websockets Support* staat uit.") and "Edit > Details" in gap

    # Een eigen location / met proxy_set_header: de schakelaar helpt niet, het advies werkt wel.
    gap = npm_gap(host(THEMED_ROOT))
    assert gap and "location /" in gap and "helpt daar niet" in gap and SNIPPET in gap
    assert npm_gap(host(THEMED_ROOT + SNIPPET)) is None
    assert "staat ook uit" in npm_gap(host(THEMED_ROOT, websockets=False))
    only_include = "location / {\n  include conf.d/include/proxy.conf;\n}\n"
    assert "neemt conf.d/include/proxy.conf op" in npm_gap(host(only_include))

    # Zonder eigen proxy_set_header erft de location die van het serverniveau.
    bare = "location / {\n  proxy_pass http://app:80;\n}\n"
    assert npm_gap(host(bare)) is None
    assert "staat uit, en de eigen location /" in npm_gap(host(bare, websockets=False))
    server_level = "proxy_set_header Upgrade $http_upgrade;\nproxy_set_header Connection upgrade;\n" + bare
    assert npm_gap(host(server_level, websockets=False)) is None

    # Een include die we niet kunnen lezen: niets beweren, de proef beslist.
    assert npm_gap(host("location / {\n  include /data/nginx/custom/ws.conf;\n}\n")) is None
    # Uitgecommentarieerde regels tellen niet; een uitgecommentarieerde location / ook niet.
    commented = THEMED_ROOT.replace(
        "    sub_filter_once on;", "    # proxy_set_header Upgrade $http_upgrade;"
    )
    assert npm_gap(host(commented))
    assert npm_gap(host("# location / {\n#   proxy_set_header Host $host;\n# }\n")) is None


def test_npm_gap_picks_the_location_nginx_would():
    hub = (
        "location = /notifications/hub {\n  proxy_set_header Upgrade $http_upgrade;\n"
        "  proxy_set_header Connection $http_connection;\n  include conf.d/include/proxy.conf;\n}\n"
    )
    assert npm_gap(host(THEMED_ROOT + hub)) is None
    # Een regex wint van een gewone prefix ...
    regex = "location ~ ^/notifications {\n  proxy_set_header Host $host;\n  proxy_pass http://app;\n}\n"
    gap = npm_gap(host(regex))
    assert gap and "location ~ ^/notifications" in gap
    # ... maar niet van ^~.
    stop = (
        "location ^~ /notifications/ {\n  proxy_set_header Upgrade $http_upgrade;\n"
        "  proxy_set_header Connection upgrade;\n  proxy_pass http://app;\n}\n"
    )
    assert npm_gap(host(regex + stop)) is None
    # Custom locations van NPM krijgen de upgrade van de schakelaar, of van hun eigen Advanced.
    root = {"path": "/", "forward_host": "app", "forward_port": 80, "advanced_config": ""}
    assert npm_gap(host(locations=[root])) is None
    gap = npm_gap(host(websockets=False, locations=[root]))
    assert gap and "custom location /" in gap
    own = {
        **root,
        "path": "/notifications/hub",
        "advanced_config": "proxy_set_header Upgrade $http_upgrade;\nproxy_set_header Connection upgrade;",
    }
    assert npm_gap(host(websockets=False, locations=[root, own])) is None


def mock(handler) -> None:
    live_sync.TRANSPORT = httpx.MockTransport(handler)


async def test_probe_reads_only_the_answer_of_the_handshake():
    seen: list[httpx.Request] = []

    def hub(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(401, headers={HUB_HEADER: "1"})

    mock(hub)
    result = await probe("https://vaultx.example.com/")
    assert result.outcome == "ok" and result.status == 401
    [req] = seen
    assert str(req.url) == "https://vaultx.example.com/notifications/hub"
    assert req.headers["upgrade"] == "websocket" and req.headers["connection"].lower() == "upgrade"
    assert req.headers["sec-websocket-version"] == "13" and len(req.headers["sec-websocket-key"]) == 24
    assert "access_token" not in str(req.url) and "authorization" not in req.headers

    cases = {
        101: ("ok", None),
        404: ("lost", None),
        200: ("lost", None),
        403: ("refused", None),
        502: ("error", None),
        302: ("redirect", "authentik.example.com"),
    }
    for status, (outcome, detail) in cases.items():
        headers = {"location": "https://authentik.example.com/outpost.goauthentik.io/start"}
        mock(lambda r, s=status, h=headers: httpx.Response(s, headers=h))
        result = await probe("https://vaultx.example.com")
        assert (result.outcome, result.status) == (outcome, status)
        if detail:
            assert result.detail == detail

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("geen route", request=request)

    mock(down)
    assert await probe("https://vaultx.example.com") == live_sync.Probe("unreachable", detail="ConnectError")


async def _live(only: set[str], fake_npm=None):
    from app.services.npm_client import NPMClient

    def npm(conn) -> NPMClient:
        return NPMClient(conn.base_url, verify_tls=conn.verify_tls, transport=fake_npm.transport)

    async with get_sessionmaker()() as db:
        return await run_checks(db, get_settings(), npm_factory=npm if fake_npm else None, only=only)


async def test_doctor_live_sync_check(admin, fake_npm):
    [f] = await _live({"live-sync"})
    assert f.check == "live-sync" and f.level == OK and "http://testserver/notifications/hub" in f.message

    mock(lambda r: httpx.Response(404, json={"detail": "Not Found"}))
    [f] = await _live({"live-sync"})
    assert f.level == WARN and "een 404 in plaats van de hub" in f.message
    assert "Websockets Support" in f.message and "deploy/debian/nginx-vaultx.conf" in f.message

    mock(lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("traag", request=r)))
    [f] = await _live({"live-sync"})
    assert f.level == INFO and "ConnectTimeout" in f.message

    # Met NPM erbij: de host van VaultX zonder websockets geeft een eigen melding, en live-sync
    # verwijst ernaar; staat NPM goed, dan ligt het aan de nginx op de nodes.
    org = (await admin.post_json("/api/v1/organizations", {"slug": "ls", "name": "LS"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    assert (
        await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    ).status_code == 201
    vaultx = proxy_host(60, ["testserver"], advanced_config=THEMED_ROOT)
    fake_npm.hosts += [vaultx, proxy_host(61, ["grafana.example.com"], advanced_config=THEMED_ROOT)]
    mock(lambda r: httpx.Response(404))
    found = {f.check: f for f in await _live({"npm", "live-sync"}, fake_npm)}
    ws = found["npm NPM websockets"]
    assert ws.level == WARN and "testserver (NPM-id 60)" in ws.message and "grafana" not in ws.message
    assert SNIPPET in ws.message and "404 op GET /notifications/hub" in ws.message
    assert "Los eerst de melding 'websockets' bij npm op" in found["live-sync"].message

    vaultx["advanced_config"] = THEMED_ROOT + SNIPPET
    found = {f.check: f for f in await _live({"npm", "live-sync"}, fake_npm)}
    assert "npm NPM websockets" not in found
    assert "NPM geeft de upgrade door, dus valt hij weg op de nodes" in found["live-sync"].message

    # Een uitgeschakelde host telt niet (ook niet voor forward-auth).
    vaultx["advanced_config"] = THEMED_ROOT
    vaultx["enabled"] = False
    found = {f.check: f for f in await _live({"npm"}, fake_npm)}
    assert set(found) == {"npm NPM"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@asynccontextmanager
async def serve(app) -> AsyncIterator[int]:
    """De echte app achter uvicorn (zonder lifespan), in dezelfde event loop als de test."""
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, lifespan="off", log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.02)
    try:
        yield port
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 10)


@asynccontextmanager
async def upgrade_dropping_proxy(upstream: int) -> AsyncIterator[int]:
    """Een proxy zoals NPM zonder Websockets Support: Upgrade en Connection gaan niet mee."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
        kept = [line for line in head[:-2] if not line.lower().startswith(("upgrade:", "connection:"))]
        up_reader, up_writer = await asyncio.open_connection("127.0.0.1", upstream)
        up_writer.write("\r\n".join([*kept, "Connection: close", "", ""]).encode("latin-1"))
        await up_writer.drain()
        writer.write(await up_reader.read())
        await writer.drain()
        writer.close()
        up_writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()
        await server.wait_closed()


async def test_real_hub_answers_the_probe_and_still_takes_apps(app, make_client):
    from websockets.asyncio.client import connect
    from websockets.exceptions import InvalidStatus

    from app.services.vault_push import NotificationHub
    from tests.test_vault import bearer, enroll

    live_sync.TRANSPORT = None  # echt netwerk, enkel naar 127.0.0.1
    hub = NotificationHub(get_settings().database_url)
    hub.start()
    await asyncio.wait_for(hub.listening.wait(), 10)
    app.state.vault_hub = hub
    try:
        async with serve(app) as port:
            assert await probe(f"http://127.0.0.1:{port}") == live_sync.Probe("ok", 401)
            # Een verlopen of vals token: ook 401 met het kenmerk, en een foutmelding zoals Bitwarden.
            with pytest.raises(InvalidStatus) as denied:
                async with connect(f"ws://127.0.0.1:{port}/notifications/hub?access_token=vals"):
                    pass  # pragma: no cover
            assert denied.value.response.status_code == 401
            assert denied.value.response.headers[HUB_HEADER] == "1"
            assert json.loads(denied.value.response.body)["object"] == "error"

            # Een app met een geldig token komt er nog altijd in (SignalR-handshake, json).
            c = await make_client()
            account = await enroll(c, "jonas")
            token = (await bearer(c, account, "desktop"))["Authorization"].removeprefix("Bearer ")
            async with connect(f"ws://127.0.0.1:{port}/notifications/hub?access_token={token}") as ws:
                await ws.send('{"protocol":"json","version":1}\x1e')
                assert await asyncio.wait_for(ws.recv(), 5) == "{}\x1e"

            # Zoals NPM zonder Websockets Support: VaultX krijgt een gewone GET en antwoordt 404.
            async with upgrade_dropping_proxy(port) as proxy:
                result = await probe(f"http://127.0.0.1:{proxy}")
            assert result == live_sync.Probe("lost", 404)
    finally:
        del app.state.vault_hub
        await hub.stop()
