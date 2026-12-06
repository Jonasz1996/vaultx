"""Backlog 85: preflight vóór een update (nieuwe migraties en Python-afhankelijkheden)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app import cli
from app.services import preflight as pf
from tests.test_contract import CONTRACT, _valid, _validator

PREFLIGHT = _validator("preflight.schema.json")
REPO = Path(__file__).resolve().parents[2]


def _checkout(tmp: Path, *, migration: bool = False, extra_req: str | None = None) -> Path:
    root = tmp / "nieuw"
    backend = root / "backend"
    shutil.copytree(
        REPO / "backend" / "alembic", backend / "alembic", ignore=shutil.ignore_patterns("__pycache__")
    )
    (backend / "app").mkdir(parents=True)
    (backend / "app" / "__init__.py").write_text('__version__ = "9.9.9"\n')
    req = (REPO / "backend" / "requirements.txt").read_text()
    if extra_req:
        req += extra_req + "\n"
    (backend / "requirements.txt").write_text(req)
    if migration:
        heads, _ = pf.migrations(REPO)
        (backend / "alembic" / "versions" / "20990101_9999_test.py").write_text(
            f'"""Testmigratie voor preflight"""\n\nrevision = "9999"\ndown_revision = "{heads[0]}"\n'
            "branch_labels = None\ndepends_on = None\n\n\n"
            "def upgrade():\n    pass\n\n\ndef downgrade():\n    pass\n"
        )
    return root


def test_same_code_has_nothing_to_do():
    r = pf.compare(REPO)
    _valid(PREFLIGHT, r)
    assert not r["migrations"]["added"] and not r["pip_install"] and not r["downgrade"]
    assert "enkel code" in r["notes"][0]


def test_new_migration_and_dependency(tmp_path):
    target = _checkout(tmp_path, migration=True, extra_req="pyyaml>=6  # test")
    r = pf.compare(target, db_heads=set(pf.migrations(REPO)[0]))
    _valid(PREFLIGHT, r)
    assert [m["id"] for m in r["migrations"]["added"]] == ["9999"]
    assert r["migrations"]["added"][0]["description"] == "Testmigratie voor preflight"
    assert r["requirements"]["added"] == ["pyyaml>=6"] and r["pip_install"]
    assert r["target"]["version"] == "9.9.9" and r["target"]["migrations"] == ["9999"]
    assert r["database"]["matches_current"] and not r["database"]["matches_target"]
    text = pf.render(r)
    assert "+ migratie 9999" in text and "+ pip pyyaml>=6" in text

    # Andersom (terug naar oudere code): migratie valt weg, waarschuwing.
    back = pf.compare(REPO, current=target)
    _valid(PREFLIGHT, back)
    assert back["downgrade"] and [m["id"] for m in back["migrations"]["removed"]] == ["9999"]
    assert any("oudere code" in n for n in back["notes"])


def test_changed_requirement_line(tmp_path):
    target = _checkout(tmp_path)
    req = target / "backend" / "requirements.txt"
    req.write_text(req.read_text().replace("asyncssh[bcrypt]>=2.24,<3", "asyncssh[bcrypt]>=2.30,<3"))
    r = pf.compare(target)
    assert r["requirements"]["changed"] == ["asyncssh[bcrypt]>=2.24,<3 -> asyncssh[bcrypt]>=2.30,<3"]


def test_not_a_checkout(tmp_path):
    with pytest.raises(pf.PreflightError):
        pf.compare(tmp_path)


async def test_cli_json(tmp_path, capsys):
    target = _checkout(tmp_path, migration=True)
    assert await cli.preflight(str(target), True) == 0
    out = json.loads(capsys.readouterr().out)
    _valid(PREFLIGHT, out)
    assert out["database"]["migrations"]  # de testdatabase staat op de huidige migratie
    assert await cli.preflight(str(tmp_path / "bestaat-niet"), False) == 1
    assert (CONTRACT / "preflight.schema.json").is_file()
