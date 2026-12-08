"""Backlog 147: *2FA onthouden* vervalt bij elke wijziging van de tweede stap (zoals Vaultwarden 1.37.3)."""

from __future__ import annotations

import json
import time

from tests.soft_webauthn import SoftKey
from tests.test_bitwarden_parity import _enable_2fa
from tests.test_vault import enroll, token
from tests.test_webauthn import VAULT, add_vault_key


async def _remember(c, account, secret: str, device: str, offset: int) -> str:
    """Inloggen met de authenticator en *onthouden*; geeft het onthoud-token van dat toestel."""
    from app.services import totp

    code = totp.code_at(secret, time.time() + offset)
    r = await token(
        c,
        account.email,
        account.password_hash,
        device,
        twoFactorToken=code,
        twoFactorProvider="0",
        twoFactorRemember="1",
    )
    assert r.status_code == 200, r.text
    return r.json()["TwoFactorToken"]


async def _remembered(c, account, remember: str, device: str) -> bool:
    r = await token(
        c, account.email, account.password_hash, device, twoFactorToken=remember, twoFactorProvider="5"
    )
    if r.status_code == 200:
        return True
    assert r.status_code == 400 and "TwoFactorProviders2" in r.json(), r.text
    return False


async def _remember_with_key(c, account, key: SoftKey, device: str) -> str:
    """Inloggen met de beveiligingssleutel (zoals de Bitwarden-connector) en *onthouden*."""
    r = await token(c, account.email, account.password_hash, device)
    assert r.status_code == 400
    options = r.json()["TwoFactorProviders2"]["7"]
    answer = json.dumps(key.get(options, bitwarden=True))
    r = await token(
        c,
        account.email,
        account.password_hash,
        device,
        twoFactorToken=answer,
        twoFactorProvider="7",
        twoFactorRemember="1",
    )
    assert r.status_code == 200, r.text
    return r.json()["TwoFactorToken"]


async def _audit(make_client, action: str) -> list[dict]:
    admin = await make_client()
    await admin.login("admin", groups=["vaultx-admins"])
    return (await admin.get("/api/v1/audit", params={"action": action})).json()["items"]


async def test_adding_a_security_key_forgets_remembered_devices(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    secret, _ = await _enable_2fa(c, account)
    remember = await _remember(c, account, secret, "laptop", 30)
    assert await _remembered(c, account, remember, "laptop")

    await add_vault_key(c, account, SoftKey())

    assert not await _remembered(c, account, remember, "laptop")
    enabled = await _audit(make_client, "vault.2fa.enable")
    assert enabled[0]["details"]["method"] == "beveiligingssleutel"
    assert enabled[0]["details"]["remember_revoked"] == 1


async def test_removing_one_method_while_another_stays_forgets_remembered_devices(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    key = SoftKey()
    first = await add_vault_key(c, account, key)
    secret, _ = await _enable_2fa(c, account)
    remember = await _remember(c, account, secret, "laptop", 30)
    other = await _remember_with_key(c, account, key, "gsm")
    assert await _remembered(c, account, other, "gsm")

    # De authenticator weg (met de sleutel als bewijs): 2FA blijft aan, maar geen toestel onthoudt nog.
    options = (await c.post_json(f"{VAULT}/2fa/challenge", {})).json()["options"]
    body = {"master_password_hash": account.password_hash, "security_key": key.get(options)}
    r = await c.post_json(f"{VAULT}/2fa/authenticator/remove", body)
    assert r.status_code == 204, r.text
    assert (await c.get(VAULT)).json()["two_factor_enabled"] is True
    assert not await _remembered(c, account, remember, "laptop")
    assert not await _remembered(c, account, other, "gsm")
    removed = await _audit(make_client, "vault.2fa.disable")
    assert removed[0]["details"]["remember_revoked"] == 2
    assert removed[0]["details"]["two_factor_off"] is False
    assert first["recovery_code"]


async def test_turning_off_and_recovery_code_forget_remembered_devices(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    secret, recovery = await _enable_2fa(c, account)
    remember = await _remember(c, account, secret, "laptop", 30)

    # Een ander toestel logt in met de herstelcode: 2FA gaat uit en het onthouden toestel vergeet het.
    r = await token(
        c, account.email, account.password_hash, "nieuw", twoFactorToken=recovery, twoFactorProvider="8"
    )
    assert r.status_code == 200, r.text
    disabled = await _audit(make_client, "vault.2fa.disable")
    assert disabled[0]["details"]["reason"] == "herstelcode gebruikt"
    assert disabled[0]["details"]["remember_revoked"] == 1

    # Opnieuw aanzetten: het oude onthoud-token werkt niet meer, dus weer een code vragen.
    secret, _ = await _enable_2fa(c, account)
    assert not await _remembered(c, account, remember, "laptop")


async def test_nothing_remembered_means_no_audit_detail(make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    await _enable_2fa(c, account)
    enabled = await _audit(make_client, "vault.2fa.enable")
    assert enabled[0]["details"] == {"method": "authenticator"}
