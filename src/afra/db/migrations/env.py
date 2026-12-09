"""Alembic environment for async SQLAlchemy databases."""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from dotenv import dotenv_values
from sqlalchemy import Connection, pool
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import async_engine_from_config

from afra.config import PROJECT_ROOT, load_environment
from afra.db.models import Base

load_environment()

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
runtime_url = os.getenv("AFRA_DATABASE_URL")
migration_url = os.getenv("AFRA_MIGRATION_DATABASE_URL")
if runtime_url and runtime_url.startswith("postgresql") and not migration_url:
    migration_url = dotenv_values(PROJECT_ROOT / ".env.migrations").get(
        "AFRA_MIGRATION_DATABASE_URL"
    )
    if not migration_url:
        raise RuntimeError("PostgreSQL migrations require separate migration credentials")
database_url = migration_url or runtime_url
if runtime_url and runtime_url.startswith("postgresql") and database_url and not database_url.startswith("postgresql"):
    raise RuntimeError("PostgreSQL migrations require a PostgreSQL migration target")
if database_url and database_url.startswith("postgresql"):
    try:
        target = make_url(database_url)
        runtime_target = make_url(runtime_url) if runtime_url else None
    except (ValueError, ArgumentError):
        raise RuntimeError("Invalid PostgreSQL migration configuration") from None
    if target.username == "afra_runtime" or (
        runtime_target
        and (
            target.get_backend_name() != "postgresql"
            or (target.host, target.port, target.database)
            != (runtime_target.host, runtime_target.port, runtime_target.database)
        )
    ):
        raise RuntimeError("PostgreSQL migration target or role is unsafe")
if database_url:
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata, literal_binds=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(config.get_section(config.config_ini_section, {}) or {}, prefix="sqlalchemy.", poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
