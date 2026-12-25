"""Tests for Phase 1 foundations: Alembic, prod settings, logging, /api/ready, and RSS probe."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import subprocess
import sys

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine

from app import models  # noqa: F401 - register all ORM models on Base.metadata
from app.core.config import Settings
from app.core.database import Base
from app.core.logging_config import JsonLogFormatter, redact_sensitive_text, request_id_var
from app.main import app
from app.services.customs_audit import factory

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
client = TestClient(app)


def test_alembic_upgrade_head_on_empty_db_and_no_autogenerate_diff(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fresh_alembic.sqlite3"
    db_url = f"sqlite+pysqlite:///{db_file}"

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")

    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine.connect() as conn:
            mc = MigrationContext.configure(
                conn,
                opts={
                    "target_metadata": Base.metadata,
                    "compare_type": False,
                    "include_object": lambda _obj, name, type_, _refl, _cmp: not (
                        type_ == "table" and name == "alembic_version"
                    ),
                },
            )
            diff = compare_metadata(mc, Base.metadata)
        assert diff == []
    finally:
        engine.dispose()


def test_settings_fail_fast_in_prod_without_postgres_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CUSTOMS_DATABASE_URL", raising=False)
    monkeypatch.delenv("ENV", raising=False)

    with pytest.raises(ValidationError, match="PostgreSQL URL"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            ENV="prod",
            database_url=None,
        )

    with pytest.raises(ValidationError, match="PostgreSQL URL"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            ENV="prod",
            database_url="sqlite+pysqlite:///local.db",
        )

    ok = Settings(
        _env_file=None,  # type: ignore[call-arg]
        ENV="prod",
        database_url="postgresql+psycopg://u:p@db.example:5432/cace",
    )
    assert ok.env == "prod"


def test_api_ready_reports_ready_and_fails_closed_on_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _HealthyService:
        def ping_checkpointer(self) -> None:
            return None

    class _DownService:
        def ping_checkpointer(self) -> None:
            raise RuntimeError("checkpointer down")

    monkeypatch.setattr(factory, "get_app_customs_audit_service", lambda: _HealthyService())
    ok_resp = client.get("/api/ready")
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["status"] == "ready"
    assert body["database"] == "connected"
    assert body["checkpointer"] == "ready"
    assert "commit" in body

    monkeypatch.setattr(factory, "get_app_customs_audit_service", lambda: _DownService())
    fail_resp = client.get("/api/ready")
    assert fail_resp.status_code == 503
    assert fail_resp.json() == {
        "detail": "The customs-audit workflow/checkpointer is unavailable."
    }


def test_json_log_formatter_includes_request_id_and_redacts_secrets() -> None:
    formatter = JsonLogFormatter()
    token = request_id_var.set("req-test-123")
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg=(
                "key=gsk_supersecretkey123 auth=Bearer tok_abc.def "
                "dsn=postgresql://user:supersecret@db.local:5432/cace"
            ),
            args=(),
            exc_info=None,
        )
        line = formatter.format(record)
    finally:
        request_id_var.reset(token)

    assert "\n" not in line
    payload = json.loads(line)
    assert payload["request_id"] == "req-test-123"
    assert payload["level"] == "INFO"
    assert "gsk_supersecretkey123" not in payload["message"]
    assert "tok_abc.def" not in payload["message"]
    assert "supersecret" not in payload["message"]
    assert "gsk_[REDACTED]" in payload["message"]
    assert "Bearer [REDACTED]" in payload["message"]
    assert redact_sensitive_text("password=my_pass") == "password=[REDACTED]"


def test_rss_probe_script_runs_and_reports_mib() -> None:
    proc = subprocess.run(  # noqa: S603 - fixed local script path
        [sys.executable, str(REPO_ROOT / "scripts" / "rss_probe.py"), "--json"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    payload = json.loads(proc.stdout.strip())
    assert payload["rss_mib"] > 0
    assert payload["within_budget"] is True
