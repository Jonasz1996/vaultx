"""Preflight vóór een update (backlog 85): wat verandert er als deze node naar een andere commit gaat?

ClusterForge (of Jonas met de hand) haalt de nieuwe commit op in een map en vraagt dan op een node
``python -m app.cli preflight <map> --json``. Het antwoord volgt ``docs/contract/preflight.schema.json``:

- welke migraties er bij komen (met hun omschrijving), of welke er wegvallen (terug naar oudere code:
  de database blijft nieuwer en schrijven wordt geweigerd tot de nieuwe code terug staat);
- welke regels in ``backend/requirements.txt`` bij komen, weg gaan of veranderen (pip install nodig);
- welke PR's er volgens ``CHANGELOG.md`` bij komen, met hun kolom *Bij de update* (backlog 133);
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
_CELL = re.compile(r"(?<!\\)\|")
_PR = re.compile(r"#(\d+)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
# "Bij de update" zonder iets te doen.
_NOTHING = {"", "niets", "geen", "-", "—", "n.v.t"}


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
_WANTED_LOG = re.compile(r"^(?:.*/)?CHANGELOG\.md$")  # naast backend/ (backlog 133), optioneel


@contextmanager
def unpack_bundle(data: bytes) -> Iterator[Path]:
    """Een tar(.gz) van een commit (``git archive``, met of zonder map ervoor) veilig uitpakken in
    een tijdelijke map: enkel requirements.txt, app/__init__.py, de migraties en CHANGELOG.md, gewone
    bestanden, geen absolute paden of ``..``. Wordt na afloop gewist."""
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
            if not (m or _WANTED_LOG.match(name)) or not member.isfile():
                continue
            parts = Path(name).parts
            if name.startswith("/") or ".." in parts:
                raise PreflightError(f"Ongeldig pad in de bundel: {member.name}")
            count += 1
            if count > 2000 or member.size > 5 * 1024 * 1024:
                raise PreflightError("Bundel bevat te veel of te grote bestanden")
            if m and m.group(2) == "requirements.txt":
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


def _plain(text: str) -> str:
    """Markdown van een tabelcel als gewone tekst (links, vet, cursief, code)."""
    text = _LINK.sub(r"\1", text)
    return re.sub(r"\s+", " ", text.replace("**", "").replace("`", "").replace("*", "")).strip()


def _title(what: str, limit: int = 140) -> str:
    """De kern van de kolom *Wat*: het eerste vette stuk, anders tot de eerste ':' of '('."""
    m = _BOLD.search(what)
    title = _plain(m.group(1) if m else re.split(r": | \(|\. ", what, maxsplit=1)[0])
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


def changelog(root: Path) -> list[dict[str, Any]] | None:
    """De PR-rijen van ``CHANGELOG.md`` (backlog 133), zie :func:`parse_changelog`. None zonder
    ``CHANGELOG.md`` (een kleine bundel voor de API)."""
    path = root / "CHANGELOG.md"
    if not path.is_file():
        return None
    return parse_changelog(path.read_text(encoding="utf-8"))


def parse_changelog(text: str) -> list[dict[str, Any]]:
    """De PR-rijen van een ``CHANGELOG.md``, zoals ze in het bestand staan (nieuwste eerst): ``pr``,
    ``title`` (kern van *Wat*), ``migration`` en ``on_update`` (*Bij de update*, markdown). Per tabel
    volgens de kop, want oudere tabellen hebben andere kolommen. Ook voor de CHANGELOG.md van GitHub
    (backlog 184): enkel tekst, er wordt niets uitgevoerd."""
    rows: list[dict[str, Any]] = []
    seen: set[int] = set()
    header: list[str] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            header = None
            continue
        cells = [c.strip().replace("\\|", "|") for c in _CELL.split(line.strip().strip("|"))]
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue  # scheidingsregel onder de kop

        def col(name: str, cells: list[str] = cells, header: list[str] = header) -> str:
            i = header.index(name) if name in header else -1
            return cells[i] if 0 <= i < len(cells) else ""

        m = _PR.fullmatch(col("pr"))
        if not m or int(m.group(1)) in seen:
            continue
        seen.add(int(m.group(1)))
        rows.append(
            {
                "pr": int(m.group(1)),
                "title": _title(col("wat")),
                "migration": _plain(col("migratie")),
                "on_update": col("bij de update"),
            }
        )
    return rows


def update_kind(on_update: str) -> str:
    """Wat de kolom *Bij de update* vraagt (backlog 149): ``niets`` (leeg, of enkel "niets" of
    "geen"), ``weten`` (begint met "niets" of "geen" en zegt er iets bij, bv. "niets (standaard
    aan)" of "niets. De nodes melden zich vanzelf …") of ``doen`` (al de rest: er moet iets gebeuren)."""
    plain = _plain(on_update).lower()
    if plain.rstrip(".") in _NOTHING:
        return "niets"
    if re.match(r"(niets|geen)\b", plain):
        return "weten"
    return "doen"


def needs_action(on_update: str) -> bool:
    """Zegt de kolom meer dan "niets"? Dat is ``action`` in het antwoord (ook uitleg telt, zoals
    sinds #248); of er echt iets te doen is, zegt :func:`update_kind`."""
    return update_kind(on_update) != "niets"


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
    # Backlog 133: de rijen van CHANGELOG.md die er in de nieuwe commit bij komen (enkel als beide
    # checkouts het bestand hebben; anders zou elke rij "nieuw" lijken).
    cur_log, new_log = changelog(current), changelog(target)
    log: dict[str, Any] | None = None
    if cur_log is not None and new_log is not None:
        known = {r["pr"] for r in cur_log}
        added_rows = [
            {**r, "action": needs_action(r["on_update"]), "kind": update_kind(r["on_update"])}
            for r in new_log
            if r["pr"] not in known
        ]
        log = {"added": added_rows}
        todo = [r for r in added_rows if r["kind"] == "doen"]
        info = [r for r in added_rows if r["kind"] == "weten"]
        if todo:
            prs = ", ".join(f"#{r['pr']}" for r in todo)
            notes.append(
                f"{len(todo)} PR('s) vragen iets bij de update ({prs}): zie Bij de update (changelog.added)."
            )
        if info:
            prs = ", ".join(f"#{r['pr']}" for r in info)
            notes.append(f"{len(info)} PR('s) met uitleg, maar niets te doen ({prs}): zie Bij de update.")
    out: dict[str, Any] = {
        "current": {"version": version(current), "migrations": cur_heads},
        "target": {"version": version(target), "migrations": new_heads},
        "migrations": {"added": added, "removed": removed},
        "requirements": req,
        "pip_install": bool(req["added"] or req["removed"] or req["changed"]),
        "downgrade": bool(removed),
        "notes": notes,
    }
    if log is not None:
        out["changelog"] = log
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
    added = (r.get("changelog") or {}).get("added") or []
    if added:
        lines.append(f"Bij de update (CHANGELOG.md, {len(added)} nieuwe PR('s)):")

        def kind(x: dict[str, Any]) -> str:
            # Een antwoord van een oudere VaultX (via de API) heeft nog geen kind.
            return x.get("kind") or ("doen" if x["action"] else "niets")

        for heading, wanted in (("Te doen:", "doen"), ("Goed om te weten (niets te doen):", "weten")):
            rows = [x for x in added if kind(x) == wanted]
            if rows:
                lines.append(f"  {heading}")
            for row in rows:
                mig = f", migratie {row['migration']}" if row["migration"] not in ("", "geen") else ""
                lines.append(f"  #{row['pr']} {row['title']}{mig}")
                lines.append(f"      -> {_plain(row['on_update'])}")
        rest = [f"#{x['pr']}" for x in added if kind(x) == "niets"]
        if rest:
            lines.append(f"  Niets te doen voor {', '.join(rest)}.")
    return "\n".join(lines)
