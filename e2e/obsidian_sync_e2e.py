"""VaultX Sync (Obsidian-plugin) tegen een echte VaultX: inloggen zoals een Bitwarden-client,
notities, canvas, bijlagen en plugindata tussen twee toestellen, conflict en verwijderen.

    python e2e/obsidian_sync_e2e.py
"""

from __future__ import annotations

import os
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
    bundle = Path(tempfile.mkdtemp(prefix="obsidian-e2e-")) / "sync.mjs"
    subprocess.run(
        [
            "npx",
            "esbuild",
            "e2e/sync.ts",
            "--bundle",
            "--platform=node",
            "--format=esm",
            "--target=node22",
            f"--outfile={bundle}",
        ],
        cwd=PLUGIN,
        env={**os.environ, "NODE_PATH": str(PLUGIN / "node_modules")},
        check=True,
    )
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
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{base}/health").status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.2)
        else:
            raise SystemExit("backend start niet")
        user = httpx.Client(base_url=base)
        login(user, fake, EMAIL.split("@")[0], EMAIL, [])
        payload = subprocess.run(
            [
                "node",
                "--experimental-strip-types",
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
        subprocess.run(
            ["node", str(bundle), base, EMAIL, PASSWORD], check=True, timeout=300
        )
    finally:
        server.terminate()
        server.wait(timeout=20)
        fake.stop()


if __name__ == "__main__":
    main()
