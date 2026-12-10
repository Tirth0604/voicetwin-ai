import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings

_ph = PasswordHasher()
ALGO = "HS256"


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(hashed: str, password: str) -> bool:
    try:
        return _ph.verify(hashed, password)
    except VerifyMismatchError:
        return False


def create_token(user_id: uuid.UUID, kind: str, token_version: int) -> str:
    s = get_settings()
    ttl = (timedelta(minutes=s.access_token_minutes) if kind == "access"
           else timedelta(days=s.refresh_token_days))
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "typ": kind, "ver": token_version,
               "iat": now, "exp": now + ttl, "jti": uuid.uuid4().hex}
    return jwt.encode(payload, s.jwt_secret.get_secret_value(), algorithm=ALGO)


def decode_token(token: str, kind: str) -> dict:
    payload = jwt.decode(token, get_settings().jwt_secret.get_secret_value(), algorithms=[ALGO])
    if payload.get("typ") != kind:
        raise jwt.InvalidTokenError("wrong token type")
    return payload
