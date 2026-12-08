"""De vingerafdrukzin van de testhelper (bw_crypto) tegen de testvector van Bitwarden zelf (backlog 187).

De webkluis rekent de zin in de browser uit (frontend/src/vault/crypto.ts, met dezelfde vector in
fingerprint.test.ts); de e2e-tests vergelijken wat ze tonen met deze onafhankelijke berekening.
"""

from __future__ import annotations

from tests.bw_crypto import fingerprint_phrase

# bitwarden-crypto 3.0.0 (de SDK van de Bitwarden-apps), src/fingerprint.rs, test_fingerprint.
BW_USER = "a09726a0-9590-49d1-a5f5-afe300b6a515"
BW_KEY = (
    "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAuyYs8W7NWf0Zv35Ueco93730dtRKi4Jhc6Snar+86drE+ruSfaCWMcbgsAoAj2Pm6KAz"
    "aJrTIVCqBERQ23OncpzjfcGAeyf+v3w/gSw/EjihMJ4AG5ICY4hLFYcGdgwa+7is+TVO0i6PEWjKQa3l2+mQo2XY7pg2ngHDMssV4gxSqq+qoBX3"
    "+FBhewCYdOV+3cebwsAzz7HwoFTxKViwNW8crbHonhZPhZgfIAzEkzo5MvzQg5azhLKW6vuPfaOQFC5HqPykVnh8OPzO0uzUi3+97CguAu4N2Cgw"
    "VYXltZuw2fGamdVw3kjbxQPbOE1tL0j7gyTwYKkfUl2m8gMh1QIDAQAB"
)


def test_same_phrase_as_bitwarden() -> None:
    assert fingerprint_phrase(BW_USER, BW_KEY) == "turban-deftly-anime-chatroom-unselfish"


def test_phrase_depends_on_user() -> None:
    assert fingerprint_phrase(BW_USER.replace("a0", "b0", 1), BW_KEY) != fingerprint_phrase(BW_USER, BW_KEY)
