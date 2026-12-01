"""Authentik is een toevoeging: een onbekende identiteit krijgt niet vanzelf een account, en je kan
een Authentik-identiteit (bv. akadmin) aan je bestaande account koppelen."""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx
import pytest

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def no_auto_create(monkeypatch):
    monkeypatch.setattr(get_settings(), "oidc_auto_create", False)
    # De meeste tests maken bewust een (leeg) account via het keuzescherm; standaard staat dat uit.
    monkeypatch.setattr(get_settings(), "oidc_new_accounts", True)


async def _flow(c, sub: str, *, email: str | None = None, **params) -> httpx.Response:
    """Het Authentik-aanmelden zoals c.login, met extra parameters op /auth/login."""
    c.fake.next_claims = {
        "sub": sub,
        "email": email or f"{sub}@example.com",
        "email_verified": True,
        "preferred_username": sub,
        "name": sub.title(),
        "groups": ["vaultx-admins"] if sub == "jonas" else [],
    }
    r = await c.get("/auth/login", params={"next": "/vault", **params})
    assert r.status_code == 303, r.text
    async with httpx.AsyncClient() as idp:
        r2 = await idp.get(r.headers["location"])
    callback = urlsplit(r2.headers["location"])
    return await c.get(f"{callback.path}?{callback.query}")


async def _me(c) -> dict:
    r = await c.get("/api/v1/me")
    assert r.status_code == 200, r.text
    return r.json()


async def test_first_user_is_created_then_unknown_identities_wait(make_client):
    jonas = await make_client()
    r = await _flow(jonas, "jonas", email="jonas@jbogaert.be")
    assert r.headers["location"] == "/vault"  # lege VaultX: de eerste gebruiker meteen
    me = await _me(jonas)
    assert me["email"] == "jonas@jbogaert.be"

    other = await make_client()
    r = await _flow(other, "akadmin", email="admin@example.org")
    assert r.status_code == 303 and r.headers["location"] == "/login/nieuw?next=%2Fvault"
    assert (await other.get("/api/v1/me")).status_code == 401
    pending = (await other.get("/auth/pending")).json()
    assert pending == {
        "username": "akadmin",
        "email": "admin@example.org",
        "name": "Akadmin",
        "can_create": True,
    }

    # Bewust een nieuw account: enkel met de CSRF-header.
    assert (await other.post("/auth/pending/create")).status_code == 403
    r = await other.post("/auth/pending/create", headers=other.mutating_headers())
    assert r.status_code == 200 and r.json()["redirect_url"] == "/"
    assert (await _me(other))["email"] == "admin@example.org"
    assert (await other.get("/auth/pending")).status_code == 404


async def test_link_after_logging_in_with_existing_account(make_client):
    jonas = await make_client()
    await _flow(jonas, "jonas", email="jonas@jbogaert.be")
    jonas_id = (await _me(jonas))["id"]

    c = await make_client()
    r = await _flow(c, "akadmin", email="admin@example.org")
    assert r.headers["location"].startswith("/login/nieuw")
    # Koppelen: eerst aanmelden met het bestaande account, dan de wachtende identiteit koppelen.
    await _flow(c, "jonas", email="jonas@jbogaert.be")
    r = await c.post("/auth/pending/link", headers=c.mutating_headers())
    assert r.status_code == 200 and r.json() == {"linked": "akadmin"}

    # Voortaan meldt akadmin aan op het account van jonas, zonder e-mail of groepen te wijzigen.
    later = await make_client()
    r = await _flow(later, "akadmin", email="admin@example.org")
    assert r.headers["location"] == "/vault"
    me = await _me(later)
    assert me["id"] == jonas_id and me["email"] == "jonas@jbogaert.be" and me["is_admin"]
    ids = (await later.get("/api/v1/me/identities")).json()
    assert ids["primary"]["username"] == "jonas"
    [linked] = ids["linked"]
    assert linked["username"] == "akadmin" and linked["last_login_at"]

    # Loskoppelen: daarna is akadmin weer onbekend.
    assert (
        await later.delete(f"/api/v1/me/identities/{linked['id']}", headers=later.mutating_headers())
    ).status_code == 204
    again = await make_client()
    assert (await _flow(again, "akadmin")).headers["location"].startswith("/login/nieuw")

    audit = (await jonas.get("/api/v1/audit", params={"action": "user.identity_linked"})).json()["items"]
    assert audit and audit[0]["details"]["identity"] == "akadmin"


async def test_link_from_settings_moves_an_empty_account(make_client):
    jonas = await make_client()
    await _flow(jonas, "jonas", email="jonas@jbogaert.be")
    users_before = len((await jonas.get("/api/v1/users")).json()["items"])

    # Het lege account van vroeger (zoals akadmin na 0741114).
    empty = await make_client()
    await _flow(empty, "akadmin", email="admin@example.org")
    await empty.post("/auth/pending/create", headers=empty.mutating_headers())
    assert len((await jonas.get("/api/v1/users")).json()["items"]) == users_before + 1

    # Mijn account > Authentik-account koppelen: aanmelden als akadmin, terug naar jonas.
    r = await _flow(jonas, "akadmin", email="admin@example.org", link="1")
    assert r.headers["location"] == "/vault?gekoppeld=1"
    assert jonas.fake.prompts[-1] == "login"  # Authentik vraagt opnieuw welk account
    # Per ongeluk weer als jonas zelf: niets gekoppeld, wel een duidelijke melding.
    r = await _flow(jonas, "jonas", email="jonas@jbogaert.be", link="1")
    assert r.headers["location"] == "/vault?gekoppeld=eigen"
    assert (await _me(jonas))["email"] == "jonas@jbogaert.be"
    # Het lege account blijft staan (nooit zelf verwijderen), gedeactiveerd en zonder identiteit.
    users = (await jonas.get("/api/v1/users")).json()["items"]
    assert len(users) == users_before + 1
    [old] = [u for u in users if u["email"] == "admin@example.org"]
    assert old["is_active"] is False
    audit = (await jonas.get("/api/v1/audit", params={"action": "user.identity_linked"})).json()["items"]
    assert audit[0]["details"]["deactivated_empty_account"]["email"] == "admin@example.org"
    # De oude sessie van het lege account werkt niet meer.
    assert (await empty.get("/api/v1/me")).status_code == 401


async def test_link_refuses_an_account_with_content(make_client):
    jonas = await make_client()
    await _flow(jonas, "jonas")
    bob = await make_client()
    await _flow(bob, "bob")
    await bob.post("/auth/pending/create", headers=bob.mutating_headers())
    assert (await bob.post_json("/api/v1/links", {"url": "https://example.org"})).status_code == 201

    r = await _flow(jonas, "bob", link="1")
    assert r.headers["location"] == "/login?error=identity_in_use&next=%2Fvault"
    assert (await _me(bob))["username"] == "bob"

    # Zonder sessie kan je niets koppelen.
    anon = await make_client()
    r = await _flow(anon, "carol", link="1")
    assert r.headers["location"].startswith("/login?error=link_no_session")


async def test_silent_background_login_shows_no_choice(make_client):
    jonas = await make_client()
    await _flow(jonas, "jonas")
    c = await make_client()
    r = await _flow(c, "akadmin", silent="only")
    assert r.headers["location"].startswith("/login?stil=1")
    assert (await c.get("/auth/pending")).status_code == 404


async def test_cli_deletes_only_an_empty_account(make_client):
    from app import cli
    from app.core.errors import VaultXError

    jonas = await make_client()
    await _flow(jonas, "jonas", email="jonas@jbogaert.be")
    for sub in ("akadmin", "bob"):
        c = await make_client()
        await _flow(c, sub)
        await c.post("/auth/pending/create", headers=c.mutating_headers())
        if sub == "bob":
            assert (await c.post_json("/api/v1/links", {"url": "https://example.org"})).status_code == 201

    with pytest.raises(VaultXError, match="links"):
        await cli.delete_empty_user("bob@example.com")
    with pytest.raises(VaultXError, match="0 accounts"):
        await cli.delete_empty_user("niemand@example.com")
    assert await cli.delete_empty_user("AKADMIN@example.com") == "akadmin@example.com"
    users = (await jonas.get("/api/v1/users")).json()["items"]
    assert {u["email"] for u in users} == {"jonas@jbogaert.be", "bob@example.com"}


async def test_no_new_accounts_via_authentik_by_default(make_client, monkeypatch):
    """Backlog 1/12: standaard koppelt Authentik enkel aan een bestaand account."""
    monkeypatch.setattr(get_settings(), "oidc_new_accounts", False)
    monkeypatch.setattr(get_settings(), "oidc_auto_create", True)  # doet zonder new_accounts niets
    jonas = await make_client()
    await _flow(jonas, "jonas", email="jonas@jbogaert.be")  # lege VaultX: de eerste gebruiker wel
    users_before = len((await jonas.get("/api/v1/users")).json()["items"])

    c = await make_client()
    r = await _flow(c, "akadmin", email="admin@example.org")
    assert r.headers["location"].startswith("/login/nieuw")
    assert (await c.get("/auth/pending")).json()["can_create"] is False
    r = await c.post("/auth/pending/create", headers=c.mutating_headers())
    assert r.status_code == 403 and "koppel" in r.text
    assert len((await jonas.get("/api/v1/users")).json()["items"]) == users_before

    # Koppelen kan wel.
    await _flow(c, "jonas", email="jonas@jbogaert.be")
    assert (await c.post("/auth/pending/link", headers=c.mutating_headers())).status_code == 200
