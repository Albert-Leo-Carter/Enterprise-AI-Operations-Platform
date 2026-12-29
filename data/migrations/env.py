"""Alembic migration environment for EAOP `eaop_data` (independent migration chain)."""

from __future__ import annotations

from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import attach_monorepo_packages, get_settings
from app.core.db import Base

attach_monorepo_packages()

import governance.models  # noqa: E402, F401
import integration.models  # noqa: E402, F401
import lineage.models  # noqa: E402, F401
import metadata.models  # noqa: E402, F401
import quality.models  # noqa: E402, F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
VERSION_TABLE = "alembic_version"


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
