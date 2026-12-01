"""Backlog 31: `verify-backup` zet een dump terug in een tijdelijke database en controleert hem."""

from __future__ import annotations

import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.cli import main as cli_main
from app.core.db import get_sessionmaker
from app.core.security import seal_secret
from app.models import NpmConnection
from app.services.backup_verify import PREFIX, BackupVerifier, VerifyError, _conninfo
from tests.bw_crypto import encrypt
from tests.test_vault_orgs import _person

SECRET = os.environ["VAULTX_SECRET_KEY"]


def _url() -> str:
    return os.environ["VAULTX_DATABASE_URL"]


def _dump(tmp_path: Path) -> Path:
    url = make_url(_url())
    out = tmp_path / "vaultx-test.dump"
    env = {**os.environ, "PGPASSWORD": str(url.password or "")}
    subprocess.run(
        ["pg_dump", "-Fc", "-f", str(out), "--dbname", _conninfo(url, password=False)], check=True, env=env
    )
    return out


async def _data(admin, make_client) -> None:
    jonas, acc, _, bw = await _person(make_client, "jonas", [])
    name = encrypt(b"router", acc.user_key[:32], acc.user_key[32:])
    r = await jonas.post("/api/ciphers", json={"type": 1, "name": name, "login": {}}, headers=bw)
    assert r.status_code == 200, r.text
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    async with get_sessionmaker()() as db:
        conn = NpmConnection(organization_id=org["id"], name="npm", base_url="http://npm", identity="a@b.c")
        conn.secret_ciphertext = b""
        db.add(conn)
        await db.flush()
        conn.secret_ciphertext = seal_secret(SECRET, "npm-wachtwoord", f"npm:{conn.id}")
        await db.commit()


def _databases() -> set[str]:
    with psycopg.connect(_conninfo(make_url(_url()))) as conn:
        rows = conn.execute("SELECT datname FROM pg_database WHERE datname LIKE %s", (PREFIX + "%",))
        return {r[0] for r in rows.fetchall()}


def _levels(findings) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in findings:
        if out.get(f.check) != "fail":
            out[f.check] = f.level
    return out


async def test_verify_backup_restores_and_checks(admin, make_client, tmp_path, capsys):
    await _data(admin, make_client)
    dump = _dump(tmp_path)
    before = _databases()

    findings = BackupVerifier(_url(), SECRET).run(dump, upgrade=True)
    levels = _levels(findings)
    assert levels == {
        "dump": "ok",
        "terugzetten": "ok",
        "schema": "ok",
        "inhoud": "ok",
        "versleuteling": "ok",
        "geheime sleutel": "ok",
        "migraties": "ok",
    }, findings
    inhoud = next(f.message for f in findings if f.check == "inhoud")
    assert "2 gebruikers" in inhoud and "1 kluizen" in inhoud and "1 kluisitems" in inhoud
    # De tijdelijke database is weer weg, de live database onaangeroerd.
    assert _databases() == before
    text_out = "\n".join(f.message for f in findings)
    assert "router" not in text_out and "npm-wachtwoord" not in text_out

    # Andere VAULTX_SECRET_KEY: de dump is zonder de juiste .env niet bruikbaar.
    wrong = BackupVerifier(_url(), "x" * 48).run(dump)
    assert _levels(wrong)["geheime sleutel"] == "fail"

    # Een oude dump geeft een waarschuwing.
    old = BackupVerifier(_url(), SECRET).run(dump, now=datetime.now(UTC) + timedelta(days=3))
    assert any(f.check == "dump" and f.level == "warn" for f in old)

    # Via de CLI, als JSON en met exitcode 0.
    assert cli_main(["verify-backup", str(dump), "--json"]) == 0
    assert '"ready": true' in capsys.readouterr().out


async def test_verify_backup_refuses_bad_input(admin, make_client, tmp_path, capsys):
    bad = tmp_path / "geen.dump"
    bad.write_bytes(b"dit is geen dump")
    with pytest.raises(VerifyError, match="geen leesbare pg_dump"):
        BackupVerifier(_url(), SECRET).run(bad)
    assert cli_main(["verify-backup", str(bad)]) == 1
    assert "FOUT" in capsys.readouterr().out

    await _data(admin, make_client)
    dump = _dump(tmp_path)
    live = make_url(_url()).database
    # Nooit terugzetten in de live database of een database met een andere naam.
    for name in (live, "andere"):
        with pytest.raises(VerifyError, match="nooit in"):
            BackupVerifier(_url(), SECRET).run(dump, into=name)
    async with get_sessionmaker()() as db:
        assert (await db.execute(text("SELECT count(*) FROM users"))).scalar() == 2

    # --into: bestaande controledatabase, twee keer na elkaar (wordt eerst leeggemaakt).
    target = f"{PREFIX}_test"
    with psycopg.connect(_conninfo(make_url(_url())), autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{target}"')
    try:
        for _ in range(2):
            findings = BackupVerifier(_url(), SECRET).run(dump, into=target)
            assert _levels(findings)["terugzetten"] == "ok", findings
    finally:
        with psycopg.connect(_conninfo(make_url(_url())), autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
