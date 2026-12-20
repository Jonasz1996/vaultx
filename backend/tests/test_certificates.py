"""F2: Let's Encrypt aanvragen bij App publiceren, en waarschuwingen voor certificaten die verlopen."""

from __future__ import annotations

from sqlalchemy import text

from app.core.db import get_engine
from app.services.npm_publish import PublishInput, plan_publish
from tests.fake_npm import proxy_host
from tests.test_app_publish import (  # noqa: F401
    OUTPOST_URL,
    _cert,
    _codes,
    _preview,
    _publish,
    _setup,
    fast_probe,
)


def _le_certs(fake_npm) -> list[dict]:
    return [c for c in fake_npm.certificates if c["provider"] == "letsencrypt"]


def test_plan_letsencrypt():
    data = PublishInput(
        name="Grafana",
        domain="grafana.domain.be",
        forward_scheme="http",
        forward_host="grafana",
        forward_port=3000,
        letsencrypt=True,
        protect=False,
    )
    plan = plan_publish(data, existing_hosts=[], certificates=[], outpost_url=None)
    assert not plan.blocked
    assert plan.certificate_request["domain_names"] == ["grafana.domain.be"]
    assert plan.body["ssl_forced"] and plan.body["http2_support"]
    assert "Let's Encrypt" in plan.steps[0]

    # Een bestaand certificaat dat het domein al dekt: waarschuwen. Allebei kiezen: weigeren.
    plan = plan_publish(data, existing_hosts=[], certificates=[_cert(3, ["*.domain.be"])], outpost_url=None)
    assert "certificate_exists" in [c.code for c in plan.checks]
    data.certificate_id = 3
    plan = plan_publish(data, existing_hosts=[], certificates=[_cert(3, ["*.domain.be"])], outpost_url=None)
    assert "certificate_choice" in [c.code for c in plan.checks] and plan.blocked


async def test_publish_with_new_letsencrypt_certificate(admin, fake_npm, fake_authentik):
    _, _, base = await _setup(admin, fake_npm, fake_authentik)
    plan = await _preview(admin, base, certificate_id=0, letsencrypt=True, domain="new.example.org")
    assert plan["can_apply"], plan
    assert "http_challenge" in _codes(plan)
    assert plan["certificate"]["provider"] == "letsencrypt"

    change = await _publish(admin, base, certificate_id=0, letsencrypt=True, domain="new.example.org")
    assert change["status"] == "applied", change
    [cert] = _le_certs(fake_npm)
    assert cert["domain_names"] == ["new.example.org"]
    host = fake_npm.host(change["npm_id"])
    assert host["certificate_id"] == cert["id"] and host["ssl_forced"]

    # Na een sync staat de vervaldatum bij de host in de catalogus.
    org_id = base.split("/")[4]
    assert (await admin.post_json(f"{base}/sync", {})).status_code == 200
    async with get_engine().begin() as conn:
        app_id = await conn.scalar(
            text("SELECT application_id FROM npm_hosts WHERE npm_id = :n"), {"n": change["npm_id"]}
        )
    detail = (await admin.get(f"/api/v1/organizations/{org_id}/applications/{app_id}")).json()
    assert detail["hosts"][0]["cert_expires_at"].startswith("2027-01-01")
    assert detail["hosts"][0]["cert_name"] == "new.example.org"


async def test_letsencrypt_failure_publishes_nothing(admin, fake_npm, fake_authentik):
    _, _, base = await _setup(admin, fake_npm, fake_authentik)
    fake_npm.letsencrypt_error = "Some challenges have failed."
    change = await _publish(admin, base, certificate_id=0, letsencrypt=True, domain="new.example.org")
    assert change["status"] == "refused", change
    assert "Let's Encrypt gaf geen certificaat" in change["message"] and "niets" in change["message"]
    assert [h["id"] for h in fake_npm.hosts] == [1]
    assert not fake_authentik.providers and not _le_certs(fake_npm)


async def test_rollback_also_removes_the_new_certificate(admin, fake_npm, fake_authentik):
    _, _, base = await _setup(admin, fake_npm, fake_authentik)
    # Authentik weigert: de host komt er niet, het nieuwe certificaat gaat weer weg.
    fake_authentik.fail["POST /core/applications/"] = (500, {"detail": "kapot"})
    change = await _publish(admin, base, certificate_id=0, letsencrypt=True, domain="new.example.org")
    assert change["status"] == "refused", change
    assert "certificaat is ook verwijderd" in change["message"]
    assert not _le_certs(fake_npm) and [h["id"] for h in fake_npm.hosts] == [1]

    # nginx weigert de host: host en certificaat weg.
    fake_authentik.fail.clear()
    await admin.patch_json(base, {"authentik_outpost_url": "http://does-not-exist:9000"})
    change = await _publish(admin, base, certificate_id=0, letsencrypt=True, domain="new.example.org")
    assert change["status"] == "rolled_back", change
    assert "certificaat is ook verwijderd" in change["message"]
    assert not _le_certs(fake_npm) and [h["id"] for h in fake_npm.hosts] == [1]


async def test_dashboard_warns_for_expiring_certificates_in_use(admin, fake_npm, fake_authentik):
    _, conn, base = await _setup(admin, fake_npm, fake_authentik)
    fake_npm.certificates = [
        _cert(3, ["*.domain.be"], 5),
        _cert(4, ["other.be"], 60),
        _cert(5, ["old.domain.be"], -2),
        _cert(6, ["unused.be"], 1),
    ]
    fake_npm.hosts = [
        proxy_host(1, ["wiki.domain.be"], certificate_id=3),
        proxy_host(2, ["git.domain.be"], certificate_id=3),
        proxy_host(7, ["other.be"], certificate_id=4),
        proxy_host(8, ["old.domain.be"], certificate_id=5),
    ]
    assert (await admin.post_json(f"{base}/sync", {})).status_code == 200
    warnings = [w for w in (await admin.get("/api/v1/dashboard")).json()["warnings"]]
    certs = [w for w in warnings if w["kind"] == "certificate_expiring"]
    assert len(certs) == 2, certs  # niet het certificaat van 60 dagen, niet het ongebruikte
    old, wild = certs  # eerst wat al verlopen is
    assert "is verlopen" in old["message"] and "old.domain.be" in old["message"]
    assert "wiki.domain.be, git.domain.be" in wild["message"] and "nog 4 dagen" in wild["message"]
    assert wild["link"].endswith(f"/{conn['id']}/beheer?tab=certificate")

    # Vernieuwd in NPM: na de volgende sync is de waarschuwing weg. Zonder certificaat ook.
    fake_npm.certificates[0] = _cert(3, ["*.domain.be"], 80)
    fake_npm.hosts[3]["certificate_id"] = 0
    assert (await admin.post_json(f"{base}/sync", {})).status_code == 200
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert not [w for w in warnings if w["kind"] == "certificate_expiring"]


async def test_sync_works_without_certificate_permission(admin, fake_npm, fake_authentik):
    _, _, base = await _setup(admin, fake_npm, fake_authentik)
    fake_npm.deny_certificate_expand = True
    r = await admin.post_json(f"{base}/sync", {})
    assert r.status_code == 200, r.text
    assert r.json()["hosts_total"] == 1
