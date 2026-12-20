"""Server-side translations (i18n).

English is the source language: every user-facing text in the code is English, wrapped in ``_()``.
Other languages live in ``app/locales/<code>.json`` as ``{"English text": "translation"}``; a text that
is missing there falls back to English. Placeholders are ``{name}`` and keep the same names in every
language: ``_("Item {name} not found", name=item.name)``.

The language of a request, in order:

1. the ``X-VaultX-Locale`` header (the web interface sends the language it shows),
2. the language the signed-in user chose (My account), set by ``current_principal``,
3. ``Accept-Language`` (Bitwarden apps, the browser extension, a published note),
4. the default language of the installation (Settings > Integrations > Language), else English.

Outside a request (background jobs, ntfy notifications, the CLI) the default language of the
installation applies. Log lines and the API documentation (OpenAPI) are always English.

Add a language = add ``app/locales/<code>.json``; ``tests/test_i18n.py`` checks that every text in
the code has a translation with the same placeholders.
"""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from functools import cache, lru_cache
from pathlib import Path

from starlette.types import ASGIApp, Receive, Scope, Send

SOURCE = "en"
LOCALE_HEADER = "x-vaultx-locale"
_DIR = Path(__file__).resolve().parent.parent / "locales"
_PLACEHOLDER = re.compile(r"\{(\w+)\}")

# The language of the running request; None = the default language of the installation.
_current: ContextVar[str | None] = ContextVar("vaultx_locale", default=None)
# Set when the request itself named a language (header); the user's own choice does not override it.
_explicit: ContextVar[bool] = ContextVar("vaultx_locale_explicit", default=False)


@cache
def available() -> tuple[str, ...]:
    """The languages there are: English plus every ``locales/<code>.json``."""
    return (SOURCE, *sorted(p.stem for p in _DIR.glob("*.json")))


@cache
def catalog(code: str) -> dict[str, str]:
    """The translations of one language (empty for English and for an unknown language)."""
    path = _DIR / f"{code}.json"
    if code == SOURCE or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("@")}


def supported(code: str | None) -> str | None:
    """The best language there is for a code ("nl-BE" -> "nl"), or None."""
    if not code:
        return None
    code = code.strip().replace("_", "-")
    if code in available():
        return code
    base = code.split("-")[0].lower()
    return base if base in available() else None


def from_accept_language(header: str | None) -> str | None:
    """The first supported language in an Accept-Language header, by weight."""
    if not header:
        return None
    ranked: list[tuple[float, int, str]] = []
    for i, part in enumerate(header.split(",")):
        lang, _sep, params = part.strip().partition(";")
        q = 1.0
        for p in params.split(";"):
            name, _eq, value = p.strip().partition("=")
            if name == "q":
                try:
                    q = float(value)
                except ValueError:
                    q = 0.0
        if lang and lang != "*" and q > 0:
            ranked.append((-q, i, lang))
    for _q, _i, lang in sorted(ranked):
        if found := supported(lang):
            return found
    return None


def default_locale() -> str:
    """The default language of the installation (it can change at runtime via Integrations)."""
    from app.core.config import get_settings

    try:
        return supported(get_settings().default_locale) or SOURCE
    except Exception:  # noqa: BLE001 - settings not loadable (CLI without .env): English
        return SOURCE


def current_locale() -> str:
    return _current.get() or default_locale()


def set_locale(code: str | None, *, explicit: bool = False) -> None:
    """Set the language of the running request (or task)."""
    found = supported(code)
    if found:
        _current.set(found)
        if explicit:
            _explicit.set(True)


def set_user_locale(code: str | None) -> None:
    """The signed-in user's own choice, unless the request already named a language."""
    if not _explicit.get():
        set_locale(code)


def _fill(text: str, values: dict[str, object]) -> str:
    if not values:
        return text
    return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), text)


@cache
def _templates(code: str) -> tuple[tuple[re.Pattern[str], tuple[str, ...], str], ...]:
    """The texts with placeholders, as patterns: for a text that was filled in before it was translated."""
    out = []
    for msgid, text in catalog(code).items():
        names = tuple(_PLACEHOLDER.findall(msgid))
        if not names:
            continue
        parts = _PLACEHOLDER.split(msgid)
        pattern = "".join("(.+?)" if i % 2 else re.escape(p) for i, p in enumerate(parts))
        out.append((re.compile(f"^{pattern}$", re.S), names, text))
    return tuple(out)


def _literal(text: str) -> str:
    return "".join(_PLACEHOLDER.split(text)[::2])


@cache
def _translated(code: str) -> tuple[frozenset[str], tuple[re.Pattern[str], ...]]:
    """The translations themselves: exact texts, and patterns for those with placeholders whose fixed
    words differ from the English ("{label}: {value}" says nothing about the language)."""
    texts = frozenset(catalog(code).values())
    patterns = []
    for msgid, text in catalog(code).items():
        if not _PLACEHOLDER.search(text) or _literal(text) == _literal(msgid):
            continue
        parts = _PLACEHOLDER.split(text)
        pattern = "".join("(.+?)" if i % 2 else re.escape(p) for i, p in enumerate(parts))
        patterns.append(re.compile(f"^{pattern}$", re.S))
    return texts, tuple(patterns)


def _already_translated(code: str, msgid: str) -> bool:
    """A text that is already in ``code`` (an error translated where it was raised, then passed through
    ``_()`` again). Without this check, Dutch text with "of" (or) matched the English template
    "{label}: {bad} of {value}" and became "... van ..."."""
    texts, patterns = _translated(code)
    return msgid in texts or any(p.match(msgid) for p in patterns)


@lru_cache(maxsize=4096)
def _lookup(code: str, msgid: str) -> str:
    found = catalog(code).get(msgid)
    if found is not None:
        return found
    # A constant that was filled in at import (f-string), e.g. the name of a right: match it on the template.
    if len(msgid) < 2000 and "{" not in msgid and not _already_translated(code, msgid):
        for pattern, names, text in _templates(code):
            m = pattern.match(msgid)
            if m:
                return _fill(text, dict(zip(names, m.groups(), strict=True)))
    return msgid


def translate(code: str, msgid: str, **values: object) -> str:
    """Translate into a given language (tests, or a notification for one user)."""
    if not isinstance(msgid, str) or code == SOURCE:
        return _fill(msgid, values) if isinstance(msgid, str) else msgid
    return _fill(_lookup(code, msgid), values)


def _(msgid: str, **values: object) -> str:
    """The text in the language of the running request, with ``{placeholders}`` filled in."""
    return translate(current_locale(), msgid, **values)


def _n(singular: str, plural: str, count: int, **values: object) -> str:
    """Singular or plural by ``count`` (both forms have ``{count}`` if they show it)."""
    return _(singular if count == 1 else plural, count=count, **values)


def N_(msgid: str) -> str:  # noqa: N802 - gettext convention
    """Marks a text for translation without translating it yet (a constant at import time);
    translate it with ``_()`` where it is shown."""
    return msgid


class LocaleMiddleware:
    """Sets the language of each request from X-VaultX-Locale or Accept-Language (see above)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        named = supported(headers.get(LOCALE_HEADER.encode(), b"").decode("latin-1"))
        token = _current.set(
            named or from_accept_language(headers.get(b"accept-language", b"").decode("latin-1"))
        )
        token_explicit = _explicit.set(named is not None)
        try:
            await self.app(scope, receive, send)
        finally:
            _current.reset(token)
            _explicit.reset(token_explicit)
