"""Backlog 214: controle ``outposts`` in ``doctor`` en *Systeemstatus*.

Per outpost van Authentik (proxy, LDAP, RADIUS, RAC, ook de ingebouwde): meldde elke instantie zich de
laatste 10 minuten, en draait ze de versie van Authentik? Nooit FOUT, hoogstens LET OP.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.services.authentik_client import AuthentikClient
from app.services.doctor import FAIL, INFO, OK, WARN, Finding, run_checks
from tests.conftest import AUTHENTIK_TOKEN
from tests.fake_authentik import EMBEDDED, FakeAuthentik


async def _outposts(fake: FakeAuthentik, settings=None) -> list[Finding]:
    def ak() -> AuthentikClient:
        return AuthentikClient("http://authentik.test", AUTHENTIK_TOKEN, transport=fake.transport)

    async with get_sessionmaker()() as db:
        found = await run_checks(db, settings or get_settings(), authentik_factory=ak, only={"outposts"})
    out = [f for f in found if f.check == "outposts"]
    assert not [f for f in out if f.level == FAIL], out  # nooit een fout
    return out


def _state(host: str, *, minutes: float = 1, **over: Any) -> dict[str, Any]:
    seen = datetime.now(UTC) - timedelta(minutes=minutes)
    return {
        "uid": host,
        "last_seen": seen.isoformat().replace("+00:00", "Z"),
        "version": "2026.10.2",
        "version_should": "2026.10.2",
        "version_outdated": False,
        "hostname": host,
        **over,
    }


def _outpost(fake: FakeAuthentik, pk: str, name: str, kind: str, providers: int = 1) -> None:
    fake.outposts[pk] = {
        "pk": pk,
        "name": name,
        "type": kind,
        "providers": list(range(providers)),
        "managed": None,
    }


async def test_every_outpost_healthy_old_or_silent(admin, fake_authentik):
    fake = fake_authentik
    fake.outpost_states[EMBEDDED] = [_state("authentik-server")]
    _outpost(fake, "ldap-1", "LDAP homelab", "ldap")
    fake.outpost_states["ldap-1"] = [_state("ldap-a"), _state("ldap-b")]
    _outpost(fake, "proxy-2", "Proxy NAS", "proxy", providers=2)
    _outpost(fake, "rad-3", "RADIUS oud", "radius", providers=0)

    found = await _outposts(fake)
    by = {f.message.split(":")[0]: f for f in found}
    assert len(found) == 4
    embedded = by["Outpost authentik Embedded Outpost (proxy)"]
    assert embedded.level == OK and "1 instantie(s) (authentik-server, versie 2026.10.2)" in embedded.message
    ldap = next(f for f in found if f.message.startswith("Outpost LDAP homelab (LDAP)"))
    assert ldap.level == OK and "2 instantie(s) (ldap-a, ldap-b" in ldap.message
    # Providers maar geen instantie: let op. Geen providers en geen instantie: niet in gebruik.
    proxy = next(f for f in found if f.message.startswith("Outpost Proxy NAS (proxy)"))
    assert proxy.level == WARN and "2 provider(s)" in proxy.message and "AUTHENTIK_HOST" in proxy.message
    radius = next(f for f in found if f.message.startswith("Outpost RADIUS oud (RADIUS)"))
    assert radius.level == INFO and "niet in gebruik" in radius.message

    # Eén van twee instanties zwijgt al een half uur, en de andere draait een oudere versie.
    fake.outpost_states["ldap-1"] = [
        _state("ldap-a", minutes=30),
        _state("ldap-b", version="2026.8.1", version_outdated=True),
    ]
    found = await _outposts(fake)
    ldap = next(f for f in found if f.message.startswith("Outpost LDAP homelab"))
    assert ldap.level == WARN
    assert "1 van 2 instanties meldden zich meer dan 10 minuten niet (ldap-a)" in ldap.message
    assert "Authentik verwacht 2026.10.2" in ldap.message and "2026.8.1" in ldap.message

    # Alle instanties stil: wanneer de laatste zich meldde.
    old = datetime.now(UTC) - timedelta(hours=2)
    fake.outpost_states["ldap-1"] = [
        _state("ldap-a", last_seen=old.isoformat().replace("+00:00", "Z")),
        _state("ldap-b", minutes=180),
    ]
    ldap = next(f for f in await _outposts(fake) if f.message.startswith("Outpost LDAP homelab"))
    assert ldap.level == WARN and f"laatst om {old:%Y-%m-%d %H:%M} UTC" in ldap.message


async def test_outposts_without_token_rights_or_authentik(admin, fake_authentik):
    fake = fake_authentik
    fake.forbidden = {"GET /outposts/instances/"}
    [f] = await _outposts(fake)
    assert f.level == INFO and "authentik_outposts.view_outpost" in f.message
    fake.forbidden = set()
    fake.down = True
    [f] = await _outposts(fake)
    assert f.level == INFO and f.message.startswith("Niet nagekeken")
    fake.down = False
    settings = get_settings().model_copy(update={"authentik_api_token": None})
    [f] = await _outposts(fake, settings)
    assert f.level == INFO and "geen API-token" in f.message
