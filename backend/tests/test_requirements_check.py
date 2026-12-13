"""Backlog 234: doctor ``pakketten`` vergelijkt de venv van de node met backend/requirements.txt."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.services import doctor, requirements_check
from app.services.requirements_check import Requirement, parse, satisfies


def test_parse_skips_options_comments_and_markers() -> None:
    text = """# Runtime-afhankelijkheden
-r requirements.txt
--index-url https://pypi.example/simple
fastapi>=0.166.0,<0.167
uvicorn[standard] >= 0.54, <1   # met extra's
psycopg[binary]>=3.3.10,<4
tomli>=2 ; python_version < "3.11"
cryptography

"""
    assert parse(text) == [
        Requirement("fastapi", ">=0.166.0,<0.167"),
        Requirement("uvicorn", ">=0.54,<1"),
        Requirement("psycopg", ">=3.3.10,<4"),
        Requirement("tomli", ">=2"),
        Requirement("cryptography", ""),
    ]


@pytest.mark.parametrize(
    ("installed", "spec", "ok"),
    [
        ("0.166.0", ">=0.166.0,<0.167", True),
        ("0.149.0", ">=0.166.0,<0.167", False),  # de venv van vóór de update
        ("0.167.1", ">=0.166.0,<0.167", False),
        ("2.1.10", ">=2.1.10,<2.2", True),
        ("2.1", ">=2.1.10,<2.2", False),
        ("45.0.7", ">=45", True),
        ("1.4.0", "==1.4", True),
        ("1.4.1", "!=1.4.1", False),
        ("1.2.9", "==1.2.*", True),
        ("1.3.0", "==1.2.*", False),
        ("2.1.12", "~=2.1.10", True),
        ("2.2.0", "~=2.1.10", False),
        ("2.9", "~=2.1", True),
        ("3.0", "~=2.1", False),
        ("3.3.10rc1", ">=3.3.10", True),  # enkel het releasedeel telt
        ("0.0.20", ">=0.0.20", True),
        ("1.0", "", True),
        ("1.0", ">=een-onbekende-vorm", True),  # wat we niet kennen, geeft geen vals alarm
    ],
)
def test_satisfies(installed: str, spec: str, ok: bool) -> None:
    assert satisfies(installed, spec) is ok


def test_check_names_missing_and_wrong_versions(tmp_path: Path) -> None:
    req = tmp_path / "requirements.txt"
    req.write_text("fastapi>=0.1\nsqlalchemy<1.0\nbestaat-niet-vaultx-234>=1\n", encoding="utf-8")
    total, problems = requirements_check.check(req)
    assert total == 3
    assert [p.requirement.name for p in problems] == ["sqlalchemy", "bestaat-niet-vaultx-234"]
    assert problems[0].describe().startswith("sqlalchemy 2.")
    assert problems[0].describe().endswith("(nodig <1.0)")
    assert problems[1].describe() == "bestaat-niet-vaultx-234 ontbreekt (nodig >=1)"
    assert requirements_check.check(tmp_path / "weg.txt") is None


def test_this_venv_matches_requirements() -> None:
    # De tests draaien in een venv uit requirements-dev.txt: die hoort te kloppen.
    [finding] = doctor._packages()
    assert finding.level == doctor.OK, finding.message
    assert "pakketten uit requirements.txt kloppen" in finding.message


def test_doctor_warns_with_the_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    req = tmp_path / "requirements.txt"
    req.write_text("fastapi>=999\n", encoding="utf-8")
    monkeypatch.setattr(requirements_check, "REQUIREMENTS", req)
    [finding] = doctor._packages()
    assert finding.level == doctor.WARN
    assert "1 van 1 pakketten" in finding.message
    assert "fastapi 0." in finding.message and "(nodig >=999)" in finding.message
    assert f"install -r {req}" in finding.message
    monkeypatch.setattr(requirements_check, "REQUIREMENTS", tmp_path / "weg.txt")
    assert doctor._packages()[0].level == doctor.INFO


async def test_only_pakketten() -> None:
    async with get_sessionmaker()() as db:
        findings = await doctor.run_checks(db, get_settings(), only={"pakketten"})
    assert {f.check for f in findings} == {"pakketten"}
    assert "pakketten" in doctor.parse_only("pakketten")
