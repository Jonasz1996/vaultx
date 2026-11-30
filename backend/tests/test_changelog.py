"""Backlog 25: CHANGELOG.md noemt de nieuwste migratie, zodat een update voorspelbaar blijft."""

from __future__ import annotations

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
