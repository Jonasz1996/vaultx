"""Clientcrypto zoals de Bitwarden-clients die doen, voor tests (PBKDF2, EncString type 2).

Bewust los van de server- en frontendcode geschreven, zodat de tests een
onafhankelijke controle zijn van het formaat.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import padding, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ITERATIONS = 600_000


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def master_key(password: str, salt: str, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), iterations, 32)


def master_password_hash(mkey: bytes, password: str) -> str:
    return b64(hashlib.pbkdf2_hmac("sha256", mkey, password.encode(), 1, 32))


def stretch(mkey: bytes) -> tuple[bytes, bytes]:
    """HKDF-Expand (zonder extract) naar een enc- en mac-sleutel."""
    enc = hmac.new(mkey, b"enc\x01", hashlib.sha256).digest()
    mac = hmac.new(mkey, b"mac\x01", hashlib.sha256).digest()
    return enc, mac


def encrypt(plain: bytes, enc_key: bytes, mac_key: bytes) -> str:
    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    data = padder.update(plain) + padder.finalize()
    enc = Cipher(algorithms.AES(enc_key), modes.CBC(iv)).encryptor()
    ct = enc.update(data) + enc.finalize()
    mac = hmac.new(mac_key, iv + ct, hashlib.sha256).digest()
    return f"2.{b64(iv)}|{b64(ct)}|{b64(mac)}"


def decrypt(enc_string: str, enc_key: bytes, mac_key: bytes) -> bytes:
    assert enc_string.startswith("2.")
    iv, ct, mac = (base64.b64decode(x) for x in enc_string[2:].split("|"))
    assert hmac.compare_digest(hmac.new(mac_key, iv + ct, hashlib.sha256).digest(), mac)
    dec = Cipher(algorithms.AES(enc_key), modes.CBC(iv)).decryptor()
    padded = dec.update(ct) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(padded) + unpadder.finalize()


@dataclass
class Account:
    email: str
    password: str
    mkey: bytes
    user_key: bytes

    @property
    def password_hash(self) -> str:
        return master_password_hash(self.mkey, self.password)

    def enc(self, text: str) -> str:
        return encrypt(text.encode(), self.user_key[:32], self.user_key[32:])

    def enc_bytes(self, data: bytes) -> str:
        return encrypt(data, self.user_key[:32], self.user_key[32:])

    def dec(self, enc_string: str) -> str:
        return decrypt(enc_string, self.user_key[:32], self.user_key[32:]).decode()


def new_enrollment(email: str, password: str) -> tuple[Account, dict]:
    salt = email.strip().lower()
    mkey = master_key(password, salt)
    enc_key, mac_key = stretch(mkey)
    user_key = os.urandom(64)
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pkcs8 = private.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    spki = private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    account = Account(salt, password, mkey, user_key)
    payload = {
        "salt": salt,
        "kdf": 0,
        "kdf_iterations": ITERATIONS,
        "master_password_hash": account.password_hash,
        "user_key": encrypt(user_key, enc_key, mac_key),
        "public_key": b64(spki),
        "private_key": encrypt(pkcs8, user_key[:32], user_key[32:]),
    }
    return account, payload


def unwrap_user_key(mkey: bytes, enc_user_key: str) -> bytes:
    return decrypt(enc_user_key, *stretch(mkey))


def argon2_master_key(password: str, salt: str, iterations: int, memory_mib: int, parallelism: int) -> bytes:
    """Argon2id zoals de Bitwarden-clients: salt = SHA-256(e-mailadres), geheugen in KiB."""
    from argon2.low_level import Type, hash_secret_raw

    return hash_secret_raw(
        password.encode(),
        hashlib.sha256(salt.encode()).digest(),
        time_cost=iterations,
        memory_cost=memory_mib * 1024,
        parallelism=parallelism,
        hash_len=32,
        type=Type.ID,
    )


def wrap_user_key(mkey: bytes, user_key: bytes) -> str:
    return encrypt(user_key, *stretch(mkey))


__all__ = ["Account", "argon2_master_key", "new_enrollment", "unwrap_user_key", "wrap_user_key"]


# --- Gedeelde kluizen: organisatiesleutel per lid (EncString type 4, RSA-OAEP-SHA1) ---------


def wrap_for(public_key_b64: str, data: bytes) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding as apad

    pub = serialization.load_der_public_key(base64.b64decode(public_key_b64))
    ct = pub.encrypt(data, apad.OAEP(mgf=apad.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None))  # noqa: S303
    return "4." + b64(ct)


def unwrap_with(account: Account, private_key_enc: str, enc: str) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding as apad

    pkcs8 = decrypt(private_key_enc, account.user_key[:32], account.user_key[32:])
    priv = serialization.load_der_private_key(pkcs8, password=None)
    assert enc.startswith("4.")
    return priv.decrypt(  # type: ignore[union-attr]
        base64.b64decode(enc[2:]),
        apad.OAEP(mgf=apad.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None),  # noqa: S303
    )


# De EFF-lijst van 7776 woorden, in dezelfde volgorde als Bitwarden (wordlist.ts van de clients).
EFF_WORDS_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "vault" / "effWords.ts"


def fingerprint_phrase(user_id: str, public_key_b64: str) -> str:
    """Vingerafdrukzin zoals de Bitwarden-apps (backlog 187): HKDF-Expand met SHA-256(publieke sleutel)
    als sleutel en het gebruikers-id als info, dat getal (big-endian) dan telkens modulo de lijst."""
    text = EFF_WORDS_TS.read_text()
    words = text[text.index("const LIST = `") + len("const LIST = `") :].split("`", 1)[0].split()
    key_hash = hashlib.sha256(base64.b64decode(public_key_b64)).digest()
    rest = int.from_bytes(hmac.new(key_hash, user_id.encode() + b"\x01", hashlib.sha256).digest(), "big")
    out = []
    for _ in range(5):
        rest, index = divmod(rest, len(words))
        out.append(words[index])
    return "-".join(out)
