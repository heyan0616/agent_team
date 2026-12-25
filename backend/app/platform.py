"""Runtime platform: the single composition root for the Phase 1 MVP.

All runtime components share one platform so tools, models, events, storage and
safety policy are wired exactly once. Tests may build an isolated platform by
passing a fresh workspace directory.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.core.config import ConfigManager, repo_root
from app.core.errors import AppError
from app.repositories.artifacts import ArtifactStore
from app.repositories.filesystem import (
    FilesystemConversationRepository,
    FilesystemDefinitionStore,
    FilesystemRunRepository,
)
from app.repositories.postgres import (
    PostgresDefinitionStore,
    PostgresRepository,
    PostgresRunRepository,
)
from app.repositories.scoped import ScopedConversationRepository, ScopedDefinitionStore, ScopedRunRepository
from app.runtime.agent_executor import AgentExecutor
from app.runtime.copilot_engine import CopilotCliEngine, resolve_agent_engine
from app.runtime.hive_engine import HiveEngine
from app.runtime.job_queue import create_job_queue
from app.runtime.langgraph_engine import LangGraphWorkflowEngine
from app.runtime.models import ModelRouter
from app.runtime.queue_worker import QueueWorker
from app.runtime.run_manager import RunManager
from app.runtime.skill_runtime import SkillRuntime
from app.runtime.tool_runtime import ToolRuntime
from app.runtime.workflow_engine import WorkflowEngine
from app.safety.guard import PathGuard

logger = logging.getLogger("nexus.platform")


class EventBus:
    """Small in-process pub/sub used to fan run events out to WebSockets.

    The durable event journal lives in the run repository. Subscribers are
    ephemeral: a reconnecting client replays from its last sequence.
    """

    def __init__(self) -> None:
        self._queues: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._conversation_queues: dict[str, set[asyncio.Queue]] = defaultdict(set)

    def publish(self, event: Any) -> None:
        run_id = getattr(event, "run_id", None)
        if not run_id:
            return
        for queue in list(self._queues.get(run_id, set())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # A slow observer must never block the runtime; it will catch
                # up from the REST journal using its last sequence.
                try:
                    queue.get_nowait()
                    queue.put_nowait(event)
                except Exception:  # pragma: no cover - defensive
                    pass

    def subscribe(self, run_id: str, maxsize: int = 1000) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._queues[run_id].add(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue) -> None:
        self._queues.get(run_id, set()).discard(queue)
        if run_id in self._queues and not self._queues[run_id]:
            self._queues.pop(run_id, None)

    # Conversations use the same primitive so specialist replies pushed by a
    # run can appear without polling. The API additionally supports polling.
    def publish_conversation(self, conversation_id: str, frame: dict[str, Any]) -> None:
        for queue in list(self._conversation_queues.get(conversation_id, set())):
            try:
                queue.put_nowait(frame)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait(frame)
                except Exception:  # pragma: no cover
                    pass

    def subscribe_conversation(self, conversation_id: str, maxsize: int = 200) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._conversation_queues[conversation_id].add(queue)
        return queue

    def unsubscribe_conversation(self, conversation_id: str, queue: asyncio.Queue) -> None:
        self._conversation_queues.get(conversation_id, set()).discard(queue)
        if conversation_id in self._conversation_queues and not self._conversation_queues[conversation_id]:
            self._conversation_queues.pop(conversation_id, None)


class Platform:
    """Instantiated once per API process (or per isolated test)."""

    def __init__(
        self,
        workspace_dir: Path | str | None = None,
        config_dir: Path | str | None = None,
        *,
        env: dict[str, str] | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> None:
        explicit_workspace = workspace_dir or os.environ.get("AVT_WORKSPACE_DIR") or os.environ.get("AVT_WORKSPACE")
        workspace = Path(explicit_workspace or repo_root() / "workspace")
        self.config = ConfigManager(workspace, Path(config_dir) if config_dir else None, env=env, overrides=overrides)
        if explicit_workspace:
            # An explicitly supplied workspace (tests, isolated instances, env)
            # wins over the repo-relative default in configs/storage.yaml.
            self.workspace = Path(explicit_workspace).expanduser().resolve()
        else:
            self.workspace = self.config.resolve_path(self.config.get("storage.definitions.root", "./workspace"))
        self.workspace.mkdir(parents=True, exist_ok=True)

        # Durable storage is opt-in: the filesystem remains the default local
        # adapter. Enabling postgres switches definitions + runs/events, or an
        # individual storage.*.backend may opt in separately.
        pg_enabled = bool(self.config.get("postgres.enabled", False))
        def_backend = str(self.config.get("storage.definitions.backend", "filesystem")).strip().lower()
        run_backend = str(self.config.get("storage.runtime_events.backend", "filesystem")).strip().lower()
        queue_enabled = bool(self.config.get("runtime.queue.enabled", False))
        queue_backend = str(self.config.get("runtime.queue.backend", "sqlite")).strip().lower()
        needs_postgres = pg_enabled or def_backend == "postgres" or run_backend == "postgres" or (
            queue_enabled and queue_backend == "postgres"
        )
        self.postgres: PostgresRepository | None = None
        if needs_postgres:
            connection_env = str(self.config.get("postgres.connection_env", "DATABASE_URL") or "DATABASE_URL")
            dsn = (
                str(self.config.get("postgres.dsn", "") or "")
                or os.environ.get(connection_env, "")
                or os.environ.get("DATABASE_URL", "")
            )
            if not dsn:
                raise AppError(
                    "postgres_unavailable",
                    f"PostgreSQL storage/queue is enabled but {connection_env} is not configured",
                    503,
                )
            self.postgres = PostgresRepository(dsn)
            self.postgres.ensure_schema()
        if pg_enabled or def_backend == "postgres":
            shared_defs = PostgresDefinitionStore(self.postgres)  # type: ignore[arg-type]
        else:
            shared_defs = FilesystemDefinitionStore(self.workspace)
        self.defs = ScopedDefinitionStore(self, shared_defs)
        if pg_enabled or run_backend == "postgres":
            shared_runs = PostgresRunRepository(self.postgres)  # type: ignore[arg-type]
        else:
            shared_runs = FilesystemRunRepository(self.workspace)
        self.runs = ScopedRunRepository(self, shared_runs)
        self.conversations = ScopedConversationRepository(self, FilesystemConversationRepository(self.workspace))
        self.artifacts = ArtifactStore(self.workspace)
        self.path_guard = PathGuard(self.workspace, self.config.section("safety"))
        self.bus = EventBus()
        self.model_router = ModelRouter(self.config)

        # Runtime components share this platform object.
        self.run_manager = RunManager(self)
        self.agent_engine = resolve_agent_engine(self.config)
        self.copilot_engine = CopilotCliEngine(self)
        self.tool_runtime = ToolRuntime(self)
        self.skill_runtime = SkillRuntime(self)
        self.agent_executor = AgentExecutor(self)
        runtime_kind = str(self.config.get("runtime.workflow_runtime", "langgraph")).strip().lower()
        if runtime_kind == "langgraph":
            try:
                self.workflow_engine = LangGraphWorkflowEngine(self)
            except Exception:  # pragma: no cover - dependency fallback
                logger.exception("LangGraph runtime unavailable; falling back to the native DAG runtime")
                self.workflow_engine = WorkflowEngine(self)
        else:
            self.workflow_engine = WorkflowEngine(self)
        self.hive_engine = HiveEngine(self)
        self.queue = create_job_queue(self)
        self.queue_worker = QueueWorker(self) if self.queue is not None else None

        # Assigned by app.services.* during bootstrap to avoid circular imports.
        self.services: Any = None
        self.scheduler: Any = None
        self.registry_service: Any = None
        self.run_service: Any = None
        self.conversation_service: Any = None
        self.schedule_service: Any = None
        self.system_service: Any = None
        self.security_service: Any = None
        self.webhook_service: Any = None
        self.mcp_service: Any = None
        self.memory_service: Any = None
        self.evaluation_service: Any = None
        self.started_at: str | None = None

    def reload_config(self) -> None:
        """Re-read config after preferences were persisted."""
        self.config.reload()
        # Rebuild the path guard with any safety changes.
        self.path_guard = PathGuard(self.workspace, self.config.section("safety"))

    async def shutdown(self) -> None:
        if self.scheduler is not None:
            try:
                await self.scheduler.shutdown()
            except Exception:  # pragma: no cover - defensive shutdown
                logger.exception("Scheduler shutdown failed")
        if self.queue_worker is not None:
            try:
                await self.queue_worker.stop(graceful=True)
            except Exception:  # pragma: no cover - defensive shutdown
                logger.exception("Queue worker shutdown failed")
        await self.run_manager.shutdown()
        if self.queue is not None:
            try:
                await self.queue.close()
            except Exception:  # pragma: no cover
                logger.exception("Queue close failed")
        close_engine = getattr(self.workflow_engine, "shutdown", None)
        if close_engine is not None:
            await close_engine()


_platform: Platform | None = None


def get_platform() -> Platform:
    """Return the process-wide platform (created lazily)."""
    global _platform
    if _platform is None:
        _platform = Platform()
    return _platform


def set_platform(platform: Platform | None) -> None:
    """Replace the process platform (used by bootstrap and tests)."""
    global _platform
    _platform = platform


def build_platform(
    workspace_dir: Path | str | None = None,
    config_dir: Path | str | None = None,
    *,
    env: dict[str, str] | None = None,
    overrides: dict[str, Any] | None = None,
) -> Platform:
    return Platform(workspace_dir, config_dir, env=env, overrides=overrides)
