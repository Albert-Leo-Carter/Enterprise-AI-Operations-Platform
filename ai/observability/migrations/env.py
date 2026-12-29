"""Alembic migration environment for EAOP M7 (`eaop_ai`, isolated `alembic_version_obs`)."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import get_settings
from app.core.db import Base
import app.models.observability  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
# Isolated version table so M3 (`alembic_version`), M4 (`alembic_version_agent`),
# M5 (`alembic_version_orch`), M6 (`alembic_version_rag_memory`), and M7 (`alembic_version_obs`)
# coexist cleanly in `eaop_ai`.
VERSION_TABLE = "alembic_version_obs"


def _resolve_url() -> str:
    env_url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get("SYNC_DATABASE_URL")
    if env_url:
        return env_url
    settings = get_settings()
    return settings.MIGRATION_DATABASE_URL or settings.SYNC_DATABASE_URL


def run_migrations_offline() -> None:
    context.configure(
        url=_resolve_url(),
        target_metadata=target_metadata,
        version_table=VERSION_TABLE,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    cfg = config.get_section(config.config_ini_section, {})
    cfg["sqlalchemy.url"] = _resolve_url()
    connectable = engine_from_config(cfg, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table=VERSION_TABLE,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
