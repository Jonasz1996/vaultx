"""MFA op de LDAP-outpost van Authentik: status lezen, verplicht maken, terugzetten en opruimen."""

from __future__ import annotations

from tests.fake_authentik import FakeAuthentik
from tests.test_ldap_outpost import _setup


def _provider(fake: FakeAuthentik) -> dict:
    [p] = [p for p in fake.providers.values() if p["type"] == "ldap"]
    return p


async def test_status_reads_the_default_flow_as_optional(admin, fake_authentik, fake_ldap):
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    r = await admin.get(f"{base}/mfa")
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["mode"] == "optional" and st["code"] and st["push"] and st["mfa_support"]
    assert not st["managed"] and st["plan"]
    assert any("enkel voor wie" in m for m in st["messages"])


async def test_enforce_builds_flow_and_relax_restores(admin, fake_authentik, fake_ldap):
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    before = _provider(fake_authentik)["authorization_flow"]
    stages_before = set(fake_authentik.stages)

    r = await admin.post_json(f"{base}/mfa", {})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["mode"] == "required" and st["managed"] and st["code"] and st["push"]
    assert st["flow_slug"] == "vaultx-ldap-mfa-thuis"
    flow_pk = fake_authentik.flows["vaultx-ldap-mfa-thuis"]
    assert _provider(fake_authentik)["authorization_flow"] == flow_pk
    new = [fake_authentik.stages[k] for k in set(fake_authentik.stages) - stages_before]
    [validate] = [s for s in new if s["kind"] == "authenticator/validate"]
    assert validate["not_configured_action"] == "deny"
    assert "webauthn" not in validate["device_classes"]
    [policy] = fake_authentik.policies.values()
    assert "service_account" in policy["expression"]
    [vb] = [b for b in fake_authentik.flow_bindings if b["stage"] == validate["pk"]]
    assert any(b.get("policy") == policy["pk"] and b["target"] == vb["pk"] for b in fake_authentik.bindings)

    again = await admin.post_json(f"{base}/mfa", {})
    assert again.status_code == 422

    r = await admin.post_json(f"{base}/mfa/relax", {})
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "optional" and not r.json()["managed"]
    assert _provider(fake_authentik)["authorization_flow"] == before
    assert "vaultx-ldap-mfa-thuis" not in fake_authentik.flows
    assert set(fake_authentik.stages) == stages_before and not fake_authentik.policies


async def test_enforce_rolls_back_on_failure(admin, fake_authentik, fake_ldap):
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    before = _provider(fake_authentik)["authorization_flow"]
    stages_before = set(fake_authentik.stages)
    fake_authentik.fail["POST /policies/expression/"] = (400, {"name": ["kapot"]})
    r = await admin.post_json(f"{base}/mfa", {})
    assert r.status_code == 502, r.text
    assert "teruggedraaid" in r.text
    assert "vaultx-ldap-mfa-thuis" not in fake_authentik.flows
    assert set(fake_authentik.stages) == stages_before
    assert _provider(fake_authentik)["authorization_flow"] == before
    del fake_authentik.fail["POST /policies/expression/"]
    assert (await admin.post_json(f"{base}/mfa", {})).status_code == 200


async def test_remove_outpost_cleans_up_mfa_flow(admin, fake_authentik, fake_ldap):
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    stages_before = set(fake_authentik.stages)
    assert (await admin.post_json(f"{base}/mfa", {})).status_code == 200
    r = await admin.post_json(f"{base}/remove", {})
    assert r.status_code == 200, r.text
    assert "vaultx-ldap-mfa-thuis" not in fake_authentik.flows
    assert set(fake_authentik.stages) == stages_before and not fake_authentik.policies


async def test_relax_without_enforce_is_refused(admin, fake_authentik, fake_ldap):
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    assert (await admin.post_json(f"{base}/mfa/relax", {})).status_code == 422


async def test_manual_revert_in_authentik_then_cleanup(admin, fake_authentik, fake_ldap):
    """Runbook "LDAP-login lukt niet meer": de bindflow met de hand in Authentik terugzetten, daarna
    in VaultX enkel nog opruimen. VaultX zet de flow die je koos niet terug."""
    _, base, _ = await _setup(admin, fake_authentik, fake_ldap)
    before = _provider(fake_authentik)["authorization_flow"]
    stages_before = set(fake_authentik.stages)
    assert (await admin.post_json(f"{base}/mfa", {})).status_code == 200

    # Met de hand terug op een andere flow (hier: een eigen flow die je in Authentik maakte).
    fake_authentik.flows["mijn-flow"] = "flow-hand"
    _provider(fake_authentik)["authorization_flow"] = "flow-hand"
    st = (await admin.get(f"{base}/mfa")).json()
    assert not st["managed"] and st["leftover"]
    assert any("met de hand" in m for m in st["messages"])
    assert (await admin.post_json(f"{base}/mfa", {})).status_code == 422  # eerst opruimen

    r = await admin.post_json(f"{base}/mfa/relax", {})
    assert r.status_code == 200, r.text
    assert not r.json()["leftover"] and not r.json()["managed"]
    assert _provider(fake_authentik)["authorization_flow"] == "flow-hand"
    assert "vaultx-ldap-mfa-thuis" not in fake_authentik.flows
    assert set(fake_authentik.stages) == stages_before and not fake_authentik.policies

    # En daarna weer verplicht te maken.
    _provider(fake_authentik)["authorization_flow"] = before
    assert (await admin.post_json(f"{base}/mfa", {})).status_code == 200
