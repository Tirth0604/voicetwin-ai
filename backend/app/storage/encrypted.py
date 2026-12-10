"""Encrypted blob store on local disk. Object keys are bound to ciphertext via AES-GCM AAD,
so a blob cannot be swapped under another key without failing decryption."""
import os
import uuid
from pathlib import Path

from app.core.config import get_settings
from app.security.crypto import decrypt, encrypt


def _path(key: str) -> Path:
    root = Path(get_settings().storage_dir).resolve()
    p = (root / key).resolve()
    if root not in p.parents:
        raise ValueError("invalid storage key")
    return p


def put(user_id: uuid.UUID, data_key: bytes, kind: str, data: bytes) -> str:
    key = f"{user_id}/{kind}/{uuid.uuid4().hex}.bin"
    p = _path(key)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(encrypt(data_key, data, key.encode()))
    os.replace(tmp, p)
    return key


def get(data_key: bytes, key: str) -> bytes:
    return decrypt(data_key, _path(key).read_bytes(), key.encode())


def delete(key: str) -> None:
    _path(key).unlink(missing_ok=True)


def delete_user(user_id: uuid.UUID) -> None:
    import shutil
    shutil.rmtree(_path(str(user_id)), ignore_errors=True)
