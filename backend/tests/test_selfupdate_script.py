"""deploy/debian/selfupdate.sh (zelfupdate-helper) met nagemaakte systemctl, curl, pg_dump, alembic, npm.

Echte git en bash: een origin met twee releases (v0.1.0 en v0.2.0), een installatie op v0.1.0. De
nagemaakte ``systemctl start`` "migreert" (de database krijgt de revisie uit ``backend/rev`` van de
code) en zet de healthcheck op de commit die draait, tenzij die commit kapot moet zijn.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "debian" / "selfupdate.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None or shutil.which("flock") is None,
    reason="bash, git en flock nodig",
)

STUBS = {
    "id": 'if [ "${1:-}" = "-u" ]; then echo 0; else /usr/bin/id "$@"; fi\n',
    "runuser": 'while [ "$1" != "--" ]; do shift; done; shift; exec "$@"\n',
    "pg_dump": 'echo "dump van $FAKE/db_rev"\n',
    "dropdb": 'echo dropdb >>"$FAKE/calls"\n',
    "createdb": 'echo createdb >>"$FAKE/calls"\n',
    "pg_restore": 'echo pg_restore >>"$FAKE/calls"; echo 0001 >"$FAKE/db_rev"\n',
    "nginx": "exit 0\n",
    "curl": '[ -f "$FAKE/health" ] && cat "$FAKE/health" || exit 22\n',
    "systemctl": """case "$1" in
  restart|start)
    cp "$APP/backend/rev" "$FAKE/db_rev"
    sha=$(git -C "$APP" rev-parse HEAD)
    if [ "$sha" != "${FAKE_BROKEN:-}" ]; then
      printf '{"status":"ok","commit":"%s"}' "$sha" >"$FAKE/health"
    fi ;;
  stop) rm -f "$FAKE/health" ;;
esac
echo "systemctl $*" >>"$FAKE/calls"
""",
    "npm": """if [ "$1" = "run" ]; then mkdir -p dist.new && git rev-parse HEAD >dist.new/index.html; fi
""",
}

ALEMBIC = """#!/usr/bin/env bash
case "$1" in
  current) echo "$(cat "$FAKE/db_rev") (head)" ;;
  downgrade)
    if [ -n "${FAKE_DOWNGRADE_FAIL:-}" ]; then echo "downgrade kapot" >&2; exit 1; fi
    echo "$2" >"$FAKE/db_rev"; echo "downgrade $2" >>"$FAKE/calls" ;;
esac
"""


def _exe(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body if body.startswith("#!") else "#!/usr/bin/env bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    return subprocess.run(
        ["git", "-c", "init.defaultBranch=main", *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit(work: Path, rev: str, reqs: str, tag: str) -> str:
    (work / "backend").mkdir(exist_ok=True)
    (work / "backend" / "rev").write_text(f"{rev}\n")
    (work / "backend" / "requirements.txt").write_text(reqs)
    (work / "frontend").mkdir(exist_ok=True)
    (work / "frontend" / "package.json").write_text("{}\n")
    (work / "deploy" / "debian").mkdir(parents=True, exist_ok=True)
    (work / "deploy" / "debian" / "vaultx.service").write_text(f"[Service]\n# {rev}\n")
    (work / "deploy" / "debian" / "nginx-vaultx.conf").write_text(f"# {rev}\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", tag)
    _git(work, "tag", tag)
    return _git(work, "rev-parse", "HEAD")


@pytest.fixture
def setup(tmp_path: Path):
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q")
    v1 = _commit(work, "0001", "fastapi==1\n", "v0.1.0")
    v2 = _commit(work, "0002", "fastapi==2\n", "v0.2.0")
    origin = tmp_path / "origin.git"
    _git(tmp_path, "clone", "-q", "--bare", str(work), str(origin))
    app = tmp_path / "app"
    _git(tmp_path, "clone", "-q", str(origin), str(app))
    _git(app, "checkout", "-q", "-B", "main", v1)
    (app / "frontend" / "dist").mkdir()
    (app / "frontend" / "dist" / "index.html").write_text(v1)
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "db_rev").write_text("0001\n")
    (fake / "health").write_text(json.dumps({"commit": v1}))
    bin_ = tmp_path / "bin"
    for name, body in STUBS.items():
        _exe(bin_ / name, body)
    venv = app / "venv" / "bin"
    venv.mkdir(parents=True)
    os.symlink(sys.executable, venv / "python")
    _exe(venv / "pip", 'echo "pip $*" >>"$FAKE/calls"\n')
    _exe(venv / "alembic", ALEMBIC)
    env_file = tmp_path / "vaultx.env"
    env_file.write_text("VAULTX_DATABASE_URL=postgresql://x\n")
    unit = tmp_path / "vaultx.service"
    unit.write_text("[Service]\n# 0001\n")
    site = tmp_path / "nginx-site"
    site.write_text("# 0001\n")
    env = {
        **os.environ,
        "PATH": f"{bin_}:{os.environ['PATH']}",
        "FAKE": str(fake),
        "APP": str(app),
        "VAULTX_APP_DIR": str(app),
        "VAULTX_ENV_FILE": str(env_file),
        "VAULTX_BACKUP_DIR": str(tmp_path / "backups"),
        "VAULTX_NGINX_SITE": str(site),
        "VAULTX_UNIT": str(unit),
        "VAULTX_SELFUPDATE_REQUEST_DIR": str(tmp_path / "req"),
        "VAULTX_SELFUPDATE_STATE_DIR": str(tmp_path / "state"),
        "VAULTX_HEALTH_TRIES": "2",
    }
    return {"app": app, "fake": fake, "env": env, "v1": v1, "v2": v2, "tmp": tmp_path, "unit": unit}


def run(s, *args: str, **extra: str) -> tuple[subprocess.CompletedProcess, dict]:
    proc = subprocess.run(
        ["bash", str(SCRIPT), *args], env={**s["env"], **extra}, capture_output=True, text=True, timeout=120
    )
    status_file = s["tmp"] / "state" / "status.json"
    status = json.loads(status_file.read_text()) if status_file.exists() else {}
    return proc, status


def head(s) -> str:
    return _git(s["app"], "rev-parse", "HEAD")


def test_update_to_a_newer_release(setup):
    proc, st = run(setup, "v0.2.0")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert st["state"] == "gelukt" and st["to"] == "v0.2.0"
    assert head(setup) == setup["v2"]
    assert (setup["fake"] / "db_rev").read_text().strip() == "0002"
    assert (setup["app"] / "frontend" / "dist" / "index.html").read_text().strip() == setup["v2"]
    assert not (setup["app"] / "frontend" / "dist.prev").exists()
    assert Path(st["backup"]).exists()
    calls = (setup["fake"] / "calls").read_text()
    assert "pip install --quiet -r backend/requirements.txt" in calls  # requirements veranderden
    assert "# 0002" in setup["unit"].read_text()


def test_unhealthy_update_rolls_back_migrations_code_and_ui(setup):
    proc, st = run(setup, "v0.2.0", FAKE_BROKEN=setup["v2"])
    assert proc.returncode == 1
    assert st["state"] == "teruggezet", proc.stdout + proc.stderr
    assert head(setup) == setup["v1"]
    assert _git(setup["app"], "symbolic-ref", "--short", "HEAD") == "main"
    assert (setup["fake"] / "db_rev").read_text().strip() == "0001"
    assert "downgrade 0001" in (setup["fake"] / "calls").read_text()
    assert (setup["app"] / "frontend" / "dist" / "index.html").read_text().strip() == setup["v1"]
    assert "# 0001" in setup["unit"].read_text()
    assert json.loads((setup["fake"] / "health").read_text())["commit"] == setup["v1"]


def test_failed_downgrade_restores_the_dump(setup):
    proc, st = run(setup, "v0.2.0", FAKE_BROKEN=setup["v2"], FAKE_DOWNGRADE_FAIL="1")
    assert st["state"] == "teruggezet", proc.stdout + proc.stderr
    calls = (setup["fake"] / "calls").read_text()
    assert "dropdb" in calls and "pg_restore" in calls
    assert head(setup) == setup["v1"]


def test_refuses_downgrades_branches_and_unknown_tags(setup):
    for tag, why in [("main", "Geen geldige release-tag"), ("v9.9.9", "bestaat niet")]:
        proc, st = run(setup, tag)
        assert proc.returncode == 1
        assert st["state"] == "mislukt" and why in st["message"], st
        assert head(setup) == setup["v1"]
    assert run(setup, "v0.2.0")[1]["state"] == "gelukt"
    proc, st = run(setup, "v0.1.0")
    assert st["state"] == "mislukt" and "niet nieuwer" in st["message"]
    assert head(setup) == setup["v2"]


def test_reads_and_removes_the_request_of_vaultx(setup):
    req = setup["tmp"] / "req"
    req.mkdir()
    (req / "request").write_text("v0.2.0\n")
    proc, st = run(setup)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (req / "request").exists()
    assert st["state"] == "gelukt" and head(setup) == setup["v2"]


def test_symlinked_request_is_ignored(setup):
    req = setup["tmp"] / "req"
    req.mkdir()
    target = setup["tmp"] / "elders"
    target.write_text("v0.2.0\n")
    os.symlink(target, req / "request")
    proc, _ = run(setup)
    assert proc.returncode == 0
    assert not (req / "request").exists() and target.exists()
    assert head(setup) == setup["v1"]
