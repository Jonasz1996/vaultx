"""Backlog 148: prelogin met een grens per IP-adres, en de teller vergeet oude adressen."""

from __future__ import annotations

from app.services.login_attempts import Attempts


async def test_prelogin_has_a_limit_per_ip(make_client, monkeypatch):
    from app.api.bitwarden import identity

    monkeypatch.setattr(identity, "PRELOGIN_IP_LIMIT", 3)
    c = await make_client()
    for path in (
        "/identity/accounts/prelogin",
        "/identity/accounts/prelogin/password",
        "/identity/accounts/prelogin",
    ):
        r = await c.post(path, json={"email": "iemand@example.com"})
        assert r.status_code == 200, r.text
        assert r.json()["kdfIterations"] > 0
    r = await c.post("/identity/accounts/prelogin", json={"email": "iemand@example.com"})
    assert r.status_code == 429
    assert r.headers["retry-after"] == "60"
    # Zoals elke fout voor de Bitwarden-apps: een ErrorModel met de melding.
    assert "Probeer het over een minuut opnieuw" in r.json()["message"]


def test_allow_counts_requests_within_the_window(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.services.login_attempts.time.monotonic", lambda: now[0])
    a = Attempts()
    assert all(a.allow(["ip:1"], 2, 60) for _ in range(2))
    assert not a.allow(["ip:1"], 2, 60)
    assert a.allow(["ip:2"], 2, 60)  # een ander adres telt apart
    now[0] += 61
    assert a.allow(["ip:1"], 2, 60)


def test_old_keys_are_forgotten(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.services.login_attempts.time.monotonic", lambda: now[0])
    a = Attempts()
    a.PRUNE_EVERY = 10
    for i in range(9):
        a.fail([f"ip:{i}"])
    assert len(a) == 9
    # Een uur later: de volgende opruimbeurt laat enkel het nieuwe adres staan.
    now[0] += Attempts.MIN_AGE + 1
    a.fail(["ip:nieuw"])
    assert len(a) == 1


def test_a_long_window_keeps_its_keys(monkeypatch):
    """Een venster langer dan een uur (bv. een LDAP-blokkering van 2 uur) blijft volledig tellen."""
    now = [1000.0]
    monkeypatch.setattr("app.services.login_attempts.time.monotonic", lambda: now[0])
    a = Attempts()
    a.PRUNE_EVERY = 2
    assert not a.blocked(["user:jonas"], 1, 2 * 3600)
    a.fail(["user:jonas"])
    now[0] += 3600 + 60
    a.fail(["ip:x"])  # opruimbeurt
    assert a.blocked(["user:jonas"], 1, 2 * 3600)


def test_too_many_keys_drops_the_oldest(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.services.login_attempts.time.monotonic", lambda: now[0])
    a = Attempts()
    a.MAX_KEYS = 5
    for i in range(7):
        now[0] += 1
        a.fail([f"ip:{i}"])
    assert len(a) == 5
    assert not a.blocked(["ip:0"], 1, 3600) and a.blocked(["ip:6"], 1, 3600)
