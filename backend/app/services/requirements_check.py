"""Kloppen de Python-pakketten van deze node met ``backend/requirements.txt``? (backlog 234)

Na een update met nieuwe versies (bv. de afhankelijkheden van dependabot) moet elke node
``pip install -r backend/requirements.txt`` doen. Doet de template van ClusterForge dat niet bij het
herbouwen, dan draait de node verder op de oude versies; ontbreekt een pakket, dan start hij niet
eens. ``doctor --only pakketten`` zegt per node wat niet klopt, met het commando.

Bewust zonder ``packaging``: dat zit enkel in de venv van de tests (via pytest). De vergelijkers
die ``requirements.txt`` gebruikt (``>=``, ``<``, ``==``, ``!=``, ``<=``, ``>``, ``~=``) volstaan,
op het releasedeel van een versie (``2.1.10``; ``rc1`` of ``.post1`` tellen niet mee).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from app.core.i18n import _

REQUIREMENTS = Path(__file__).resolve().parents[2] / "requirements.txt"

_LINE = re.compile(r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(?P<spec>[^;]*)")
_SPEC = re.compile(r"^(?P<op>~=|==|!=|>=|<=|>|<)\s*(?P<version>[0-9][0-9A-Za-z.*+!-]*)$")
_RELEASE = re.compile(r"^\d+(?:\.\d+)*")


@dataclass(frozen=True)
class Requirement:
    name: str
    spec: str
    """Zoals in het bestand, bv. ``>=0.166.0,<0.167`` (leeg = elke versie)."""


@dataclass(frozen=True)
class Mismatch:
    requirement: Requirement
    installed: str | None
    """None = niet geïnstalleerd."""

    def describe(self) -> str:
        want = _(" (needs {spec})", spec=self.requirement.spec) if self.requirement.spec else ""
        if self.installed is None:
            return _("{name} is missing{want}", name=self.requirement.name, want=want)
        return f"{self.requirement.name} {self.installed}{want}"


def parse(text: str) -> list[Requirement]:
    """De pakketten uit een requirements-bestand; opties (``-r``, ``--index-url``) en commentaar niet."""
    out: list[Requirement] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = _LINE.match(line)
        if m:
            out.append(Requirement(m["name"], m["spec"].replace(" ", "")))
    return out


def _release(version: str) -> tuple[int, ...]:
    m = _RELEASE.match(version.strip().lstrip("vV"))
    return tuple(int(p) for p in m.group(0).split(".")) if m else ()


def _cmp(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    width = max(len(a), len(b))
    pa, pb = a + (0,) * (width - len(a)), b + (0,) * (width - len(b))
    return (pa > pb) - (pa < pb)


def satisfies(installed: str, spec: str) -> bool:
    """Voldoet ``installed`` aan alle delen van ``spec`` (komma = en)? Een deel dat we niet kennen,
    telt als voldaan: liever een controle te weinig dan een vals alarm."""
    have = _release(installed)
    if not have:
        return True
    for part in filter(None, spec.split(",")):
        m = _SPEC.match(part)
        if not m:
            continue
        op, version = m["op"], m["version"]
        if version.endswith(".*"):  # ==1.2.* / !=1.2.*
            prefix = _release(version[:-2])
            same = have[: len(prefix)] == prefix
            if (op == "==" and not same) or (op == "!=" and same):
                return False
            continue
        want = _release(version)
        c = _cmp(have, want)
        ok = {
            "==": c == 0,
            "!=": c != 0,
            ">=": c >= 0,
            "<=": c <= 0,
            ">": c > 0,
            "<": c < 0,
            # ~=2.1.10 betekent >=2.1.10 en ==2.1.*; ~=2.1 betekent >=2.1 en ==2.*.
            "~=": c >= 0 and have[: max(len(want) - 1, 1)] == want[: max(len(want) - 1, 1)],
        }[op]
        if not ok:
            return False
    return True


def _installed(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def check(path: Path | None = None) -> tuple[int, list[Mismatch]] | None:
    """(aantal pakketten, wat niet klopt), of None zonder requirements-bestand."""
    try:
        requirements = parse((path or REQUIREMENTS).read_text(encoding="utf-8"))
    except OSError:
        return None
    problems = []
    for req in requirements:
        version = _installed(req.name)
        if version is None or not satisfies(version, req.spec):
            problems.append(Mismatch(req, version))
    return len(requirements), problems
