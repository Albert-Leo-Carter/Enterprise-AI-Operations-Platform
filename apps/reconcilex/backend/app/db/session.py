"""Async and Sync SQLAlchemy engine and session factories."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
import app.core.tenant  # noqa: F401  Ensure after_begin RLS event listener is registered


def _register_pg_pool_rls_hygiene(engine) -> None:
    """Defense-in-depth: guarantee pooled PG16 connections never carry stale RLS GUCs on checkin."""

    @event.listens_for(engine, "checkin")
    def _reset_rls_on_checkin(dbapi_connection, _connection_record) -> None:
        if dbapi_connection is None or getattr(engine.dialect, "name", "") != "postgresql":
            return
        try:
            cur = dbapi_connection.cursor()
            try:
                cur.execute("SELECT set_config('app.current_tenant_id', '', false)")
            finally:
                cur.close()
            # Explicitly return psycopg3/asyncpg connection to IDLE so pool_pre_ping never hits INTRANS
            if not getattr(dbapi_connection, "autocommit", False):
                dbapi_connection.commit()
        except Exception:
            try:
                dbapi_connection.rollback()
            except Exception:
                pass


def _build_async_engine() -> AsyncEngine:
    settings = get_settings()
    kwargs: dict = {"echo": False, "future": True}
    if not settings.DATABASE_URL.startswith("sqlite"):
        kwargs.update({"pool_pre_ping": True, "pool_size": 10, "max_overflow": 20, "pool_recycle": 1800})
    eng = create_async_engine(settings.DATABASE_URL, **kwargs)
    _register_pg_pool_rls_hygiene(eng.sync_engine)
    return eng


async_engine = _build_async_engine()
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

_is_sync_sqlite = get_settings().SYNC_DATABASE_URL.startswith("sqlite")
sync_connect_args = {"timeout": 30} if _is_sync_sqlite else {}
_sync_pool_kwargs: dict = {} if _is_sync_sqlite else {"pool_size": 10, "max_overflow": 20, "pool_recycle": 1800}
sync_engine = create_engine(
    get_settings().SYNC_DATABASE_URL,
    echo=False,
    future=True,
    pool_pre_ping=not _is_sync_sqlite,
    connect_args=sync_connect_args,
    **_sync_pool_kwargs,
)
_register_pg_pool_rls_hygiene(sync_engine)
SyncSessionLocal = sessionmaker(bind=sync_engine, class_=Session, expire_on_commit=False, autoflush=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
