from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

_s = get_settings()
# tests drive the app from several event loops (pytest-asyncio and TestClient); pooled asyncpg
# connections are bound to one loop, so tests use NullPool
engine = (create_async_engine(_s.database_url, poolclass=NullPool) if _s.env == "test" else
          create_async_engine(_s.database_url, pool_pre_ping=True, pool_size=10))
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
