"""Regression tests for Render Free Tier + Neon PostgreSQL deployment setup."""

from __future__ import annotations

from pathlib import Path

import yaml

from app.core.database import normalize_database_url
from app.services.customs_audit.checkpointer import _normalize_psycopg_dsn

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_normalize_database_url_converts_cloud_postgres_schemes() -> None:
    assert (
        normalize_database_url("postgres://user:pass@ep-cool.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://user:pass@ep-cool.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql://user:pass@ep-cool.neon.tech/neondb")
        == "postgresql+psycopg://user:pass@ep-cool.neon.tech/neondb"
    )
    assert (
        normalize_database_url("postgresql+psycopg://user:pass@localhost:5432/cace")
        == "postgresql+psycopg://user:pass@localhost:5432/cace"
    )
    assert (
        normalize_database_url("sqlite:///./cace.sqlite3")
        == "sqlite:///./cace.sqlite3"
    )
    assert (
        normalize_database_url("sqlite+pysqlite:///:memory:")
        == "sqlite+pysqlite:///:memory:"
    )


def test_normalize_psycopg_dsn_strips_sqlalchemy_drivers_and_short_scheme() -> None:
    assert (
        _normalize_psycopg_dsn("postgres://user:pass@ep-cool.neon.tech/neondb")
        == "postgresql://user:pass@ep-cool.neon.tech/neondb"
    )
    assert (
        _normalize_psycopg_dsn("postgresql+psycopg://user:pass@ep-cool.neon.tech/neondb")
        == "postgresql://user:pass@ep-cool.neon.tech/neondb"
    )


def test_render_blueprint_and_slim_docker_configuration() -> None:
    blueprint = yaml.safe_load(
        (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    )
    assert isinstance(blueprint, dict)
    services = blueprint["services"]
    assert len(services) == 1
    svc = services[0]
    assert svc["runtime"] == "docker"
    assert svc["plan"] == "free"
    assert svc["dockerfilePath"] == "./backend/Dockerfile.render"
    assert svc["healthCheckPath"] == "/health"

    env_map = {item["key"]: item.get("value") for item in svc["envVars"]}
    assert env_map["REGULATORY_ENABLE_REAL_MODELS"] == "false"
    assert env_map["CUSTOMS_SERVE_FRONTEND"] == "true"
    assert env_map["CUSTOMS_ENABLE_DEMO_SAMPLES"] == "true"
    assert env_map["LANGGRAPH_CHECKPOINT_BACKEND"] == "postgres"

    reqs = (REPO_ROOT / "backend" / "requirements-render.txt").read_text(
        encoding="utf-8"
    )
    req_lines = {line.strip().lower() for line in reqs.splitlines() if line.strip()}
    assert any(line.startswith("psycopg-pool") for line in req_lines)
    assert not any("torch" in line for line in req_lines)
    assert not any("sentence-transformers" in line for line in req_lines)

    dockerfile = (REPO_ROOT / "backend" / "Dockerfile.render").read_text(
        encoding="utf-8"
    )
    assert "bootstrap_runtime_data.py" in dockerfile
    assert "synthetic_factory/clean_cotton_tshirts" in dockerfile
    assert "synthetic_factory/error_quantity_mismatch" in dockerfile
    assert "python -m scripts.bootstrap_runtime_data" in dockerfile

    ignore_lines = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "synthetic_factory/**" in ignore_lines
    assert "synthetic_factory" not in ignore_lines
    assert "!synthetic_factory/clean_cotton_tshirts/**" in ignore_lines
    assert "!synthetic_factory/error_quantity_mismatch/**" in ignore_lines
