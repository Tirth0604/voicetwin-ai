import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("VT_DATABASE_URL",
                      "postgresql+asyncpg://voicetwin:voicetwin@localhost:5432/voicetwin_test")
os.environ.setdefault("VT_ENV", "test")
os.environ.setdefault("VT_REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("VT_JWT_SECRET", "test-jwt-secret-0123456789abcdef-0123456789")
os.environ.setdefault("VT_MASTER_KEY", "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=")
# tests marked needs_groq check the opt-in cloud route and its accounting
os.environ.setdefault("VT_LLM_SIMPLE", "groq:openai/gpt-oss-20b")
os.environ.setdefault("VT_LLM_COMPLEX", "groq:openai/gpt-oss-120b")
os.environ.setdefault("VT_LLM_FALLBACKS", '["groq:openai/gpt-oss-20b", "local"]')

import httpx
import pytest

BACKEND = Path(__file__).resolve().parents[1]


def _alembic(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, check=True,
                   env=os.environ.copy(), capture_output=True)


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    _alembic("downgrade", "base")
    _alembic("upgrade", "head")
    yield


@pytest.fixture(autouse=True)
async def clean_state():
    from sqlalchemy import text

    from app.core.redis import get_redis
    from app.database.session import engine
    get_redis.cache_clear()  # redis connections are loop-bound; fresh client per test
    await get_redis().flushdb()
    async with engine.begin() as conn:
        await conn.execute(text(
            "TRUNCATE users, audit_logs, consent_records, api_usage_records, knowledge_documents, "
            "conversations, messages, sessions "
            "RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
async def client():
    from app.main import app
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def make_user(client, email="owner@example.com", password="correct horse battery"):
    r = await client.post("/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()
