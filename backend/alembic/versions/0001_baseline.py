"""Baseline schema matching existing CACE SQLAlchemy models + Postgres FTS column.

Revision ID: 0001_baseline
Revises: None
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

from app import models  # noqa: F401 - register all ORM models on Base.metadata
from app.core.database import Base

# revision identifiers, used by Alembic.
revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PG_SEARCH_VECTOR_DDL = """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_name = 'regulatory_chunks'
          AND column_name = 'search_vector'
    ) THEN
        ALTER TABLE regulatory_chunks
            ADD COLUMN search_vector tsvector
            GENERATED ALWAYS AS (
                to_tsvector(
                    'english',
                    coalesce(source_document, '') || ' ' ||
                    coalesce(sro_number, '') || ' ' ||
                    coalesce(section, '') || ' ' ||
                    coalesce(text, '')
                )
            ) STORED;
    END IF;
END $$;
CREATE INDEX IF NOT EXISTS ix_regulatory_chunks_search_vector
    ON regulatory_chunks USING GIN (search_vector);
"""


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)
    if bind.dialect.name == "postgresql":
        bind.execute(text(_PG_SEARCH_VECTOR_DDL))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(text("DROP INDEX IF EXISTS ix_regulatory_chunks_search_vector"))
    Base.metadata.drop_all(bind=bind, checkfirst=True)
