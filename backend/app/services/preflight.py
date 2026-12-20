"""Preflight vóór een update (backlog 85): wat verandert er als deze node naar een andere commit gaat?

ClusterForge (of Jonas met de hand) haalt de nieuwe commit op in een map en vraagt dan op een node
``python -m app.cli preflight <map> --json``. Het antwoord volgt ``docs/contract/preflight.schema.json``:

- welke migraties er bij komen (met hun omschrijving), of welke er wegvallen (terug naar oudere code:
  de database blijft nieuwer en schrijven wordt geweigerd tot de nieuwe code terug staat);
- welke regels in ``backend/requirements.txt`` bij komen, weg gaan of veranderen (pip install nodig);
- welke PR's er volgens ``CHANGELOG.md`` bij komen, met hun kolom *Bij de update* (backlog 133);
- de versie nu en straks, en de stand van de database;
- hoe lang een nieuwe migratie ongeveer duurt (backlog 216), als ze zegt welke tabel ze helemaal doorloopt.

Een migratie die elke rij van een tabel leest of herschrijft (een index, een UPDATE zonder WHERE),
zegt dat met ``preflight_scans``, een lijst van letterlijke dicts::

    preflight_scans = [
        {"table": "links", "column": "text_content", "per_second": 250,
         "what": "bouwt een index over de tekst van {n} links"},
    ]

``table`` (en optioneel ``column``: enkel rijen waar die niet leeg is) zijn namen, geen SQL; ``per_second``
is een voorzichtige schatting (gemeten op een snelle machine, gedeeld door drie); ``what`` is gewone tekst
waarin ``{n}`` het aantal rijen wordt. De preflight telt die rijen met de database van de node en zegt
bv. *bouwt een index over de tekst van 12.345 links: reken op ongeveer 50 seconden*. Zo weet je hoe lang
de eerste node na de update bezig is (de andere wachten op de lock).

Leest enkel bestanden en (optioneel) ``alembic_version`` en het aantal rijen; verandert niets.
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
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.i18n import _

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
            _(
                "{root} is not a VaultX checkout (backend/alembic and backend/requirements.txt are missing)",
                root=root,
            )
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


_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
MAX_SCANS = 10
EXACT_LIMIT = 1_000_000  # tot zoveel rijen (volgens de statistiek van PostgreSQL) echt tellen


def scans(value: Any) -> list[dict[str, Any]]:
    """``preflight_scans`` van een migratie, nagekeken: al wat geen geldige tabel en snelheid heeft,
    valt weg (een bundel komt van buiten; nooit SQL, enkel namen)."""
    out: list[dict[str, Any]] = []
    for item in value if isinstance(value, list | tuple) else []:
        if not isinstance(item, dict) or len(out) >= MAX_SCANS:
            continue
        table, column = item.get("table"), item.get("column")
        rate, what = item.get("per_second"), item.get("what")
        if not (isinstance(table, str) and _NAME.match(table)):
            continue
        if column is not None and not (isinstance(column, str) and _NAME.match(column)):
            continue
        if isinstance(rate, bool) or not isinstance(rate, int | float) or not rate > 0:
            continue
        scan: dict[str, Any] = {"table": table, "per_second": float(rate)}
        if column:
            scan["column"] = column
        if isinstance(what, str) and what.strip():
            scan["what"] = " ".join(what.split())[:120]
        out.append(scan)
    return out


def _revision(rev: str, doc: str, declared: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"id": rev, "description": doc}
    found = scans(declared)
    if found:
        out["scans"] = found
    return out


def static_migrations(root: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Zoals :func:`migrations`, maar zonder de migratiebestanden uit te voeren: enkel ``revision``,
    ``down_revision`` en de docstring worden gelezen (voor een geüploade bundel, backlog 94)."""
    revs: dict[str, dict[str, Any]] = {}
    for path in sorted((_backend(root) / "alembic" / "versions").glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise PreflightError(
                _("Migration {name} is not valid Python: {exc}", name=path.name, exc=exc)
            ) from exc
        found: dict[str, Any] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], node.value
            elif isinstance(node, ast.AnnAssign):
                target, value = node.target, node.value
            else:
                continue
            if isinstance(target, ast.Name) and target.id in ("revision", "down_revision", "preflight_scans"):
                found[target.id] = _literal(value)
        rev = found.get("revision")
        if not isinstance(rev, str):
            continue
        down = found.get("down_revision")
        downs = [down] if isinstance(down, str) else [d for d in down or () if isinstance(d, str)]
        doc = (ast.get_docstring(tree) or "").split("\n\n", 1)[0].strip()
        revs[rev] = {"id": rev, "description": doc, "down": downs, "scans": found.get("preflight_scans")}
    if not revs:
        raise PreflightError(_("No migrations found in backend/alembic/versions"))
    parents = {d for r in revs.values() for d in r["down"]}
    heads = sorted(set(revs) - parents)
    # Van oud naar nieuw: een revisie komt pas na al haar voorgangers.
    ordered: list[dict[str, str]] = []
    done: set[str] = set()
    todo = sorted(revs)
    while todo:
        ready = [r for r in todo if all(d in done or d not in revs for d in revs[r]["down"])]
        if not ready:
            raise PreflightError(_("Migrations form a cycle (down_revision)"))
        for r in ready:
            ordered.append(_revision(r, revs[r]["description"], revs[r]["scans"]))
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
        raise PreflightError(_("Bundle bigger than {value} MB", value=MAX_BUNDLE // (1024 * 1024)))
    try:
        tar = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")  # noqa: SIM115 - gesloten in de with hieronder
    except tarfile.TarError as exc:
        raise PreflightError(_("Not a tar or tar.gz: {exc}", exc=exc)) from exc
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
                raise PreflightError(_("Invalid path in the bundle: {name}", name=member.name))
            count += 1
            if count > 2000 or member.size > 5 * 1024 * 1024:
                raise PreflightError(_("Bundle contains too many or too big files"))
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
                _("Bundle must contain exactly one VaultX checkout (backend/requirements.txt)")
            )
        root = out.joinpath(*Path(prefixes.pop()).parts)
        if not (root / "backend" / "alembic" / "versions").is_dir():
            raise PreflightError(_("Bundle contains no backend/alembic/versions"))
        _backend(root)
        yield root


def migrations(root: Path) -> tuple[list[str], list[dict[str, str]]]:
    """(heads, alle revisies van oud naar nieuw met omschrijving) van de checkout in ``root``."""
    cfg = Config()
    cfg.set_main_option("script_location", str(_backend(root) / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    revs = [
        _revision(r.revision, (r.doc or "").strip(), getattr(r.module, "preflight_scans", None))
        for r in script.walk_revisions()
    ]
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
    heads, _unused = migrations(root)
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
            _(
                (
                    "{value} new migration(s): the first node that starts runs them under the lock; old "
                    "nodes keep working (database 'ahead')."
                ),
                value=len(added),
            )
        )
    if removed:
        notes.append(
            _(
                "Back to older code: the database stays at the newer migration. VaultX then reads, but "
                "refuses writes (schema guard) until the newer code is back. No downgrade without a "
                "backup."
            )
        )
    if req["added"] or req["removed"] or req["changed"]:
        notes.append(
            _("Different Python dependencies: pip install -r backend/requirements.txt is part of the update.")
        )
    if not notes:
        notes.append(_("No migrations and no new dependencies: only code."))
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
                _(
                    "{value} PR(s) ask for something on update ({prs}): see On update (changelog.added).",
                    value=len(todo),
                    prs=prs,
                )
            )
        if info:
            prs = ", ".join(f"#{r['pr']}" for r in info)
            notes.append(
                _(
                    "{value} PR(s) with explanation, but nothing to do ({prs}): see On update.",
                    value=len(info),
                    prs=prs,
                )
            )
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


# --- hoe lang duren de nieuwe migraties? (backlog 216) ----------------------------------------------

LONG_SECONDS = 10  # vanaf zo lang een aparte regel bij de notities


def scan_targets(report: dict[str, Any]) -> list[tuple[str, str | None]]:
    """De (tabel, kolom)-paren die de nieuwe migraties helemaal doorlopen, om te tellen."""
    out: list[tuple[str, str | None]] = []
    for m in report["migrations"]["added"]:
        for scan in m.get("scans", []):
            key = (scan["table"], scan.get("column"))
            if key not in out:
                out.append(key)
    return out


async def count_rows(
    db: AsyncSession, targets: list[tuple[str, str | None]]
) -> dict[tuple[str, str | None], tuple[int, bool]]:
    """Per (tabel, kolom): (aantal rijen, exact?). Een tabel die nog niet bestaat (een eerdere nieuwe
    migratie maakt ze) telt 0; een kolom die nog niet bestaat, telt niet mee (dan alle rijen). Boven
    EXACT_LIMIT rijen de schatting van PostgreSQL (pg_class.reltuples), zonder de tabel te lezen.
    Enkel namen die :data:`_NAME` volgen, tussen aanhalingstekens: nooit SQL uit een migratie."""
    out: dict[tuple[str, str | None], tuple[int, bool]] = {}
    for table, column in targets:
        if not _NAME.match(table) or (column is not None and not _NAME.match(column)):
            continue
        estimate = await db.scalar(
            text("SELECT reltuples::bigint FROM pg_class WHERE oid = to_regclass(CAST(:t AS text))"),
            {"t": table},
        )
        if estimate is None:  # bestaat (nog) niet
            out[(table, column)] = (0, True)
            continue
        if estimate > EXACT_LIMIT:
            out[(table, column)] = (int(estimate), False)
            continue
        has_column = column is not None and bool(
            await db.scalar(
                text(
                    "SELECT count(*) FROM pg_attribute WHERE attrelid = to_regclass(CAST(:t AS text)) "
                    "AND attname = :c AND attnum > 0 AND NOT attisdropped"
                ),
                {"t": table, "c": column},
            )
        )
        where = f' WHERE "{column}" IS NOT NULL' if has_column else ""
        rows = await db.scalar(text(f'SELECT count(*) FROM "{table}"{where}'))  # noqa: S608 - enkel _NAME
        out[(table, column)] = (int(rows or 0), True)
    return out


def duration(seconds: float) -> str:
    """Een ruwe duur in woorden: een schatting, geen belofte."""
    if seconds < 1:
        return _("less than a second")
    if seconds < LONG_SECONDS:
        return _("a few seconds")
    if seconds < 55:
        return _("about {value} seconds", value=max(10, round(seconds / 10) * 10))
    minutes = round(seconds / 60)
    if minutes < 60:
        return _("about 1 minute") if minutes <= 1 else _("about {minutes} minutes", minutes=minutes)
    return _("about {value} hours", value=f"{seconds / 3600:.1f}").replace(".", ",")


def _thousands(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def apply_counts(report: dict[str, Any], counts: dict[tuple[str, str | None], tuple[int, bool]]) -> None:
    """Vult bij elke scan ``rows``, ``exact`` en ``seconds`` in, en ``migration_seconds`` met een notitie
    als het samen minstens LONG_SECONDS duurt."""
    total = 0.0
    counted = False
    for m in report["migrations"]["added"]:
        for scan in m.get("scans", []):
            found = counts.get((scan["table"], scan.get("column")))
            if found is None:
                continue
            rows, exact = found
            scan["rows"], scan["exact"] = rows, exact
            scan["seconds"] = round(rows / scan["per_second"], 1)
            total += scan["seconds"]
            counted = True
    if not counted:
        return
    report["migration_seconds"] = round(total, 1)
    if total >= LONG_SECONDS:
        report["notes"].insert(
            1,
            _(
                (
                    "The new migrations go through large tables: count on {value} for the first node that "
                    "starts (the other nodes wait until it's done)."
                ),
                value=duration(total),
            ),
        )


def scan_text(scan: dict[str, Any]) -> str:
    """Eén regel onder de migratie: wat ze doorloopt en hoe lang dat ongeveer duurt."""
    what = scan.get("what") or _("goes through {n} rows of ") + scan["table"]
    if scan.get("rows") is None:
        return what.replace("{n}", _("all")) + _(" (not counted: no database)")
    n = _thousands(scan["rows"]) if scan.get("exact", True) else "ongeveer " + _thousands(scan["rows"])
    return _("{value}: count on {value2}", value=what.replace("{n}", n), value2=duration(scan["seconds"]))


def render(r: dict[str, Any]) -> str:
    lines = [
        _(
            "Now:    VaultX {version}, migration {value}",
            version=r["current"]["version"],
            value=", ".join(r["current"]["migrations"]),
        ),
        _(
            "Later:  VaultX {version}, migration {value}",
            version=r["target"]["version"],
            value=", ".join(r["target"]["migrations"]),
        ),
    ]
    if "database" in r:
        lines.append(
            _("Database: migration {value}", value=", ".join(r["database"]["migrations"]) or _("(none)"))
        )
    for m in r["migrations"]["added"]:
        lines.append(_("  + migration {id}: {description}", id=m["id"], description=m["description"]))
        lines += [f"      {scan_text(scan)}" for scan in m.get("scans", [])]
    for m in r["migrations"]["removed"]:
        lines.append(_("  - migration {id}: {description}", id=m["id"], description=m["description"]))
    for key, sign in (("added", "+"), ("removed", "-"), ("changed", "~")):
        for line in r["requirements"][key]:
            lines.append(f"  {sign} pip {line}")
    lines += [f"* {n}" for n in r["notes"]]
    added = (r.get("changelog") or {}).get("added") or []
    if added:
        lines.append(_("On update (CHANGELOG.md, {value} new PR(s)):", value=len(added)))

        def kind(x: dict[str, Any]) -> str:
            # Een antwoord van een oudere VaultX (via de API) heeft nog geen kind.
            return x.get("kind") or ("doen" if x["action"] else "niets")

        for heading, wanted in ((_("To do:"), "doen"), (_("Good to know (nothing to do):"), "weten")):
            rows = [x for x in added if kind(x) == wanted]
            if rows:
                lines.append(f"  {heading}")
            for row in rows:
                mig = (
                    _(", migration {migration}", migration=row["migration"])
                    if row["migration"] not in ("", "geen")
                    else ""
                )
                lines.append(f"  #{row['pr']} {row['title']}{mig}")
                lines.append(f"      -> {_plain(row['on_update'])}")
        rest = [f"#{x['pr']}" for x in added if kind(x) == "niets"]
        if rest:
            lines.append(_("  Nothing to do for {value}.", value=", ".join(rest)))
    return "\n".join(lines)
