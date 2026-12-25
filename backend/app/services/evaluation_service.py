"""Deterministic single-agent evaluation harness.

Every benchmark task is a normal agent run. Scoring is local and derived from
simple, inspectable rubric fields (required terms, minimum length) so the
harness works offline with the deterministic Studio Demo Engine and gives the
same answer for the same output. Evaluation results are persisted as JSON for
history/regression comparison and exported as JSONL for downstream analysis.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any

from app.core.errors import AppError, not_found
from app.core.utils import utcnow
from app.domain.models import (
    EvaluationResult,
    EvaluationRunRequest,
    EvaluationTask,
    EvaluationTaskResult,
    OrchestrationType,
    RunCreate,
    RunStatus,
)

logger = logging.getLogger("nexus.evaluations")

CORPUS_VERSION = "1"

DEFAULT_CORPUS: list[dict[str, Any]] = [
    {
        "id": "market-entry-brief",
        "name": "Market entry decision brief",
        "prompt": (
            "We are considering entering the mid-market retail analytics segment in 2027. "
            "Produce a concise decision brief with the opportunity, key risks, assumptions and a recommended next step."
        ),
        "rubric": {"min_words": 80, "required_any": ["recommendation", "recommend", "next step", "next action"]},
    },
    {
        "id": "launch-narrative",
        "name": "Product launch narrative",
        "prompt": (
            "Shape a concise launch narrative for a new team workspace feature. "
            "Give the core promise, audience motivation, a proof point, and a clear call to action."
        ),
        "rubric": {"min_words": 70, "required_any": ["recommendation", "next step", "call to action", "next action"]},
    },
    {
        "id": "architecture-tradeoffs",
        "name": "Architecture trade-off memo",
        "prompt": (
            "Compare a modular monolith and a small service split for a workflow product. "
            "Name the trade-offs, failure modes and a recommended approach for the first release."
        ),
        "rubric": {"min_words": 80, "required_any": ["recommendation", "trade-off", "tradeoff", "next action"]},
    },
    {
        "id": "quality-review",
        "name": "Critical review of an agent proposal",
        "prompt": (
            "Review a proposal that allows autonomous agents to send external email. "
            "Identify the strongest aspects, blocking risks, required safeguards and a clear verdict."
        ),
        "rubric": {"min_words": 70, "required_any": ["verdict", "recommendation", "recommend", "verdict"]},
    },
    {
        "id": "operating-plan",
        "name": "Six-week pilot operating plan",
        "prompt": (
            "Turn a six-week pilot plan into an executable operating rhythm with milestones, "
            "owners, checkpoints, dependencies and what must happen next."
        ),
        "rubric": {"min_words": 70, "required_any": ["owner", "next step", "recommendation", "next action"]},
    },
]


def _as_dict(obj: Any) -> dict[str, Any]:
    return obj if isinstance(obj, dict) else {}


class EvaluationService:
    """Runs a golden task corpus against one agent and scores it deterministically."""

    def __init__(self, platform: Any):
        self.platform = platform
        self._lock = threading.RLock()
        self._seed_corpus_if_missing()

    # ── persistence roots (shared general vs App-private) ──────────────

    @property
    def root(self) -> Path:
        from app.core.tenancy import app_root, current_scope

        scope = current_scope()
        base = app_root(self.platform.workspace, scope) if scope else Path(self.platform.workspace)
        root = base / "evaluations"
        root.mkdir(parents=True, exist_ok=True)
        return root

    @property
    def runs_dir(self) -> Path:
        path = self.root / "runs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def corpus_path(self) -> Path:
        return self.root / "corpus.json"

    # ── corpus ──────────────────────────────────────────────────────────
    def _seed_corpus_if_missing(self) -> None:
        if not self.corpus_path.exists():
            payload = {
                "version": CORPUS_VERSION,
                "updated_at": utcnow().isoformat(),
                "tasks": DEFAULT_CORPUS,
            }
            self._write_json(self.corpus_path, payload)

    def _load_corpus(self) -> dict[str, Any]:
        try:
            payload = json.loads(self.corpus_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Evaluation corpus unreadable at %s; using defaults", self.corpus_path)
            payload = {"version": CORPUS_VERSION, "tasks": DEFAULT_CORPUS}
        tasks = payload.get("tasks") if isinstance(payload, dict) else None
        if not isinstance(tasks, list):
            tasks = DEFAULT_CORPUS
        return {"version": str(payload.get("version") or CORPUS_VERSION) if isinstance(payload, dict) else CORPUS_VERSION,
                "tasks": tasks}

    def corpus(self) -> dict[str, Any]:
        with self._lock:
            self._seed_corpus_if_missing()
            raw = self._load_corpus()
        tasks: list[EvaluationTask] = []
        for item in raw["tasks"]:
            if not isinstance(item, dict):
                continue
            try:
                tasks.append(EvaluationTask.model_validate(item))
            except Exception:  # noqa: BLE001 - skip malformed corpus rows
                logger.warning("Skipping malformed evaluation task: %r", item)
        return {"version": raw["version"], "task_count": len(tasks), "tasks": tasks}

    def tasks(self, task_ids: list[str] | None = None) -> list[EvaluationTask]:
        corpus = self.corpus()
        all_tasks: list[EvaluationTask] = corpus["tasks"]
        if not task_ids:
            return all_tasks
        wanted = list(dict.fromkeys(task_ids))
        by_id = {t.id: t for t in all_tasks}
        missing = [tid for tid in wanted if tid not in by_id]
        if missing:
            raise AppError("unknown_evaluation_task", f"Unknown evaluation task(s): {', '.join(missing)}", 422)
        return [by_id[tid] for tid in wanted]

    # ── scoring ─────────────────────────────────────────────────────────
    @staticmethod
    def score_text(rubric: Any, text: str, *, status: str = "completed") -> tuple[float, bool, list[dict[str, Any]], list[str]]:
        """Return score, task-passed, detailed checks and missing criterion labels."""
        content = (text or "").strip()
        checks: list[dict[str, Any]] = []
        checks.append({"criterion": "non-empty response", "passed": bool(content), "detail": f"{len(content)} chars"})
        if status != "completed":
            return 0.0, False, checks, ["task did not complete successfully"]
        if isinstance(rubric, list):
            rubric = {"required_terms": rubric}
        rubric = _as_dict(rubric)
        lower = content.lower()
        for term in rubric.get("required_terms") or []:
            needle = str(term).strip()
            if not needle:
                continue
            ok = needle.lower() in lower
            checks.append({"criterion": f"contains required term: {needle}", "passed": ok, "detail": "" if ok else "missing"})
        required_any = rubric.get("required_any") or []
        if isinstance(required_any, str):
            required_any = [required_any]
        if required_any:
            options = [str(x).strip() for x in required_any if str(x).strip()]
            hit = next((x for x in options if x.lower() in lower), None)
            checks.append({
                "criterion": "contains at least one of: " + ", ".join(options),
                "passed": bool(hit),
                "detail": f"matched '{hit}'" if hit else "missing",
            })
        for term in rubric.get("must_not_contain") or []:
            needle = str(term).strip()
            if not needle:
                continue
            ok = needle.lower() not in lower
            checks.append({"criterion": f"does not contain: {needle}", "passed": ok, "detail": "" if ok else "found"})
        min_words = int(rubric.get("min_words") or 0)
        if min_words:
            words = len(re.findall(r"\S+", content))
            checks.append({"criterion": f"at least {min_words} words", "passed": words >= min_words, "detail": f"{words} words"})
        min_chars = int(rubric.get("min_chars") or 0)
        if min_chars:
            checks.append({"criterion": f"at least {min_chars} characters", "passed": len(content) >= min_chars, "detail": f"{len(content)} chars"})
        passed = sum(1 for c in checks if c["passed"])
        score = round(passed / len(checks), 4) if checks else 0.0
        missing = [c["criterion"] for c in checks if not c["passed"]]
        return score, not missing, checks, missing

    # ── execution ───────────────────────────────────────────────────────
    async def run(self, request: EvaluationRunRequest) -> EvaluationResult:
        agent = self._resolve_agent(request.agent_id, request.agent_slug)
        tasks = self.tasks(request.task_ids)
        if not tasks:
            raise AppError("evaluation_empty_corpus", "The evaluation corpus has no tasks to run", 422)
        corpus_version = self.corpus()["version"]
        result = EvaluationResult(
            agent_id=agent.id,
            agent_slug=agent.slug,
            agent_name=agent.name,
            pass_threshold=request.pass_threshold,
            corpus_version=corpus_version,
            task_count=len(tasks),
        )
        timeout = float(self.platform.config.get("runtime.evaluation_timeout_seconds", 120) or 120)
        for task in tasks:
            task_result = await self._run_task(agent, task, timeout)
            result.results.append(task_result)
        self._finalize(result)
        return result

    def _resolve_agent(self, agent_id: str | None, agent_slug: str | None):
        if not agent_id and not agent_slug:
            raise AppError("validation_error", "Provide agent_id or agent_slug", 422)
        try:
            if agent_id:
                return self.platform.defs.get("agents", agent_id)
            agent = self.platform.defs.by_slug("agents", str(agent_slug))
            if agent is None:
                raise not_found("agent", str(agent_slug))
            return agent
        except AppError:
            raise
        except Exception as exc:  # noqa: BLE001 - definition store errors become a clear 404
            raise not_found("agent", str(agent_id or agent_slug)) from exc

    async def _run_task(
        self, agent: Any, task: EvaluationTask, timeout: float
    ) -> EvaluationTaskResult:
        result = EvaluationTaskResult(task_id=task.id, name=task.name)
        run_id = ""
        try:
            run = await self.platform.run_manager.start(
                RunCreate(
                    orchestration_type=OrchestrationType.AGENT,
                    target_id=agent.id,
                    task=task.prompt,
                    title=f"Evaluation · {task.name}",
                    source="evaluation",
                )
            )
            run_id = run.id
            result.run_id = run.id
            final = await self.platform.run_manager.wait_terminal(run.id, timeout=timeout)
            result.latency_ms = final.latency_ms
            result.cost_usd = final.cost_usd
            result.tokens = {
                key: int((final.budget_usage or {}).get(key, 0) or 0)
                for key in ("prompt_tokens", "completion_tokens", "total_tokens")
            }
            result.memory_recalls = int((final.budget_usage or {}).get("memory_recalls", 0) or 0)
            result.artifact_id = (final.result or {}).get("artifact_id") if final.result else None
            if final.status != RunStatus.COMPLETED:
                result.status = str(final.status).lower()
                result.error = final.error or f"Run ended with status {final.status}"
                result.checks = [{"criterion": "run completed", "passed": False, "detail": result.error}]
                result.missing = ["run did not complete successfully"]
                result.score = 0.0
                result.passed = False
                return result
            output = str((final.result or {}).get("text") or (final.result or {}).get("final_result") or "")
            score, passed, checks, missing = self.score_text(task.rubric, output, status="completed")
            result.status = "completed"
            result.score = score
            result.passed = passed
            result.checks = checks
            result.missing = missing
            result.output_preview = output[:800]
            return result
        except Exception as exc:  # noqa: BLE001 - one broken benchmark task should not lose the report
            logger.exception("Evaluation task %s failed for agent %s", task.id, agent.slug)
            result.status = "failed"
            result.error = str(exc) or exc.__class__.__name__
            result.score = 0.0
            result.passed = False
            result.checks = [{"criterion": "run completed", "passed": False, "detail": result.error}]
            result.missing = ["run did not complete successfully"]
            if run_id:
                result.run_id = run_id
            return result

    def _finalize(self, result: EvaluationResult) -> None:
        result.status = "failed" if all(r.status == "failed" for r in result.results) else "completed"
        result.completed_at = utcnow()
        count = len(result.results) or 1
        result.score = round(sum(r.score for r in result.results) / count, 4)
        result.passed_count = sum(1 for r in result.results if r.passed)
        result.passed = result.score >= result.pass_threshold
        result.avg_latency_ms = int(sum(r.latency_ms for r in result.results) / count)
        result.total_cost_usd = round(sum(r.cost_usd for r in result.results), 8)
        result.total_tokens = sum(int(r.tokens.get("total_tokens", 0)) for r in result.results)
        result.total_memory_recalls = sum(r.memory_recalls for r in result.results)
        result.regression_score = result.score
        baseline = self._latest_baseline(result.agent_id, exclude_id=result.id)
        if baseline is not None:
            result.baseline_score = baseline.score
            result.delta = round(result.score - baseline.score, 4)
            result.regressed = result.delta < -0.05
        self._write_result(result)

    def _latest_baseline(self, agent_id: str, *, exclude_id: str = "") -> EvaluationResult | None:
        candidates: list[EvaluationResult] = []
        for path in self.runs_dir.glob("eval_*.json"):
            if path.stem == exclude_id:
                continue
            try:
                item = EvaluationResult.model_validate_json(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 - ignore unreadable historical reports
                continue
            if item.agent_id == agent_id and item.status == "completed":
                candidates.append(item)
        candidates.sort(key=lambda item: item.created_at, reverse=True)
        return candidates[0] if candidates else None

    def _write_result(self, result: EvaluationResult) -> None:
        self._write_json(self.runs_dir / f"{result.id}.json", result.model_dump(mode="json"))

    # ── reads and export ────────────────────────────────────────────────
    def list_results(self, limit: int = 50) -> list[EvaluationResult]:
        items: list[EvaluationResult] = []
        for path in self.runs_dir.glob("eval_*.json"):
            try:
                items.append(EvaluationResult.model_validate_json(path.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001
                logger.warning("Ignoring unreadable evaluation report %s", path)
        items.sort(key=lambda item: item.created_at, reverse=True)
        return items[: max(1, limit)]

    def get(self, eval_id: str) -> EvaluationResult:
        path = self.runs_dir / f"{eval_id}.json"
        if not path.exists():
            raise not_found("evaluation", eval_id)
        try:
            return EvaluationResult.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise AppError("evaluation_corrupt", f"Evaluation report {eval_id} could not be read", 500) from exc

    def export_jsonl(self, eval_id: str) -> str:
        result = self.get(eval_id)
        corpus = {task.id: task for task in self.corpus()["tasks"]}
        lines: list[str] = []
        for item in result.results:
            task = corpus.get(item.task_id)
            record = {
                "evaluation_id": result.id,
                "agent_id": result.agent_id,
                "agent_slug": result.agent_slug,
                "task": task.model_dump(mode="json") if task else {"id": item.task_id, "name": item.name},
                "result": item.model_dump(mode="json"),
                "score": result.score,
                "passed": result.passed,
                "baseline_score": result.baseline_score,
                "delta": result.delta,
            }
            lines.append(json.dumps(record, ensure_ascii=False))
        return "\n".join(lines) + ("\n" if lines else "")

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        tmp.replace(path)
