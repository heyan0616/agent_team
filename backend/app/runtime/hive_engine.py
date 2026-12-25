from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any

from app.core.errors import AppError
from app.core.utils import snippet, utcnow
from app.domain.models import Actor, Hive, Run
from app.runtime.hive_graph import ADVANCED_HIVE_TOPOLOGIES, run_hive_topology_graph
from app.runtime.run_manager import RunCancelled

logger = logging.getLogger("nexus.hive")


class HiveEngine:
    """Bounded multi-agent orchestration.

    Phase 1 keeps the HIVE execution model explicit instead of pretending to be
    an unbounded autonomous swarm:

      plan (coordinator analysis) → split into assignable tasks → run bounded
      parallel batches → review whole-round outputs → optionally revise →
      aggregate into a contract-shaped final report.

    All state that the UI renders (task board, messages, artifacts, reviews,
    unresolved issues, budgets) lives in ``run.hive_state`` so it survives
    paging and can be inspected after completion.
    """

    def __init__(self, platform: Any):
        self.platform = platform
        self.rm = platform.run_manager
        self.config = platform.config

    # ── validation ───────────────────────────────────────────────────────

    def validate(self, hive: Hive | dict[str, Any]) -> dict[str, Any]:
        data = hive.model_dump(mode="json") if hasattr(hive, "model_dump") else dict(hive or {})
        issues: list[dict[str, Any]] = []

        def add(severity: str, message: str, target: str | None = None) -> None:
            issues.append({"severity": severity, "message": message, **({"target": target} if target else {})})

        topology = str(data.get("topology") or "coordinator")
        if topology not in ("coordinator", "parallel_specialist", "review_debate", *ADVANCED_HIVE_TOPOLOGIES):
            add("error", f"Unsupported HIVE topology '{topology}'")
        members = data.get("members") or []
        if not isinstance(members, list) or not members:
            add("error", "A HIVE needs at least one specialist member")
            members = []

        def agent_exists(slug: str | None) -> bool:
            if not slug:
                return False
            try:
                agent = self.platform.defs.by_slug("agents", slug)
            except Exception:
                agent = None
            if agent is None:
                add("error", f"Agent '{slug}' does not exist", slug)
                return False
            if not getattr(agent, "enabled", True):
                add("error", f"Agent '{slug}' is disabled", slug)
                return False
            if self.platform.agent_engine == "copilot":
                for message in self.platform.copilot_engine.validate_agent(agent):
                    add("error", message, slug)
            return True

        coordinator = data.get("coordinator")
        if topology == "coordinator" and not coordinator:
            add("error", "Coordinator topology needs a coordinator agent")
        if coordinator:
            agent_exists(coordinator)
        seen: set[str] = set()
        for idx, member in enumerate(members):
            slug = member.get("agent") if isinstance(member, dict) else None
            if not slug:
                add("error", f"Member {idx + 1} is missing an agent reference")
                continue
            if slug in seen:
                add("warning", f"Agent '{slug}' appears more than once in the member roster", slug)
            seen.add(slug)
            agent_exists(slug)

        collab = data.get("collaboration") or {}
        budget = data.get("budget") or {}
        for field in ("reviewer", "final_aggregator"):
            if collab.get(field):
                agent_exists(collab[field])
        if topology == "review_debate" and collab.get("review_required", True):
            if not (collab.get("reviewer") or coordinator or collab.get("final_aggregator")):
                add("warning", "No reviewer is configured; a team member will be asked to review the round")
        max_rounds = int(collab.get("max_rounds") or 2)
        max_tasks = int(collab.get("max_tasks") or 6)
        if max_rounds < 1:
            add("error", "collaboration.max_rounds must be at least 1")
        if max_tasks < 1:
            add("error", "collaboration.max_tasks must be at least 1")
        if members and max_tasks < len(members):
            add("warning", f"max_tasks ({max_tasks}) is smaller than the roster ({len(members)}); extra members will not be assigned a task")
        for field in ("max_parallel_tasks", "max_parallel_members"):
            if int(collab.get(field) or 0) < 1:
                add("error", f"collaboration.{field} must be at least 1")
        for field in ("max_total_steps", "max_runtime_seconds", "max_model_calls"):
            if int(budget.get(field) or 0) < 1:
                add("error", f"budget.{field} must be at least 1")
        if int(budget.get("max_model_calls") or 0) and members and int(budget.get("max_model_calls") or 0) < 2:
            add("warning", "budget.max_model_calls is too small to delegate and synthesize")
        output = data.get("output") or {}
        if not (output.get("required_sections") or []):
            add("warning", "No output.required_sections are configured; the synthesis will use the default structure")

        errors = [x for x in issues if x["severity"] == "error"]
        return {
            "valid": not errors,
            "issues": issues,
            "errors": errors,
            "warnings": [x for x in issues if x["severity"] == "warning"],
            "member_count": len(members),
            "topology": topology,
        }

    # ── execution ────────────────────────────────────────────────────────

    async def execute(self, run: Run) -> None:
        snapshot = run.definition_snapshot or {}
        agents: dict[str, Any] = (snapshot.get("_resolved") or {}).get("agents") or {}
        collab = snapshot.get("collaboration") or {}
        output = snapshot.get("output") or {}
        members = snapshot.get("members") or []
        topology = str(snapshot.get("topology") or "coordinator")
        coordinator_slug = snapshot.get("coordinator")
        coordinator = agents.get(coordinator_slug) if coordinator_slug else None
        member_briefs = self._member_briefs(snapshot, agents)
        constraints = self._constraints(run)
        required_sections = list(output.get("required_sections") or [
            "Executive summary", "Findings", "Risks & open questions",
        ])
        max_rounds = max(1, int(collab.get("max_rounds") or 2))
        state = self._new_state(run, snapshot, agents, member_briefs, constraints, required_sections)
        run.hive_state = state
        self._touch(run, state)

        reviewer_slug, reviewer_agent = self._choose_reviewer(snapshot, state)
        state["reviewer"] = reviewer_slug
        state["reviewer_name"] = (reviewer_agent or {}).get("name")
        aggregator_slug, aggregator_agent = self._choose_aggregator(snapshot, state)
        state["aggregator"] = aggregator_slug
        state["aggregator_name"] = (aggregator_agent or {}).get("name")
        review_enabled = bool(collab.get("review_required", True)) and bool(reviewer_slug)
        state["review_required"] = review_enabled

        self._add_message(
            run, state,
            sender="hive", sender_name=coordinator.get("name") if coordinator else "Crewvane HIVE",
            sender_type="hive", recipient="team", recipient_name="Team",
            mtype="coordination",
            content=(
                f"**Mission accepted.** {run.task}\n\n"
                f"Topology: `{topology}` · {len(members)} specialist(s) · max {max_rounds} round(s)\n"
                f"Output contract: {', '.join(required_sections)}"
                + (f"\n\nConstraints: {', '.join(constraints)}" if constraints else "")
            ),
        )
        self._emit_hive(run, "hive.planning", "HIVE planning started", {"topology": topology})

        # 1. Coordinator's reading of the problem and work breakdown.
        if coordinator and topology == "coordinator":
            ok, reason = self._can_call(run, state, reserve=1)
            if ok:
                state["phase"] = "coordinator_analysis"
                self._emit_hive(run, "hive.phase.started", "Coordinator is analysing the goal", {"phase": state["phase"]})
                analysis_context = {
                    "goal": run.task,
                    "constraints": constraints,
                    "members": member_briefs,
                    "inputs": run.input,
                    "responsibility": "Clarify the goal, divide the work and set the quality bar for the team.",
                }
                try:
                    result = await self.platform.agent_executor.run_agent(
                        run.id, coordinator,
                        "Analyse the goal and produce a concise work breakdown and quality bar for this team.",
                        analysis_context,
                        phase="coordinator_analysis", node_id="hive", task_id="coordinator-analysis",
                        step_name="Coordinator analysis", round_index=1, auto_tools=False,
                        max_model_calls=max(1, self._model_limit(snapshot) - 1),
                    )
                    analysis = result["text"]
                    state["coordinator_analysis"] = analysis
                    art = await self.rm.add_artifact(
                        run.id, "coordinator-analysis.md", analysis, media_type="text/markdown",
                        step_id=result.get("step_id"), description="Coordinator's reading and work breakdown",
                    )
                    self._register_artifact(state, art, task_id=None, producer=coordinator_slug)
                    self._add_message(
                        run, state,
                        sender=coordinator_slug or "coordinator", sender_name=coordinator.get("name", "Coordinator"),
                        sender_type="agent", recipient="team", recipient_name="Team",
                        mtype="coordination", content=snippet(analysis, 1800),
                        artifact_id=art.id,
                    )
                    self._touch(run, state)
                except RunCancelled:
                    raise
                except AppError as exc:
                    if exc.code == "model_budget_exceeded":
                        state["limitations"].append("Coordinator analysis was skipped: model-call budget exhausted.")
                        self._add_message(
                            run, state, sender="system", sender_name="Crewvane", sender_type="system",
                            recipient="team", recipient_name="Team", mtype="system",
                            content="Coordinator analysis was skipped because the model-call budget was exhausted. The team proceeds with the configured member briefs.",
                        )
                        self._touch(run, state)
                    else:
                        raise
            else:
                state["limitations"].append(f"Coordinator analysis was skipped: {reason}.")
                self._touch(run, state)

        # 2. Create one assignable, acceptance-checked task per specialist.
        state["phase"] = "delegating"
        self._create_tasks(run, state, snapshot, agents, member_briefs)
        tasks: list[dict[str, Any]] = state["tasks"]
        if not tasks:
            raise AppError("hive_no_tasks", "No specialist tasks could be assigned. Check the member roster and max_tasks.", 422)
        self._refresh_assignments(state)
        self._touch(run, state)
        self._emit_hive(run, "hive.tasks.created", f"{len(tasks)} tasks delegated", {"count": len(tasks)})

        # 3. Execute rounds: pending tasks → review → optional revision. The
        # three new topologies run a compiled LangGraph control loop and hand
        # the resulting board back to the same synthesis path.
        if topology in ADVANCED_HIVE_TOPOLOGIES:
            await run_hive_topology_graph(
                self, run, state, snapshot, reviewer_slug, reviewer_agent or {}, member_briefs,
            )
            tasks = state["tasks"]
            current_round = int(state.get("round_index") or 1)
        else:
            current_round = 1
            state["round_index"] = current_round
            state["rounds_completed"] = 0
        while True:
            pending = [t for t in tasks if t.get("status") == "pending"]
            if pending:
                state["phase"] = "revision" if any(int(t.get("round") or 1) > 1 for t in pending) else "execution"
                self._emit_hive(
                    run, "hive.phase.started",
                    f"Round {current_round}: running {len(pending)} task(s)",
                    {"phase": state["phase"], "round_index": current_round, "pending": len(pending)},
                )
                await self._run_task_batch(run, state, snapshot, pending)
                self._touch(run, state)
            review_tasks = [t for t in tasks if t.get("status") == "review"]
            if not review_tasks:
                # The execution round completed even when review is disabled.
                state["rounds_completed"] = max(int(state.get("rounds_completed") or 0), current_round)
                self._touch(run, state)
                break

            can_review, reason = self._can_call(run, state, reserve=1)
            if not can_review or not reviewer_slug:
                state["limitations"].append(
                    f"Review round {current_round} was skipped: {reason or 'no reviewer available'}."
                )
                for task in review_tasks:
                    task["status"] = "done"
                    task["review_verdict"] = "skipped"
                    task["updated_at"] = self._now()
                state["rounds_completed"] = max(int(state.get("rounds_completed") or 0), current_round)
                self._add_message(
                    run, state, sender="system", sender_name="Crewvane", sender_type="system",
                    recipient="team", recipient_name="Team", mtype="system",
                    content=f"Review round {current_round} was skipped ({reason or 'no reviewer available'}). The final synthesis will carry the limitation explicitly.",
                )
                self._refresh_assignments(state)
                self._touch(run, state)
                break

            state["phase"] = "review"
            verdict, review_text, issues = await self._review_round(
                run, state, snapshot, reviewer_slug, reviewer_agent or {}, review_tasks, member_briefs,
            )
            state["rounds_completed"] = current_round
            self._refresh_assignments(state)
            self._touch(run, state)

            if verdict == "needs_revision" and current_round < max_rounds:
                next_round = current_round + 1
                for task in review_tasks:
                    task["status"] = "pending"
                    task["round"] = next_round
                    task["review_verdict"] = "needs_revision"
                    task["updated_at"] = self._now()
                    self._add_message(
                        run, state,
                        sender=reviewer_slug, sender_name=(reviewer_agent or {}).get("name", "Reviewer"),
                        sender_type="agent", recipient=task["assignee"], recipient_name=task["assignee_name"],
                        mtype="revision", task_id=task["id"], round_index=next_round,
                        content=(
                            f"**Revision requested for “{task['title']}” — round {next_round}.**\n\n"
                            f"{snippet(review_text, 1500)}\n\n"
                            "Address the review issues and return a complete revised contribution."
                        ),
                    )
                current_round = next_round
                state["round_index"] = current_round
                state["phase"] = "revision"
                self._touch(run, state)
                self._emit_hive(
                    run, "hive.revision.started", f"Review requested revisions; starting round {current_round}",
                    {"round_index": current_round, "tasks": [t["id"] for t in review_tasks]},
                )
                continue

            if verdict == "needs_revision":
                # Round ceiling reached: keep the evidence but mark the work
                # as unresolved instead of pretending the review passed.
                state["limitations"].append(
                    f"Review still requested changes after the maximum {max_rounds} round(s); "
                    "affected tasks are marked blocked and the issues remain open."
                )
                for task in review_tasks:
                    task["status"] = "blocked"
                    task["review_verdict"] = "needs_revision"
                    task["block_reason"] = "Review requires further revision; round limit reached."
                    task["updated_at"] = self._now()
            else:
                for task in review_tasks:
                    task["status"] = "done"
                    task["review_verdict"] = verdict
                    task["updated_at"] = self._now()
            self._refresh_assignments(state)
            self._touch(run, state)
            break

        if not any(t.get("result") for t in tasks):
            state["phase"] = "blocked"
            self._touch(run, state)
            raise AppError(
                "hive_no_results",
                "No team member produced a usable result. Open the task board to see each blocker.",
                500,
                {"tasks": [{"id": t.get("id"), "title": t.get("title"), "block_reason": t.get("block_reason")} for t in tasks]},
            )

        # 4. Final aggregation under the configured output contract.
        state["phase"] = "synthesis"
        self._emit_hive(run, "hive.phase.started", "Synthesising the final report", {"phase": "synthesis"})
        final_text = await self._synthesize(run, state, snapshot, agents, aggregator_slug, aggregator_agent, tasks)
        fmt = str(output.get("format") or "markdown")
        ext = "json" if fmt == "json" else "md"
        media = "application/json" if fmt == "json" else "text/markdown"
        art = await self.rm.add_artifact(
            run.id, f"hive-final-result.{ext}", final_text, media_type=media,
            description="Final HIVE synthesis",
        )
        self._register_artifact(state, art, task_id=None, producer=aggregator_slug or "hive")
        final_sender = aggregator_slug or "hive"
        final_name = (aggregator_agent or {}).get("name") or (coordinator or {}).get("name") or "Crewvane HIVE"
        self._add_message(
            run, state, sender=final_sender, sender_name=final_name, sender_type="agent" if aggregator_slug else "hive",
            recipient="user", recipient_name="You", mtype="final", content=snippet(final_text, 1600), artifact_id=art.id,
        )
        state["final_result"] = final_text
        state["phase"] = "complete"
        state["completed_at"] = self._now()
        state["limitations"] = list(dict.fromkeys(state["limitations"]))
        state["unresolved_issues"] = list(dict.fromkeys(state["unresolved_issues"]))[:24]
        state["required_sections"] = required_sections
        state["output_format"] = fmt
        run.result = {
            "text": final_text,
            "final_result": final_text,
            "format": fmt,
            "required_sections": required_sections,
            "rounds_completed": state.get("rounds_completed", 0),
            "round_index": state.get("round_index", 1),
            "task_count": len(tasks),
            "completed_task_count": len([t for t in tasks if t.get("status") == "done"]),
            "blocked_task_count": len([t for t in tasks if t.get("status") == "blocked"]),
            "unresolved_issues": state["unresolved_issues"],
            "artifact_id": art.id,
        }
        self._touch(run, state)
        self._emit_hive(run, "hive.completed", "HIVE synthesis completed", {
            "rounds_completed": state.get("rounds_completed", 0),
            "tasks": len(tasks),
            "blocked_tasks": len([t for t in tasks if t.get("status") == "blocked"]),
            "artifact_id": art.id,
        })

    # ── state / message / artifact helpers ───────────────────────────────

    @staticmethod
    def _now() -> str:
        return utcnow().isoformat()

    @staticmethod
    def _constraints(run: Run) -> list[str]:
        raw = (run.input or {}).get("constraints")
        if raw is None:
            return []
        if isinstance(raw, str):
            return [raw] if raw.strip() else []
        if isinstance(raw, list):
            return [str(x) for x in raw if str(x).strip()]
        return [str(raw)]

    def _new_state(
        self, run: Run, snapshot: dict[str, Any], agents: dict[str, Any],
        member_briefs: list[dict[str, Any]], constraints: list[str], required_sections: list[str],
    ) -> dict[str, Any]:
        budget = snapshot.get("budget") or {}
        collab = snapshot.get("collaboration") or {}
        return {
            "goal": run.task,
            "constraints": constraints,
            "topology": snapshot.get("topology") or "coordinator",
            "coordinator": snapshot.get("coordinator"),
            "coordinator_name": (agents.get(snapshot.get("coordinator")) or {}).get("name"),
            "members": member_briefs,
            "phase": "planning",
            "round_index": 0,
            "rounds_completed": 0,
            "max_rounds": int(collab.get("max_rounds") or 2),
            "review_required": bool(collab.get("review_required", True)),
            "reviewer": None,
            "reviewer_name": None,
            "aggregator": None,
            "aggregator_name": None,
            "tasks": [],
            "assignments": [],
            "messages": [],
            "artifacts": [],
            "reviews": [],
            "unresolved_issues": [],
            "limitations": [],
            "required_sections": required_sections,
            "output_format": (snapshot.get("output") or {}).get("format") or "markdown",
            "coordinator_analysis": None,
            "final_result": None,
            "budget": {
                "max_total_steps": int(budget.get("max_total_steps") or 24),
                "max_runtime_seconds": int(budget.get("max_runtime_seconds") or 300),
                "max_model_calls": int(budget.get("max_model_calls") or 16),
            },
            "budget_usage": {},
            "inputs": {k: v for k, v in (run.input or {}).items() if k not in ("task", "constraints", "data")},
            "started_at": self._now(),
            "completed_at": None,
        }

    def _touch(self, run: Run, state: dict[str, Any]) -> None:
        try:
            started = datetime.fromisoformat(state.get("started_at") or "")
            elapsed = max(0.0, (utcnow() - started).total_seconds())
        except (TypeError, ValueError):
            elapsed = 0.0
        usage = dict(run.budget_usage or {})
        usage["steps"] = len(run.steps)
        usage["elapsed_seconds"] = round(elapsed, 2)
        state["budget_usage"] = usage
        state["updated_at"] = self._now()
        run.hive_state = state
        try:
            self.rm.store.save(run)
        except Exception:  # pragma: no cover - persistence is best effort
            logger.exception("Could not save HIVE state")

    def _member_briefs(self, snapshot: dict[str, Any], agents: dict[str, Any]) -> list[dict[str, Any]]:
        briefs: list[dict[str, Any]] = []
        for member in snapshot.get("members") or []:
            slug = member.get("agent") if isinstance(member, dict) else None
            if not slug:
                continue
            agent = agents.get(slug) or {}
            briefs.append({
                "agent": slug,
                "name": agent.get("name") or slug,
                "role": agent.get("role") or "Specialist",
                "responsibility": (member.get("responsibility") if isinstance(member, dict) else "")
                or agent.get("role") or "Independent analysis",
            })
        return briefs

    def _add_message(
        self, run: Run, state: dict[str, Any], *, sender: str, sender_name: str, sender_type: str,
        recipient: str, recipient_name: str | None, mtype: str, content: str,
        task_id: str | None = None, round_index: int | None = None, artifact_id: str | None = None,
    ) -> dict[str, Any]:
        now = self._now()
        message = {
            "id": f"msg-{len(state['messages']) + 1}",
            "sender": sender,
            "sender_name": sender_name,
            "sender_type": sender_type,
            "recipient": recipient,
            "recipient_name": recipient_name,
            "type": mtype,
            "content": content,
            "summary": snippet(content.replace("**", ""), 220),
            "task_id": task_id,
            "round_index": round_index,
            "artifact_id": artifact_id,
            "created_at": now,
        }
        state["messages"].append(message)
        actor_type = sender_type if sender_type in ("agent", "user", "tool", "hive") else "system"
        actor = Actor(type=actor_type, id=sender, name=sender_name)
        self.rm._emit(
            run.id, "hive.message.created",
            actor=actor, summary=f"{sender_name} → {recipient_name or recipient}: {message['summary']}",
            payload={"message": message},
        )
        return message

    def _register_artifact(self, state: dict[str, Any], art: Any, *, task_id: str | None, producer: str | None) -> dict[str, Any]:
        entry = {
            "id": getattr(art, "id", None),
            "name": getattr(art, "name", ""),
            "media_type": getattr(art, "media_type", "text/markdown"),
            "size_bytes": getattr(art, "size_bytes", 0),
            "task_id": task_id,
            "producer": producer,
            "created_at": getattr(art, "created_at", None).isoformat() if getattr(art, "created_at", None) else self._now(),
        }
        state["artifacts"].append(entry)
        return entry

    def _refresh_assignments(self, state: dict[str, Any]) -> None:
        state["assignments"] = [
            {
                "task_id": task["id"],
                "agent": task["assignee"],
                "assignee_name": task["assignee_name"],
                "round": task.get("round", 1),
                "status": task.get("status", "pending"),
                "title": task["title"],
            }
            for task in state.get("tasks", [])
        ]

    def _emit_hive(self, run: Run, event_type: str, summary: str, payload: dict[str, Any] | None = None) -> None:
        self.rm._emit(run.id, event_type, summary=summary, payload=payload or {})

    # ── budget helpers ───────────────────────────────────────────────────

    def _model_limit(self, snapshot: dict[str, Any]) -> int:
        configured = int(self.config.get("runtime.max_model_calls_per_run", 100))
        own = int((snapshot.get("budget") or {}).get("max_model_calls") or 16)
        return max(0, min(configured, own))

    def _can_call(self, run: Run, state: dict[str, Any], *, reserve: int = 0) -> tuple[bool, str]:
        used = int((run.budget_usage or {}).get("model_calls", 0))
        budget = state.get("budget") or {}
        limit = min(self._model_limit(run.definition_snapshot or {}), int(budget.get("max_model_calls") or 0) or 10**9)
        if used >= max(0, limit - reserve):
            return False, f"model-call budget reached ({used}/{limit})"
        max_steps = int(budget.get("max_total_steps") or 24)
        if len(run.steps) >= max(1, max_steps - 1):
            return False, f"step budget reached ({len(run.steps)}/{max_steps})"
        try:
            started = datetime.fromisoformat(state.get("started_at") or "")
            elapsed = (utcnow() - started).total_seconds()
        except (TypeError, ValueError):
            elapsed = 0.0
        max_seconds = int(budget.get("max_runtime_seconds") or 300)
        if elapsed >= max(1.0, max_seconds - 2):
            return False, f"runtime budget reached ({elapsed:.0f}s/{max_seconds}s)"
        return True, ""

    # ── agents / task construction ───────────────────────────────────────

    def _choose_reviewer(self, snapshot: dict[str, Any], state: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
        agents: dict[str, Any] = (snapshot.get("_resolved") or {}).get("agents") or {}
        collab = snapshot.get("collaboration") or {}
        candidates = [collab.get("reviewer"), snapshot.get("coordinator"), collab.get("final_aggregator")]
        candidates.extend(m.get("agent") for m in snapshot.get("members") or [] if isinstance(m, dict))
        for slug in candidates:
            if slug and slug in agents:
                return slug, agents[slug]
        return None, None

    def _choose_aggregator(self, snapshot: dict[str, Any], state: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
        agents: dict[str, Any] = (snapshot.get("_resolved") or {}).get("agents") or {}
        collab = snapshot.get("collaboration") or {}
        candidates = [collab.get("final_aggregator"), snapshot.get("coordinator"), collab.get("reviewer")]
        candidates.extend(m.get("agent") for m in snapshot.get("members") or [] if isinstance(m, dict))
        for slug in candidates:
            if slug and slug in agents:
                return slug, agents[slug]
        return None, None

    def _create_tasks(
        self, run: Run, state: dict[str, Any], snapshot: dict[str, Any],
        agents: dict[str, Any], member_briefs: list[dict[str, Any]],
    ) -> None:
        collab = snapshot.get("collaboration") or {}
        max_tasks = max(1, int(collab.get("max_tasks") or 6))
        require_acceptance = bool(collab.get("require_task_acceptance_criteria", True))
        coordinator_slug = snapshot.get("coordinator")
        coordinator = agents.get(coordinator_slug) if coordinator_slug else None
        sender_slug = coordinator_slug or "hive"
        sender_name = (coordinator or {}).get("name") or "Crewvane HIVE"
        sender_type = "agent" if coordinator else "hive"
        used_titles: set[str] = set()
        for idx, member in enumerate(snapshot.get("members") or []):
            if len(state["tasks"]) >= max_tasks:
                state["limitations"].append(
                    f"Task cap reached: {max_tasks} task(s) allowed, {len(member_briefs) - idx} member brief(s) not assigned."
                )
                break
            if not isinstance(member, dict) or not member.get("agent"):
                continue
            slug = member["agent"]
            agent = agents.get(slug) or {}
            if not agent:
                state["limitations"].append(f"Member '{slug}' was skipped because its agent definition is missing.")
                continue
            name = agent.get("name") or slug
            role = agent.get("role") or "Specialist"
            responsibility = member.get("responsibility") or role or "Independent analysis"
            title = f"{name} — {responsibility}"
            if len(title) > 88:
                title = title[:87].rstrip() + "…"
            base_title = title
            n = 2
            while title in used_titles:
                title = f"{base_title} ({n})"
                n += 1
            used_titles.add(title)
            task_id = f"task-{len(state['tasks']) + 1}"
            acceptance = []
            if require_acceptance:
                acceptance = [
                    f"Directly address the assigned responsibility: {responsibility}",
                    "Separate evidence, assumptions and recommendations; name the trade-offs.",
                    "Return concrete findings, risks/open questions and a recommended next step in Markdown.",
                ]
            description = (
                f"You are {name}, the team's {role}. Work on this task for the shared goal.\n\n"
                f"## Shared goal\n{run.task}\n\n"
                f"## Your responsibility\n{responsibility}\n\n"
                "Work independently from your own lens. Do not wait for another specialist's output; "
                "the reviewer will integrate across contributions afterwards."
            )
            if state.get("constraints"):
                description += "\n\n## Constraints\n" + "\n".join(f"- {c}" for c in state["constraints"])
            if acceptance:
                description += "\n\n## Acceptance criteria\n" + "\n".join(f"- {a}" for a in acceptance)
            data_note = (run.input or {}).get("data")
            if data_note:
                description += "\n\n## Supplied data\n" + json.dumps(data_note, ensure_ascii=False, default=str)[:1500]
            task = {
                "id": task_id,
                "title": title,
                "description": description,
                "responsibility": responsibility,
                "assignee": slug,
                "assignee_name": name,
                "assignee_role": role,
                "status": "pending",
                "round": 1,
                "acceptance_criteria": acceptance,
                "result": None,
                "artifact_ids": [],
                "created_at": self._now(),
                "updated_at": self._now(),
            }
            state["tasks"].append(task)
            self._add_message(
                run, state, sender=sender_slug, sender_name=sender_name, sender_type=sender_type,
                recipient=slug, recipient_name=name, mtype="delegation",
                task_id=task_id, round_index=1,
                content=(
                    f"**Task assigned — {title}**\n\n{responsibility}\n\n"
                    + ("**Acceptance criteria**\n" + "\n".join(f"- {a}" for a in acceptance) if acceptance else "")
                ),
            )

    # ── task execution ───────────────────────────────────────────────────

    async def _run_task_batch(
        self, run: Run, state: dict[str, Any], snapshot: dict[str, Any], tasks: list[dict[str, Any]],
    ) -> None:
        collab = snapshot.get("collaboration") or {}
        limit = max(1, min(
            int(collab.get("max_parallel_tasks") or 2),
            int(collab.get("max_parallel_members") or 3),
        ))
        sem = asyncio.Semaphore(limit)

        async def worker(task: dict[str, Any]) -> None:
            async with sem:
                await self._run_one_task(run, state, snapshot, task)

        results = await asyncio.gather(*(worker(t) for t in tasks), return_exceptions=True)
        for task, result in zip(tasks, results):
            if isinstance(result, BaseException):
                if task.get("status") in ("pending", "in_progress"):
                    task["status"] = "blocked"
                    task["block_reason"] = f"Unexpected error: {type(result).__name__}: {snippet(str(result), 300)}"
                    task["updated_at"] = self._now()
                if isinstance(result, (RunCancelled, asyncio.CancelledError)):
                    raise result
                raise result

    async def _run_one_task(
        self, run: Run, state: dict[str, Any], snapshot: dict[str, Any], task: dict[str, Any],
    ) -> None:
        task_id = task["id"]
        await self.rm.gate(run.id)
        ok, reason = self._can_call(run, state, reserve=1)
        if not ok:
            task["status"] = "blocked"
            task["block_reason"] = f"Skipped before start: {reason}."
            task["updated_at"] = self._now()
            self._refresh_assignments(state)
            self._touch(run, state)
            self._add_message(
                run, state, sender="system", sender_name="Crewvane", sender_type="system",
                recipient=task["assignee"], recipient_name=task["assignee_name"], mtype="blocked",
                task_id=task_id, round_index=task.get("round", 1),
                content=f"Task was not started because the {reason}. Try again with a larger budget.",
            )
            self._emit_hive(run, "hive.task.blocked", f"Task blocked: {task['title']}", {"task_id": task_id, "reason": task["block_reason"]})
            return
        agents: dict[str, Any] = (snapshot.get("_resolved") or {}).get("agents") or {}
        agent = agents.get(task["assignee"])
        if not agent:
            task["status"] = "blocked"
            task["block_reason"] = f"Agent '{task['assignee']}' is not in the run snapshot."
            task["updated_at"] = self._now()
            self._refresh_assignments(state)
            self._touch(run, state)
            return
        round_index = int(task.get("round") or 1)
        phase = "revision" if round_index > 1 else "task"
        task["status"] = "in_progress"
        task["started_at"] = self._now()
        task["updated_at"] = self._now()
        # A task that was started and then fails keeps its previous result as
        # the last usable evidence; its round history records the failed try.
        task.setdefault("history", [])
        self._refresh_assignments(state)
        self._touch(run, state)
        self._emit_hive(
            run, "hive.task.started",
            f"{task['assignee_name']} started: {task['title']}",
            {"task_id": task_id, "round_index": round_index, "task": task},
        )
        member_briefs = state.get("members") or []
        context: dict[str, Any] = {
            "goal": run.task,
            "task": task["description"],
            "brief": task["description"],
            "responsibility": task["responsibility"],
            "constraints": state.get("constraints") or [],
            "inputs": run.input,
            "data": (run.input or {}).get("data"),
            "coordination_brief": state.get("coordinator_analysis") or "",
            "members": member_briefs,
            "round_index": round_index,
            "required_sections": state.get("required_sections") or [],
            "task_title": task["title"],
            "task_id": task_id,
            "acceptance_criteria": task.get("acceptance_criteria") or [],
        }
        if phase == "revision":
            context["review"] = state.get("last_review_text") or ""
            context["review_issues"] = state.get("last_review_issues") or []
        if phase == "revision":
            task_text = (
                f"Revise your contribution “{task['title']}” for the shared goal. "
                "The reviewer found issues in the previous round. Address every issue explicitly and "
                "return a complete, improved contribution — not just a diff."
            )
            if context.get("review_issues"):
                task_text += "\n\nReview issues:\n" + "\n".join(f"- {x}" for x in context["review_issues"][:8])
            step_name = f"Revise · {task['assignee_name']} — {task['title']}"
        else:
            task_text = task["description"]
            step_name = f"{task['assignee_name']} — {task['title']}"
        try:
            result = await self.platform.agent_executor.run_agent(
                run.id, agent, task_text, context,
                phase=phase, node_id="hive", task_id=task_id,
                round_index=round_index, step_name=step_name, auto_tools=True,
                max_model_calls=max(1, self._model_limit(snapshot) - 1),
            )
        except RunCancelled:
            raise
        except AppError as exc:
            task["status"] = "blocked"
            task["block_reason"] = snippet(exc.message, 400)
            task["error"] = exc.code
            task["updated_at"] = self._now()
            task["history"].append({
                "round": round_index, "phase": phase, "status": "blocked",
                "summary": snippet(exc.message, 300), "completed_at": self._now(),
            })
            if exc.code == "model_budget_exceeded":
                state["limitations"].append(
                    f"Task “{task['title']}” was stopped by the model-call budget during round {round_index}."
                )
            self._refresh_assignments(state)
            self._touch(run, state)
            self._add_message(
                run, state, sender="system", sender_name="Crewvane", sender_type="system",
                recipient=task["assignee"], recipient_name=task["assignee_name"], mtype="blocked",
                task_id=task_id, round_index=round_index,
                content=(
                    f"**Task blocked — {task['title']}** (round {round_index})\n\n"
                    f"Reason: {snippet(exc.message, 500)}\n\n"
                    "The task board keeps the blocker visible; other specialists continue where possible."
                ),
            )
            self._emit_hive(
                run, "hive.task.blocked", f"{task['assignee_name']} blocked: {task['title']}",
                {"task_id": task_id, "round_index": round_index, "reason": task["block_reason"], "code": exc.code},
            )
            return
        text = result["text"]
        task["result"] = text
        task["last_result_round"] = round_index
        task["error"] = None
        task["block_reason"] = None
        task["updated_at"] = self._now()
        task["last_completed_at"] = self._now()
        pod = {
            "model_calls": result.get("model_calls"),
            "usage": result.get("usage"),
            "provider": (result.get("provider") or {}).get("provider_label"),
        }
        task["last_run"] = pod
        art_name = f"{task_id}-{task['assignee']}-round-{round_index}.md".replace("/", "-")
        art = await self.rm.add_artifact(
            run.id, art_name, text, media_type="text/markdown",
            step_id=result.get("step_id"),
            description=f"{task['assignee_name']} · round {round_index} · {task['title']}",
        )
        task.setdefault("artifact_ids", []).append(art.id)
        task["history"].append({
            "round": round_index, "phase": phase, "status": "completed",
            "artifact_id": art.id, "summary": snippet(text, 320), "completed_at": self._now(),
        })
        self._register_artifact(state, art, task_id=task_id, producer=task["assignee"])
        task["status"] = "review" if state.get("review_required") and state.get("reviewer") else "done"
        if task["status"] == "done":
            task["review_verdict"] = task.get("review_verdict") or "not_required"
        self._refresh_assignments(state)
        self._touch(run, state)
        coord_slug = state.get("coordinator") or "team"
        coord_name = state.get("coordinator_name") or "Team"
        self._add_message(
            run, state, sender=task["assignee"], sender_name=task["assignee_name"], sender_type="agent",
            recipient=coord_slug, recipient_name=coord_name, mtype="report",
            task_id=task_id, round_index=round_index, artifact_id=art.id,
            content=(
                f"**Report — {task['title']} (round {round_index})**\n\n"
                f"{snippet(text, 1300)}\n\n_Full artifact: {art.name}_"
            ),
        )
        self._emit_hive(
            run, "hive.task.completed",
            f"{task['assignee_name']} completed: {task['title']}",
            {"task_id": task_id, "round_index": round_index, "status": task["status"], "artifact_id": art.id},
        )

    # ── review ───────────────────────────────────────────────────────────

    async def _review_round(
        self, run: Run, state: dict[str, Any], snapshot: dict[str, Any],
        reviewer_slug: str, reviewer_agent: dict[str, Any], review_tasks: list[dict[str, Any]],
        member_briefs: list[dict[str, Any]],
    ) -> tuple[str, str, list[str]]:
        round_index = int(state.get("round_index") or 1)
        task_outputs = {
            t["title"]: (t.get("result") or "")[:3200]
            for t in review_tasks if t.get("result")
        }
        reviewer_name = reviewer_agent.get("name") or reviewer_slug
        is_demo = self._is_demo_provider(reviewer_agent)
        # The built-in studio engine is deterministic; forcing one revision
        # round when budget allows lets the local demo exercise the full loop.
        force_revision = bool(is_demo and round_index < int(state.get("max_rounds") or 2))
        review_context: dict[str, Any] = {
            "goal": run.task,
            "constraints": state.get("constraints") or [],
            "task_outputs": task_outputs,
            "member_outputs": task_outputs,
            "unresolved_issues": list(state.get("unresolved_issues") or []),
            "rounds_completed": int(state.get("rounds_completed") or 0),
            "round_index": round_index,
            "max_rounds": int(state.get("max_rounds") or 2),
            "required_sections": state.get("required_sections") or [],
            "review_round": round_index,
            "reviewer": reviewer_name,
            "members": member_briefs,
            "force_needs_revision": force_revision,
            "brief": (
                "Review the team's round contributions. Identify only decision-relevant gaps: evidence, "
                "integration, ownership and risks. End with a line `Verdict: PASS` or `Verdict: NEEDS_REVISION`."
            ),
            "task": "Review the team's contributions for this round.",
        }
        review_prompt = (
            f"Review the team's round {round_index} contributions for the shared goal. "
            "Be specific and concise. List issues to close, open questions, and finish with "
            "`Verdict: PASS` (with conditions if needed) or `Verdict: NEEDS_REVISION`. "
            "Use only the supplied outputs; do not invent evidence."
        )
        result = await self.platform.agent_executor.run_agent(
            run.id, reviewer_agent, review_prompt, review_context,
            phase="review", node_id="hive", task_id=None, round_index=round_index,
            step_name=f"Review round {round_index} · {reviewer_name}", auto_tools=False,
            max_model_calls=max(1, self._model_limit(snapshot) - 1),
        )
        review_text = result["text"]
        verdict, raw_verdict = self._parse_verdict(review_text)
        issues = self._extract_issues(review_text)
        for issue in issues:
            if issue not in state["unresolved_issues"]:
                state["unresolved_issues"].append(issue)
        state["last_review_text"] = review_text
        state["last_review_issues"] = issues
        art = await self.rm.add_artifact(
            run.id, f"review-round-{round_index}.md", review_text, media_type="text/markdown",
            step_id=result.get("step_id"), description=f"Review by {reviewer_name} · round {round_index}",
        )
        self._register_artifact(state, art, task_id=None, producer=reviewer_slug)
        review_record = {
            "id": f"review-{len(state['reviews']) + 1}",
            "round": round_index,
            "reviewer": reviewer_slug,
            "reviewer_name": reviewer_name,
            "verdict": verdict,
            "raw_verdict": raw_verdict,
            "summary": snippet(review_text, 400),
            "issues": issues,
            "review_text": review_text,
            "artifact_id": art.id,
            "created_at": self._now(),
        }
        state["reviews"].append(review_record)
        coord_slug = state.get("coordinator") or "team"
        coord_name = state.get("coordinator_name") or "Team"
        self._add_message(
            run, state, sender=reviewer_slug, sender_name=reviewer_name, sender_type="agent",
            recipient=coord_slug, recipient_name=coord_name, mtype="review",
            round_index=round_index, artifact_id=art.id,
            content=(
                f"**Review — round {round_index} · Verdict: {verdict.replace('_', ' ').upper()}**\n\n"
                f"{snippet(review_text, 1600)}\n\n_Full review: {art.name}_"
            ),
        )
        self._touch(run, state)
        self._emit_hive(
            run, "hive.review.completed",
            f"Review round {round_index}: {verdict.replace('_', ' ')}",
            {"round": round_index, "verdict": verdict, "reviewer": reviewer_slug, "issue_count": len(issues)},
        )
        return verdict, review_text, issues

    def _is_demo_provider(self, agent: dict[str, Any]) -> bool:
        profile = agent.get("model_profile") or "default_reasoning"
        try:
            provider_id, _label, _cfg = self.config.provider_for(profile)
            return str(provider_id) == "studio"
        except Exception:
            return False

    @staticmethod
    def _parse_verdict(text: str) -> tuple[str, str]:
        plain = re.sub(r"[*_`]", "", text or "")
        matches = re.findall(
            r"verdict\s*[:\-–]?\s*(pass(?:\s+with\s+conditions)?|needs\s+revision|reject)",
            plain, flags=re.IGNORECASE,
        )
        raw = matches[-1].strip() if matches else ""
        low = raw.lower()
        if low.startswith("needs") or low == "reject":
            return "needs_revision", raw or "needs_revision"
        if low.startswith("pass"):
            return "pass", raw
        # A review without a machine-readable verdict should not trap the
        # team in repeated revision loops. Pass conditionally and surface it.
        return "pass", raw

    @staticmethod
    def _extract_issues(text: str) -> list[str]:
        issues: list[str] = []
        current = ""
        keywords = ("issue", "question", "revision", "challenge", "condition", "gap", "risk")
        for line in (text or "").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                current = stripped.lstrip("#").strip().rstrip(":").lower()
                continue
            bold_header = re.fullmatch(r"\*\*([^*]+?)\*\*", stripped)
            if bold_header:
                current = bold_header.group(1).strip().rstrip(":").lower()
                continue
            if stripped.startswith(("- ", "* ")) and any(k in current for k in keywords):
                item = re.sub(r"^[-*]\s+", "", stripped)
                item = re.sub(r"\*\*", "", item).strip()
                if item and item not in issues:
                    issues.append(item)
        return issues[:8]

    # ── synthesis ────────────────────────────────────────────────────────

    async def _synthesize(
        self, run: Run, state: dict[str, Any], snapshot: dict[str, Any], agents: dict[str, Any],
        aggregator_slug: str | None, aggregator_agent: dict[str, Any] | None, tasks: list[dict[str, Any]],
    ) -> str:
        outputs = {t["title"]: (t.get("result") or "")[:3200] for t in tasks if t.get("result")}
        blocked = [
            {"title": t["title"], "assignee": t["assignee_name"], "reason": t.get("block_reason") or t.get("error") or "blocked"}
            for t in tasks if t.get("status") == "blocked"
        ]
        context: dict[str, Any] = {
            "goal": run.task,
            "constraints": state.get("constraints") or [],
            "member_outputs": outputs,
            "task_outputs": outputs,
            "unresolved_issues": list(state.get("unresolved_issues") or []),
            "rounds_completed": int(state.get("rounds_completed") or 0),
            "required_sections": state.get("required_sections") or [],
            "format": state.get("output_format") or "markdown",
            "reviews": [
                {"round": r["round"], "verdict": r["verdict"], "summary": r["summary"]}
                for r in state.get("reviews") or []
            ],
            "blocked_tasks": blocked,
            "limitations": list(state.get("limitations") or []),
            "members": state.get("members") or [],
            "data": (run.input or {}).get("data"),
            "brief": (
                "Aggregate the team's contributions into one decision-ready deliverable. "
                "Integrate, do not concatenate. Honour the required sections and unresolved issues."
            ),
            "task": "Synthesise the team's final deliverable.",
        }
        if aggregator_agent:
            ok, reason = self._can_call(run, state, reserve=0)
            if ok:
                prompt = (
                    "Synthesise the team's contributions into the final deliverable. Use the required sections: "
                    + ", ".join(state.get("required_sections") or [])
                    + ". Preserve material disagreements and unresolved questions; do not pretend blocked tasks succeeded."
                )
                try:
                    result = await self.platform.agent_executor.run_agent(
                        run.id, aggregator_agent, prompt, context,
                        phase="synthesis", node_id="hive", task_id=None,
                        round_index=int(state.get("round_index") or 1),
                        step_name=f"Final synthesis · {aggregator_agent.get('name', 'Aggregator')}",
                        auto_tools=False, max_model_calls=self._model_limit(snapshot),
                    )
                    text = result["text"]
                    if text and text.strip():
                        return text
                    state["limitations"].append("The synthesis model returned empty content; a local structured fallback was used.")
                except AppError as exc:
                    if exc.code == "model_budget_exceeded":
                        state["limitations"].append("Final synthesis model call was refused by the model-call budget; a local structured fallback was used.")
                    elif exc.code == "agent_timeout":
                        state["limitations"].append("Final synthesis timed out; a local structured fallback was used.")
                    else:
                        raise
            else:
                state["limitations"].append(f"Final synthesis model call was skipped ({reason}); a local structured fallback was used.")
        else:
            state["limitations"].append("No aggregator agent was available; a local structured fallback was used.")
        return self._fallback_report(state, outputs, blocked)

    def _fallback_report(self, state: dict[str, Any], outputs: dict[str, str], blocked: list[dict[str, Any]]) -> str:
        sections = state.get("required_sections") or ["Executive summary", "Findings", "Risks & open questions"]
        lines: list[str] = [
            f"# {snippet(state.get('goal') or 'HIVE result', 90)}",
            "",
            "> **Synthesis fallback:** the aggregator model call was not available under the run budget. "
            "This report is assembled deterministically from completed task outputs and review records.",
            "",
        ]
        used: set[str] = set()
        for section in sections:
            low = str(section).lower()
            if ("summary" in low or "结论" in low) and "summary" not in used:
                used.add("summary")
                lines += [
                    f"## {section}", "",
                    f"- **Goal:** {snippet(state.get('goal') or '', 500)}",
                    f"- **Completed contributions:** {len(outputs)}",
                    f"- **Review rounds completed:** {state.get('rounds_completed', 0)}",
                    f"- **Open issues:** {len(state.get('unresolved_issues') or [])}",
                    "",
                ]
            elif ("risk" in low or "question" in low or "风险" in low) and "risk" not in used:
                used.add("risk")
                lines += [f"## {section}", ""]
                for issue in state.get("unresolved_issues") or []:
                    lines.append(f"- {issue}")
                if not state.get("unresolved_issues"):
                    lines.append("- No open issues were extracted; validate assumptions before acting.")
                for item in blocked:
                    lines.append(f"- **Blocked:** {item['title']} — {item['reason']}")
                lines.append("")
            else:
                lines += [f"## {section}", ""]
                if outputs:
                    for title, text in list(outputs.items())[:8]:
                        lines.append(f"### {title}")
                        lines.append(snippet(text, 500))
                        lines.append("")
                else:
                    lines.append("- No completed specialist output was available for this section.")
                    lines.append("")
        if state.get("limitations"):
            lines += ["## Run limitations", ""] + [f"- {x}" for x in state["limitations"]] + [""]
        return "\n".join(lines)
