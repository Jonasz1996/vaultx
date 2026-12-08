"""Backlog 145: elke job in .github/workflows heeft een tijdslimiet.

Zonder ``timeout-minutes`` houdt een vastgelopen job zijn runner tot zes uur vast. Met hoogstens 20
runners tegelijk (gratis plan) schuift dan de hele rij op, ook de run op main. Bewust zonder YAML-
bibliotheek: een job is een sleutel op twee spaties onder ``jobs:``.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
MAX_MINUTES = 60
TIMEOUT = re.compile(r"^    timeout-minutes:\s*(\d+)\s*$")


def jobs(text: str) -> dict[str, list[str]]:
    """Job-naam -> de regels van die job (tot de volgende job of het einde)."""
    out: dict[str, list[str]] = {}
    current: str | None = None
    in_jobs = False
    for line in text.splitlines():
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if not in_jobs:
            continue
        if re.match(r"^\S", line):  # een volgende sleutel op het hoogste niveau
            in_jobs = False
            current = None
            continue
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*(#.*)?$", line)
        if m:
            current = m.group(1)
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return out


def test_jobs_parser_reads_jobs():
    text = (
        "on: push\njobs:\n  a:\n    runs-on: x\n    timeout-minutes: 5\n  b:\n    runs-on: y\nenv:\n  C: 1\n"
    )
    found = jobs(text)
    assert set(found) == {"a", "b"}
    assert "    timeout-minutes: 5" in found["a"]


def test_every_job_has_a_timeout():
    files = sorted(WORKFLOWS.glob("*.yml"))
    assert files, "geen workflows gevonden"
    for wf in files:
        found = jobs(wf.read_text(encoding="utf-8"))
        assert found, f"{wf.name}: geen jobs gevonden"
        for name, lines in found.items():
            limits = [m.group(1) for line in lines if (m := TIMEOUT.match(line))]
            assert limits, f"{wf.name}: job {name} heeft geen timeout-minutes"
            assert 1 <= int(limits[0]) <= MAX_MINUTES, f"{wf.name}: job {name} timeout {limits[0]}"


def test_dependency_audit_runs_weekly_and_covers_every_lockfile():
    """Backlog 155: de audit draait elke week en met de hand, op een PR enkel als de workflow zelf
    wijzigt (een nieuwe melding blokkeert zo geen PR die er niets mee te maken heeft), en elk
    npm-pakket met een lockfile staat in de matrix."""
    text = (WORKFLOWS / "afhankelijkheden-audit.yml").read_text(encoding="utf-8")
    on = text.split("\npermissions:")[0]
    assert "schedule:" in on and "workflow_dispatch:" in on and "push:" not in on
    pr = on.split("pull_request:", 1)[1]
    assert "paths:" in pr and "- .github/workflows/afhankelijkheden-audit.yml" in pr
    assert "pip-audit --requirement backend/requirements.txt" in text
    root = WORKFLOWS.parents[1]
    locks = {p.parent.name for p in root.glob("*/package-lock.json")}
    matrix = re.search(r"package: \[([^\]]+)\]", text)
    assert matrix and {x.strip() for x in matrix.group(1).split(",")} == locks, locks
