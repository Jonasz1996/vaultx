"""The doctor findings now come in the user's language from the server itself (app/core/i18n.py;
tests/test_i18n.py checks that every text has a translation). The templates in
``frontend/src/i18n/locales/<taal>/systemStatus.json`` (``checks``) stay for findings that were stored
in Dutch before that (i18n/server.ts); they must stay consistent."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCALES = ROOT / "frontend" / "src" / "i18n" / "locales"


def test_checks_are_the_same_in_every_language_and_dutch_is_the_template():
    nl = json.loads((LOCALES / "nl" / "systemStatus.json").read_text(encoding="utf-8"))["checks"]
    assert all(k == v for k, v in nl.items())
    for code in sorted(d.name for d in LOCALES.iterdir() if d.is_dir()):
        data = json.loads((LOCALES / code / "systemStatus.json").read_text(encoding="utf-8"))["checks"]
        assert set(data) == set(nl), code
        for key, value in data.items():
            assert sorted(re.findall(r"\{(\w+)\}", key)) == sorted(re.findall(r"\{(\w+)\}", value)), (
                code,
                key,
            )
    core = json.loads((LOCALES / "nl.json").read_text(encoding="utf-8"))["server"]
    assert all(k == v for k, v in core.items())
