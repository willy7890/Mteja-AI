from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# Global Async Engine
# statement_cache_size=0 disables asyncpg client-side prepared-statement
# caching. This is required for reliability behind pooled proxies
# (e.g. Neon pgBouncer) where a schema change would otherwise invalidate
# cached plans and surface as "cached statement plan is invalid" or
# intermittent asyncpg TimeoutError on subsequent requests.
engine = create_async_engine(
    settings.ASYNC_DATABASE_URL,
    echo=False,
    future=True,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_timeout=30,
    connect_args={
        "timeout": 30,
        "command_timeout": 60,
        "statement_cache_size": 0,
    },
)

# Async Session Factory
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI Dependency for providing AsyncSession instances."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()