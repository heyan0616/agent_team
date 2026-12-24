"""Service layer wiring. Call bootstrap_services once per Platform."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from app.services.consultant_service import ConsultantService
from app.services.conversation_service import ConversationService
from app.services.definition_service import DefinitionService
from app.services.evaluation_service import EvaluationService
from app.services.mcp_service import McpService
from app.services.memory_service import MemoryService
from app.services.run_service import RunService
from app.services.schedule_service import SchedulerRuntime, ScheduleService
from app.services.security_service import SecurityService
from app.services.system_service import SystemService
from app.services.webhook_service import WebhookService


def bootstrap_services(platform: Any, *, seed: bool = True, start_scheduler: bool = False) -> Any:
    """Create the service layer and seed definitions into an empty workspace."""
    if platform.services is not None:
        return platform.services
    security = SecurityService(platform)
    platform.security_service = security
    definitions = DefinitionService(platform)
    runs = RunService(platform)
    consultant = ConsultantService(platform)
    system = SystemService(platform)

    platform.registry_service = definitions
    platform.run_service = runs
    platform.system_service = system
    webhooks = WebhookService(platform)
    platform.webhook_service = webhooks
    mcp = McpService(platform)
    platform.mcp_service = mcp
    memory = MemoryService(platform)
    platform.memory_service = memory
    evaluations = EvaluationService(platform)
    platform.evaluation_service = evaluations
    platform.scheduler = SchedulerRuntime(platform)
    schedule = ScheduleService(platform)
    platform.schedule_service = schedule
    platform.services = SimpleNamespace(
        definitions=definitions, runs=runs, consultant=consultant, system=system,
        schedules=schedule, scheduler=platform.scheduler, security=security,
        webhooks=webhooks, mcp=mcp, memory=memory, evaluations=evaluations,
    )
    # ConversationService reads platform.services.consultant at construction.
    platform.conversation_service = ConversationService(platform)
    platform.services.conversations = platform.conversation_service

    if seed:
        try:
            definitions.seed()
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger("nexus.bootstrap").exception("Seeding definitions failed; continuing with empty workspace")
    return platform.services


__all__ = [
    "bootstrap_services", "DefinitionService", "RunService", "ConversationService",
    "ConsultantService", "ScheduleService", "SchedulerRuntime", "SystemService",
    "SecurityService", "WebhookService", "McpService", "MemoryService", "EvaluationService",
]
