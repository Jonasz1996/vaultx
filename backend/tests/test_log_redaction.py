"""Backlog 220 en 231: codes, tokens, zoektermen en de domeinen van pictogrammen in een adres komen niet
in de toegangslog van uvicorn.

Zie docs/wat-ziet-de-server.md#logs. De toegangsregel zelf (client, methode, pad, versie, status)
blijft volledig, zodat je een verzoek nog terugvindt; enkel de waarde van de parameter wordt ``***``.
"""

from __future__ import annotations

import logging

import pytest
from uvicorn.logging import AccessFormatter

from app.core.logging import _RedactTokenFilter


def access_line(path: str) -> str:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("192.0.2.10:51000", "GET", path, "1.1", 200),
        None,
    )
    assert _RedactTokenFilter().filter(record)
    fmt = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False)
    return fmt.format(record)


@pytest.mark.parametrize(
    ("path", "secret", "kept"),
    [
        # Inloggen met apparaat: het toestel dat aanvroeg vraagt het antwoord op met zijn toegangscode.
        (
            "/api/auth-requests/3f1c2a4e-0000-4000-8000-000000000001/response?code=Zx9yQwErTy12AbCd",
            "Zx9yQwErTy12AbCd",
            "/api/auth-requests/3f1c2a4e-0000-4000-8000-000000000001/response?code=***",
        ),
        # Terug van Authentik: de OIDC-code en de state.
        ("/auth/callback?code=ak-code-123&state=st-456", "ak-code-123", "/auth/callback?code=***&state=***"),
        # Bitwarden-SSO: de connector krijgt de code van VaultX.
        (
            "/sso-connector.html?code=vx-sso-789&state=bw-state",
            "vx-sso-789",
            "/sso-connector.html?code=***&state=***",
        ),
        # De anonieme hub van inloggen met apparaat (hoofdletter, zoals de apps het sturen).
        (
            "/notifications/anonymous-hub?Token=3f1c2a4e-0000-4000-8000-000000000001",
            "3f1c2a4e-0000-4000-8000-000000000001",
            "/notifications/anonymous-hub?Token=***",
        ),
        # Het access token van de Bitwarden-apps op de notificatie-hub (al zo sinds 8/12).
        (
            "/notifications/hub?id=1&access_token=eyJh.geheim.sig",
            "eyJh.geheim.sig",
            "/notifications/hub?id=1&access_token=***",
        ),
    ],
)
def test_codes_and_tokens_are_masked(path: str, secret: str, kept: str) -> None:
    line = access_line(path)
    assert secret not in line
    assert f'"GET {kept} HTTP/1.1" 200' in line
    assert line.startswith("192.0.2.10:51000 - ")


def test_lookalike_parameters_stay() -> None:
    # Geen geheim: de PKCE-challenge, het soort antwoord, de SSO-identificatie en paginering.
    path = (
        "/identity/connect/authorize?response_type=code&code_challenge=abc&code_challenge_method=S256"
        "&domain_hint=thuis&limit=50&offset=100&unsorted=true"
    )
    assert f'"GET {path} HTTP/1.1"' in access_line(path)


@pytest.mark.parametrize(
    ("path", "secret", "kept"),
    [
        # Links: wat je zocht en de tag waarop je filterde (backlog 231).
        (
            "/api/v1/links?q=hypotheek%20offerte&tag=bank&limit=50",
            "hypotheek",
            "/api/v1/links?q=***&tag=***&limit=50",
        ),
        # Gebruikers en de kluizen van de instantie: een naam of e-mailadres.
        ("/api/v1/users?q=an.peeters%40example.org&limit=50", "an.peeters", "/api/v1/users?q=***&limit=50"),
        # Herstellink: de gebruiker die je zoekt in Authentik.
        (
            "/api/v1/authentik-recovery/users?search=an",
            "search=an",
            "/api/v1/authentik-recovery/users?search=***",
        ),
        # Bitwarden-SSO: het token dat de apps van prevalidate meesturen.
        (
            "/identity/connect/authorize?client_id=web&ssoToken=s3cr3t-sso&state=st",
            "s3cr3t-sso",
            "/identity/connect/authorize?client_id=web&ssoToken=***&state=***",
        ),
        # Pictogrammen: het domein zegt welke sites in je kluis en je links staan.
        ("/icons/mijnbank.example/icon.png", "mijnbank", "/icons/***/icon.png"),
    ],
)
def test_search_terms_and_icon_domains_are_masked(path: str, secret: str, kept: str) -> None:
    line = access_line(path)
    assert secret not in line
    assert f'"GET {kept} HTTP/1.1" 200' in line


def test_other_paths_with_icons_stay() -> None:
    # Enkel het domein in /icons/<domein>/icon.png; andere paden met "icons" blijven zoals ze zijn.
    path = "/assets/icons/sprite.svg"
    assert f'"GET {path} HTTP/1.1"' in access_line(path)


def test_message_without_arguments_is_masked_too() -> None:
    record = logging.LogRecord(
        "uvicorn.error", logging.INFO, __file__, 1, "open /auth/callback?state=s1&code=geheim", None, None
    )
    assert _RedactTokenFilter().filter(record)
    assert record.getMessage() == "open /auth/callback?state=***&code=***"
