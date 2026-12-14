"""De meldingen van doctor in de taal van de gebruiker (Systeemstatus). De webinterface vertaalt de
Nederlandse zin met een sjabloon uit ``frontend/src/i18n/locales/<taal>/systemStatus.json`` (``checks``: de
zin van de server met {plaatshouders} als sleutel, de vertaling als waarde; zie i18n/server.ts). Deze test
eist dat elke melding die doctor.py zelf opbouwt een sjabloon heeft, zodat een nieuwe controle niet
ongemerkt Nederlands blijft op een Engelse pagina."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCALES = ROOT / "frontend" / "src" / "i18n" / "locales"
DOCTOR = ROOT / "backend" / "app" / "services" / "doctor.py"


def _pattern(template: str) -> re.Pattern[str]:
    parts = re.split(r"\{(\w+)\}", template)
    return re.compile("^" + "".join("([\\s\\S]+?)" if i % 2 else re.escape(p) for i, p in enumerate(parts)) + "$")


def _sample(node: ast.expr) -> str | None:
    """De zin met elke expressie vervangen door X (None als ze niet uit vaste tekst en f-strings bestaat)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "X" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _sample(node.left), _sample(node.right)
        return None if left is None or right is None else left + right
    return None


def test_every_doctor_message_has_a_translation():
    checks = json.loads((LOCALES / "en" / "systemStatus.json").read_text(encoding="utf-8"))["checks"]
    patterns = [_pattern(k) for k in checks]
    missing = []
    for node in ast.walk(ast.parse(DOCTOR.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Finding" and len(node.args) >= 3:
            sample = _sample(node.args[2])
            if sample is not None and not any(p.match(sample) for p in patterns):
                missing.append(f"doctor.py:{node.lineno}: {sample[:80]}")
    assert not missing, "geen sjabloon in systemStatus.json (checks):\n" + "\n".join(missing)


def test_checks_are_the_same_in_every_language_and_dutch_is_the_template():
    nl = json.loads((LOCALES / "nl" / "systemStatus.json").read_text(encoding="utf-8"))["checks"]
    assert all(k == v for k, v in nl.items())
    for code in sorted(d.name for d in LOCALES.iterdir() if d.is_dir()):
        data = json.loads((LOCALES / code / "systemStatus.json").read_text(encoding="utf-8"))["checks"]
        assert set(data) == set(nl), code
        for key, value in data.items():
            assert sorted(re.findall(r"\{(\w+)\}", key)) == sorted(re.findall(r"\{(\w+)\}", value)), (code, key)
    core = json.loads((LOCALES / "nl.json").read_text(encoding="utf-8"))["server"]
    assert all(k == v for k, v in core.items())
