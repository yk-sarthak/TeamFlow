import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app import models  # noqa: F401  (registers every table on Base.metadata)
from app.core.config import settings
from app.db.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Allow overriding with `-x db_url=...` (used by tests); otherwise use DATABASE_URL.
db_url = context.get_x_argument(as_dictionary=True).get("db_url") or settings.async_database_url
config.set_main_option("sqlalchemy.url", db_url)

target_metadata = Base.metadata

# Postgres normalizes expression indexes (adds ::casts), so autogenerate always sees a
# spurious diff for the full-text index. It is managed by migration 0004; skip comparing it.
SKIP_COMPARE = {"ix_tasks_search"}


def include_name(name, type_, parent_names) -> bool:
    return not (type_ == "index" and name in SKIP_COMPARE)


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    return not (type_ == "index" and name in SKIP_COMPARE)


def run_migrations_offline() -> None:
    context.configure(
        url=db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_name=include_name,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    # Alembic's migration API is synchronous, so run it via run_sync on an async connection.
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
