"""Async SQLAlchemy engine & session factory for EAOP M6 (`eaop_ai` with PG16 FORCE RLS)."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Session

from app.core.config import get_settings
from eaop_platform_core.rls import register_after_begin_rls_listener

# Ensure every PG16 transaction re-applies `app.current_tenant_id` automatically after commit/refresh
register_after_begin_rls_listener(Session)


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        is_sqlite = settings.DATABASE_URL.startswith("sqlite")
        connect_args = {"check_same_thread": False} if is_sqlite else {}
        pool_kwargs = (
            {}
            if is_sqlite
            else {"pool_size": 10, "max_overflow": 20, "pool_timeout": 5.0, "pool_recycle": 1800}
        )
        _engine = create_async_engine(
            settings.DATABASE_URL,
            echo=settings.DEBUG,
            pool_pre_ping=True,
            connect_args=connect_args,
            **pool_kwargs,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), class_=AsyncSession, expire_on_commit=False)
    return _session_factory


def reset_engine_for_tests(engine: AsyncEngine | None = None) -> None:
    global _engine, _session_factory
    _engine = engine
    _session_factory = (
        async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False) if engine is not None else None
    )


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session
