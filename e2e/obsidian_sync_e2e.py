"""VaultX Sync (Obsidian-plugin) tegen een echte VaultX: inloggen zoals een Bitwarden-client,
notities, canvas, bijlagen en plugindata tussen twee toestellen, conflict en verwijderen; daarna
vaultx-notes (een gewone map) en een sync tegen een VaultX met een lage limiet per toestel.

    python e2e/obsidian_sync_e2e.py
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bitwarden_e2e import BACKEND, DB, PASSWORD, ROOT, free_port, login  # noqa: E402
from tests.fake_oidc import FakeOIDCProvider  # noqa: E402

PLUGIN = ROOT / "obsidian-plugin"
# Eigen account per run: CI draait meerdere e2e-scripts op dezelfde database.
EMAIL = f"obsidian-{uuid.uuid4().hex[:8]}@example.com"
# Aanvragen per minuut per toestel voor de tweede VaultX (backlog 113).
LIMIT = 10


def serve(env: dict[str, str], port: int) -> subprocess.Popen:
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=BACKEND,
        env=env,
    )
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health").status_code == 200:
                return server
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    server.terminate()
    raise SystemExit("backend start niet")


def main() -> None:
    fake = FakeOIDCProvider()
    fake.start()
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "VAULTX_DATABASE_URL": DB,
        "VAULTX_SECRET_KEY": "e2e-secret-key-e2e-secret-key-0123456789",
        "VAULTX_PUBLIC_URL": base,
        "VAULTX_OIDC_ISSUER": fake.issuer,
        "VAULTX_OIDC_AUTO_CREATE": "true",
        "VAULTX_OIDC_NEW_ACCOUNTS": "true",
        "VAULTX_OIDC_CLIENT_ID": fake.client_id,
        "VAULTX_OIDC_CLIENT_SECRET": fake.client_secret,
        "VAULTX_COOKIE_SECURE": "false",
        "VAULTX_NPM_SYNC_INTERVAL_MINUTES": "0",
        "VAULTX_LOG_LEVEL": "WARNING",
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
    )
    bundles = Path(tempfile.mkdtemp(prefix="obsidian-e2e-"))
    subprocess.run(
        [
            "npx",
            "esbuild",
            "e2e/sync.ts",
            "e2e/limiet.ts",
            "--bundle",
            "--platform=node",
            "--format=esm",
            "--target=node22",
            f"--outdir={bundles}",
            "--out-extension:.js=.mjs",
        ],
        cwd=PLUGIN,
        env={**os.environ, "NODE_PATH": str(PLUGIN / "node_modules")},
        check=True,
    )
    server = serve(env, port)
    try:
        user = httpx.Client(base_url=base)
        login(user, fake, EMAIL.split("@")[0], EMAIL, [])
        payload = subprocess.run(
            [
                "node",
                "--experimental-strip-types",
                "--import",
                (ROOT / "e2e" / "ts_resolve.mjs").as_uri(),
                str(ROOT / "e2e" / "vault_enroll.mts"),
                EMAIL,
                PASSWORD,
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        r = user.post(
            "/api/v1/me/vault",
            content=payload,
            headers={"X-VaultX-CSRF": "1", "Content-Type": "application/json"},
        )
        assert r.status_code == 201, r.text
        subprocess.run(["node", str(bundles / "sync.mjs"), base, EMAIL, PASSWORD], check=True, timeout=300)
        notes_cli(base, user)
        sync_limit(env, bundles / "limiet.mjs")
    finally:
        server.terminate()
        server.wait(timeout=20)
        fake.stop()


def sync_limit(env: dict[str, str], script: Path) -> None:
    """Backlog 113: een tweede VaultX (zelfde database) met een lage limiet per toestel. Het toestel
    gebruikt de limiet eerst op; een volledige sync moet daarna toch afgerond raken."""
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    print(f"VaultX Sync: limiet van {LIMIT} per minuut, de sync wacht de Retry-After af (±1 minuut)")
    server = serve({**env, "VAULTX_PUBLIC_URL": base, "VAULTX_NOTES_SYNC_RATE_PER_MINUTE": str(LIMIT)}, port)
    try:
        subprocess.run(["node", str(script), base, EMAIL, PASSWORD, str(LIMIT)], check=True, timeout=240)
    finally:
        server.terminate()
        server.wait(timeout=20)


def notes_cli(base: str, user: httpx.Client) -> None:
    """vaultx-notes (backlog 115): een gewone map op schijf, zonder Obsidian-plugin. Twee mappen (A
    en B) als twee toestellen tegen dezelfde VaultX, na de toestellen van sync.ts."""
    cli = PLUGIN / "vaultx-notes.mjs"
    if not cli.exists():
        subprocess.run(["node", "esbuild.config.mjs"], cwd=PLUGIN, check=True)
    work = Path(tempfile.mkdtemp(prefix="vaultx-notes-e2e-"))
    a, b, cfg = work / "A", work / "B", work / "config"
    env = {**os.environ, "VAULTX_NOTES_CONFIG": str(cfg), "VX_PW": PASSWORD}

    def run(*args: str, code: int = 0, pw: str = "VX_PW") -> str:
        r = subprocess.run(
            ["node", str(cli), *args, *(["--passwordenv", pw] if args[0] == "sync" else [])],
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            stdin=subprocess.DEVNULL,
        )
        assert r.returncode == code, (args, r.returncode, r.stdout, r.stderr)
        return r.stdout + r.stderr

    def trashed() -> int:
        notes = user.get("/api/v1/me/notes").json()
        return sum(1 for n in notes if n["deleted_at"])

    first = ("--server", base, "--email", EMAIL)
    print("vaultx-notes: fout master password = fout, geen bestanden en niets onthouden")
    env["FOUT"] = "fout-wachtwoord"
    run("sync", str(a), *first, code=1, pw="FOUT")
    assert not list(a.rglob("*.md"))
    assert not list(cfg.glob("*.json")), list(cfg.iterdir())

    print("vaultx-notes: map A haalt alles binnen (zonder .obsidian en zonder prullenbak)")
    out = run("sync", str(a), *first)
    assert "binnen" in out, out
    assert (a / "Infra/Proxmox.md").read_text() == "versie A"
    conflict = next(a.glob("Infra/Proxmox (conflict *).md"))
    assert conflict.read_text() == "versie B"
    assert (a / "Bijlagen/schema.png").read_bytes() == bytes([137, 80, 78, 71, 1, 2, 3])
    assert not (a / ".obsidian").exists() and not (a / "Bord.canvas").exists()

    print("vaultx-notes: map B (tweede toestel), dan wijzigen, hernoemen, nieuw en bijlage in A")
    run("sync", str(b), *first)
    before = trashed()
    (a / "Infra/Proxmox.md").write_text("versie A2")
    (a / "Archief").mkdir()
    conflict.rename(a / "Archief/Oud conflict.md")
    (a / "Nieuw").mkdir()
    (a / "Nieuw/Vanuit de map.md").write_text("---\ntags: [map]\n---\nZie [[Proxmox]] #map\n")
    (a / "Bijlagen/foto.jpg").write_bytes(b"\xff\xd8 jpeg")
    out = run("sync", str(a))
    assert "Hernoemd: Infra/Proxmox (conflict" in out and "-> Archief/Oud conflict.md" in out, out
    run("sync", str(b))
    assert (b / "Infra/Proxmox.md").read_text() == "versie A2"
    assert (b / "Archief/Oud conflict.md").read_text() == "versie B"
    assert not list(b.glob("Infra/Proxmox (conflict *).md"))
    assert (b / "Nieuw/Vanuit de map.md").read_text().startswith("---\ntags: [map]")
    assert (b / "Bijlagen/foto.jpg").read_bytes() == b"\xff\xd8 jpeg"
    # Hernoemd = dezelfde notitie in VaultX (geschiedenis blijft), niet weg en opnieuw.
    assert trashed() == before, (trashed(), before)

    print("vaultx-notes: B verwijdert, A zet het in .trash; daarna een conflict")
    (b / "Nieuw/Vanuit de map.md").unlink()
    run("sync", str(b))
    run("sync", str(a))
    assert not (a / "Nieuw/Vanuit de map.md").exists()
    assert (a / ".trash/Nieuw/Vanuit de map.md").exists()
    (a / "Infra/Proxmox.md").write_text("A3")
    (b / "Infra/Proxmox.md").write_text("B3")
    run("sync", str(a))
    out = run("sync", str(b))
    assert "Conflict:" in out, out
    assert (b / "Infra/Proxmox.md").read_text() == "A3"
    assert any(p.read_text() == "B3" for p in b.glob("Infra/Proxmox (conflict *).md"))

    print("vaultx-notes: --watch synchroniseert na een wijziging, Ctrl+C stopt netjes")
    watcher = subprocess.Popen(
        ["node", str(cli), "sync", str(b), "--watch", "--passwordenv", "VX_PW"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    try:
        time.sleep(4)
        (b / "Uit de watch.md").write_text("gezien door --watch")
        for _ in range(60):
            run("sync", str(a))
            if (a / "Uit de watch.md").exists():
                break
            time.sleep(1)
        assert (a / "Uit de watch.md").read_text() == "gezien door --watch"
    finally:
        watcher.send_signal(signal.SIGINT)
        out, _ = watcher.communicate(timeout=20)
    assert watcher.returncode == 0, out
    assert not list(cfg.glob("*.lock")), list(cfg.iterdir())

    print("vaultx-notes: op schijf enkel server, e-mail, toestel en syncstand (0600)")
    for f in cfg.glob("*.json"):
        assert f.stat().st_mode & 0o777 == 0o600, oct(f.stat().st_mode)
        text = f.read_text()
        assert PASSWORD not in text and "refresh" not in text.lower() and "access" not in text.lower(), f
    devices = user.get("/api/v1/me/notes/sync-devices").json()
    names = sorted(d["name"] for d in devices if d["client_version"].endswith("-cli"))
    assert len(names) == 2 and all(n.startswith("vaultx-notes (") for n in names), devices

    print("vaultx-notes: logout vergeet de map; daarna vraagt het opnieuw de server")
    out = run("logout", str(a))
    assert "Vergeten" in out, out
    run("sync", str(a), code=1)
    print("OK: vaultx-notes")


if __name__ == "__main__":
    main()
