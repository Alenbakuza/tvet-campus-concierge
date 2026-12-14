"""Field-level protection (section 6.1 "Sensitive fields", 10.3).

* AES-256-GCM for confidential values (message bodies, ticket text, phone numbers, cached status payloads).
  The ciphertext layout is: version byte | 12-byte nonce | ciphertext+tag. The data class is bound as
  associated data, so a value encrypted as one class cannot be decrypted as another.
* HMAC-SHA-256 blind index for equality lookup (phone number to identity) without decrypting.

In production the data key is a KMS-wrapped key fetched at start-up (ENCRYPTION_KEY_ID); here the key comes
from settings. Key rotation adds a new version byte and re-encrypts in the background.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION = b"\x01"


class FieldCipher:
    def __init__(self, data_key_b64: str, blind_index_key_b64: str) -> None:
        key = base64.b64decode(data_key_b64)
        if len(key) != 32:
            raise ValueError("data key must be 32 bytes")
        self._aead = AESGCM(key)
        self._bik = base64.b64decode(blind_index_key_b64)

    def encrypt(self, plaintext: str, data_class: str) -> bytes:
        nonce = os.urandom(12)
        return _VERSION + nonce + self._aead.encrypt(nonce, plaintext.encode("utf-8"), data_class.encode())

    def decrypt(self, blob: bytes | None, data_class: str) -> str | None:
        if blob is None:
            return None
        blob = bytes(blob)
        if blob[:1] != _VERSION:
            raise ValueError("unknown ciphertext version")
        nonce, ct = blob[1:13], blob[13:]
        return self._aead.decrypt(nonce, ct, data_class.encode()).decode("utf-8")

    def blind_index(self, value: str, purpose: str = "address") -> bytes:
        return hmac.new(self._bik, f"{purpose}:{value}".encode(), hashlib.sha256).digest()


def keyed_hash(key_b64: str, *parts: str) -> bytes:
    key = base64.b64decode(key_b64)
    return hmac.new(key, "\x1f".join(parts).encode(), hashlib.sha256).digest()


def constant_time_equal(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)
