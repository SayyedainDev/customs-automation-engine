"""Alembic migration environment for CACE."""

from __future__ import annotations

from logging.config import fileConfig
from pathlib import Path
import sys
from typing import Any

from alembic import context
from sqlalchemy import engine_from_config, pool

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app import models  # noqa: E402, F401 - register all ORM models on Base.metadata
from app.core.config import get_settings  # noqa: E402
from app.core.database import Base, normalize_database_url  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

#: Tables managed outside SQLAlchemy ORM (legacy migration tracker & LangGraph checkpointer).
_EXCLUDED_TABLES = frozenset(
    {
        "schema_migrations",
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoint_migrations",
    }
)
#: PostgreSQL-only generated FTS column/index managed via raw SQL in migrations.
_EXCLUDED_COLUMNS = frozenset({("regulatory_chunks", "search_vector")})
_EXCLUDED_INDEXES = frozenset({("regulatory_chunks", "ix_regulatory_chunks_search_vector")})


def include_object(
    obj: Any,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: Any,
) -> bool:
    del reflected, compare_to
    if type_ == "table" and name in _EXCLUDED_TABLES:
        return False
    if type_ == "column" and name is not None:
        table_name = getattr(getattr(obj, "table", None), "name", None)
        if (table_name, name) in _EXCLUDED_COLUMNS:
            return False
    if type_ == "index" and name is not None:
        table_name = getattr(getattr(obj, "table", None), "name", None)
        if (table_name, name) in _EXCLUDED_INDEXES:
            return False
    return True


def _resolved_url() -> str:
    configured = (config.get_main_option("sqlalchemy.url") or "").strip()
    if configured:
        return normalize_database_url(configured)
    raw = get_settings().database_url
    if not raw:
        raise RuntimeError(
            "CUSTOMS_DATABASE_URL is not configured for Alembic migrations."
        )
    return normalize_database_url(raw)


def run_migrations_offline() -> None:
    url = _resolved_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    url = _resolved_url()
    section["sqlalchemy.url"] = url
    connect_args = {"check_same_thread": False} if url.lower().startswith("sqlite") else {}

    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            compare_type=not url.lower().startswith("sqlite"),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
