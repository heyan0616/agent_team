"""Reserved PostgreSQL contract checks.

The default suite is completely offline. The live contract test only runs when
NEXUS_TEST_DATABASE_URL points at a disposable PostgreSQL database.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from app.platform import Platform
from app.repositories.postgres import PostgresRepository, schema_path
from app.services import bootstrap_services


def test_postgres_ddl_is_present_and_covers_phase_one_entities():
    path = schema_path()
    assert path.is_file()
    sql = path.read_text(encoding="utf-8")
    for table in (
        "definitions",
        "definition_versions",
        "templates",
        "schedules",
        "conversations",
        "messages",
        "runs",
        "run_events",
        "artifacts",
        "schema_migrations",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql
    assert "001_initial_schema" in sql


def test_postgres_dry_run_plan_never_connects():
    with tempfile.TemporaryDirectory() as td:
        platform = Platform(workspace_dir=Path(td) / "workspace")
        bootstrap_services(platform, seed=True)
        # A deliberately invalid DSN proves dry-run never attempts a connection.
        repo = PostgresRepository("postgresql://invalid.invalid/nexus?connect_timeout=1")
        plan = repo.import_definition_store(platform.defs, dry_run=True)
        assert plan["dry_run"] is True
        assert plan["schema_exists"] is True
        assert plan["definitions"]["agents"] == 8
        assert plan["definitions"]["workflows"] == 4
        assert plan["definitions"]["hives"] == 3
        assert plan["templates"] == 12
        assert any(item.startswith("workflows:") for item in plan["definition_ids"])


@pytest.mark.postgres
def test_postgres_live_contract():
    dsn = os.environ.get("NEXUS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("NEXUS_TEST_DATABASE_URL is not configured")
    pytest.importorskip("psycopg")
    with tempfile.TemporaryDirectory() as td:
        platform = Platform(workspace_dir=Path(td) / "workspace")
        bootstrap_services(platform, seed=True)
        repo = PostgresRepository(dsn)
        plan = repo.import_definition_store(platform.defs, dry_run=False)
        assert plan["imported"] is True
        imported = repo.list_definitions("agents")
        assert len(imported) == 8
