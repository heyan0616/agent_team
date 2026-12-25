"""System status and the small online-editable configuration surface."""
from __future__ import annotations

import os
from typing import Any

from app import __version__
from app.core.errors import AppError, validation_error
from app.core.tenancy import app_root, current_scope

EDITABLE = {
    "runtime": ["demo_pacing_ms", "max_inline_payload_chars", "max_concurrent_runs"],
    "ui": ["theme", "reduce_motion"],
}


class SystemService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform

    def counts(self) -> dict[str, int]:
        p = self.platform
        return {
            "agents": len(p.defs.list("agents")),
            "skills": len(p.defs.list("skills")),
            "tools": len(p.defs.list("tools")),
            "workflows": len(p.defs.list("workflows")),
            "hives": len(p.defs.list("hives")),
            "schedules": len(p.defs.list("schedules")),
            "templates": len(p.defs.list("templates")),
            "runs": len(p.runs.list()),
            "conversations": len(p.conversations.list()),
        }

    def _artifact_count(self) -> int:
        root = self.platform.artifacts._active_root()
        if not root.exists():
            return 0
        count = 0
        for path in root.rglob("*.json"):
            try:
                import json

                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("id"):
                    count += 1
            except Exception:  # noqa: BLE001
                continue
        return count

    def status(self) -> dict[str, Any]:
        p = self.platform
        providers = p.model_router.provider_status()
        profiles = p.model_router.profile_status()
        runtime = p.config.section("runtime")
        runs = p.runs.list()
        active = 0
        for run in runs:
            if not p.run_service.summary(run).is_terminal:
                active += 1
        scheduler = p.scheduler
        scheduler_status: dict[str, Any] = {
            "running": bool(getattr(scheduler, "running", False)),
            "job_count": scheduler.job_count() if scheduler is not None else 0,
            "note": getattr(scheduler, "note", "In-process scheduler"),
            "enabled": bool(p.config.get("scheduler.enabled", True)),
        }
        scope = current_scope()
        storage_root = app_root(p.workspace, scope) if scope else p.workspace
        queue_cfg = runtime.get("queue") or {}
        if not isinstance(queue_cfg, dict):
            queue_cfg = {}
        definitions_backend = str(p.config.get("storage.definitions.backend", "filesystem"))
        runtime_events_backend = str(p.config.get("storage.runtime_events.backend", "filesystem"))
        return {
            "status": "ok",
            "app": {
                "name": p.config.get("app.name", "Crewvane"),
                "tagline": p.config.get("app.tagline", "Virtual Team OS"),
                "version": __version__,
                "checkpoint": "Phase 2G",
                "environment": p.config.get("app.environment", "local"),
            },
            "runtime": {
                "active_runs": active,
                "max_concurrent_runs": int(runtime.get("max_concurrent_runs", 3)),
                "demo": any(x.get("type") == "studio_demo" for x in providers),
                "demo_pacing_ms": int(runtime.get("demo_pacing_ms", 0)),
                "max_steps_per_run": int(runtime.get("max_steps_per_run", 80)),
                "max_model_calls_per_run": int(runtime.get("max_model_calls_per_run", 100)),
                "max_inline_payload_chars": int(runtime.get("max_inline_payload_chars", 8000)),
                "queue": {
                    "enabled": getattr(p, "queue", None) is not None,
                    "backend": queue_cfg.get("backend") if getattr(p, "queue", None) is not None else None,
                    "embedded_worker": bool(queue_cfg.get("embedded_worker", False)),
                    "worker_concurrency": int(queue_cfg.get("worker_concurrency", 1)),
                    "max_concurrent_jobs": int(queue_cfg.get("max_concurrent_jobs", 3)),
                },
            },
            "storage": {
                "type": definitions_backend,
                "definitions_backend": definitions_backend,
                "runtime_events_backend": runtime_events_backend,
                "workspace": str(storage_root),
                "artifact_count": self._artifact_count(),
                "writeable": os.access(storage_root, os.W_OK),
            },
            "agent_engine": p.copilot_engine.status(),
            "scheduler": scheduler_status,
            "providers": providers,
            "profiles": profiles,
            "counts": self.counts(),
            "limits": {
                "max_concurrent_runs": int(runtime.get("max_concurrent_runs", 3)),
                "max_steps_per_run": int(runtime.get("max_steps_per_run", 80)),
                "max_model_calls_per_run": int(runtime.get("max_model_calls_per_run", 100)),
                "default_step_timeout_seconds": int(runtime.get("default_step_timeout_seconds", 600)),
                "default_run_timeout_seconds": int(runtime.get("default_run_timeout_seconds", 1800)),
            },
        }

    def config_view(self) -> dict[str, Any]:
        p = self.platform
        eff = p.config.effective(redact=True)
        scope = current_scope()
        return {
            "config": eff["config"],
            "sources": eff["sources"],
            "config_dir": eff["config_dir"],
            "workspace_dir": str(p.workspace),
            "editable": EDITABLE,
            "online_editable": EDITABLE,
            "scope": {"tenant_id": scope.tenant_id, "app_id": scope.app_id} if scope else None,
            "preferences_path": str((app_root(p.workspace, scope) if scope else p.workspace) / "preferences.json"),
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict) or not patch:
            raise validation_error("Provide at least one editable setting")
        unknown_sections = set(patch) - set(EDITABLE)
        if unknown_sections:
            raise AppError(
                "config_not_online_editable",
                "These config sections cannot be edited online: " + ", ".join(sorted(unknown_sections)),
                400, {"keys": sorted(unknown_sections)},
            )
        if any(v is None for v in patch.values()):
            raise validation_error("Config sections must be objects")
        try:
            self.platform.config.update_preferences(patch)
        except ValueError as exc:
            raise validation_error(str(exc)) from exc
        # Wake queued workers so an increased limit takes effect immediately;
        # waiters re-read the live limit before acquiring a slot.
        self.platform.run_manager.notify_capacity_changed()
        return self.config_view()
