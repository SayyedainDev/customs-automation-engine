from collections.abc import Generator
from functools import lru_cache
import re

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

_BARE_POSTGRES_PREFIX = re.compile(r"^postgres(?:ql)?://", re.IGNORECASE)


def normalize_database_url(database_url: str) -> str:
    """Normalize PostgreSQL URLs (e.g., Neon/Render ``postgres://``) to ``postgresql+psycopg://``."""
    stripped = (database_url or "").strip()
    if _BARE_POSTGRES_PREFIX.match(stripped):
        return _BARE_POSTGRES_PREFIX.sub("postgresql+psycopg://", stripped, count=1)
    return stripped


class Base(DeclarativeBase):
    """Base class shared by all SQLAlchemy database models."""


@lru_cache
def get_engine() -> Engine:
    database_url = get_settings().database_url
    if not database_url:
        raise RuntimeError(
            "CUSTOMS_DATABASE_URL is not configured. Copy .env.example to .env "
            "and provide your PostgreSQL connection URL."
        )
    normalized_url = normalize_database_url(database_url)
    if normalized_url.lower().startswith("sqlite"):
        return create_engine(
            normalized_url,
            pool_pre_ping=True,
            connect_args={"check_same_thread": False},
        )
    # Recycle pooled connections before Neon's 5-minute scale-to-zero timeout.
    return create_engine(normalized_url, pool_pre_ping=True, pool_recycle=240)


def get_db_session() -> Generator[Session, None, None]:
    """Provide one database session per request and always close it."""
    session_factory = sessionmaker(
        bind=get_engine(),
        autoflush=False,
        expire_on_commit=False,
    )
    with session_factory() as session:
        yield session


def create_tables() -> None:
    """Create tables for local development.

    A migration tool such as Alembic should replace this once schemas evolve.
    """
    from app import models  # noqa: F401 - imports models into Base.metadata

    Base.metadata.create_all(bind=get_engine())
