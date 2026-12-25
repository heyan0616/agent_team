from __future__ import annotations

import asyncio
import copy
import logging
from datetime import datetime
from typing import Any

from app.core.auth import current_principal
from app.core.errors import AppError, conflict, not_found
from app.core.tenancy import GENERAL_SCOPE, Scope, app_root, current_scope, use_scope
from app.core.utils import snippet, utcnow
from app.domain.models import (
    ACTIVE_STATUSES,
    TERMINAL_STATUSES,
    Actor,
    Agent,
    Approval,
    ApprovalDecision,
    ApprovalStatus,
    Artifact,
    Hive,
    OrchestrationType,
    Run,
    RunControl,
    RunCreate,
    RunEvent,
    RunStatus,
    Step,
    StepStatus,
    Workflow,
)

logger = logging.getLogger("nexus.run_manager")


class RunCancelled(Exception):
    """Raised cooperatively when the user cancels a run."""


class RunManager:
    def __init__(self, platform: Any):
        self.platform = platform
        self.store = platform.runs
        self.bus = platform.bus
        self.config = platform.config
        self.workspace = platform.workspace
        self._tasks: dict[str, asyncio.Task] = {}
        self._resume_events: dict[str, asyncio.Event] = {}
        self._paused: set[str] = set()
        self._cancel_requested: set[str] = set()
        self._approval_waiters: dict[str, asyncio.Event] = {}
        self._input_waiters: dict[str, dict[str, Any]] = {}
        self._done_events: dict[str, asyncio.Event] = {}
        # Dynamic concurrency gate: the limit is re-read from live config on
        # every acquisition, so increasing it online wakes queued work.
        self._active_runs = 0
        self._capacity_waiters: set[asyncio.Event] = set()
        self._closed = False
        self._recovery_done = False
        self._control_next_check: dict[str, float] = {}
        self._aux_tasks: set[asyncio.Task] = set()

    async def _acquire_slot(self) -> None:
        while True:
            limit = max(1, int(self.config.get("runtime.max_concurrent_runs", 3)))
            if self._active_runs < limit:
                self._active_runs += 1
                return
            waiter = asyncio.Event()
            self._capacity_waiters.add(waiter)
            try:
                await waiter.wait()
            finally:
                self._capacity_waiters.discard(waiter)

    def _release_slot(self) -> None:
        self._active_runs = max(0, self._active_runs - 1)
        self.notify_capacity_changed()

    def notify_capacity_changed(self) -> None:
        """Called after live config changes; waiters re-check the current limit."""
        for waiter in list(self._capacity_waiters):
            waiter.set()

    async def recover_after_restart(self) -> dict[str, int]:
        """Reconcile runs that were active when the previous process stopped.

        A workflow run whose checkpoint belongs to the current runtime can be
        resumed from its last completed graph step.  Runs with no compatible
        checkpoint (other orchestration types, other runtime, legacy snapshots)
        are failed explicitly so a restart never leaves an active ghost run.
        """
        if self._recovery_done:
            return {"resumed": 0, "paused": 0, "failed": 0}
        self._recovery_done = True
        summary = {"resumed": 0, "paused": 0, "failed": 0}
        for run in list(self.store.list()):
            if run.status not in ACTIVE_STATUSES:
                continue
            outcome = await self._recover_active_run(run, cause="restart", schedule_task=True)
            if outcome:
                summary[outcome] += 1
        return summary

    async def _recover_active_run(self, run: Run, *, cause: str, schedule_task: bool) -> str | None:
        """Repair one interrupted active run after restart or lease loss.

        Only LangGraph workflows with a checkpoint from the current runtime can
        resume.  Everything else is failed explicitly; a resumed workflow is
        requeued (or kept paused) so a worker can claim it again.
        """
        if cause == "restart":
            interrupted = "Interrupted by a server restart before this run completed."
            interrupted_step = "Interrupted by a server restart before this step completed."
            approval_note = "Run interrupted by a server restart"
            recovered_summary = "Run recovered from its last checkpoint after a server restart"
            code = "interrupted_by_restart"
        else:
            interrupted = "Interrupted when its worker lease expired before this run completed."
            interrupted_step = "Interrupted after its worker lease expired before this step completed."
            approval_note = "Run interrupted after its worker lease expired"
            recovered_summary = "Run recovered from its last checkpoint after its worker lease expired"
            code = "worker_lease_expired"
        now = utcnow()
        snap = run.definition_snapshot or {}
        engine = self.platform.workflow_engine
        runtime = getattr(engine, "runtime_name", "legacy")
        can_resume = bool(getattr(engine, "supports_resume", False))
        resumable = (
            run.orchestration_type == OrchestrationType.WORKFLOW
            and can_resume
            and snap.get("_runtime") == runtime
        )
        if not resumable:
            run.status = RunStatus.FAILED
            run.error = interrupted
            run.finished_at = now
            self._apply_terminal_metrics(run)
            run.updated_at = now
            run.current_step_id = None
            run.waiting_for = None
            for approval in run.approvals:
                if approval.status == ApprovalStatus.PENDING:
                    approval.status = ApprovalStatus.CANCELLED
                    approval.decided_at = now
                    approval.decision_note = approval_note
            for step in run.steps:
                if step.status in (StepStatus.PENDING, StepStatus.RUNNING, StepStatus.WAITING):
                    step.status = StepStatus.FAILED
                    step.finished_at = step.finished_at or now
            self._emit(
                run.id, "run.failed", status=RunStatus.FAILED.value,
                summary=run.error,
                payload={"error": run.error, "code": code, "details": {"resumable": False}},
            )
            self.store.save(run)
            self._dispatch_outbound(run.id, "run.failed")
            return "failed"

        previous_status = run.status
        was_paused = previous_status == RunStatus.PAUSED
        # Pending approvals cannot outlive their worker; the approval node
        # re-requests approval when the graph resumes.
        for approval in run.approvals:
            if approval.status == ApprovalStatus.PENDING:
                approval.status = ApprovalStatus.CANCELLED
                approval.decided_at = now
                approval.decision_note = approval_note
        # Any in-flight step is re-executed by the resumed graph node.
        for step in run.steps:
            if step.status in (StepStatus.PENDING, StepStatus.RUNNING, StepStatus.WAITING):
                step.status = StepStatus.FAILED
                step.error = interrupted_step
                step.finished_at = step.finished_at or now
        run.status = RunStatus.PAUSED if was_paused else RunStatus.QUEUED
        run.finished_at = None
        run.error = None
        run.waiting_for = None
        run.current_step_id = None
        run.updated_at = now
        self._emit(
            run.id, "run.recovered", status=run.status.value,
            summary=recovered_summary,
            payload={
                "previous_status": previous_status.value,
                "paused": was_paused,
                "resumed_from_checkpoint": True,
                "cause": code,
            },
        )
        self.store.save(run)
        resume_event = asyncio.Event()
        self._resume_events[run.id] = resume_event
        self._done_events[run.id] = asyncio.Event()
        if was_paused:
            self._paused.add(run.id)
        else:
            self._paused.discard(run.id)
            resume_event.set()
        self._cancel_requested.discard(run.id)
        if schedule_task:
            loop = asyncio.get_running_loop()
            self._tasks[run.id] = loop.create_task(
                self._execute(run.id), name=f"nexus-run-{run.id}-recovered",
            )
        return "paused" if was_paused else "resumed"

    # ── start / execute ──────────────────────────────────────────────────

    async def start(self, request: RunCreate) -> Run:
        if self._closed:
            raise AppError("shutting_down", "The runtime is shutting down", 503)
        principal = current_principal()
        workspace_id = principal.workspace_id if principal is not None else "ws_default"
        scope = current_scope() or Scope(GENERAL_SCOPE, GENERAL_SCOPE)
        if request.idempotency_key:
            for existing in self.store.list():
                if (
                    existing.idempotency_key == request.idempotency_key
                    and existing.workspace_id == workspace_id
                    and existing.tenant_id == scope.tenant_id
                    and existing.app_id == scope.app_id
                ):
                    return existing
        target, kind = self._resolve_target(request)
        self._validate_target(target, kind)
        snapshot = self._snapshot(target)
        snapshot["_runtime"] = getattr(self.platform.workflow_engine, "runtime_name", "legacy")
        input_data = copy.deepcopy(getattr(target, "default_input", {}) or {})
        input_data.update(copy.deepcopy(request.input or {}))
        task = (request.task or "").strip()
        if not task:
            task = str(input_data.get("task") or "").strip()
        if kind == OrchestrationType.AGENT and not task:
            raise AppError("task_required", "Describe the task before starting an agent run", 400)
        if kind == OrchestrationType.HIVE and not task:
            raise AppError("task_required", "Describe the team goal before starting a HIVE run", 400)
        if kind == OrchestrationType.WORKFLOW and not task:
            task = str(input_data.get("task") or getattr(target, "description", "") or getattr(target, "name", "Workflow run"))
        # The effective task is authoritative: a target's default_input task must
        # never shadow the task the user (or schedule) supplied for this run.
        input_data["task"] = task
        run = Run(
            title=request.title or f"{getattr(target, 'name', 'Run')} · {snippet(task, 46)}",
            orchestration_type=kind,
            target_id=target.id,
            target_slug=getattr(target, "slug", ""),
            target_name=getattr(target, "name", ""),
            target_version=int(getattr(target, "version", 1) or 1),
            status=RunStatus.QUEUED,
            task=task,
            input=input_data,
            definition_snapshot=snapshot,
            source=request.source or "manual",
            idempotency_key=request.idempotency_key,
            model_provider=self._primary_provider(snapshot),
            workspace_id=workspace_id,
            created_by=principal.user_id if principal is not None else "",
            tenant_id=scope.tenant_id,
            app_id=scope.app_id,
        )
        self.store.save(run)
        self._resume_events[run.id] = asyncio.Event()
        self._resume_events[run.id].set()
        self._done_events[run.id] = asyncio.Event()
        self._emit(run.id, "run.created", summary=f"Run created for {run.target_name}",
                   payload={"orchestration_type": kind.value, "target": run.target_name})
        self._emit(run.id, "run.queued", summary="Waiting for an execution slot",
                   payload={"status": RunStatus.QUEUED.value})
        await self._schedule_run(run.id, idempotency_key=request.idempotency_key or run.id)
        return run

    def _queue_mode(self) -> bool:
        return getattr(self.platform, "queue", None) is not None

    async def _schedule_run(self, run_id: str, *, idempotency_key: str | None = None) -> None:
        queue = getattr(self.platform, "queue", None)
        if queue is None:
            loop = asyncio.get_running_loop()
            self._tasks[run_id] = loop.create_task(self._execute(run_id), name=f"nexus-run-{run_id}")
            return
        max_attempts = max(1, int(self.config.get("runtime.queue.max_attempts", 3) or 3))
        run = self.store.get(run_id)
        payload = {"run_id": run_id}
        if run is not None:
            payload.update({"tenant_id": run.tenant_id, "app_id": run.app_id})
        await queue.enqueue(
            "run.execute",
            run_id,
            payload=payload,
            idempotency_key=idempotency_key or run_id,
            max_attempts=max_attempts,
            tenant_id=run.tenant_id if run is not None else None,
            app_id=run.app_id if run is not None else None,
        )

    def _resolve_target(self, request: RunCreate) -> tuple[Any, OrchestrationType]:
        kind = request.orchestration_type
        plural = {OrchestrationType.AGENT: "agents", OrchestrationType.WORKFLOW: "workflows", OrchestrationType.HIVE: "hives"}[kind]
        target = None
        if request.target_id:
            target = self.platform.defs.get(plural, request.target_id)
        elif request.target_slug:
            target = self.platform.defs.by_slug(plural, request.target_slug)
        if target is None:
            ident = request.target_id or request.target_slug or "(missing)"
            raise not_found(kind.value, ident)
        return target, kind

    def _validate_target(self, target: Any, kind: OrchestrationType) -> None:
        if getattr(target, "enabled", True) is False:
            raise conflict("definition_disabled", "This definition is disabled")
        if kind == OrchestrationType.WORKFLOW:
            validation = self.platform.workflow_engine.validate(target)
            if not validation["valid"]:
                raise AppError("invalid_workflow", "Workflow validation failed", 422, validation)
        elif kind == OrchestrationType.HIVE:
            validation = self.platform.hive_engine.validate(target)
            if not validation["valid"]:
                raise AppError("invalid_hive", "HIVE validation failed", 422, validation)

    def _snapshot(self, target: Any) -> dict[str, Any]:
        snapshot = target.model_dump(mode="json")
        agents: dict[str, Any] = {}
        tools: dict[str, Any] = {}
        skills: dict[str, Any] = {}
        workflows: dict[str, Any] = {}
        if isinstance(target, Agent):
            # Use a separate copy: `snapshot` later contains `_resolved.agents`;
            # pointing that entry back at the snapshot itself creates a cycle
            # and makes run.json impossible to serialize.
            agents[target.slug] = target.model_dump(mode="json")
            tool_list = list(getattr(target, "tools", []) or [])
            skill_list = list(getattr(target, "skills", []) or [])
        elif isinstance(target, Workflow):
            # Snapshot nested workflow definitions too, so subflows are
            # reproducible even if the live definition changes while a parent
            # run is waiting on an approval or paused.
            queue = [target]
            seen_workflows: set[str] = set()
            tool_list: list[str] = []
            skill_list: list[str] = []
            while queue:
                workflow = queue.pop(0)
                if workflow.slug in seen_workflows:
                    continue
                seen_workflows.add(workflow.slug)
                if workflow is not target:
                    workflows[workflow.slug] = workflow.model_dump(mode="json")
                for item in workflow.nodes:
                    if item.agent:
                        agent = self.platform.defs.by_slug("agents", item.agent)
                        if agent is not None:
                            agents[item.agent] = agent.model_dump(mode="json")
                            tool_list.extend(getattr(agent, "tools", []) or [])
                            skill_list.extend(getattr(agent, "skills", []) or [])
                    if item.tool:
                        tool_list.append(item.tool)
                    if item.type == "subflow":
                        cfg = item.config or {}
                        slug = str(cfg.get("workflow") or cfg.get("target") or "").strip()
                        if slug and slug not in seen_workflows:
                            child = self.platform.defs.by_slug("workflows", slug)
                            if child is not None:
                                queue.append(child)
        elif isinstance(target, Hive):
            slugs: list[str] = []
            if target.coordinator:
                slugs.append(target.coordinator)
            slugs.extend(m.agent for m in target.members)
            if target.collaboration.reviewer:
                slugs.append(target.collaboration.reviewer)
            if target.collaboration.final_aggregator:
                slugs.append(target.collaboration.final_aggregator)
            tool_list: list[str] = []
            skill_list: list[str] = []
            for slug in list(dict.fromkeys(slugs)):
                agent = self.platform.defs.by_slug("agents", slug)
                if agent is not None:
                    agents[slug] = agent.model_dump(mode="json")
                    tool_list.extend(getattr(agent, "tools", []) or [])
                    skill_list.extend(getattr(agent, "skills", []) or [])
        # always add default model-profile relevant tools/skills by agent registry
        for slug in list(dict.fromkeys(tool_list)):
            tool = self.platform.defs.by_slug("tools", slug)
            if tool is not None:
                tools[slug] = tool.model_dump(mode="json")
        for slug in list(dict.fromkeys(skill_list)):
            skill = self.platform.defs.by_slug("skills", slug)
            if skill is not None:
                skills[slug] = skill.model_dump(mode="json")
        snapshot["_resolved"] = {"agents": agents, "tools": tools, "skills": skills, "workflows": workflows}
        snapshot["_snapshot_at"] = utcnow().isoformat()
        return snapshot

    def _primary_provider(self, snapshot: dict[str, Any]) -> str | None:
        resolved = snapshot.get("_resolved", {})
        agents = resolved.get("agents", {})
        profile = None
        if snapshot.get("mode") == "workflow":
            for node in snapshot.get("nodes", []):
                if node.get("agent") and node["agent"] in agents:
                    profile = agents[node["agent"]].get("model_profile")
                    break
        elif snapshot.get("mode") == "hive":
            if snapshot.get("coordinator") and snapshot["coordinator"] in agents:
                profile = agents[snapshot["coordinator"]].get("model_profile")
        elif snapshot.get("slug") in agents:
            profile = agents[snapshot["slug"]].get("model_profile")
        if not profile:
            profile = "default_reasoning"
        provider_id, _, _ = self.config.provider_for(profile)
        return provider_id

    async def _execute(self, run_id: str) -> None:
        # A queued worker/restarted scheduler may not be inside the HTTP request
        # context.  Re-enter the run owner's scope before touching definitions,
        # artifacts or the event stream.
        first = self.store.require(run_id)
        owner = Scope(first.tenant_id, first.app_id)
        active = current_scope() or Scope(GENERAL_SCOPE, GENERAL_SCOPE)
        if active != owner:
            with use_scope(None if owner.is_general else owner):
                await self._execute(run_id)
            return
        acquired = False
        try:
            await self._acquire_slot()
            acquired = True
            await self.gate(run_id)
            run = self.store.require(run_id)
            if run.status == RunStatus.CANCELLED:
                return
            run.started_at = run.started_at or utcnow()
            run.updated_at = utcnow()
            run.status = RunStatus.RUNNING
            self._emit(run_id, "run.started", summary="Run is executing",
                       payload={"orchestration_type": run.orchestration_type.value})
            self.store.save(run)
            if run.orchestration_type == OrchestrationType.AGENT:
                await self.platform.agent_executor.execute(run)
            elif run.orchestration_type == OrchestrationType.WORKFLOW:
                await self.platform.workflow_engine.execute(run)
            elif run.orchestration_type == OrchestrationType.HIVE:
                await self.platform.hive_engine.execute(run)
            await self.gate(run_id)
            self.finish_success(run_id)
        except RunCancelled:
            self._ensure_cancelled(run_id)
        except asyncio.CancelledError:
            raise
        except AppError as exc:
            self.finish_failure(run_id, exc.message, code=exc.code, details=exc.details)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Run %s failed unexpectedly", run_id)
            self.finish_failure(run_id, f"Internal error: {type(exc).__name__}: {exc}", code="internal_error")
        finally:
            if acquired:
                self._release_slot()
            done = self._done_events.get(run_id)
            if done is not None:
                done.set()
            self._tasks.pop(run_id, None)

    async def execute_queued(self, run_id: str) -> Run:
        """Entry point for a durable queue job (same process or standalone worker)."""
        run = self.store.require(run_id)
        if run.status in TERMINAL_STATUSES:
            return run
        if run.status != RunStatus.QUEUED:
            # A worker reclaimed a job after the previous lease expired.  Repair
            # the interrupted run exactly as a restart would, then execute from
            # its checkpoint (if the runtime can resume it).
            await self._recover_active_run(run, cause="worker_lease", schedule_task=False)
            run = self.store.require(run_id)
            if run.status in TERMINAL_STATUSES:
                return run
        await self._execute(run_id)
        return self.store.require(run_id)

    def finish_success(self, run_id: str) -> None:
        run = self.store.require(run_id)
        if run.status == RunStatus.CANCELLED:
            return
        run.status = RunStatus.COMPLETED
        run.progress = 100
        run.finished_at = utcnow()
        run.updated_at = utcnow()
        self._apply_terminal_metrics(run)
        run.waiting_for = None
        run.current_step_id = None
        self._emit(run_id, "run.completed", status=RunStatus.COMPLETED.value,
                   summary="Run completed", payload={"progress": 100, "result": _clip(run.result, 1200)})
        self.store.save(run)
        self._dispatch_outbound(run_id, "run.completed")

    def finish_failure(self, run_id: str, message: str, *, code: str = "run_failed", details: dict | None = None) -> None:
        run = self.store.require(run_id)
        if run.status == RunStatus.CANCELLED:
            return
        run.status = RunStatus.FAILED
        run.error = message
        run.finished_at = utcnow()
        run.updated_at = utcnow()
        self._apply_terminal_metrics(run)
        run.waiting_for = None
        run.current_step_id = None
        for step in run.steps:
            if step.status in (StepStatus.RUNNING, StepStatus.WAITING, StepStatus.PENDING):
                step.status = StepStatus.FAILED
                step.finished_at = step.finished_at or utcnow()
                if step.started_at:
                    step.duration_ms = _duration_ms(step.started_at, step.finished_at)
        self._emit(run_id, "run.failed", status=RunStatus.FAILED.value, summary=message,
                   payload={"error": message, "code": code, "details": details or {}})
        self.store.save(run)
        self._dispatch_outbound(run_id, "run.failed")

    def _ensure_cancelled(self, run_id: str) -> None:
        run = self.store.get(run_id)
        if run is None or run.status == RunStatus.CANCELLED:
            return
        run.status = RunStatus.CANCELLED
        run.finished_at = run.finished_at or utcnow()
        run.updated_at = utcnow()
        run.waiting_for = None
        self._apply_terminal_metrics(run)
        self.store.save(run)

    @staticmethod
    def _apply_terminal_metrics(run: Run) -> None:
        """Record wall-clock latency and estimated provider cost on every terminal path."""
        usage = run.budget_usage or {}
        try:
            run.cost_usd = round(max(0.0, float(usage.get("estimated_cost_usd", 0) or 0)), 8)
        except (TypeError, ValueError):
            run.cost_usd = 0.0
        if run.started_at and run.finished_at:
            try:
                run.latency_ms = max(0, int((run.finished_at - run.started_at).total_seconds() * 1000))
            except (TypeError, ValueError):
                run.latency_ms = 0
        else:
            run.latency_ms = 0

    # ── controls ─────────────────────────────────────────────────────────

    async def control(self, run_id: str, control: RunControl) -> Run:
        self.store.require(run_id)
        if control.action == "pause":
            return self.pause(run_id)
        if control.action == "resume":
            return self.resume(run_id)
        if control.action == "cancel":
            return self.cancel(run_id)
        if control.action == "retry":
            return await self.retry(run_id, control.note)
        raise AppError("validation_error", "Unknown control action", 400)

    def pause(self, run_id: str) -> Run:
        run = self.store.require(run_id)
        if run.status in TERMINAL_STATUSES:
            raise conflict("run_terminal", "Cannot pause a finished run")
        if run.status in (RunStatus.WAITING_APPROVAL, RunStatus.WAITING_INPUT):
            raise conflict("run_waiting", "Resolve the pending approval or input before pausing")
        if run.status == RunStatus.PAUSED:
            return run
        self._paused.add(run_id)
        event = self._resume_events.setdefault(run_id, asyncio.Event())
        event.clear()
        run.status = RunStatus.PAUSED
        run.updated_at = utcnow()
        self._emit(run_id, "run.paused", status=RunStatus.PAUSED.value, summary="Run paused by user")
        self.store.save(run)
        return run

    def resume(self, run_id: str) -> Run:
        run = self.store.require(run_id)
        if run.status != RunStatus.PAUSED:
            raise conflict("run_not_paused", "Only a paused run can be resumed")
        self._paused.discard(run_id)
        event = self._resume_events.setdefault(run_id, asyncio.Event())
        event.set()
        run.status = RunStatus.RUNNING
        run.updated_at = utcnow()
        self._emit(run_id, "run.resumed", status=RunStatus.RUNNING.value, summary="Run resumed by user")
        self.store.save(run)
        return run

    def cancel(self, run_id: str) -> Run:
        run = self.store.require(run_id)
        if run.status in TERMINAL_STATUSES:
            return run
        self._cancel_requested.add(run_id)
        self._paused.discard(run_id)
        event = self._resume_events.setdefault(run_id, asyncio.Event())
        event.set()
        for approval in run.approvals:
            if approval.status == ApprovalStatus.PENDING:
                approval.status = ApprovalStatus.CANCELLED
                approval.decided_at = utcnow()
                approval.decision_note = "Run cancelled"
                waiter = self._approval_waiters.get(approval.id)
                if waiter:
                    waiter.set()
        if run_id in self._input_waiters:
            self._input_waiters[run_id]["event"].set()
        now = utcnow()
        for step in run.steps:
            if step.status in (StepStatus.RUNNING, StepStatus.WAITING):
                step.status = StepStatus.CANCELLED
                step.finished_at = now
                if step.started_at:
                    step.duration_ms = _duration_ms(step.started_at, now)
                self._emit(run_id, "step.cancelled", summary=f"Step cancelled: {step.name}",
                           step={"id": step.id, "name": step.name, "node_id": step.node_id},
                           status=StepStatus.CANCELLED.value)
        run.status = RunStatus.CANCELLED
        run.finished_at = now
        run.updated_at = now
        self._apply_terminal_metrics(run)
        run.waiting_for = None
        run.current_step_id = None
        self._emit(run_id, "run.cancelled", status=RunStatus.CANCELLED.value, summary="Run cancelled by user")
        self.store.save(run)
        self._dispatch_outbound(run_id, "run.cancelled")
        queue = getattr(self.platform, "queue", None)
        if queue is not None:
            self._spawn_aux(queue.cancel_for_run(run_id))
        done = self._done_events.get(run_id)
        if done is not None and run_id not in self._tasks:
            done.set()
        return run

    async def retry(self, run_id: str, note: str = "") -> Run:
        old = self.store.require(run_id)
        if old.status not in TERMINAL_STATUSES:
            raise conflict("run_not_terminal", "Only a finished run can be retried")
        runtime_snapshot = copy.deepcopy(old.definition_snapshot) or {}
        runtime_snapshot["_runtime"] = getattr(self.platform.workflow_engine, "runtime_name", "legacy")
        run = Run(
            title=old.title,
            orchestration_type=old.orchestration_type,
            target_id=old.target_id,
            target_slug=old.target_slug,
            target_name=old.target_name,
            target_version=old.target_version,
            status=RunStatus.QUEUED,
            task=old.task,
            input=copy.deepcopy(old.input),
            definition_snapshot=runtime_snapshot,
            retried_from=old.id,
            source=old.source,
            model_provider=old.model_provider,
            workspace_id=old.workspace_id,
            created_by=old.created_by,
            tenant_id=old.tenant_id,
            app_id=old.app_id,
        )
        if old.retried_from:
            run.retried_from = old.retried_from
            if hasattr(run, "retry_root"):
                pass
        self.store.save(run)
        self._resume_events[run.id] = asyncio.Event()
        self._resume_events[run.id].set()
        self._done_events[run.id] = asyncio.Event()
        self._emit(run.id, "run.retried", summary="Retry created from a previous run",
                   payload={"retried_from": run_id, "note": note})
        self._emit(run.id, "run.created", summary=f"Run created for {run.target_name}",
                   payload={"orchestration_type": run.orchestration_type.value, "retried_from": run_id})
        self._emit(run.id, "run.queued", summary="Waiting for an execution slot",
                   payload={"status": RunStatus.QUEUED.value})
        await self._schedule_run(run.id, idempotency_key=run.id)
        return run

    async def wait_terminal(self, run_id: str, timeout: float | None = None) -> Run:
        self.store.require(run_id)
        if self._queue_mode():
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout if timeout is not None else None
            while True:
                run = self.store.require(run_id)
                if run.status in TERMINAL_STATUSES:
                    return run
                if deadline is not None and loop.time() >= deadline:
                    raise asyncio.TimeoutError(f"Timed out waiting for run {run_id}")
                await asyncio.sleep(0.05)
        event = self._done_events.get(run_id)
        if event is not None:
            await asyncio.wait_for(event.wait(), timeout=timeout)
        return self.store.require(run_id)

    def _spawn_aux(self, coro: Any) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return
        task = loop.create_task(coro)
        self._aux_tasks.add(task)
        task.add_done_callback(self._aux_tasks.discard)

    # ── cooperative gates ────────────────────────────────────────────────

    def is_cancelled(self, run_id: str) -> bool:
        if run_id in self._cancel_requested:
            return True
        run = self.store.get(run_id)
        if run is not None and run.status == RunStatus.CANCELLED:
            self._cancel_requested.add(run_id)
            return True
        return False

    async def _sync_remote_control(self, run_id: str, *, force: bool = False) -> bool:
        """In queue mode, notice pause/resume/cancel saved by another process.

        Local mode keeps its existing in-memory cooperative gates.  Only queue
        mode pays the small store read (throttled to ~5 Hz per run).
        """
        if not self._queue_mode():
            return False
        loop = asyncio.get_running_loop()
        now = loop.time()
        if not force and now < self._control_next_check.get(run_id, 0.0):
            return False
        self._control_next_check[run_id] = now + 0.2
        run = self.store.get(run_id)
        if run is None:
            return False
        if run.status == RunStatus.CANCELLED:
            self._cancel_requested.add(run_id)
            self._paused.discard(run_id)
            ev = self._resume_events.get(run_id)
            if ev is not None:
                ev.set()
            return True
        if run.status == RunStatus.PAUSED:
            if run_id not in self._paused:
                self._paused.add(run_id)
                ev = self._resume_events.setdefault(run_id, asyncio.Event())
                ev.clear()
                return True
            return False
        if run_id in self._paused and run.status in (RunStatus.RUNNING, RunStatus.QUEUED):
            self._paused.discard(run_id)
            ev = self._resume_events.setdefault(run_id, asyncio.Event())
            ev.set()
            return True
        return False

    async def gate(self, run_id: str) -> None:
        while True:
            if run_id in self._cancel_requested:
                raise RunCancelled()
            ev = self._resume_events.get(run_id)
            if run_id in self._paused and ev is not None:
                if self._queue_mode():
                    if not ev.is_set():
                        try:
                            await asyncio.wait_for(ev.wait(), timeout=0.2)
                        except asyncio.TimeoutError:
                            pass
                    await self._sync_remote_control(run_id, force=True)
                else:
                    await ev.wait()
                continue
            if self._queue_mode():
                try:
                    changed = await self._sync_remote_control(run_id)
                except RunCancelled:
                    raise
                if changed:
                    continue
            return

    async def pace(self, run_id: str, seconds: float | None = None) -> None:
        base = float(self.config.get("runtime.demo_pacing_ms", 150)) / 1000.0
        delay = base if seconds is None else seconds
        if delay <= 0:
            await self.gate(run_id)
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + delay
        while loop.time() < deadline:
            await self.gate(run_id)
            await asyncio.sleep(min(0.04, max(0.0, deadline - loop.time())))
        await self.gate(run_id)

    # ── approvals / input ────────────────────────────────────────────────

    async def request_approval(
        self, run_id: str, step_id: str, prompt: str, details: dict[str, Any] | None = None
    ) -> bool:
        run = self.store.require(run_id)
        if run.status in TERMINAL_STATUSES:
            raise RunCancelled()
        approval = Approval(run_id=run_id, step_id=step_id, prompt=prompt, details=details or {})
        run.approvals.append(approval)
        run.status = RunStatus.WAITING_APPROVAL
        run.waiting_for = {"type": "approval", "approval_id": approval.id, "step_id": step_id, "prompt": prompt}
        run.updated_at = utcnow()
        waiter = asyncio.Event()
        self._approval_waiters[approval.id] = waiter
        step = next((s for s in run.steps if s.id == step_id), None)
        if step is not None:
            step.status = StepStatus.WAITING
        self._emit(run_id, "approval.requested", summary=prompt,
                   step={"id": step_id, "name": step.name if step else "", "node_id": step.node_id if step else ""},
                   status=RunStatus.WAITING_APPROVAL.value,
                   payload={"approval_id": approval.id, "details": details or {}})
        self.store.save(run)
        try:
            if self._queue_mode():
                # In queue mode the decision usually lands in another process;
                # poll the durable run record for the approval's outcome.
                while not waiter.is_set():
                    try:
                        await asyncio.wait_for(waiter.wait(), timeout=0.2)
                    except asyncio.TimeoutError:
                        latest = self.store.require(run_id)
                        current = next((a for a in latest.approvals if a.id == approval.id), None)
                        if current is not None and current.status != ApprovalStatus.PENDING:
                            waiter.set()
                        elif latest.status == RunStatus.CANCELLED:
                            waiter.set()
            else:
                await waiter.wait()
        finally:
            self._approval_waiters.pop(approval.id, None)
        if self.is_cancelled(run_id):
            raise RunCancelled()
        root = self.store.require(run_id)
        if root.status == RunStatus.CANCELLED:
            raise RunCancelled()
        decided = next((a for a in root.approvals if a.id == approval.id), approval)
        root.waiting_for = None
        if root.status == RunStatus.WAITING_APPROVAL:
            root.status = RunStatus.RUNNING
            root.updated_at = utcnow()
            self._emit(run_id, "run.resumed", status=RunStatus.RUNNING.value, summary="Run resumed after approval decision")
        current_step = next((s for s in root.steps if s.id == step_id), None)
        if current_step is not None and current_step.status == StepStatus.WAITING:
            current_step.status = StepStatus.RUNNING
        self.store.save(root)
        return decided.status == ApprovalStatus.APPROVED

    async def decide_approval(self, run_id: str, approval_id: str, decision: ApprovalDecision) -> Approval:
        run = self.store.require(run_id)
        approval = next((a for a in run.approvals if a.id == approval_id), None)
        if approval is None:
            raise not_found("approval", approval_id)
        if approval.status != ApprovalStatus.PENDING:
            raise conflict("approval_already_decided", "This approval has already been decided")
        if run.status in TERMINAL_STATUSES or run.status != RunStatus.WAITING_APPROVAL:
            raise conflict("run_not_waiting", "This run is not waiting for an approval decision")
        approved = decision.decision == "approve"
        approval.status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        approval.decided_at = utcnow()
        approval.decision_note = decision.note
        approval.decided_by = "user"
        step = next((s for s in run.steps if s.id == approval.step_id), None)
        self._emit(
            run_id,
            "approval.approved" if approved else "approval.rejected",
            status=approval.status.value,
            summary=f"Approval {'granted' if approved else 'rejected'}: {approval.prompt}",
            step={"id": step.id, "name": step.name, "node_id": step.node_id} if step else {},
            payload={"approval_id": approval_id, "note": decision.note},
        )
        self.store.save(run)
        waiter = self._approval_waiters.get(approval_id)
        if waiter:
            waiter.set()
        return approval

    async def request_input(
        self, run_id: str, step_id: str, prompt: str, schema: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        run = self.store.require(run_id)
        if run.status in TERMINAL_STATUSES:
            raise RunCancelled()
        run.input.pop("_queue_input", None)
        waiter = {"event": asyncio.Event(), "data": None}
        self._input_waiters[run_id] = waiter
        run.status = RunStatus.WAITING_INPUT
        run.waiting_for = {"type": "input", "step_id": step_id, "prompt": prompt, "schema": schema or {}}
        run.updated_at = utcnow()
        step = next((s for s in run.steps if s.id == step_id), None)
        if step:
            step.status = StepStatus.WAITING
        self._emit(run_id, "input.requested", summary=prompt,
                   step={"id": step_id, "name": step.name if step else "", "node_id": step.node_id if step else ""},
                   status=RunStatus.WAITING_INPUT.value, payload={"prompt": prompt, "schema": schema or {}})
        self.store.save(run)
        try:
            if self._queue_mode():
                while not waiter["event"].is_set():
                    try:
                        await asyncio.wait_for(waiter["event"].wait(), timeout=0.2)
                    except asyncio.TimeoutError:
                        latest = self.store.require(run_id)
                        if latest.status == RunStatus.CANCELLED:
                            waiter["data"] = None
                            waiter["event"].set()
                        elif latest.waiting_for is None and "_queue_input" in latest.input:
                            waiter["data"] = latest.input.get("_queue_input")
                            waiter["event"].set()
            else:
                await waiter["event"].wait()
        finally:
            self._input_waiters.pop(run_id, None)
        if self.is_cancelled(run_id):
            raise RunCancelled()
        root = self.store.require(run_id)
        if root.status == RunStatus.CANCELLED:
            raise RunCancelled()
        if waiter["data"] is None:
            raise RunCancelled()
        root.input.pop("_queue_input", None)
        root.waiting_for = None
        if root.status == RunStatus.WAITING_INPUT:
            root.status = RunStatus.RUNNING
            root.updated_at = utcnow()
        step = next((s for s in root.steps if s.id == step_id), None)
        if step is not None and step.status == StepStatus.WAITING:
            step.status = StepStatus.RUNNING
        self.store.save(root)
        return waiter["data"]

    async def submit_input(self, run_id: str, data: dict[str, Any]) -> Run:
        run = self.store.require(run_id)
        waiter = self._input_waiters.get(run_id)
        if run.status != RunStatus.WAITING_INPUT:
            raise conflict("no_pending_input", "This run is not waiting for input")
        run.input["_queue_input"] = data
        run.waiting_for = None
        run.status = RunStatus.RUNNING
        run.updated_at = utcnow()
        self._emit(run_id, "input.submitted", summary="Input submitted by user", payload={"data": _clip(data, 500)})
        self.store.save(run)
        if waiter is not None:
            waiter["data"] = data
            waiter["event"].set()
        return run

    def _ensure_cancelled_waiter(self, run_id: str) -> None:
        if run_id in self._cancel_requested:
            raise RunCancelled()

    # ── steps / events / artifacts ───────────────────────────────────────

    async def start_step(
        self,
        run_id: str,
        *,
        name: str,
        step_type: str,
        node_id: str = "",
        parent_step_id: str | None = None,
        actor: Actor | dict[str, Any] | None = None,
        input: dict[str, Any] | None = None,
        round_index: int | None = None,
        task_id: str | None = None,
        model_profile: str | None = None,
        tool_id: str | None = None,
    ) -> Step:
        run = self.store.require(run_id)
        if run.status in TERMINAL_STATUSES:
            raise RunCancelled()
        await self.gate(run_id)
        step = Step(
            run_id=run_id,
            node_id=node_id,
            name=name,
            step_type=step_type,
            status=StepStatus.RUNNING,
            actor=Actor.model_validate(actor) if actor else Actor(),
            input=input or {},
            started_at=utcnow(),
            parent_step_id=parent_step_id,
            round_index=round_index,
            task_id=task_id,
            model_profile=model_profile,
            tool_id=tool_id,
        )
        run.steps.append(step)
        run.current_step_id = step.id
        run.updated_at = utcnow()
        self._emit(run_id, "step.started", status=StepStatus.RUNNING.value,
                   summary=f"Started: {step.name}",
                   actor=step.actor if step.actor else None,
                   step={"id": step.id, "name": step.name, "node_id": step.node_id, "step_type": step_type},
                   payload={"step_type": step_type, "input": _clip(step.input, 600),
                            "round_index": round_index, "task_id": task_id})
        self.store.save(run)
        return step

    def finish_step(
        self,
        run_id: str,
        step_id: str,
        status: StepStatus = StepStatus.COMPLETED,
        *,
        output: dict[str, Any] | None = None,
        error: str | None = None,
        summary: str | None = None,
    ) -> Step:
        run = self.store.require(run_id)
        step = next((s for s in run.steps if s.id == step_id), None)
        if step is None:
            raise not_found("step", step_id)
        if step.status == StepStatus.CANCELLED and run.status == RunStatus.CANCELLED:
            return step
        now = utcnow()
        step.status = status
        step.finished_at = now
        if step.started_at:
            step.duration_ms = _duration_ms(step.started_at, now)
        if output is not None:
            step.output = output
        if error is not None:
            step.error = error
        run.updated_at = now
        self._emit(
            run_id,
            f"step.{status.value.lower()}",
            status=status.value,
            summary=summary or (f"{step.name}: {status.value.lower()}"),
            actor=step.actor,
            step={"id": step.id, "name": step.name, "node_id": step.node_id, "step_type": step.step_type},
            payload={"output": _clip(output or {}, 900), "error": error, "duration_ms": step.duration_ms},
        )
        self.store.save(run)
        return step

    def record_progress(self, run_id: str, progress: int, summary: str = "") -> None:
        run = self.store.require(run_id)
        progress = max(0, min(100, int(progress)))
        if progress == run.progress:
            return
        run.progress = progress
        run.updated_at = utcnow()
        self._emit(run_id, "run.progress", summary=summary or f"Progress {progress}%",
                   payload={"progress": progress})
        self.store.save(run)

    async def add_artifact(
        self,
        run_id: str,
        name: str,
        content: str | bytes,
        *,
        media_type: str | None = None,
        step_id: str | None = None,
        description: str = "",
    ) -> Artifact:
        run = self.store.require(run_id)
        artifact = self.platform.artifacts.create(
            run_id, name, content, media_type=media_type, step_id=step_id, description=description
        )
        run.artifacts.append(artifact)
        run.updated_at = utcnow()
        self._emit(run_id, "artifact.created", summary=f"Artifact created: {artifact.name}",
                   step={"id": step_id} if step_id else {},
                   payload={"artifact_id": artifact.id, "name": artifact.name,
                            "media_type": artifact.media_type, "size_bytes": artifact.size_bytes})
        self.store.save(run)
        return artifact

    def _emit(
        self,
        run_id: str,
        event_type: str,
        *,
        actor: Actor | None = None,
        step: dict[str, Any] | None = None,
        status: str | None = None,
        summary: str = "",
        payload: dict[str, Any] | None = None,
    ) -> RunEvent:
        self.store.require(run_id)
        sequence = self.store.last_sequence(run_id) + 1
        event = RunEvent(
            run_id=run_id,
            trace_id=run_id,
            span_id=(step or {}).get("id", ""),
            sequence=sequence,
            event_type=event_type,
            actor=actor or Actor(),
            step=step or {},
            status=status,
            summary=summary,
            payload=payload or {},
        )
        self.store.append_event(event)
        if self.config.get("storage.runtime_events.local_journal_enabled", False):
            try:
                run = self.store.get(run_id)
                scope = Scope(
                    getattr(run, "tenant_id", None) or GENERAL_SCOPE,
                    getattr(run, "app_id", None) or GENERAL_SCOPE,
                )
                trace_dir = app_root(self.workspace, scope) / "traces"
                trace_dir.mkdir(parents=True, exist_ok=True)
                with (trace_dir / f"{run_id}.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(event.model_dump_json() + "\n")
            except OSError:
                logger.exception("Could not append trace journal for %s", run_id)
        self.bus.publish(event)
        return event

    def _dispatch_outbound(self, run_id: str, event: str) -> None:
        """Schedule signed outbound deliveries without risking the run result."""
        service = getattr(self.platform, "webhook_service", None)
        if service is None:
            return
        run = self.store.get(run_id)
        if run is None:
            return
        try:
            service.dispatch_run_event(run, event)
        except Exception:  # noqa: BLE001 - delivery is best-effort after commit
            logger.exception("Could not schedule webhook delivery for %s", run_id)

    # ── convenience for engines ──────────────────────────────────────────

    def active(self, run_id: str) -> bool:
        run = self.store.get(run_id)
        return bool(run and run.status not in TERMINAL_STATUSES)

    async def shutdown(self) -> None:
        self._closed = True
        for run_id in list(self._tasks):
            self._cancel_requested.add(run_id)
            ev = self._resume_events.get(run_id)
            if ev:
                ev.set()
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        if self._aux_tasks:
            await asyncio.gather(*list(self._aux_tasks), return_exceptions=True)
            self._aux_tasks.clear()


def _duration_ms(start: datetime, end: datetime) -> int:
    return max(0, int((end - start).total_seconds() * 1000))


def _clip(value: Any, max_chars: int) -> Any:
    """Clip huge strings inside a JSON-like payload for safe inline events."""
    if isinstance(value, str):
        return value if len(value) <= max_chars else value[:max_chars].rstrip() + "…"
    if isinstance(value, list):
        return [_clip(v, max_chars) for v in value[:30]]
    if isinstance(value, dict):
        return {k: _clip(v, max_chars) for k, v in list(value.items())[:40]}
    return value
