"""Preflight vóór een update (backlog 85): wat verandert er als deze node naar een andere commit gaat?

ClusterForge (of Jonas met de hand) haalt de nieuwe commit op in een map en vraagt dan op een node
``python -m app.cli preflight <map> --json``. Het antwoord volgt ``docs/contract/preflight.schema.json``:

- welke migraties er bij komen (met hun omschrijving), of welke er wegvallen (terug naar oudere code:
  de database blijft nieuwer en schrijven wordt geweigerd tot de nieuwe code terug staat);
- welke regels in ``backend/requirements.txt`` bij komen, weg gaan of veranderen (pip install nodig);
- de versie nu en straks, en de stand van de database.

Leest enkel bestanden en (optioneel) ``alembic_version``; verandert niets.
"""

from __future__ import annotations

import ast
import hashlib
import io
import re
import tarfile
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[3]
_VERSION = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.M)
_REQ_NAME = re.compile(r"^([A-Za-z0-9_.-]+)(\[[^\]]*\])?")


class PreflightError(ValueError):
    pass


def _backend(root: Path) -> Path:
    backend = root / "backend"
    if not (backend / "alembic" / "versions").is_dir() or not (backend / "requirements.txt").is_file():
        raise PreflightError(
            f"{root} is geen VaultX-checkout (backend/alembic en backend/requirements.txt ontbreken)"
        )
    return backend


def requirements(root: Path) -> dict[str, str]:
    """Naam (kleine letters, - i.p.v. _) -> volledige regel, zonder commentaar en lege regels."""
    out: dict[str, str] = {}
    for raw in (_backend(root) / "requirements.txt").read_text().splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = _REQ_NAME.match(line)
        if m:
            out[m.group(1).lower().replace("_", "-")] = line
    return out


def _literal(node: ast.AST | None) -> Any:
    try:
        return ast.literal_eval(node) if node is not None else None
    except ValueError:
        return None


def static_migrations(root: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Zoals :func:`migrations`, maar zonder de migratiebestanden uit te voeren: enkel ``revision``,
    ``down_revision`` en de docstring worden gelezen (voor een geüploade bundel, backlog 94)."""
    revs: dict[str, dict[str, Any]] = {}
    for path in sorted((_backend(root) / "alembic" / "versions").glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise PreflightError(f"Migratie {path.name} is geen geldige Python: {exc}") from exc
        found: dict[str, Any] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], node.value
            elif isinstance(node, ast.AnnAssign):
                target, value = node.target, node.value
            else:
                continue
            if isinstance(target, ast.Name) and target.id in ("revision", "down_revision"):
                found[target.id] = _literal(value)
        rev = found.get("revision")
        if not isinstance(rev, str):
            continue
        down = found.get("down_revision")
        downs = [down] if isinstance(down, str) else [d for d in down or () if isinstance(d, str)]
        doc = (ast.get_docstring(tree) or "").split("\n\n", 1)[0].strip()
        revs[rev] = {"id": rev, "description": doc, "down": downs}
    if not revs:
        raise PreflightError("Geen migraties gevonden in backend/alembic/versions")
    parents = {d for r in revs.values() for d in r["down"]}
    heads = sorted(set(revs) - parents)
    # Van oud naar nieuw: een revisie komt pas na al haar voorgangers.
    ordered: list[dict[str, str]] = []
    done: set[str] = set()
    todo = sorted(revs)
    while todo:
        ready = [r for r in todo if all(d in done or d not in revs for d in revs[r]["down"])]
        if not ready:
            raise PreflightError("Migraties vormen een kring (down_revision)")
        for r in ready:
            ordered.append({"id": r, "description": revs[r]["description"]})
            done.add(r)
        todo = [r for r in todo if r not in done]
    return heads, ordered


MAX_BUNDLE = 50 * 1024 * 1024
_WANTED = re.compile(r"^(?:(.*)/)?backend/(requirements\.txt|app/__init__\.py|alembic/versions/[^/]+\.py)$")


@contextmanager
def unpack_bundle(data: bytes) -> Iterator[Path]:
    """Een tar(.gz) van een commit (``git archive``, met of zonder map ervoor) veilig uitpakken in
    een tijdelijke map: enkel requirements.txt, app/__init__.py en de migraties, gewone bestanden,
    geen absolute paden of ``..``. Wordt na afloop gewist."""
    if len(data) > MAX_BUNDLE:
        raise PreflightError(f"Bundel groter dan {MAX_BUNDLE // (1024 * 1024)} MB")
    try:
        tar = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")  # noqa: SIM115 - gesloten in de with hieronder
    except tarfile.TarError as exc:
        raise PreflightError(f"Geen tar of tar.gz: {exc}") from exc
    with tar, tempfile.TemporaryDirectory(prefix="vaultx-preflight-") as tmp:
        out = Path(tmp)
        prefixes: set[str] = set()
        count = 0
        for member in tar:
            name = member.name[2:] if member.name.startswith("./") else member.name
            m = _WANTED.match(name)
            if not m or not member.isfile():
                continue
            parts = Path(name).parts
            if name.startswith("/") or ".." in parts:
                raise PreflightError(f"Ongeldig pad in de bundel: {member.name}")
            count += 1
            if count > 2000 or member.size > 5 * 1024 * 1024:
                raise PreflightError("Bundel bevat te veel of te grote bestanden")
            if m.group(2) == "requirements.txt":
                prefixes.add(m.group(1) or "")
            src = tar.extractfile(member)
            if src is None:
                continue
            dest = out.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(src.read())
        if len(prefixes) != 1:
            raise PreflightError(
                "Bundel moet precies één VaultX-checkout bevatten (backend/requirements.txt)"
            )
        root = out.joinpath(*Path(prefixes.pop()).parts)
        if not (root / "backend" / "alembic" / "versions").is_dir():
            raise PreflightError("Bundel bevat geen backend/alembic/versions")
        _backend(root)
        yield root


def migrations(root: Path) -> tuple[list[str], list[dict[str, str]]]:
    """(heads, alle revisies van oud naar nieuw met omschrijving) van de checkout in ``root``."""
    cfg = Config()
    cfg.set_main_option("script_location", str(_backend(root) / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    revs = [{"id": r.revision, "description": (r.doc or "").strip()} for r in script.walk_revisions()]
    return sorted(script.get_heads()), revs[::-1]


def version(root: Path) -> str | None:
    init = _backend(root) / "app" / "__init__.py"
    m = _VERSION.search(init.read_text()) if init.is_file() else None
    return m.group(1) if m else None


def code_info(root: Path = ROOT) -> dict[str, Any]:
    heads, _ = migrations(root)
    reqs = requirements(root)
    digest = hashlib.sha256("\n".join(sorted(reqs.values())).encode()).hexdigest()
    return {"version": version(root), "migrations": heads, "requirements_sha256": digest}


def compare(
    target: Path, current: Path = ROOT, db_heads: set[str] | None = None, *, static: bool = False
) -> dict[str, Any]:
    """``static=True`` voert de migraties van ``target`` niet uit (geüploade bundel)."""
    target = target.resolve()
    cur_heads, cur_revs = migrations(current)
    new_heads, new_revs = (static_migrations if static else migrations)(target)
    cur_ids = {r["id"] for r in cur_revs}
    new_ids = {r["id"] for r in new_revs}
    added = [r for r in new_revs if r["id"] not in cur_ids]
    removed = [r for r in cur_revs if r["id"] not in new_ids]

    old_req, new_req = requirements(current), requirements(target)
    req = {
        "added": sorted(new_req[k] for k in new_req.keys() - old_req.keys()),
        "removed": sorted(old_req[k] for k in old_req.keys() - new_req.keys()),
        "changed": sorted(
            f"{old_req[k]} -> {new_req[k]}"
            for k in old_req.keys() & new_req.keys()
            if old_req[k] != new_req[k]
        ),
    }
    notes: list[str] = []
    if added:
        notes.append(
            f"{len(added)} nieuwe migratie(s): de eerste node die start voert ze uit onder de lock; "
            "oude nodes blijven werken (database 'ahead')."
        )
    if removed:
        notes.append(
            "Terug naar oudere code: de database blijft op de nieuwere migratie. VaultX leest dan wel, "
            "maar weigert schrijven (schema guard) tot de nieuwere code terug staat. "
            "Geen downgrade zonder back-up."
        )
    if req["added"] or req["removed"] or req["changed"]:
        notes.append(
            "Andere Python-afhankelijkheden: pip install -r backend/requirements.txt hoort bij de update."
        )
    if not notes:
        notes.append("Geen migraties en geen nieuwe afhankelijkheden: enkel code.")
    out: dict[str, Any] = {
        "current": {"version": version(current), "migrations": cur_heads},
        "target": {"version": version(target), "migrations": new_heads},
        "migrations": {"added": added, "removed": removed},
        "requirements": req,
        "pip_install": bool(req["added"] or req["removed"] or req["changed"]),
        "downgrade": bool(removed),
        "notes": notes,
    }
    if db_heads is not None:
        out["database"] = {
            "migrations": sorted(db_heads),
            "matches_current": set(db_heads) == set(cur_heads),
            "matches_target": set(db_heads) == set(new_heads),
        }
    return out


def render(r: dict[str, Any]) -> str:
    lines = [
        f"Nu:     VaultX {r['current']['version']}, migratie {', '.join(r['current']['migrations'])}",
        f"Straks: VaultX {r['target']['version']}, migratie {', '.join(r['target']['migrations'])}",
    ]
    if "database" in r:
        lines.append(f"Database: migratie {', '.join(r['database']['migrations']) or '(geen)'}")
    for m in r["migrations"]["added"]:
        lines.append(f"  + migratie {m['id']}: {m['description']}")
    for m in r["migrations"]["removed"]:
        lines.append(f"  - migratie {m['id']}: {m['description']}")
    for key, sign in (("added", "+"), ("removed", "-"), ("changed", "~")):
        for line in r["requirements"][key]:
            lines.append(f"  {sign} pip {line}")
    lines += [f"* {n}" for n in r["notes"]]
    return "\n".join(lines)
