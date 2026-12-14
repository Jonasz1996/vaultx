"""Backlog 85: preflight vóór een update (nieuwe migraties en Python-afhankelijkheden)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from app import cli
from app.services import preflight as pf
from tests.test_contract import CONTRACT, _valid, _validator

PREFLIGHT = _validator("preflight.schema.json")
REPO = Path(__file__).resolve().parents[2]


# Drie nieuwe PR's bovenaan de eerste tabel van CHANGELOG.md: één vraagt iets bij de update, één geeft
# enkel uitleg (backlog 149) en één niets.
NEW_ROWS = (
    "| #9999 | **Testfunctie voor preflight** ([docs](docs/x.md)), met een \\| in de tekst | 9999 "
    "| `VAULTX_TEST=1` zetten in *ClusterForge* |\n"
    "| #9997 | **Nieuwe melding** | geen | niets (standaard aan) |\n"
    "| #9998 | Kleine fix: niets bijzonders | geen | niets |\n"
)


def _changelog_with_new_rows() -> str:
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    sep = "|----|-----|----------|---------------|\n"
    assert sep in text
    return text.replace(sep, sep + NEW_ROWS, 1)


# Backlog 216: een migratie die tabellen helemaal doorloopt; enkel geldige namen tellen.
SCAN_MIGRATION = """\"\"\"Testmigratie die tabellen doorloopt\"\"\"

revision = "9999"
down_revision = "{head}"
branch_labels = None
depends_on = None

preflight_scans = [
    {{"table": "links", "column": "text_content", "per_second": 0.1, "what": "leest {{n}} links"}},
    {{"table": "nog_niet", "per_second": 1000}},
    {{"table": "links; DROP TABLE links", "per_second": 1}},
    {{"table": "links", "column": "x OR 1=1", "per_second": 1}},
]


def upgrade():
    pass


def downgrade():
    pass
"""


def _checkout(
    tmp: Path,
    *,
    migration: bool = False,
    extra_req: str | None = None,
    changelog: str | None = None,
    scans: bool = False,
) -> Path:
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
    if changelog is not None:
        (root / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    if scans:
        heads, _ = pf.migrations(REPO)
        (backend / "alembic" / "versions" / "20990101_9999_test.py").write_text(
            SCAN_MIGRATION.format(head=heads[0])
        )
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
    assert "enkel code" in r["notes"][0] and len(r["notes"]) == 1
    assert r["changelog"] == {"added": []}


def test_changelog_rows_follow_each_table_header():
    """Backlog 133: elke PR-rij van CHANGELOG.md, ook uit oudere tabellen met andere kolommen."""
    rows = pf.changelog(REPO)
    assert rows is not None and len(rows) > 150
    prs = [r["pr"] for r in rows]
    assert len(prs) == len(set(prs)) and prs[0] == max(prs), "nieuwste eerst, elke PR één keer"
    by_pr = {r["pr"]: r for r in rows}
    assert (
        by_pr[244]["migration"] == "0056" and by_pr[244]["title"] == "SSO-plugins: gewijzigd op het toestel"
    )
    assert by_pr[246]["on_update"] == "niets" and not pf.needs_action(by_pr[246]["on_update"])
    assert pf.needs_action(by_pr[244]["on_update"]), "niets. Maar … zegt meer dan niets"
    # Backlog 149: uitleg achter "niets" is goed om te weten, geen opdracht.
    assert pf.update_kind(by_pr[244]["on_update"]) == "weten"
    assert pf.update_kind(by_pr[246]["on_update"]) == "niets"
    assert pf.update_kind("`VAULTX_TEST=1` zetten in *ClusterForge*") == "doen"
    assert pf.update_kind("Geen; daarna het token in VaultX zetten") == "weten"
    assert pf.update_kind("Geenszins overslaan: eerst X") == "doen"
    # Tabel "Op main": PR | Datum | Wat | Migratie (geen kolom Bij de update).
    assert (
        by_pr[48]["title"] == "Invuller M4"
        and by_pr[48]["migration"] == "0018"
        and by_pr[48]["on_update"] == ""
    )
    assert pf.changelog(REPO / "backend") is None


def test_changelog_in_preflight(tmp_path):
    """Backlog 133: de nieuwe PR's met hun kolom Bij de update, zodat stap 2 van het runbook vanzelf gaat."""
    target = _checkout(tmp_path, changelog=_changelog_with_new_rows())
    r = pf.compare(target)
    _valid(PREFLIGHT, r)
    assert r["changelog"]["added"] == [
        {
            "pr": 9999,
            "title": "Testfunctie voor preflight",
            "migration": "9999",
            "on_update": "`VAULTX_TEST=1` zetten in *ClusterForge*",
            "action": True,
            "kind": "doen",
        },
        {
            "pr": 9997,
            "title": "Nieuwe melding",
            "migration": "geen",
            "on_update": "niets (standaard aan)",
            "action": True,
            "kind": "weten",
        },
        {
            "pr": 9998,
            "title": "Kleine fix",
            "migration": "geen",
            "on_update": "niets",
            "action": False,
            "kind": "niets",
        },
    ]
    assert r["notes"][0].startswith("Geen migraties")
    assert r["notes"][1].startswith("1 PR('s) vragen iets bij de update (#9999)")
    assert r["notes"][2].startswith("1 PR('s) met uitleg, maar niets te doen (#9997)")
    text = pf.render(r)
    assert "Bij de update (CHANGELOG.md, 3 nieuwe PR('s)):" in text
    assert (
        "  Te doen:\n  #9999 Testfunctie voor preflight, migratie 9999\n"
        "      -> VAULTX_TEST=1 zetten in ClusterForge\n"
        "  Goed om te weten (niets te doen):\n  #9997 Nieuwe melding\n      -> niets (standaard aan)\n"
        "  Niets te doen voor #9998."
    ) in text

    # Een antwoord van een oudere VaultX (zonder kind) toont het zoals vroeger: alles met uitleg apart.
    for row in r["changelog"]["added"]:
        del row["kind"]
    old = pf.render(r)
    assert "  Te doen:\n  #9999" in old and "#9997 Nieuwe melding" in old and "Goed om te weten" not in old

    # Zonder CHANGELOG.md in de nieuwe checkout (of de huidige): geen changelog, geen gok.
    (target / "CHANGELOG.md").unlink()
    assert "changelog" not in pf.compare(target)
    assert "changelog" not in pf.compare(REPO, current=target)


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


def _tarball(root: Path, prefix: str = "vaultx-nieuw/") -> bytes:
    import io
    import tarfile

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(root.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                tar.add(path, arcname=prefix + path.relative_to(root).as_posix())
    return buf.getvalue()


def test_static_migrations_match_alembic(tmp_path):
    """Backlog 94: een geüploade bundel wordt niet uitgevoerd, maar geeft hetzelfde resultaat."""
    assert pf.static_migrations(REPO) == pf.migrations(REPO)
    target = _checkout(tmp_path, migration=True)
    assert pf.compare(target, static=True) == pf.compare(target)


def test_unpack_bundle_is_safe(tmp_path):
    import io
    import tarfile

    target = _checkout(tmp_path, migration=True, extra_req="pyyaml>=6")
    for prefix in ("vaultx-abc123/", "", "./"):
        with pf.unpack_bundle(_tarball(target, prefix)) as root:
            r = pf.compare(root, static=True)
            assert [m["id"] for m in r["migrations"]["added"]] == ["9999"] and r["pip_install"]
            kept = root
        assert not kept.exists()  # tijdelijke map gewist

    def evil(name: str) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(name)
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
        return buf.getvalue()

    for bad in (evil("../backend/requirements.txt"), evil("a/../../backend/requirements.txt"), b"geen tar"):
        with pytest.raises(pf.PreflightError), pf.unpack_bundle(bad):
            pass
    with pytest.raises(pf.PreflightError), pf.unpack_bundle(evil("README.md")):
        pass


async def test_preflight_api(tmp_path, admin, make_client):
    target = _checkout(tmp_path, migration=True, extra_req="pyyaml>=6", changelog=_changelog_with_new_rows())
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "ClusterForge"})).json()["token"]
    bot = await make_client()
    auth = {"Authorization": f"Bearer {token}", "Content-Type": "application/gzip"}
    r = await bot.post("/api/v1/health/preflight", content=_tarball(target), headers=auth)
    assert r.status_code == 200, r.text
    out = r.json()
    _valid(PREFLIGHT, out)
    assert [m["id"] for m in out["migrations"]["added"]] == ["9999"] and out["pip_install"]
    assert out["database"]["matches_current"] and r.headers["cache-control"] == "no-store, no-transform"
    # CHANGELOG.md in de bundel, met kind per rij (backlog 149)
    assert [(c["pr"], c["kind"]) for c in out["changelog"]["added"]] == [
        (9999, "doen"),
        (9997, "weten"),
        (9998, "niets"),
    ]

    assert (await bot.post("/api/v1/health/preflight", content=b"x", headers=auth)).status_code == 422
    assert (await bot.post("/api/v1/health/preflight", content=b"", headers=auth)).status_code == 422
    assert (await (await make_client()).post("/api/v1/health/preflight", content=b"x")).status_code == 401
    user = await make_client()
    await user.login("bob")
    bob_key = (await user.post_json("/api/v1/me/api-keys", {"name": "x"})).json()["token"]
    r = await bot.post(
        "/api/v1/health/preflight",
        content=_tarball(target),
        headers={**auth, "Authorization": f"Bearer {bob_key}"},
    )
    assert r.status_code == 403


def test_runbook_explains_every_decision():
    """Backlog 114: het runbook zegt bij elk beslissend veld van de preflight wat je doet."""
    runbook = (REPO / "docs" / "clusterforge.md").read_text(encoding="utf-8")
    update = runbook.split("## Updaten", 1)[1].split("\n## ", 1)[0]
    first = update.split("\n2. ", 1)[0]
    assert "Preflight" in first, "Preflight hoort de eerste stap van Updaten te zijn"
    rows = [line for line in first.splitlines() if line.strip().startswith("| `")]
    fields = {m for line in rows for m in re.findall(r"`([a-z_.]+)", line.split("|")[1])}
    schema = json.loads((CONTRACT / "preflight.schema.json").read_text(encoding="utf-8"))
    for field in (
        "pip_install",
        "downgrade",
        "migrations.added",
        "database.matches_current",
        "changelog.added",
    ):
        top = field.split(".")[0]
        assert top in schema["properties"], field
        assert field in fields, f"{field} ontbreekt in de tabel van stap 1 in docs/clusterforge.md"


# --- backlog 216: hoe lang duren de nieuwe migraties? --------------------------------------------------


def test_scans_are_names_not_sql():
    ok = {"table": "links", "column": "text_content", "per_second": 250, "what": " leest\n  {n} links"}
    assert pf.scans([ok]) == [
        {"table": "links", "per_second": 250.0, "column": "text_content", "what": "leest {n} links"}
    ]
    bad = [
        {"table": "links; DROP TABLE links", "per_second": 1},
        {"table": "links", "column": "x OR 1=1", "per_second": 1},
        {"table": "Links", "per_second": 1},
        {"table": "links", "per_second": True},
        {"table": "links", "per_second": 0},
        {"table": "links"},
        "links",
        None,
    ]
    assert pf.scans(bad) == [] and pf.scans("links") == [] and pf.scans(None) == []
    assert len(pf.scans([{"table": "t", "per_second": 1}] * 20)) == pf.MAX_SCANS
    # 0068 (de index over de tekst van links) zegt het zelf, voor ClusterForge en de API hetzelfde.
    [mig] = [m for m in pf.migrations(REPO)[1] if m["id"] == "0068"]
    assert mig["scans"][0]["table"] == "links" and mig["scans"][0]["column"] == "text_content"


def test_duration_words():
    assert [pf.duration(s) for s in (0.2, 4, 26, 54, 90, 600, 7200)] == [
        "minder dan een seconde",
        "enkele seconden",
        "ongeveer 30 seconden",
        "ongeveer 50 seconden",
        "ongeveer 2 minuten",
        "ongeveer 10 minuten",
        "ongeveer 2,0 uur",
    ]


async def test_long_migration_is_announced(tmp_path, admin, make_client, monkeypatch, capsys):
    from sqlalchemy import text

    from app.core.db import get_sessionmaker

    for i in range(3):
        r = await admin.post_json("/api/v1/links", {"url": f"https://example.com/{i}"})
        assert r.status_code == 201, r.text
    async with get_sessionmaker()() as db:
        await db.execute(text("UPDATE links SET text_content = 'tekst' WHERE url <> 'https://example.com/0'"))
        await db.commit()

    target = _checkout(tmp_path, scans=True)
    r = pf.compare(target)
    [mig] = r["migrations"]["added"]
    assert [s["table"] for s in mig["scans"]] == ["links", "nog_niet"]  # de rest is geen naam
    assert "      leest alle links (niet geteld: geen database)" in pf.render(r)

    async with get_sessionmaker()() as db:
        counts = await pf.count_rows(db, pf.scan_targets(r))
    assert counts == {("links", "text_content"): (2, True), ("nog_niet", None): (0, True)}
    pf.apply_counts(r, counts)
    _valid(PREFLIGHT, r)
    assert [(s["rows"], s["seconds"]) for s in mig["scans"]] == [(2, 20.0), (0, 0.0)]
    assert r["migration_seconds"] == 20.0
    out = pf.render(r)
    assert "      leest 2 links: reken op ongeveer 20 seconden" in out
    assert "      doorloopt 0 rijen van nog_niet: reken op minder dan een seconde" in out
    assert any("reken op ongeveer 20 seconden voor de eerste node" in n for n in r["notes"])

    # Een grote tabel: de schatting van PostgreSQL, zonder ze te lezen.
    monkeypatch.setattr(pf, "EXACT_LIMIT", 0)
    async with get_sessionmaker()() as db:
        await db.execute(text("ANALYZE links"))
        assert (await pf.count_rows(db, [("links", "text_content")]))[("links", "text_content")] == (3, False)

    # Zo ook in de CLI en via de API (een bundel, niet uitgevoerd).
    monkeypatch.setattr(pf, "EXACT_LIMIT", 1_000_000)
    assert await cli.preflight(str(target), True) == 0
    cli_out = json.loads(capsys.readouterr().out)
    _valid(PREFLIGHT, cli_out)
    assert cli_out["migrations"]["added"][0]["scans"][0]["rows"] == 2 and cli_out["migration_seconds"] == 20.0
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "ClusterForge"})).json()["token"]
    bot = await make_client()
    auth = {"Authorization": f"Bearer {token}", "Content-Type": "application/gzip"}
    api = await bot.post("/api/v1/health/preflight", content=_tarball(target), headers=auth)
    assert api.status_code == 200, api.text
    _valid(PREFLIGHT, api.json())
    assert api.json()["migrations"]["added"][0]["scans"][0]["rows"] == 2
