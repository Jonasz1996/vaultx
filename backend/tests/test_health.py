async def test_health(make_client):
    c = await make_client()
    r = await c.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.headers["x-request-id"]


async def test_ready_checks_database(make_client):
    c = await make_client()
    r = await c.get("/health/ready")
    assert r.status_code == 200
    assert {k: r.json()[k] for k in ("status", "database", "migrations")} == {
        "status": "ok",
        "database": "up",
        "migrations": "ok",
    }


def test_migration_state():
    from app.services.doctor import known_migrations, migration_state

    heads, known = known_migrations()
    older = next(iter(known - heads))
    assert migration_state(set(heads)) == "ok"
    assert migration_state({older}) == "behind"
    assert migration_state({"9999_van_een_nieuwere_versie"}) == "ahead"
    assert migration_state(set()) == "none"


async def test_ready_is_503_while_schema_is_behind(make_client, monkeypatch):
    from app.api import health

    monkeypatch.setattr(health, "migration_state", lambda current: "behind")
    c = await make_client()
    r = await c.get("/health/ready")
    assert r.status_code == 503 and r.json()["migrations"] == "behind" and r.json()["expected"]


async def test_openapi_available(make_client):
    c = await make_client()
    r = await c.get("/api/openapi.json")
    assert r.status_code == 200
    assert "/api/v1/organizations" in r.json()["paths"]


def test_insecure_settings_are_listed():
    from app.core.config import get_settings

    s = get_settings().model_copy(
        update={"cookie_secure": False, "public_url": "http://vaultx.lan", "oidc_verify_tls": True}
    )
    problems = s.insecure_settings()
    assert any("COOKIE_SECURE" in p for p in problems) and any("PUBLIC_URL" in p for p in problems)
    ok = s.model_copy(
        update={"cookie_secure": True, "public_url": "https://vaultx.example", "authentik_verify_tls": True}
    )
    assert ok.insecure_settings() == []


def test_log_lines_carry_the_request_id():
    import logging

    from app.core.context import current_request_id
    from app.core.logging import _RequestIdFilter

    token = current_request_id.set("abc123")
    try:
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", None, None)
        assert _RequestIdFilter().filter(record) and record.request_id == "abc123"
    finally:
        current_request_id.reset(token)


def test_commit_from_env_head_ref_and_packed_refs(tmp_path, monkeypatch):
    """Backlog 108: /health/ready noemt de commit, zodat ClusterForge per node kan nagaan wat draait."""
    from app.core.build import read_commit

    sha = "a95600f" + "0" * 33
    other = "b" * 40
    monkeypatch.delenv("VAULTX_COMMIT", raising=False)
    assert read_commit(tmp_path) is None  # geen git
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text(sha + "\n")  # losgekoppelde HEAD (zoals ClusterForge een commit uitcheckt)
    assert read_commit(tmp_path) == sha
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "packed-refs").write_text(f"# pack-refs\n{other} refs/heads/main\n")
    assert read_commit(tmp_path) == other
    (git / "refs" / "heads" / "main").write_text(sha + "\n")
    assert read_commit(tmp_path) == sha
    monkeypatch.setenv("VAULTX_COMMIT", "A95600F")
    assert read_commit(tmp_path) == "a95600f"
    monkeypatch.setenv("VAULTX_COMMIT", "geen-sha")
    assert read_commit(tmp_path) == sha


async def test_ready_reports_commit(make_client, monkeypatch):
    from app.api import health

    monkeypatch.setattr(health, "commit", lambda: "a95600f" + "1" * 33)
    r = await (await make_client()).get("/health/ready")
    assert r.json()["commit"].startswith("a95600f")
    monkeypatch.setattr(health, "commit", lambda: None)
    assert "commit" not in (await (await make_client()).get("/health/ready")).json()
