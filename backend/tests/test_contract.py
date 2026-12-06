"""Backlog 43: de JSON die ClusterForge leest, houdt zich aan de schema's in docs/contract/.

Breekt deze test, dan breekt een ClusterForge-taak stil. Pas dan bewust het schema aan (en de
taak in ClusterForge), niet enkel de code.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from app.cli import main as cli_main

CONTRACT = Path(__file__).resolve().parents[2] / "docs" / "contract"


def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((CONTRACT / name).read_text())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


DOCTOR = _validator("doctor-report.schema.json")
READY = _validator("health-ready.schema.json")


def _valid(validator: Draft202012Validator, data: object) -> None:
    errors = [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(data)]
    assert not errors, errors


def _invalid(validator: Draft202012Validator, data: object) -> None:
    assert list(validator.iter_errors(data)), data


def test_schemas_reject_wrong_shapes():
    _invalid(DOCTOR, {"status": "ok", "ready": "ja", "findings": []})
    _invalid(DOCTOR, {"status": "goed", "ready": True, "findings": []})
    _invalid(
        DOCTOR, {"status": "ok", "ready": True, "findings": [{"check": "x", "level": "kapot", "message": ""}]}
    )
    _invalid(READY, {"status": "ok", "database": "up"})  # ok zonder migraties en versie
    _invalid(READY, {"status": "ok", "database": "up", "migrations": "behind", "version": "1"})
    _valid(READY, {"status": "unavailable", "database": "down"})


async def test_health_ready_matches_contract(make_client, monkeypatch):
    c = await make_client()
    r = await c.get("/health/ready")
    assert r.status_code == 200
    _valid(READY, r.json())

    from app.api import health

    monkeypatch.setattr(health, "migration_state", lambda current: "behind")
    r = await c.get("/health/ready")
    assert r.status_code == 503
    _valid(READY, r.json())


async def test_health_details_matches_contract(admin, make_client, fake_npm):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "thuis", "name": "Thuis"})).json()
    body = {
        "name": "NPM",
        "base_url": "http://npm.lan:81",
        "identity": "admin@example.com",
        "secret": "npm-secret",
    }
    await admin.post_json(f"/api/v1/organizations/{org['id']}/npm-connections", body)
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "ClusterForge"})).json()["token"]
    bot = await make_client()
    headers = {"Authorization": f"Bearer {token}"}

    r = await bot.get("/api/v1/health/details", headers=headers)
    assert r.status_code == 200, [f for f in r.json()["findings"] if f["level"] == "fail"]
    _valid(DOCTOR, r.json())

    fake_npm.down = True
    r = await bot.get("/api/v1/health/details", headers=headers)
    assert r.status_code == 503 and r.json()["status"] == "fail"
    _valid(DOCTOR, r.json())


def test_doctor_cli_json_matches_contract(monkeypatch, capsys):
    from app.services import doctor as doc

    async def fake_run(db, settings, **kw):
        return [doc.Finding("database", doc.OK, "Bereikbaar"), doc.Finding("npm", doc.FAIL, "plat")]

    monkeypatch.setattr(doc, "run_checks", fake_run)
    assert cli_main(["doctor", "--json"]) == 1
    _valid(DOCTOR, json.loads(capsys.readouterr().out))


def test_doctor_cli_json_without_settings_matches_contract(monkeypatch, capsys):
    from app import cli

    class Needs(BaseModel):
        secret_key: str

    def broken():
        try:
            Needs.model_validate({})
        except ValidationError:
            raise
        raise AssertionError("onbereikbaar")

    monkeypatch.setattr(cli, "get_settings", broken)
    assert cli_main(["doctor", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ready"] is False and "VAULTX_SECRET_KEY" in out["findings"][0]["message"]
    _valid(DOCTOR, out)


@pytest.mark.parametrize("content", [b"dit is geen dump"])
def test_verify_backup_json_matches_contract(tmp_path, capsys, content):
    bad = tmp_path / "geen.dump"
    bad.write_bytes(content)
    assert cli_main(["verify-backup", str(bad), "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "fail"
    _valid(DOCTOR, out)


def test_every_doctor_check_is_documented_in_the_contract():
    """Backlog 77: ClusterForge leest de namen uit x-vaultx-checks; elke controle staat erin."""
    import json
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    schema = json.loads((root / "docs/contract/doctor-report.schema.json").read_text())
    documented = {k.split(" ")[0] for k in schema["x-vaultx-checks"]}
    source = (root / "backend/app/services/doctor.py").read_text()
    used = set(re.findall(r'Finding\(\s*"([a-z-]+)"', source))
    assert {"database", "plugins", "media-sync", "npm"} <= used
    assert used <= documented, used - documented


def test_doctor_only_names_match_the_contract():
    """Backlog 100: de namen voor `doctor --only` zijn precies de gedocumenteerde controles."""
    import json
    from pathlib import Path

    from app.services.doctor import CHECKS

    root = Path(__file__).resolve().parents[2]
    schema = json.loads((root / "docs/contract/doctor-report.schema.json").read_text())
    assert set(CHECKS) == {k.split(" ")[0] for k in schema["x-vaultx-checks"]}
