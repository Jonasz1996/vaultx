"""Preflight en media-verify tegen een echte checkout van de vorige release (backlog 103).

Zoals een update via ClusterForge: de nodes draaien de VORIGE commit (git worktree), de nieuwe
commit is deze checkout.

1. Preflight met de oude code naar deze checkout (`preflight <nieuw> --json`): volgt het contract
   en noemt precies de migraties die deze commit toevoegt. Andersom (terug naar oud) een
   downgrade-waarschuwing als er migraties bijkomen. Dezelfde uitkomst als de API-variant
   (statisch gelezen, zonder de migraties uit te voeren).
2. media-push met de OUDE code op een database van de oude versie, dan `alembic upgrade head`
   met de nieuwe code en `media-verify --json` met de nieuwe code: de snapshot van vóór de update
   moet te openen zijn (ok, of "let op" bij een ander schema), nooit een fout.

    VAULTX_DATABASE_URL=postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e \\
      python e2e/release_cli_e2e.py [vorige-commit]

Zonder argument: PREFLIGHT_BASE, anders de eerste ouder van HEAD als HEAD al op origin/main staat,
anders de merge-base met origin/main. CI haalt daarvoor de volledige geschiedenis op.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "e2e"))
sys.path.insert(0, str(ROOT / "backend"))

from media_restore_e2e import MEDIA_TOKEN, PASSPHRASE, FakeMedia  # noqa: E402

DB = os.environ.get("VAULTX_DATABASE_URL", "postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx_e2e")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def base_commit() -> str:
    if len(sys.argv) > 1:
        return git("rev-parse", sys.argv[1])
    if os.environ.get("PREFLIGHT_BASE"):
        return git("rev-parse", os.environ["PREFLIGHT_BASE"])
    head = git("rev-parse", "HEAD")
    try:
        main = git("rev-parse", "origin/main")
    except subprocess.CalledProcessError:
        return git("rev-parse", "HEAD~1")
    merge_base = git("merge-base", "HEAD", main)
    return git("rev-parse", "HEAD~1") if merge_base == head else merge_base


def run(cwd: Path, *args: str, env: dict[str, str], ok=(0,)) -> subprocess.CompletedProcess[str]:
    r = subprocess.run([sys.executable, *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
    if r.returncode not in ok:
        raise SystemExit(f"{' '.join(args)} in {cwd} gaf {r.returncode}:\n{r.stdout}\n{r.stderr}")
    return r


def step(msg: str) -> None:
    print(f"== {msg}", flush=True)


def main() -> None:
    from jsonschema import Draft202012Validator

    from app.services import preflight as pf

    base = base_commit()
    step(f"vorige release {base[:12]}, nieuw {git('rev-parse', 'HEAD')[:12]}")
    media = FakeMedia()
    media.start()
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "e2e-secret-key-e2e-secret-key-0123456789",
        "VAULTX_PUBLIC_URL": "http://127.0.0.1:9",
        "VAULTX_OIDC_ISSUER": "http://127.0.0.1:9/application/o/vaultx/",
        "VAULTX_OIDC_CLIENT_ID": "x",
        "VAULTX_OIDC_CLIENT_SECRET": "x",
        "VAULTX_COOKIE_SECURE": "false",
        "VAULTX_LOG_LEVEL": "WARNING",
        "VAULTX_MEDIA_SYNC_URL": media.url,
        "VAULTX_MEDIA_SYNC_TOKEN": MEDIA_TOKEN,
        "VAULTX_MEDIA_SYNC_PASSPHRASE": PASSPHRASE,
        "VAULTX_MEDIA_SYNC_INTERVAL_HOURS": "0",
    }
    new_backend = ROOT / "backend"
    schema = json.loads((ROOT / "docs/contract/preflight.schema.json").read_text())
    with tempfile.TemporaryDirectory(prefix="vaultx-vorige-") as tmp:
        old = Path(tmp) / "vaultx"
        git("worktree", "add", "--detach", str(old), base)
        try:
            old_backend = old / "backend"
            _, old_revs = pf.migrations(old)
            _, new_revs = pf.migrations(ROOT)
            expected = [r["id"] for r in new_revs if r["id"] not in {x["id"] for x in old_revs}]

            # Database op het schema van de vorige release (zoals de nodes nu draaien).
            run(new_backend, "-m", "alembic", "downgrade", "base", env=env)
            run(old_backend, "-m", "alembic", "upgrade", "head", env=env)

            step("preflight met de oude code naar de nieuwe commit")
            r = run(old_backend, "-m", "app.cli", "preflight", str(ROOT), "--json", env=env, ok=(0, 2))
            if r.returncode == 2:
                print("   de vorige release kent preflight nog niet (vóór #182): overgeslagen")
            else:
                out = json.loads(r.stdout)
                errors = [e.message for e in Draft202012Validator(schema).iter_errors(out)]
                assert not errors, errors
                added = [m["id"] for m in out["migrations"]["added"]]
                assert added == expected, (out["migrations"], expected)
                assert out["database"]["matches_current"], out["database"]
                assert not out["downgrade"]
                api = pf.compare(ROOT, current=old, static=True)
                assert api["migrations"] == out["migrations"] and api["requirements"] == out["requirements"]
                print(f"   {len(expected)} nieuwe migratie(s), pip_install={out['pip_install']}")

            step("preflight terug naar de vorige release (nieuwe code)")
            r = run(new_backend, "-m", "app.cli", "preflight", str(old), "--json", env=env)
            back = json.loads(r.stdout)
            assert back["downgrade"] == bool(expected), back
            assert [m["id"] for m in back["migrations"]["removed"]] == expected

            step("media-push met de oude code")
            r = run(old_backend, "-m", "app.cli", "media-push", env=env, ok=(0, 2))
            if r.returncode == 2:
                print("   de vorige release kent media-push nog niet: overgeslagen")
                return
            assert media.snapshots, "media kreeg geen snapshot"

            step("update: alembic upgrade head met de nieuwe code, dan media-verify")
            run(new_backend, "-m", "alembic", "upgrade", "head", env=env)
            r = run(new_backend, "-m", "app.cli", "media-verify", "--json", env=env, ok=(0, 1))
            report = json.loads(r.stdout)
            levels = {f["level"] for f in report["findings"] if f["check"] == "media-verify"}
            assert levels and "fail" not in levels, report
            assert r.returncode == 0
            print(f"   media-verify: {', '.join(sorted(levels))}")
            only = ("doctor", "--only", "media-sync", "--json")
            r = run(new_backend, "-m", "app.cli", *only, env=env, ok=(0, 1))
            assert any(f["check"] == "media-sync" for f in json.loads(r.stdout)["findings"]), r.stdout
        finally:
            git("worktree", "remove", "--force", str(old))
            media.stop()
    print("OK")


if __name__ == "__main__":
    main()
