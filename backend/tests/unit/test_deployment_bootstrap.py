"""Deployment bootstrap remains aligned with the documented database setup."""

from pathlib import Path


def test_docker_bootstrap_packages_and_runs_migrations_before_uvicorn() -> None:
    dockerfile = Path(__file__).resolve().parents[2] / "Dockerfile"
    source = dockerfile.read_text(encoding="utf-8")

    assert "COPY backend/alembic.ini ./alembic.ini" in source
    assert "COPY backend/alembic ./alembic" in source
    assert (
        "COPY backend/scripts/apply_migrations.py "
        "./scripts/apply_migrations.py"
    ) in source
    assert (
        "COPY backend/scripts/run_migrations.py "
        "./scripts/run_migrations.py"
    ) in source
    command = next(line for line in source.splitlines() if line.startswith("CMD "))
    assert command.index("python -m scripts.run_migrations") < command.index(
        "python -m scripts.bootstrap_runtime_data"
    )
    assert command.index("python -m scripts.bootstrap_runtime_data") < command.index(
        "python -m uvicorn"
    )
