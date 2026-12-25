"""Run read model + run controls."""
from __future__ import annotations

from typing import Any

from app.core.auth import current_principal
from app.core.errors import validation_error
from app.core.tenancy import GENERAL_SCOPE, Scope, current_scope
from app.domain.models import Run, RunControl, RunCreate, RunEvent, RunSummary


class RunService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self.repo = platform.runs
        self.manager = platform.run_manager

    # ── read model ──────────────────────────────────────────────────────

    @staticmethod
    def _visible(run: Run) -> bool:
        principal = current_principal()
        if principal is not None and run.workspace_id != principal.workspace_id:
            return False
        scope = current_scope() or Scope(GENERAL_SCOPE, GENERAL_SCOPE)
        return run.tenant_id == scope.tenant_id and run.app_id == scope.app_id

    def _require_visible(self, run_id: str) -> Run:
        run = self.repo.require(run_id)
        if not self._visible(run):
            # Do not disclose the existence of another workspace's run.
            from app.core.errors import not_found

            raise not_found("run", run_id)
        return run

    def summary(self, run: Run) -> RunSummary:
        s = run.summary()
        return s.model_copy(update={"last_sequence": self.repo.last_sequence(run.id)})

    def summaries(self, *, status: str | None = None, orchestration_type: str | None = None,
                  target_id: str | None = None, source: str | None = None,
                  search: str | None = None) -> list[RunSummary]:
        runs = self.repo.list()
        if status:
            wanted = {s.strip().upper() for s in status.split(",") if s.strip()}
            runs = [r for r in runs if str(r.status).upper() in wanted or str(r.status).lower() in {w.lower() for w in wanted}]
        if orchestration_type:
            runs = [r for r in runs if str(r.orchestration_type) == orchestration_type]
        if target_id:
            runs = [r for r in runs if r.target_id == target_id or r.target_slug == target_id]
        if source:
            runs = [r for r in runs if r.source == source]
        if search:
            needle = search.lower()
            runs = [r for r in runs if needle in f"{r.title} {r.task} {r.target_name} {r.id}".lower()]
        runs = [r for r in runs if self._visible(r)]
        return [self.summary(r) for r in runs]

    def get(self, run_id: str) -> Run:
        return self._require_visible(run_id)

    def get_summary(self, run_id: str) -> RunSummary:
        return self.summary(self.get(run_id))

    def snapshot(self, run: Run) -> dict[str, Any]:
        """Full Run JSON plus derived summary fields used by the UI."""
        data = run.model_dump(mode="json")
        summary = self.summary(run)
        derived = summary.model_dump(mode="json")
        data.update({k: derived[k] for k in ("current_step_name", "last_sequence", "is_terminal", "elapsed_seconds")})
        return data

    def snapshot_by_id(self, run_id: str) -> dict[str, Any]:
        return self.snapshot(self.get(run_id))

    def events(self, run_id: str, *, after_sequence: int = 0, limit: int | None = None,
               include_internal: bool = False) -> list[RunEvent]:
        self._require_visible(run_id)
        events = self.repo.get_events(run_id, max(0, after_sequence), limit)
        if not include_internal:
            events = [e for e in events if e.visibility == "public"]
        return events

    def events_page(self, run_id: str, *, after_sequence: int | None = 0,
                    limit: int | None = None) -> dict[str, Any]:
        after = 0 if after_sequence is None else after_sequence
        items = self.events(run_id, after_sequence=after, limit=limit)
        return {
            "items": items, "run_id": run_id, "after_sequence": after,
            "last_sequence": self.repo.last_sequence(run_id),
            "total": len(self.repo.get_events(run_id, 0)),
        }

    # ── start / control ─────────────────────────────────────────────────

    async def start(self, request: RunCreate) -> Run:
        return await self.manager.start(request)

    async def control(self, run_id: str, action: str, note: str = "") -> Run:
        self._require_visible(run_id)
        if action not in ("pause", "resume", "cancel", "retry"):
            raise validation_error("action must be pause, resume, cancel or retry")
        return await self.manager.control(run_id, RunControl(action=action, note=note or ""))

    async def approve(self, run_id: str, approval_id: str, decision: str, note: str = ""):
        from app.domain.models import ApprovalDecision

        self._require_visible(run_id)
        if decision not in ("approve", "reject"):
            raise validation_error("decision must be approve or reject")
        return await self.manager.decide_approval(run_id, approval_id, ApprovalDecision(decision=decision, note=note or ""))

    async def input(self, run_id: str, data: dict[str, Any]) -> Run:
        self._require_visible(run_id)
        return await self.manager.submit_input(run_id, data)

    # ── artifact helpers ────────────────────────────────────────────────

    def artifact_path_ok(self, artifact_id: str) -> tuple[Any, Any]:
        artifact = self.repo.find_artifact(artifact_id)
        if artifact is None:
            # Artifacts are file-backed with a JSON sidecar index. If a run's
            # in-memory/persisted artifact list is missing an entry (or the
            # artifact belongs to a run that pre-dates persistence), the store
            # remains the source of truth for downloadable deliverables.
            artifact = self.platform.artifacts.metadata(artifact_id)
        run_id = getattr(artifact, "run_id", None)
        if run_id is None and isinstance(artifact, dict):
            run_id = artifact.get("run_id")
        if run_id:
            # Resolve through the workspace-aware read path.
            self._require_visible(str(run_id))
        return artifact

    @staticmethod
    def serialize_event(event: RunEvent) -> dict[str, Any]:
        return event.model_dump(mode="json")
