"""Backlog 215: kapotte links vinden (plugin links-controle, standaard uit)."""

from __future__ import annotations

import socket
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import LinkCheck
from app.services import icons, link_check
from app.services.link_check import Outcome, next_state, offline, per_host
from tests.test_link_archive import _plugins

T0 = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)


# --- één poging, met de beveiligde fetch ---------------------------------------------------------------


class _Site(BaseHTTPRequestHandler):
    CODES = {"/ok": 200, "/weg": 404, "/foetsie": 410, "/stuk": 503, "/verboden": 403, "/te-veel": 429}

    def do_GET(self):  # noqa: N802
        if self.path == "/lus":
            self.send_response(302)
            self.send_header("Location", "/lus")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"<p>" + b"x" * 100_000  # groter dan wat VaultX leest
        self.send_response(self.CODES.get(self.path, 200))
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def site(monkeypatch):
    """Een site op 127.0.0.1; elke naam wordt naar dat adres opgelost, behalve de namen die niet bestaan."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site_port = server.server_address[1]

    async def fake_resolve(host: str, port: int) -> list[str]:
        if host == "bestaat-niet.example":
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        if host == "dns-plat.example":
            raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")
        return ["127.0.0.1"]

    monkeypatch.setattr(icons, "resolve", fake_resolve)
    orig = icons._PinnedBackend.connect_tcp

    async def connect(self, host, port, **kw):
        return await orig(self, host, site_port if port == 80 else 1, **kw)

    monkeypatch.setattr(icons._PinnedBackend, "connect_tcp", connect)
    yield
    server.shutdown()


async def test_probe_answers(site):
    lan = lambda host: True  # noqa: E731 - 127.0.0.1 is geen publiek adres
    probe = link_check.probe
    assert await probe("http://site.example/ok", lan) == Outcome("ok", 200)
    assert await probe("http://site.example/verboden", lan) == Outcome("ok", 403)  # de site is er nog
    assert await probe("http://site.example/te-veel", lan) == Outcome("ok", 429)
    assert await probe("http://site.example/weg", lan) == Outcome("kapot", 404, "HTTP 404")
    assert await probe("http://site.example/foetsie", lan) == Outcome("kapot", 410, "HTTP 410")
    assert await probe("http://site.example/stuk", lan) == Outcome("onbereikbaar", 503, "HTTP 503")
    assert await probe("http://site.example/lus", lan) == Outcome(
        "onbereikbaar", reason="te veel doorverwijzingen"
    )
    assert await probe("http://bestaat-niet.example/", lan) == Outcome("kapot", reason="onbekende host")
    assert (await probe("http://dns-plat.example/", lan)).reason == "DNS antwoordt niet"
    # Port 1 op 127.0.0.1: niemand luistert.
    assert await probe("https://site.example/", lan) == Outcome("onbereikbaar", reason="geen verbinding")
    # Een privé-adres voor wie dat niet mag, of geen http(s): overgeslagen, nooit kapot.
    skipped = await probe("http://site.example/ok", lambda host: False)
    assert skipped.kind == "overgeslagen" and "LAN" in skipped.reason
    assert (await probe("ftp://site.example/x", lan)).kind == "overgeslagen"


# --- de regels ---------------------------------------------------------------------------------------


def test_three_times_unreachable_or_404_is_broken():
    new = {"status": "nieuw", "failures": 0, "broken_since": None}
    down = Outcome("onbereikbaar", reason="geen antwoord op tijd")
    one = next_state(new, down, T0)
    assert (one["status"], one["failures"], one["due_at"]) == ("onbereikbaar", 1, T0 + timedelta(days=1))
    two = next_state(one, down, T0 + timedelta(days=1))
    assert (two["status"], two["failures"]) == ("onbereikbaar", 2)
    three = next_state(two, down, T0 + timedelta(days=2))
    assert three["status"] == "kapot" and three["broken_since"] == T0 + timedelta(days=2)
    assert three["reason"] == "3 keer na elkaar onbereikbaar (geen antwoord op tijd)"
    assert three["due_at"] == T0 + timedelta(days=9)
    # Een week later nog altijd niets: blijft kapot sinds de eerste keer.
    again = next_state(three, Outcome("kapot", 404, "HTTP 404"), T0 + timedelta(days=9))
    assert again["status"] == "kapot" and again["broken_since"] == T0 + timedelta(days=2)
    # Antwoordt ze weer: niet meer kapot.
    back = next_state(again, Outcome("ok", 200), T0 + timedelta(days=16))
    assert (back["status"], back["failures"], back["broken_since"], back["reason"]) == ("ok", 0, None, None)
    # 404 en een onbekende host: meteen kapot.
    assert next_state(new, Outcome("kapot", 404, "HTTP 404"), T0)["status"] == "kapot"
    assert next_state(back, Outcome("kapot", reason="onbekende host"), T0)["reason"] == "onbekende host"
    # Een gelukte poging tussendoor zet de teller terug.
    assert next_state(next_state(one, Outcome("ok", 200), T0), down, T0)["failures"] == 1


def test_offline_round_and_hosts():
    down = Outcome("onbereikbaar", reason="geen verbinding")
    now = T0 + timedelta(days=7)
    ok = {"status": "ok", "failures": 0, "checked_at": T0}  # antwoordde vorige week nog

    def offline_with(*outcomes: Outcome, prev: dict | None = ok) -> bool:
        return offline([(prev, o) for o in outcomes], now)

    assert offline_with(down, down, down)
    assert offline_with(down, Outcome("kapot", reason="onbekende host"), down)
    assert not offline_with(down, down)  # te weinig om te besluiten
    assert not offline_with(down, down, Outcome("onbereikbaar", 503, "HTTP 503"))  # er antwoordde iemand
    assert not offline_with(down, down, Outcome("overgeslagen", reason="LAN"), Outcome("ok", 200))
    # Enkel links die vorige keer antwoordden, tellen: anders zou een ronde met enkel links die al
    # faalden (of nieuwe) elk uur opnieuw wachten en nooit kapot worden.
    failing = {"status": "onbereikbaar", "failures": 1, "checked_at": now - timedelta(days=1)}
    assert not offline_with(down, down, down, prev=failing)
    assert not offline_with(down, down, down, prev=None)
    assert not offline([(ok, down), (ok, down), (failing, down), (None, down)], now)
    # Hoogstens een dag uitstellen: daarna telt een mislukte poging toch.
    assert offline([(ok, down)] * 3, T0 + timedelta(days=8))
    assert not offline([(ok, down)] * 3, T0 + timedelta(days=8, minutes=1))

    class Row:
        def __init__(self, url: str) -> None:
            self.url = url

    rows = [
        Row(u)
        for u in ("http://a.example/1", "http://A.example/2", "http://a.example/3", "http://b.example/")
    ]
    assert [r.url for r in per_host(rows)] == [
        "http://a.example/1",
        "http://A.example/2",
        "http://b.example/",
    ]
    assert len(per_host(rows, limit=1)) == 1


# --- de ronde en de API ------------------------------------------------------------------------------


class FakeProber:
    """Per adres een uitkomst (standaard ok), en wat er gevraagd werd (met allow_private voor het LAN)."""

    def __init__(self) -> None:
        self.answers: dict[str, Outcome] = {}
        self.default = Outcome("ok", 200)
        self.calls: list[tuple[str, bool]] = []

    async def __call__(self, url: str, allow_private) -> Outcome:
        self.calls.append((url, allow_private("192.168.1.20")))
        return self.answers.get(url, self.default)


async def _checks() -> dict[str, LinkCheck]:
    async with get_sessionmaker()() as db:
        rows = (await db.execute(select(LinkCheck))).scalars().all()
        return {str(r.link_id): r for r in rows}


async def test_weekly_round_filter_and_check_again(app, make_client, admin):
    settings = get_settings()
    fake = FakeProber()
    app.state.link_prober = fake
    c = await make_client()
    await c.login("jonas")
    urls = ["https://a.example/1", "https://a.example/2", "https://a.example/3", "https://b.example/weg"]
    urls.append("https://c.example/")
    ids = {u: (await c.post_json("/api/v1/links", {"url": u})).json()["id"] for u in urls}
    lan = (await admin.post_json("/api/v1/links", {"url": "http://nas.lan/"})).json()["id"]

    # Standaard uit: geen ronde, geen routes.
    assert await link_check.check_round(settings, fake, T0) == 0 and fake.calls == []
    assert (await c.get("/api/v1/links/controle")).status_code == 404
    await _plugins(admin, links_controle=True)

    fake.answers["https://b.example/weg"] = Outcome("kapot", 404, "HTTP 404")
    fake.answers["https://c.example/"] = Outcome("onbereikbaar", reason="geen antwoord op tijd")
    # Hoogstens 2 per host: a.example/3 wacht op de volgende ronde.
    assert await link_check.check_round(settings, fake, T0) == 5
    assert sorted(u for u, _ in fake.calls) == sorted([*urls[:2], *urls[3:], "http://nas.lan/"])
    # Een beheerder mag ook het LAN laten nakijken, een gewone gebruiker niet.
    assert dict(fake.calls)["http://nas.lan/"] is True and dict(fake.calls)["https://a.example/1"] is False
    assert await link_check.check_round(settings, fake, T0) == 1
    assert fake.calls[-1][0] == "https://a.example/3"
    assert await link_check.check_round(settings, fake, T0) == 0  # niets meer aan de beurt

    page = (await c.get("/api/v1/links", params={"broken": "true"})).json()
    assert [i["url"] for i in page["items"]] == ["https://b.example/weg"]
    item = page["items"][0]
    assert (item["check_status"], item["check_reason"]) == ("kapot", "HTTP 404")
    assert item["check_since"].startswith("2026-12-09T08:00")
    summary = (await c.get("/api/v1/links/controle")).json()
    assert summary == {"kapot": 1, "onbereikbaar": 1, "overgeslagen": 0, "nagekeken": 5, "links": 5}
    # De beheerder ziet de links van jonas niet in zijn filter.
    assert (await admin.get("/api/v1/links", params={"broken": "true"})).json()["total"] == 0

    # c.example: de dag erna en nog een dag later onbereikbaar, dan kapot.
    for day in (1, 2):
        assert await link_check.check_round(settings, fake, T0 + timedelta(days=day, minutes=1)) == 1
    checks = await _checks()
    broken = checks[ids["https://c.example/"]]
    assert broken.status == "kapot" and broken.reason.startswith("3 keer na elkaar onbereikbaar")

    # Een week later ligt het netwerk van VaultX plat: die ronde telt niet.
    fake.answers.clear()
    fake.default = Outcome("onbereikbaar", reason="geen verbinding")
    later = T0 + timedelta(days=7, hours=12)
    before = {k: r.status for k, r in (await _checks()).items()}
    assert await link_check.check_round(settings, fake, later) == 0
    after = await _checks()
    assert {k: r.status for k, r in after.items()} == before
    assert sum(r.due_at == later + timedelta(hours=1) for r in after.values()) == 4  # 2 per host
    fake.default = Outcome("ok", 200)

    # Opnieuw nakijken met de hand: b.example antwoordt weer.
    r = await c.post_json(f"/api/v1/links/controle/{ids['https://b.example/weg']}", {})
    assert r.status_code == 200, r.text
    assert r.json()["check_status"] is None
    again = await c.post_json(f"/api/v1/links/controle/{ids['https://b.example/weg']}", {})
    assert again.status_code == 429
    assert (
        await admin.post_json(f"/api/v1/links/controle/{ids['https://b.example/weg']}", {})
    ).status_code == 404
    audit = (await admin.get("/api/v1/audit", params={"action": "links.check"})).json()["items"]
    assert [a["details"] for a in audit] == [{"host": "b.example", "uitkomst": "ok"}]
    assert "/weg" not in str(audit)

    # Een ander adres: opnieuw nakijken in de volgende ronde.
    r = await c.request(
        "PATCH",
        f"/api/v1/links/{ids['https://c.example/']}",
        json={"url": "https://c.example/nieuw"},
        headers=c.mutating_headers(),
    )
    assert r.status_code == 200 and r.json()["check_status"] is None
    assert (await _checks())[ids["https://c.example/"]].status == "nieuw"

    # Het nieuwe adres bestaat niet (404): meteen kapot.
    fake.answers["https://c.example/nieuw"] = Outcome("kapot", 404, "HTTP 404")
    # Een gewijzigd adres staat op de klok van de database (func.now()): de ronde komt daarna, ook als
    # de echte tijd al voorbij T0 + 9 dagen is.
    round_at = max(T0 + timedelta(days=9), datetime.now(UTC) + timedelta(minutes=1))
    assert await link_check.check_round(settings, fake, round_at) >= 1
    assert (await _checks())[ids["https://c.example/"]].status == "kapot"
    assert (await c.get("/api/v1/links", params={"broken": "true"})).json()["total"] == 1

    # Uit: geen ronde meer en geen kapotte links in de lijst (ook niet in de filter), de stand blijft.
    await _plugins(admin, links_controle=False)
    assert await link_check.check_round(settings, fake, T0 + timedelta(days=30)) == 0
    assert all(i["check_status"] is None for i in (await c.get("/api/v1/links")).json()["items"])
    off = (await c.get("/api/v1/links", params={"broken": "true"})).json()
    assert (off["items"], off["total"]) == ([], 0)
    assert lan in await _checks() and (await _checks())[ids["https://c.example/"]].status == "kapot"
