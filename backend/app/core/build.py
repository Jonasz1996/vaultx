"""Welke commit deze node draait (backlog 108), voor ClusterForge na een update.

Volgorde: env ``VAULTX_COMMIT`` (bv. gezet door de build), anders de git-checkout waarin de code
staat (``.git/HEAD``, een ref-bestand of ``packed-refs``; zonder git-proces). Onbekend = None.
Eén keer gelezen per proces: een update herstart de service toch.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_SHA = re.compile(r"^[0-9a-f]{40}$")


def _git_dir(root: Path) -> Path | None:
    git = root / ".git"
    if git.is_dir():
        return git
    if git.is_file():  # worktree: "gitdir: <pad>"
        text = git.read_text(encoding="utf-8").strip()
        if text.startswith("gitdir:"):
            path = Path(text.split(":", 1)[1].strip())
            return path if path.is_absolute() else (root / path).resolve()
    return None


def read_commit(root: Path = ROOT) -> str | None:
    env = os.environ.get("VAULTX_COMMIT", "").strip().lower()
    if re.fullmatch(r"[0-9a-f]{7,40}", env):
        return env
    try:
        git = _git_dir(root)
        if git is None:
            return None
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if _SHA.match(head):
            return head
        if not head.startswith("ref:"):
            return None
        ref = head.split(":", 1)[1].strip()
        # In een worktree staan de refs in de gedeelde git-map (commondir).
        common = git
        if (git / "commondir").is_file():
            common = (git / (git / "commondir").read_text(encoding="utf-8").strip()).resolve()
        for base in (git, common):
            f = base / ref
            if f.is_file():
                sha = f.read_text(encoding="utf-8").strip()
                return sha if _SHA.match(sha) else None
        packed = common / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref and _SHA.match(parts[0]):
                    return parts[0]
    except OSError:
        return None
    return None


@lru_cache(maxsize=1)
def commit() -> str | None:
    return read_commit()
