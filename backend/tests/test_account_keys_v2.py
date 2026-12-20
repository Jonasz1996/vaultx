"""Bitwarden-v2-sleutels in accountKeys (token, sync): volledig of helemaal niet."""

from types import SimpleNamespace

from app.schemas.bitwarden import account_keys_json


def _account(v2=None):
    return SimpleNamespace(private_key="2.a|b|c", public_key="UEs=", account_keys_v2=v2)


def test_v1_account_has_only_the_encryption_key_pair():
    keys = account_keys_json(_account())
    assert set(keys) == {"publicKeyEncryptionKeyPair", "object"}
    assert "signedPublicKey" not in keys["publicKeyEncryptionKeyPair"]


def test_v2_blob_is_passed_on_like_bitwarden():
    v2 = {
        "signedPublicKey": "c2lnbmVk",
        "signatureKeyPair": {"wrappedSigningKey": "7.d3JhcA==", "verifyingKey": "dmVyaWZ5"},
        "securityState": {"securityState": "c3RhdGU=", "securityVersion": 2},
    }
    keys = account_keys_json(_account(v2))
    assert keys["publicKeyEncryptionKeyPair"]["signedPublicKey"] == "c2lnbmVk"
    assert keys["signatureKeyPair"] == {
        "wrappedSigningKey": "7.d3JhcA==",
        "verifyingKey": "dmVyaWZ5",
        "object": "signatureKeyPair",
    }
    assert keys["securityState"] == {"securityState": "c3RhdGU=", "securityVersion": 2}


def test_half_a_v2_blob_is_not_served():
    # Een app weigert een account met een signing key zonder security state (InconsistentState).
    keys = account_keys_json(_account({"signatureKeyPair": {"wrappedSigningKey": "7.x"}}))
    assert "signatureKeyPair" not in keys and "securityState" not in keys
