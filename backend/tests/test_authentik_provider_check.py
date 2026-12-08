"""doctor ``authentik-provider`` (backlog 162): de OAuth2-provider van VaultX in Authentik nakijken."""

from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.services import oidc_provider
from app.services.authentik_client import AuthentikClient
from app.services.doctor import INFO, OK, WARN, exit_code, render, run_checks, status
from tests.conftest import AUTHENTIK_TOKEN

PUBLIC = "http://testserver"
EXTRA = "http://vaultx.lan:8080"
TRUE_EMAIL = 'return {"email": request.user.email, "email_verified": True}'


def _mappings(email_expression: str = TRUE_EMAIL) -> list[dict[str, Any]]:
    expr = {"email": email_expression}
    return [
        {"pk": f"pk-{s}", "name": f"VaultX {s}", "scope_name": s, "expression": expr.get(s, "return {}")}
        for s in ("openid", "email", "profile", "offline_access")
    ]


def _provider(**over: Any) -> dict[str, Any]:
    p = {
        "pk": 7,
        "name": "VaultX",
        "client_id": "vaultx",
        "client_type": "confidential",
        "grant_types": ["authorization_code"],
        "signing_key": "a6b2bf5e-0000-4000-8000-000000000001",
        "include_claims_in_id_token": True,
        "property_mappings": ["pk-openid", "pk-email", "pk-profile"],
        "redirect_uris": [
            {
                "matching_mode": "strict",
                "url": f"{PUBLIC}/auth/callback",
                "redirect_uri_type": "authorization",
            },
            {"matching_mode": "strict", "url": f"{EXTRA}/auth/callback"},
            {"matching_mode": "strict", "url": f"{PUBLIC}/login?logged_out=1", "redirect_uri_type": "logout"},
            {"matching_mode": "strict", "url": f"{EXTRA}/login?logged_out=1", "redirect_uri_type": "logout"},
        ],
        "logout_method": "backchannel",
        "logout_uri": "http://192.168.115.160/auth/backchannel-logout",
    }
    return {**p, **over}


def _problems(
    provider: dict[str, Any], mappings: list[dict[str, Any]] | None = None
) -> list[tuple[str, str]]:
    return oidc_provider.check(
        provider, _mappings() if mappings is None else mappings, get_settings()
    ).problems


def test_a_provider_as_documented_is_fine():
    assert get_settings().allowed_origins == {PUBLIC, EXTRA}  # zoals conftest ze zet
    res = oidc_provider.check(_provider(), _mappings(), get_settings())
    assert res.ok and res.problems == []
    assert res.summary == (
        f"Provider VaultX (client-id vaultx): redirect-URI's voor {PUBLIC}, {EXTRA}, scopes openid email "
        "profile, signing key in orde; email_verified: true"
    )


def test_redirect_uris_are_matched_like_authentik():
    # Strict is letterlijk: een slash te veel telt niet. Het extra adres heeft een eigen melding.
    p = _provider(
        redirect_uris=[
            {"matching_mode": "strict", "url": f"{PUBLIC}/auth/callback/"},
            {"matching_mode": "strict", "url": f"{EXTRA}/auth/callback", "redirect_uri_type": "logout"},
        ]
    )
    warns = [m for lvl, m in _problems(p) if lvl == WARN]
    assert len(warns) == 2
    assert warns[0].startswith(f"Redirect-URI {PUBLIC}/auth/callback staat niet bij de provider")
    assert "Redirect URI Error" in warns[0] and "lokaal inloggen werkt wel" in warns[0]
    assert f"{EXTRA}/auth/callback" in warns[1] and "VAULTX_EXTRA_ORIGINS" in warns[1]

    # Regex met fullmatch dekt beide adressen; een kapotte regex telt gewoon niet mee.
    p = _provider(
        redirect_uris=[
            {"matching_mode": "regex", "url": "(["},
            {"matching_mode": "regex", "url": r"http://(testserver|vaultx\.lan:8080)/auth/callback"},
            {
                "matching_mode": "regex",
                "url": r"http://.*/login\?logged_out=1",
                "redirect_uri_type": "logout",
            },
        ]
    )
    assert _problems(p) == []
    p = _provider(redirect_uris=[{"matching_mode": "regex", "url": r"http://testserver/auth"}])
    assert [lvl for lvl, _ in _problems(p)].count(WARN) == 2  # fullmatch, geen prefix

    # Authentik van voor 2024.10: één tekst, een URI of regex per regel.
    legacy = f"{PUBLIC}/auth/callback\nhttp://vaultx\\.lan:8080/auth/.*\n"
    assert not [m for lvl, m in _problems(_provider(redirect_uris=legacy)) if lvl == WARN]


def test_missing_scopes_signing_key_claims_and_grant_type_warn():
    p = _provider(
        property_mappings=["pk-openid", "pk-email"],
        signing_key=None,
        include_claims_in_id_token=False,
        grant_types=["refresh_token"],
    )
    warns = [m for lvl, m in _problems(p) if lvl == WARN]
    assert warns[0].startswith("Scope profile ontbreekt bij de provider (profile: geen groepen en naam")
    assert "HS256" in warns[1] and "authentik Self-signed Certificate" in warns[1]
    assert "Include claims in id_token" in warns[2]
    assert "authorization_code" in warns[3] and "invalid_request" in warns[3]
    res = oidc_provider.check(p, _mappings(), get_settings())
    assert not res.ok


def test_mappings_the_token_cannot_see_give_info_not_warn():
    assert _problems(_provider(), mappings=[]) == [
        (
            "info",
            "Scope openid, email, profile niet te bevestigen: het API-token ziet 3 van de 3 mapping(s) "
            "van de provider niet.",
        )
    ]
    res = oidc_provider.check(_provider(), None, get_settings())
    assert res.ok and res.problems == [
        ("info", "Scopes niet nagekeken: het API-token mag de scope-mappings niet lezen.")
    ]
    assert "scopes" not in res.summary


def test_email_verified_from_the_mapping():
    default = 'return {\n    "email": request.user.email,\n    "email_verified": False\n}\n'
    [(lvl, msg)] = _problems(_provider(), _mappings(default))
    assert lvl == INFO and "(VaultX email) geeft email_verified: false" in msg and "docs/authentik.md" in msg
    # Zonder email_verified in de mapping is het voor VaultX ook false.
    [(lvl, _)] = _problems(_provider(), _mappings('return {"email": request.user.email}'))
    assert lvl == INFO
    # Een mapping die het zelf bepaalt: geen melding, wel in de samenvatting.
    dynamic = (
        'return {"email": request.user.email, "email_verified": request.user.attributes.get("ok", False)}'
    )
    res = oidc_provider.check(_provider(), _mappings(dynamic), get_settings())
    assert res.problems == [] and res.summary.endswith("email_verified uit de mapping")
    assert oidc_provider.email_verified(["return dict(email=x, email_verified=True)"]) == "ja"


def test_logout_redirect_and_backchannel_are_info():
    p = _provider(
        redirect_uris=[
            {"matching_mode": "strict", "url": f"{PUBLIC}/auth/callback"},
            {"matching_mode": "strict", "url": f"{EXTRA}/auth/callback"},
        ],
        logout_method="frontchannel",
    )
    problems = _problems(p)
    assert [lvl for lvl, _ in problems] == [INFO, INFO]
    assert problems[0][1].startswith(f"Geen Logout-redirect-URI {PUBLIC}/login?logged_out=1, {EXTRA}/login")
    assert "Back-channel logout" in problems[1][1]
    # Oudere Authentik zonder deze velden: niets te melden.
    older = {k: v for k, v in _provider().items() if k not in ("logout_method", "logout_uri", "grant_types")}
    assert _problems(older) == []


# ------------------------------------------------------------------ via doctor


async def _run(fake_authentik, settings=None, only=frozenset({"authentik", "authentik-provider"})):
    def ak() -> AuthentikClient:
        return AuthentikClient("http://authentik.test", AUTHENTIK_TOKEN, transport=fake_authentik.transport)

    async with get_sessionmaker()() as db:
        return await run_checks(db, settings or get_settings(), authentik_factory=ak, only=set(only))


def _vaultx_provider(fake_authentik, **over: Any) -> dict[str, Any]:
    settings = get_settings()
    scope = {m["scope_name"]: m["pk"] for m in fake_authentik.scope_mappings}
    p = fake_authentik.add_oauth2_provider(
        _provider(property_mappings=[scope["openid"], scope["email"], scope["profile"]], **over)
    )
    p["client_id"] = settings.oidc_client_id
    return p


async def test_doctor_reads_the_provider_by_client_id(fake_authentik):
    found = [f for f in await _run(fake_authentik) if f.check == "authentik-provider"]
    assert [(f.level, f.message) for f in found] == [
        (
            INFO,
            f"Geen OAuth2-provider met client-id {get_settings().oidc_client_id} zichtbaar voor het "
            "API-token: geen leesrecht op providers, of VAULTX_OIDC_CLIENT_ID hoort bij een andere "
            "Authentik.",
        )
    ]
    # Een andere provider met een andere client-id telt niet.
    fake_authentik.add_oauth2_provider({"name": "Grafana", "redirect_uris": []})
    _vaultx_provider(fake_authentik)
    found = [f for f in await _run(fake_authentik) if f.check == "authentik-provider"]
    assert [f.level for f in found] == [OK, INFO]  # de standaard e-mailmapping: email_verified false
    assert found[0].message.startswith("Provider VaultX (client-id ")
    assert "email_verified: false" in found[1].message
    req = [r for r in fake_authentik.requests if r.url.path == "/api/v3/providers/oauth2/"][-1]
    assert req.url.params["client_id"] == get_settings().oidc_client_id
    text = render(found)
    assert AUTHENTIK_TOKEN not in text and "secret" not in text


async def test_doctor_never_fails_on_the_provider(fake_authentik):
    _vaultx_provider(fake_authentik, signing_key=None)
    found = await _run(fake_authentik)
    by = [f for f in found if f.check == "authentik-provider"]
    assert by[0].level == WARN and "HS256" in by[0].message
    assert status(found) == "warn" and exit_code(found) == 0

    # Geen leesrecht op de scope-mappings: info, de rest wordt wel nagekeken.
    fake_authentik.fail["GET /propertymappings/"] = (403, {"detail": "You do not have permission"})
    by = [f for f in await _run(fake_authentik) if f.check == "authentik-provider"]
    assert (INFO, "Scopes niet nagekeken: het API-token mag de scope-mappings niet lezen.") in [
        (f.level, f.message) for f in by
    ]

    # Geen leesrecht op providers.
    fake_authentik.fail["GET /providers/oauth2/"] = (403, {"detail": "You do not have permission"})
    [f] = [f for f in await _run(fake_authentik) if f.check == "authentik-provider"]
    assert f.level == INFO and "mag de OAuth2-providers niet lezen" in f.message

    # Authentik plat: de controle authentik geeft de fout, deze enkel info.
    fake_authentik.down = True
    found = await _run(fake_authentik)
    by = {f.check: f for f in found}
    assert by["authentik"].level == "fail"
    assert by["authentik-provider"].level == INFO and by["authentik-provider"].message.startswith(
        "Niet nagekeken: "
    )


async def test_doctor_uses_the_token_from_integraties(admin, fake_authentik):
    """De CLI laadt Integraties niet vanzelf: zonder token in de omgeving maar met een token in
    Integraties zei doctor eerder "Geen API-token ingesteld"."""
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"authentik_api_token": AUTHENTIK_TOKEN}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 200, r.text
    cli = get_settings().model_copy()
    cli.authentik_api_token = None  # zoals een node die enkel de omgeving las
    assert not cli.authentik_api_enabled
    by = {f.check: f for f in await _run(fake_authentik, cli)}
    assert by["authentik"].level == OK
    assert by["authentik-provider"].level == INFO and "client-id" in by["authentik-provider"].message

    cli.authentik_api_token = None
    by = {f.check: f for f in await _run(fake_authentik, cli, only={"authentik-provider"})}
    assert set(by) == {"authentik-provider"} and by["authentik-provider"].level == INFO


async def test_doctor_without_token_says_so(fake_authentik):
    cli = get_settings().model_copy()
    cli.authentik_api_token = None
    [f] = [f for f in await _run(fake_authentik, cli) if f.check == "authentik-provider"]
    assert (f.level, f.message) == (INFO, "Niet nagekeken: geen API-token (Integraties > Authentik-API)")
