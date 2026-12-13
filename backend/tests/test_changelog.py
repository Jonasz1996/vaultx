"""Backlog 25: CHANGELOG.md noemt de nieuwste migratie, zodat een update voorspelbaar blijft."""

from __future__ import annotations

import re
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[2]


def test_changelog_mentions_head_migration():
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    [head] = script.get_heads()
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"| {head} |" in changelog, f"Zet migratie {head} met haar PR in CHANGELOG.md"


def test_changelog_rows_have_four_columns():
    """Een | in de tekst (bv. `||geheim||`) splitst een rij: GitHub toont de tabel dan scheef en de
    preflight leest een verkeerde kolom als *Bij de update*. In de tekst schrijf je \\|."""
    cell = re.compile(r"(?<!\\)\|")
    bad = []
    for n, line in enumerate((ROOT / "CHANGELOG.md").read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("| #"):
            cells = cell.split(line.strip().strip("|"))
            if len(cells) != 4:
                bad.append(f"regel {n} ({len(cells)} kolommen)")
    assert not bad, "Schrijf \\| voor een | in de tekst: " + ", ".join(bad)
