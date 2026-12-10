import base64

import pytest
from cryptography.exceptions import InvalidTag
from sqlalchemy import inspect, select

from app.database.session import engine
from app.models.entities import AuditLog, User
from app.security import crypto
from tests.conftest import make_user

EXPECTED_TABLES = {
    "users", "voice_profiles", "voice_samples", "consent_records", "speaker_embeddings",
    "sessions", "conversations", "messages", "knowledge_documents", "document_chunks",
    "model_configurations", "api_usage_records", "voice_evaluations", "latency_measurements",
    "audit_logs",
}


async def test_migration_creates_all_entities():
    async with engine.connect() as conn:
        tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        fks = await conn.run_sync(lambda c: inspect(c).get_foreign_keys("voice_samples"))
    assert EXPECTED_TABLES <= tables
    assert {fk["referred_table"] for fk in fks} == {"users", "voice_profiles"}


async def test_health_reports_postgres_and_redis(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json()["checks"] == {"postgres": "ok", "redis": "ok"}


async def test_register_login_me_refresh(client):
    tokens = await make_user(client)
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == "owner@example.com"
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200 and r.json()["access_token"]


async def test_password_is_hashed_and_data_key_wrapped(client):
    await make_user(client)
    async with engine.connect() as conn:
        row = (await conn.execute(select(User.password_hash, User.wrapped_data_key))).one()
    assert row.password_hash.startswith("$argon2")
    assert len(crypto.unwrap_data_key(row.wrapped_data_key)) == 32


async def test_duplicate_email_and_bad_password(client):
    await make_user(client)
    r = await client.post("/auth/register",
                          json={"email": "owner@example.com", "password": "another long pass"})
    assert r.status_code == 409
    r = await client.post("/auth/login", json={"email": "owner@example.com", "password": "wrong"})
    assert r.status_code == 401


async def test_short_password_rejected(client):
    r = await client.post("/auth/register", json={"email": "a@example.com", "password": "short"})
    assert r.status_code == 422


@pytest.mark.parametrize("header", [None, "Bearer garbage"])
async def test_protected_route_requires_valid_token(client, header):
    headers = {"Authorization": header} if header else {}
    assert (await client.get("/auth/me", headers=headers)).status_code == 401


async def test_refresh_token_cannot_be_used_as_access(client):
    tokens = await make_user(client)
    r = await client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"})
    assert r.status_code == 401


async def test_logout_all_revokes_tokens(client):
    tokens = await make_user(client)
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert (await client.post("/auth/logout-all", headers=h)).status_code == 204
    assert (await client.get("/auth/me", headers=h)).status_code == 401
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401


async def test_login_rate_limited(client):
    await make_user(client)
    codes = [(await client.post("/auth/login", json={"email": "owner@example.com",
                                                     "password": "wrong"})).status_code
             for _ in range(11)]
    assert codes[-1] == 429


async def test_audit_log_written(client):
    await make_user(client)
    async with engine.connect() as conn:
        actions = set((await conn.execute(select(AuditLog.action))).scalars())
    assert {"auth.register", "auth.login"} <= actions


def test_envelope_encryption_roundtrip_and_tamper():
    key = crypto.unwrap_data_key(crypto.new_wrapped_data_key())
    blob = crypto.encrypt(key, b"RIFF....WAVE", b"sample-1")
    assert b"WAVE" not in blob
    assert crypto.decrypt(key, blob, b"sample-1") == b"RIFF....WAVE"
    tampered = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(InvalidTag):
        crypto.decrypt(key, tampered, b"sample-1")
    with pytest.raises(InvalidTag):  # wrong associated data (e.g. swapped sample id)
        crypto.decrypt(key, blob, b"sample-2")
    assert len(base64.b64decode("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=")) == 32
