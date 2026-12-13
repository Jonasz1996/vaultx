"""Backlog 271: doctor en Systeemstatus zeggen of beveiligingssleutels en passkeys op het adres van VaultX
werken (rp-id, https, extra adressen), met wat je doet als het niet klopt. Nooit een fout."""

from __future__ import annotations

from uuid import UUID

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import WebAuthnCredential
from app.services import doctor


async def _passkeys(monkeypatch, **changes) -> list[doctor.Finding]:
    s = get_settings()
    changes.setdefault("webauthn_rp_id", None)
    changes.setdefault("extra_origins", [])
    for key, value in changes.items():
        monkeypatch.setattr(s, key, value)
    async with get_sessionmaker()() as db:
        return await doctor.run_checks(db, s, only={"passkeys"})


async def _keys(admin) -> None:
    me = UUID((await admin.get("/api/v1/me")).json()["id"])
    async with get_sessionmaker()() as db:
        for i, scope in enumerate(("login", "vault", "vault", "unlock")):
            db.add(
                WebAuthnCredential(
                    user_id=me,
                    scope=scope,
                    name=f"Sleutel {i}",
                    credential_id=bytes([i]) * 16,
                    public_key=b"cose",
                    transports=[],
                )
            )
        await db.commit()


async def test_ok_with_the_domain_and_what_hangs_on_it(admin, monkeypatch):
    [f] = await _passkeys(monkeypatch, public_url="https://vaultx.example.com")
    assert (f.check, f.level) == ("passkeys", doctor.OK)
    assert "hangen aan vaultx.example.com en werken op https://vaultx.example.com" in f.message
    assert "nog geen beveiligingssleutels" in f.message

    await _keys(admin)
    [f] = await _passkeys(monkeypatch, public_url="https://vaultx.example.com")
    assert f.level == doctor.OK
    assert (
        "4 beveiligingssleutel(s) en passkey(s) (1 voor het VaultX-login, 1 om de kluis te ontgrendelen, "
        "2 voor de kluis)" in f.message
    )
    assert "opnieuw registreren" in f.message

    # Een hoger domein als rp-id: werkt ook op het adres eronder.
    [f] = await _passkeys(monkeypatch, public_url="https://vaultx.example.com", webauthn_rp_id="example.com")
    assert f.level == doctor.OK and "hangen aan example.com" in f.message


async def test_ip_address_only(admin, monkeypatch):
    [f] = await _passkeys(monkeypatch, public_url="https://192.0.2.10")
    assert f.level == doctor.INFO
    assert "enkel een IP-adres" in f.message and "authenticator-app" in f.message
    # Met sleutels die er al zijn: die werken nu niet.
    await _keys(admin)
    [f] = await _passkeys(monkeypatch, public_url="https://192.0.2.10")
    assert f.level == doctor.WARN and "die werken dan niet" in f.message
    [f] = await _passkeys(monkeypatch, public_url="https://vaultx.example.com", webauthn_rp_id="192.0.2.10")
    assert f.level == doctor.WARN and "VAULTX_WEBAUTHN_RP_ID is een IP-adres" in f.message


async def test_http_wrong_rp_id_and_no_dot(monkeypatch):
    [f] = await _passkeys(monkeypatch, public_url="http://vaultx.example.com")
    assert f.level == doctor.WARN
    assert "enkel over https" in f.message and "https://vaultx.example.com" in f.message

    [f] = await _passkeys(
        monkeypatch, public_url="https://vaultx.example.com", webauthn_rp_id="other.example.org"
    )
    assert f.level == doctor.WARN
    assert "past niet bij het adres van VaultX (vaultx.example.com)" in f.message
    assert "Laat VAULTX_WEBAUTHN_RP_ID leeg" in f.message

    found = await _passkeys(monkeypatch, public_url="http://testserver")
    assert [x.level for x in found] == [doctor.WARN, doctor.WARN]
    assert "geen punt" in found[1].message

    # localhost mag zonder https en zonder punt.
    [f] = await _passkeys(monkeypatch, public_url="http://localhost:8000")
    assert f.level == doctor.OK and "werken op http://localhost:8000" in f.message


async def test_extra_addresses_where_keys_do_not_work(monkeypatch):
    found = await _passkeys(
        monkeypatch,
        public_url="https://vaultx.example.com",
        extra_origins=[
            "https://192.0.2.10",
            "https://vaultx.lan",
            "http://vaultx.example.com:8080",
            "https://kluis.vaultx.example.com",
        ],
    )
    assert [x.level for x in found] == [doctor.OK, doctor.INFO]
    ok, info = found
    assert "werken op https://kluis.vaultx.example.com, https://vaultx.example.com" in ok.message
    assert info.message.startswith("Op deze extra adressen (VAULTX_EXTRA_ORIGINS) werken")
    assert "https://192.0.2.10 (een IP-adres)" in info.message
    assert "https://vaultx.lan (valt niet onder vaultx.example.com)" in info.message
    assert "http://vaultx.example.com:8080 (geen https)" in info.message
    assert "kluis.vaultx" not in info.message


def test_passkeys_is_a_known_check():
    assert "passkeys" in doctor.CHECKS
    assert doctor.parse_only("passkeys,klok") == {"passkeys", "klok"}
