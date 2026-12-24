from __future__ import annotations

from pathlib import Path

import yaml
from app.core.config import ConfigManager

ROOT = Path(__file__).resolve().parents[2]


def test_system_status_reports_runtime_storage_and_queue(env):
    body = env.get("/system/status").json()
    assert body["app"]["checkpoint"] == "Phase 2G"
    assert body["storage"]["type"] == "filesystem"
    assert body["storage"]["definitions_backend"] == "filesystem"
    assert body["storage"]["runtime_events_backend"] == "filesystem"
    assert body["runtime"]["queue"] == {
        "enabled": False,
        "backend": None,
        "embedded_worker": True,
        "worker_concurrency": 3,
        "max_concurrent_jobs": 0,
    }


def test_deployment_env_overrides(tmp_path: Path) -> None:
    config = ConfigManager(
        tmp_path,
        env={
            "AVT_POSTGRES_ENABLED": "true",
            "AVT_DEFINITIONS_BACKEND": "postgres",
            "AVT_RUNTIME_EVENTS_BACKEND": "postgres",
            "AVT_QUEUE_ENABLED": "true",
            "AVT_QUEUE_BACKEND": "redis",
            "AVT_QUEUE_EMBEDDED_WORKER": "false",
            "AVT_QUEUE_WORKER_CONCURRENCY": "2",
            "AVT_QUEUE_MAX_CONCURRENT_JOBS": "4",
            "AVT_REDIS_URL": "redis://redis:6379/0",
            "AVT_AUTH_ENABLED": "true",
        },
    )
    assert config.get("postgres.enabled") is True
    assert config.get("storage.definitions.backend") == "postgres"
    assert config.get("storage.runtime_events.backend") == "postgres"
    assert config.get("runtime.queue.enabled") is True
    assert config.get("runtime.queue.backend") == "redis"
    assert config.get("runtime.queue.embedded_worker") is False
    assert config.get("runtime.queue.worker_concurrency") == 2
    assert config.get("runtime.queue.max_concurrent_jobs") == 4
    assert config.get("runtime.queue.redis_url") == "redis://redis:6379/0"
    assert config.get("security.auth_enabled") is True
    assert config.effective()["sources"]["storage.definitions.backend"] == "env:AVT_DEFINITIONS_BACKEND"


def test_deployment_artifacts_and_compose_services() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert set(compose["services"]) == {"api", "worker"}
    assert compose["services"]["api"]["build"]["dockerfile"] == "Dockerfile"
    assert compose["services"]["api"]["healthcheck"]
    assert compose["services"]["api"]["environment"]["AVT_AUTH_ENABLED"] == "${AVT_AUTH_ENABLED:-false}"
    assert compose["services"]["worker"]["depends_on"]["api"]["condition"] == "service_healthy"
    assert compose["volumes"] == {"data": None}

    postgres = yaml.safe_load((ROOT / "docker-compose.postgres.yml").read_text(encoding="utf-8"))
    assert postgres["services"]["postgres"]["image"].startswith("postgres:")
    assert postgres["services"]["api"]["environment"]["AVT_DEFINITIONS_BACKEND"] == "postgres"
    assert postgres["services"]["worker"]["environment"]["AVT_QUEUE_BACKEND"] == "postgres"
    assert "pgdata" in postgres["volumes"]

    redis = yaml.safe_load((ROOT / "docker-compose.redis.yml").read_text(encoding="utf-8"))
    assert redis["services"]["redis"]["image"].startswith("redis:")
    assert redis["services"]["api"]["environment"]["AVT_QUEUE_BACKEND"] == "redis"
    assert "redisdata" in redis["volumes"]

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM node:22-alpine AS frontend" in dockerfile
    assert "FROM python:3.13-slim AS runtime" in dockerfile
    assert "frontend/dist" in dockerfile
    assert (ROOT / ".env.compose.example").is_file()
    assert (ROOT / "docker" / "entrypoint.sh").is_file()
