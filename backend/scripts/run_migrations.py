"""Run Alembic migrations safely under a PostgreSQL advisory lock.

On pre-Alembic databases (where ``document_uploads`` exists but
``alembic_version`` does not), this script applies any remaining legacy SQL
files from ``backend/migrations`` first, then stamps ``0001_baseline`` instead
of recreating existing tables. New databases run ``alembic upgrade head`` from
scratch.

Usage::

    python -m scripts.run_migrations
    python -m scripts.run_migrations --stamp-baseline
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.core.database import get_engine, normalize_database_url
from scripts.apply_migrations import apply_migrations as apply_legacy_sql_migrations

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_ALEMBIC_INI = _BACKEND_DIR / "alembic.ini"
_BASELINE_REVISION = "0001_baseline"
#: Fixed 64-bit integer key scoped to CACE migrations so concurrent deploys serialize cleanly.
_MIGRATION_ADVISORY_LOCK_ID = 73_829_145


def _alembic_config(database_url: str | None = None) -> Config:
    cfg = Config(str(_ALEMBIC_INI))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    if database_url:
        cfg.set_main_option("sqlalchemy.url", normalize_database_url(database_url))
    return cfg


def run_migrations(
    *,
    database_url: str | None = None,
    stamp_baseline_only: bool = False,
) -> str:
    """Serialize migrations across replicas via Postgres advisory lock."""
    engine = get_engine()
    is_postgres = engine.dialect.name == "postgresql"
    cfg = _alembic_config(database_url)

    with engine.connect() as lock_conn:
        if is_postgres:
            lock_conn.execute(
                text("SELECT pg_advisory_lock(:lock_id)"),
                {"lock_id": _MIGRATION_ADVISORY_LOCK_ID},
            )
            lock_conn.commit()
        try:
            inspector = inspect(lock_conn)
            has_alembic = inspector.has_table("alembic_version")
            has_existing_app_schema = inspector.has_table("document_uploads")

            if stamp_baseline_only:
                command.stamp(cfg, _BASELINE_REVISION)
                return f"stamped:{_BASELINE_REVISION}"

            if has_existing_app_schema and not has_alembic:
                apply_legacy_sql_migrations()
                command.stamp(cfg, _BASELINE_REVISION)

            command.upgrade(cfg, "head")
            return "upgraded:head"
        finally:
            if is_postgres:
                try:
                    lock_conn.execute(
                        text("SELECT pg_advisory_unlock(:lock_id)"),
                        {"lock_id": _MIGRATION_ADVISORY_LOCK_ID},
                    )
                    lock_conn.commit()
                except Exception as exc:  # noqa: BLE001
                    logging.getLogger(__name__).warning(
                        "Failed to release migration advisory lock: %s", exc
                    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stamp-baseline",
        action="store_true",
        help="Stamp an existing database at 0001_baseline without running DDL.",
    )
    args = parser.parse_args()
    outcome = run_migrations(stamp_baseline_only=args.stamp_baseline)
    print(f"migrations: {outcome}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
