"""Envelope encryption: each user has a random 256-bit data key, stored wrapped by the master key.
Audio files and speaker embeddings are AES-256-GCM encrypted with the user's data key."""
import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

_NONCE = 12


def _master() -> bytes:
    key = base64.b64decode(get_settings().master_key.get_secret_value())
    if len(key) != 32:
        raise ValueError("VT_MASTER_KEY must be 32 bytes, base64-encoded")
    return key


def encrypt(key: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    nonce = os.urandom(_NONCE)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def decrypt(key: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    return AESGCM(key).decrypt(blob[:_NONCE], blob[_NONCE:], aad)


def new_wrapped_data_key() -> bytes:
    return encrypt(_master(), AESGCM.generate_key(bit_length=256), b"data-key")


def unwrap_data_key(wrapped: bytes) -> bytes:
    return decrypt(_master(), wrapped, b"data-key")
