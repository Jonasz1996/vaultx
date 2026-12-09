"""Backlog 31: `verify-backup` zet een dump terug in een tijdelijke database en controleert hem."""

from __future__ import annotations

import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.cli import main as cli_main
from app.core.db import get_sessionmaker
from app.core.security import seal_secret
from app.models import (
    IntegrationSetting,
    NpmConnection,
    User,
    VaultDeviceUnlock,
    VaultNote,
    VaultNoteFile,
    VaultSend,
)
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


async def test_verify_backup_checks_every_end_to_end_part(admin, make_client, tmp_path):
    """Backlog 222: niet enkel kluisitems; elke rij met klare tekst valt op, zonder de tekst te tonen."""
    await _data(admin, make_client)
    enc = encrypt(b"x", b"k" * 32, b"m" * 32)
    async with get_sessionmaker()() as db:
        user = await db.scalar(select(User).where(User.email == "jonas@example.com"))
        later = datetime.now(UTC) + timedelta(days=7)
        db.add_all(
            [
                VaultNote(user_id=user.id, content=enc),
                VaultNoteFile(user_id=user.id, name=enc, size=4, data=b"\x02iv-mac-ct"),
                VaultSend(user_id=user.id, name=enc, key=enc, text=enc, deletion_date=later),
                VaultDeviceUnlock(user_id=user.id, device_identifier="edge", name="Edge", blob=enc),
            ]
        )
        await db.commit()
    findings = BackupVerifier(_url(), SECRET).run(_dump(tmp_path))
    levels = _levels(findings)
    assert levels["versleuteling"] == "ok", findings
    assert "20 onderdelen" in next(f.message for f in findings if f.check == "versleuteling")

    # Klare tekst in vier onderdelen (en een pdf als bijlage van een notitie).
    async with get_sessionmaker()() as db:
        db.add_all(
            [
                VaultNote(user_id=user.id, content="boodschappen: melk"),
                VaultNoteFile(user_id=user.id, name=enc, size=8, data=b"%PDF-1.7"),
                VaultSend(user_id=user.id, name="Wifi thuis", key=enc, deletion_date=later),
                VaultDeviceUnlock(user_id=user.id, device_identifier="gsm", name="Gsm", blob="userkey-klaar"),
            ]
        )
        await db.execute(
            text("UPDATE vault_ciphers SET data = jsonb_set(data, '{notes}', '\"plaintekst-notitie\"')")
        )
        await db.commit()
    tmp = tmp_path / "klaar"
    tmp.mkdir()
    findings = BackupVerifier(_url(), SECRET).run(_dump(tmp))
    [found] = [f for f in findings if f.check == "versleuteling"]
    assert found.level == "fail", findings
    for part in (
        "kluisitems: 1",
        "notities: 1",
        "bijlagen van notities (inhoud): 1",
        "Sends: 1",
        "ontgrendelen met Authentik: 1",
    ):
        assert part in found.message, found.message
    assert "versies van notities" not in found.message and "Configs-kluis" not in found.message
    out = "\n".join(f.message for f in findings)
    for secret in ("melk", "Wifi", "userkey-klaar", "PDF", "plaintekst-notitie"):
        assert secret not in out


async def test_verify_backup_secret_key_counts_every_kind(admin, make_client, tmp_path):
    """Backlog 222: dezelfde soorten als doctor geheime-sleutel; een deel dat niet opengaat is LET OP."""
    await _data(admin, make_client)
    findings = BackupVerifier(_url(), SECRET).run(_dump(tmp_path))
    found = next(f for f in findings if f.check == "geheime sleutel")
    assert found.level == "ok" and "alle 1 geheimen" in found.message

    # Een waarde die met een andere sleutel bewaard werd (bv. van vóór een nieuwe sleutel).
    async with get_sessionmaker()() as db:
        db.add(
            IntegrationSetting(
                key="ntfy_url",
                value_ciphertext=seal_secret("y" * 48, '"https://ntfy.example"', "integration:ntfy_url"),
            )
        )
        await db.commit()
    tmp = tmp_path / "deels"
    tmp.mkdir()
    dump = _dump(tmp)
    found = next(f for f in BackupVerifier(_url(), SECRET).run(dump) if f.check == "geheime sleutel")
    assert found.level == "warn", found
    assert found.message.startswith("1 van 2 geheimen") and "Integraties: 1 van 1" in found.message
    # Met een heel andere sleutel gaat niets open: de dump hoort bij een andere .env.
    found = next(f for f in BackupVerifier(_url(), "x" * 48).run(dump) if f.check == "geheime sleutel")
    assert found.level == "fail" and "Geen van de 2" in found.message
