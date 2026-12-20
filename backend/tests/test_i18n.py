"""Server-side translations (app/core/i18n.py, app/locales/<code>.json).

English is the source; every text in the code that a user sees goes through ``_()`` (or ``N_()`` for a
constant) and has a translation in every language, with the same {placeholders}. A new text without a
Dutch translation fails here, so it can't silently stay English on a Dutch page.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from app.core import i18n

APP = Path(__file__).resolve().parents[1] / "app"
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _texts() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(APP.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("_", "N_", "_n")
            ):
                args = node.args[:2] if node.func.id == "_n" else node.args[:1]
                for arg in args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        found.append((str(path.relative_to(APP)), node.lineno, arg.value))
    return found


def test_every_text_has_a_translation_with_the_same_placeholders():
    texts = _texts()
    assert len(texts) > 1000
    for code in i18n.available():
        if code == i18n.SOURCE:
            continue
        catalog = i18n.catalog(code)
        missing = [f"{f}:{line}: {text[:80]}" for f, line, text in texts if text not in catalog]
        assert not missing, f"no {code} translation in app/locales/{code}.json:\n" + "\n".join(missing)
        wrong = [
            text
            for text, value in catalog.items()
            if sorted(PLACEHOLDER.findall(text)) != sorted(PLACEHOLDER.findall(value))
        ]
        assert not wrong, (code, wrong)


def test_locale_files_are_valid_json_with_text_values():
    for path in (APP / "locales").glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert all(isinstance(k, str) and isinstance(v, str) and v for k, v in data.items()), path.name


def test_translate_fills_placeholders_and_falls_back_to_english():
    assert i18n.translate("en", "Item {name} gone", name="x") == "Item x gone"
    assert i18n.translate("nl", "Not logged in") == "Niet ingelogd"
    assert i18n.translate("nl", "No vault for {email}", email="a@b.c").startswith("Geen kluis")
    assert i18n.translate("nl", "A text that has no translation") == "A text that has no translation"
    # A constant filled in before it was translated (an f-string at import) is matched on its template.
    filled = i18n.translate("en", "No vault for {email}", email="a@b.c")
    assert i18n.translate("nl", filled) == i18n.translate("nl", "No vault for {email}", email="a@b.c")
    # Translating a text that is already translated changes nothing.
    assert i18n.translate("nl", "Niet ingelogd") == "Niet ingelogd"
    # Also not when Dutch text matches an English template: "of" (or) once became "van" (of) through
    # "{label}: {bad} of {value}", e.g. an error translated where it was raised and again in DomainError.
    for done in (
        i18n.translate("nl", "This link doesn't exist (any more): revoked, or sharing is off."),
        i18n.translate(
            "nl",
            "Couldn't save the page: {message}",
            message=i18n.translate("nl", "only http or https addresses"),
        ),
    ):
        assert " of " in done
        assert i18n.translate("nl", done) == done


def test_language_codes_and_accept_language():
    assert i18n.supported("nl-BE") == "nl"
    assert i18n.supported("fr") is None
    assert i18n.from_accept_language("fr-FR,fr;q=0.9,nl;q=0.8,en;q=0.5") == "nl"
    assert i18n.from_accept_language("en-GB,nl;q=0.1") == "en"
    assert i18n.from_accept_language("de, *;q=0.5") is None


async def test_errors_come_in_the_language_of_the_request(make_client):
    c = await make_client()
    # The tests run with nl as the default language of the installation (conftest).
    assert (await c.get("/api/v1/me")).json()["detail"] == "Niet ingelogd"
    r = await c.get("/api/v1/me", headers={"X-VaultX-Locale": "en"})
    assert r.json()["detail"] == "Not logged in"
    r = await c.get("/api/v1/me", headers={"Accept-Language": "en-US,en;q=0.9"})
    assert r.json()["detail"] == "Not logged in"
    # The header wins over Accept-Language; an unknown language falls back to the default.
    r = await c.get("/api/v1/me", headers={"X-VaultX-Locale": "nl", "Accept-Language": "en"})
    assert r.json()["detail"] == "Niet ingelogd"
    r = await c.get("/api/v1/me", headers={"X-VaultX-Locale": "xx"})
    assert r.json()["detail"] == "Niet ingelogd"


ERRORS = {
    "VaultXError",
    "NotFoundError",
    "ConflictError",
    "PermissionDeniedError",
    "AuthenticationError",
    "TooManyAttemptsError",
    "InvalidOperationError",
    "UpstreamError",
    "MediaSyncError",
}


def test_errors_for_users_go_through_the_translation():
    """Een fout die de gebruiker ziet (VaultXError en kinderen) met vaste tekst moet door ``_()``: anders
    blijft ze in één taal staan (zoals "Master password is onjuist" op een Engelse pagina). Enkel
    ``f"Authentik: {...}"`` mag rechtstreeks: dat is de foutmelding van Authentik zelf."""
    bad = []
    for path in sorted(APP.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            if node.func.id not in ERRORS or not node.args:
                continue
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                bad.append(f"{path.relative_to(APP)}:{node.lineno}: {arg.value!r}")
            elif isinstance(arg, ast.JoinedStr):
                head = arg.values[0] if arg.values else None
                if isinstance(head, ast.Constant) and str(head.value).startswith("Authentik: "):
                    continue
                bad.append(f"{path.relative_to(APP)}:{node.lineno}: f-string")
    assert not bad, "\n".join(bad)
