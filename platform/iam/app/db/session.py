"""Async and sync SQLAlchemy session factories for EAOP IAM."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
import app.core.rls  # noqa: F401  Ensure after_begin PG16 RLS listener is registered


def _build_async_engine() -> AsyncEngine:
    settings = get_settings()
    kwargs: dict = {"echo": False, "future": True}
    if not settings.DATABASE_URL.startswith("sqlite"):
        kwargs.update({"pool_pre_ping": True, "pool_size": 10, "max_overflow": 20})
    return create_async_engine(settings.DATABASE_URL, **kwargs)


async_engine = _build_async_engine()
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

_sync_url = get_settings().SYNC_DATABASE_URL
sync_connect_args = {"timeout": 30} if _sync_url.startswith("sqlite") else {}
sync_engine = create_engine(
    _sync_url,
    echo=False,
    future=True,
    pool_pre_ping=not _sync_url.startswith("sqlite"),
    connect_args=sync_connect_args,
)
SyncSessionLocal = sessionmaker(bind=sync_engine, class_=Session, expire_on_commit=False, autoflush=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
