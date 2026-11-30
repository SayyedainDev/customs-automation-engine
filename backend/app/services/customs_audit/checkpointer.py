"""LangGraph checkpointer factory.

Production path: PostgreSQL (reuses ``CUSTOMS_DATABASE_URL``). If PostgreSQL is
explicitly selected, configuration or connection failures are raised instead of
silently changing durability semantics. SQLite remains an explicit local option.
In-memory checkpointing is only used for tests.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, cast

from app.core.config import get_settings

_PG_DRIVER_PREFIX = re.compile(r"^postgres(?:ql)?(?:\+[a-z0-9_]+)?://", re.IGNORECASE)


def _normalize_psycopg_dsn(database_url: str) -> str:
    """Convert SQLAlchemy or cloud postgres URLs into a ``postgresql://`` DSN for psycopg."""
    return _PG_DRIVER_PREFIX.sub("postgresql://", (database_url or "").strip(), count=1)


def _sqlite_saver(path: str) -> Any:
    from langgraph.checkpoint.sqlite import SqliteSaver

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, check_same_thread=False)
    try:
        saver = SqliteSaver(connection)
        saver.setup()
        return saver
    except Exception:
        connection.close()
        raise


def build_checkpointer() -> Any:
    """Return a checkpointer for the configured backend (never memory here)."""
    settings = get_settings()
    backend = settings.langgraph_checkpoint_backend.lower()

    if backend == "postgres":
        if not settings.database_url:
            raise RuntimeError(
                "CUSTOMS_DATABASE_URL is required for PostgreSQL checkpointing"
            )
        import psycopg
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row

        dsn = _normalize_psycopg_dsn(settings.database_url)
        try:
            from psycopg_pool import ConnectionPool  # type: ignore[import-not-found]
        except ImportError:
            connection = psycopg.connect(
                dsn,
                autocommit=True,
                prepare_threshold=0,
                row_factory=dict_row,
            )
            try:
                saver = PostgresSaver(connection)
                saver.setup()
                return saver
            except Exception:
                connection.close()
                raise

        pool = ConnectionPool(
            conninfo=dsn,
            min_size=1,
            max_size=5,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
            check=ConnectionPool.check_connection,
            open=True,
        )
        try:
            saver = PostgresSaver(cast(Any, pool))
            saver.setup()
            return saver
        except Exception:
            pool.close()
            raise

    if backend == "memory":
        # Explicitly requested (e.g. ephemeral dev); production should not use this.
        from langgraph.checkpoint.memory import InMemorySaver

        return InMemorySaver()

    if backend == "sqlite":
        return _sqlite_saver(settings.langgraph_checkpoint_path)
    raise ValueError(
        "LANGGRAPH_CHECKPOINT_BACKEND must be postgres, sqlite, or memory"
    )


def build_memory_checkpointer() -> Any:
    """In-memory checkpointer for tests only."""
    from langgraph.checkpoint.memory import InMemorySaver

    return InMemorySaver()
