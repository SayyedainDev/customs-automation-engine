"""Regression tests for Render Free Tier + Neon PostgreSQL deployment setup."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import yaml
from pytest import MonkeyPatch

from app.core.config import Settings, get_settings
from app.core.database import normalize_database_url
from app.services.customs_audit.checkpointer import _normalize_psycopg_dsn
from app.services.customs_chat import groq_support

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


def test_customs_chat_groq_model_defaults_and_reasoning_options(
    monkeypatch: MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None)
    assert settings.customs_chat_fast_model == "openai/gpt-oss-20b"
    assert settings.customs_chat_strong_model == "openai/gpt-oss-120b"
    assert settings.customs_chat_max_completion_tokens >= 1200

    recorded_calls: list[dict[str, object]] = []

    class _FakeCompletions:
        def create(self, **kwargs: object) -> SimpleNamespace:
            recorded_calls.append(dict(kwargs))
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))]
            )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=_FakeCompletions())
    )

    payload = groq_support.call_json(
        fake_client,  # type: ignore[arg-type]
        model="openai/gpt-oss-20b",
        system_prompt="sys",
        user_prompt="usr",
        max_completion_tokens=120,
        temperature=0.0,
    )
    assert payload == {"ok": True}
    assert recorded_calls[0]["max_completion_tokens"] == 600
    assert recorded_calls[0]["reasoning_effort"] == "low"

    groq_support.call_json(
        fake_client,  # type: ignore[arg-type]
        model="custom-non-reasoning-model",
        system_prompt="sys",
        user_prompt="usr",
        max_completion_tokens=120,
        temperature=0.0,
    )
    assert recorded_calls[1]["max_completion_tokens"] == 120
    assert "reasoning_effort" not in recorded_calls[1]

    monkeypatch.setenv("GROQ_API_KEY", "  gsk_trimmed_key_123 \n")
    get_settings.cache_clear()
    try:
        client = groq_support.get_groq_client()
        assert client.api_key == "gsk_trimmed_key_123"
    finally:
        get_settings.cache_clear()


def test_expanded_official_customs_sources_exist_and_are_packaged_for_docker() -> None:
    from app.services.regulatory.sources import discover_sources

    sources = discover_sources()
    assert len(sources) >= 27

    expected_pdfs = (
        "regulatory_data/raw/psw/single_declaration_import/psw_user_manual_single_declaration_imports.pdf",
        "regulatory_data/raw/fbr/export_facilitation_scheme/efs_rules_2021_updated_2026_06_17.pdf",
        "regulatory_data/raw/fbr/vehicles/fbr_import_of_vehicles_brochure_2020.pdf",
        "regulatory_data/raw/fbr/mobile_dirbs/cgo_01_2024_mobile_devices_dirbs.pdf",
        "regulatory_data/raw/fbr/fifth_schedule/fifth_schedule_customs_act_2026_27.pdf",
        "regulatory_data/raw/commerce/import_policy/import_policy_order_2022_sro_545_i_2022.pdf",
        "regulatory_data/raw/fbr/baggage/baggage_rules_2006_sro_666_i_2006.pdf",
        "regulatory_data/raw/fbr/export_sros/sro_209_i_2009_textile_duty_drawback_rates.pdf",
    )
    ignore_text = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    dockerfile = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    dockerfile_render = (REPO_ROOT / "backend" / "Dockerfile.render").read_text(
        encoding="utf-8"
    )
    for rel_path in expected_pdfs:
        assert (REPO_ROOT / rel_path).is_file(), f"Missing PDF: {rel_path}"
        assert (
            f"!{rel_path}" in ignore_text
            or "!regulatory_data/raw/psw/single_declaration_import/**" in ignore_text
        )
        assert rel_path in dockerfile
        assert rel_path in dockerfile_render

    for source in sources:
        assert source.path.exists(), f"Missing regulatory source: {source.path}"


def test_postgres_fts_stopwords_migration_016_and_compose_port_override() -> None:
    from app.services.regulatory.lexical_index import _to_tsquery_input

    assert (
        _to_tsquery_input("What is the allowance under SRO 666 or IOCO and DIRBS 2335?")
        == "allowance SRO 666 IOCO DIRBS 2335"
    )
    assert _to_tsquery_input("what is it") == "what is it"

    migration_016 = (
        REPO_ROOT / "backend" / "migrations" / "016_expand_fts_and_fix_shipment_fk.sql"
    ).read_text(encoding="utf-8")
    for required in (
        "DROP CONSTRAINT IF EXISTS chat_conversations_shipment_id_fkey",
        "DROP CONSTRAINT IF EXISTS assistant_conversations_shipment_id_fkey",
        "DROP CONSTRAINT IF EXISTS shipment_document_chunks_shipment_id_fkey",
        "coalesce(source_document, '')",
        "coalesce(sro_number, '')",
        "coalesce(section, '')",
    ):
        assert required in migration_016

    compose_text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${POSTGRES_HOST_PORT:-55432}:5432" in compose_text
    assert "CUSTOMS_OCR_EXECUTABLE: tesseract" in compose_text
    assert "GROQ_API_KEY: ${GROQ_API_KEY:-}" not in compose_text
