from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
from typing import Any

from app.core.errors import AppError
from app.core.utils import snippet
from app.domain.models import Actor, Run, StepStatus, Workflow
from app.runtime.run_manager import RunCancelled

logger = logging.getLogger("nexus.workflow")

TERMINAL_NODE_STATES = {"done", "skipped", "failed"}
_SUBFLOW_DEPTH: contextvars.ContextVar[int] = contextvars.ContextVar(
    "nexus_workflow_subflow_depth", default=0,
)
CONDITION_OPS = {
    "contains", "not_contains", "equals", "not_equals", "starts_with", "ends_with",
    "greater_than", "less_than", "exists", "is_empty", "matches",
}


class WorkflowEngine:
    """DAG executor with structured conditions, parallel branches and approvals.

    The engine is deliberately deterministic and loop-free in the MVP: a run
    never silently executes forever. Conditions are structured (subject,
    operator, value) and never evaluated with eval()/exec().
    """

    runtime_name = "legacy"
    supports_resume = False

    def __init__(self, platform: Any):
        self.platform = platform
        self.rm = platform.run_manager
        self.config = platform.config

    # ── validation ───────────────────────────────────────────────────────

    def validate(self, workflow: Workflow | dict[str, Any]) -> dict[str, Any]:
        data = workflow.model_dump(mode="json") if hasattr(workflow, "model_dump") else dict(workflow or {})
        issues: list[dict[str, Any]] = []

        def add(severity: str, message: str, node_id: str | None = None) -> None:
            issues.append({"severity": severity, "message": message, **({"node_id": node_id} if node_id else {})})

        nodes = data.get("nodes") or []
        edges = data.get("edges") or []
        if not isinstance(nodes, list) or not nodes:
            add("error", "Workflow must contain at least one node")
            nodes = []
        if not isinstance(edges, list):
            add("error", "Workflow edges must be a list")
            edges = []
        ids = [str(n.get("id") or "") for n in nodes]
        if any(not i for i in ids):
            add("error", "Every node needs a non-empty id")
        duplicates = sorted({i for i in ids if i and ids.count(i) > 1})
        if duplicates:
            add("error", f"Duplicate node ids: {', '.join(duplicates)}")
        id_set = set(ids)
        node_map = {str(n.get("id")): n for n in nodes}
        types = {i: str(n.get("type")) for i, n in node_map.items()}

        starts = [i for i, t in types.items() if t == "start"]
        ends = [i for i, t in types.items() if t == "end"]
        if not starts:
            add("error", "Workflow needs a start node")
        if not ends:
            add("error", "Workflow needs an end node")
        if len(starts) > 1:
            add("warning", "Multiple start nodes found; all will run independently")

        out_edges: dict[str, list[dict[str, Any]]] = {i: [] for i in ids}
        in_edges: dict[str, list[dict[str, Any]]] = {i: [] for i in ids}
        edge_ids = []
        for idx, edge in enumerate(edges):
            eid = str(edge.get("id") or f"edge-{idx}")
            edge_ids.append(eid)
            src, dst = str(edge.get("source") or ""), str(edge.get("target") or "")
            if src not in id_set:
                add("error", f"Edge {eid} references unknown source node '{src}'")
            if dst not in id_set:
                add("error", f"Edge {eid} references unknown target node '{dst}'")
            if src == dst:
                add("error", f"Edge {eid} has the same source and target node")
            if src in id_set and dst in id_set:
                out_edges[src].append(edge)
                in_edges[dst].append(edge)
                if types.get(src) == "condition":
                    cond = (edge.get("condition") or "").strip().lower()
                    if cond and cond not in ("true", "false", "yes", "no", "1", "0"):
                        add("error", f"Condition edge {eid} must use condition 'true' or 'false'", src)
        duplicate_edges = sorted({e for e in edge_ids if edge_ids.count(e) > 1})
        if duplicate_edges:
            add("error", f"Duplicate edge ids: {', '.join(duplicate_edges)}")

        # Reachability from starts.
        reachable: set[str] = set(starts)
        queue = list(starts)
        while queue:
            cur = queue.pop(0)
            for edge in out_edges.get(cur, []):
                dst = str(edge.get("target") or "")
                if dst in id_set and dst not in reachable:
                    reachable.add(dst)
                    queue.append(dst)
        for i in ids:
            if i and i not in reachable:
                add("error", f"Node '{i}' is not reachable from a start node", i)

        # Cycle check (Kahn).
        indegree = {i: len(in_edges.get(i, [])) for i in ids if i}
        ready = [i for i, d in indegree.items() if d == 0]
        visited = 0
        while ready:
            cur = ready.pop()
            visited += 1
            for edge in out_edges.get(cur, []):
                dst = str(edge.get("target") or "")
                if dst in indegree:
                    indegree[dst] -= 1
                    if indegree[dst] == 0:
                        ready.append(dst)
        if visited < len([i for i in ids if i]):
            add("error", "Workflow graph contains a cycle; loops must be expressed in Hive, not Workflow")

        for node in nodes:
            nid = str(node.get("id") or "")
            ntype = str(node.get("type") or "")
            cfg = node.get("config") or {}
            if ntype not in (
                "start", "end", "agent", "tool", "condition", "parallel", "join",
                "human_approval", "subflow", "transform", "delay",
            ):
                add("error", f"Node '{nid}' has unsupported type '{ntype}'", nid)
                continue
            if ntype == "start" and in_edges.get(nid):
                add("error", f"Start node '{nid}' must not have incoming edges", nid)
            if ntype == "end" and out_edges.get(nid):
                add("error", f"End node '{nid}' must not have outgoing edges", nid)
            if ntype == "agent":
                slug = node.get("agent")
                if not slug:
                    add("error", f"Agent node '{nid}' needs an agent reference", nid)
                else:
                    try:
                        agent = self.platform.defs.by_slug("agents", slug)
                    except Exception:
                        agent = None
                    if agent is None:
                        add("error", f"Agent '{slug}' does not exist", nid)
                    elif not getattr(agent, "enabled", True):
                        add("error", f"Agent '{slug}' is disabled", nid)
                    elif self.platform.agent_engine == "copilot":
                        for message in self.platform.copilot_engine.validate_agent(agent, cfg):
                            add("error", message, nid)
            if ntype == "tool":
                slug = node.get("tool")
                if not slug:
                    add("error", f"Tool node '{nid}' needs a tool reference", nid)
                else:
                    try:
                        tool = self.platform.defs.by_slug("tools", slug)
                    except Exception:
                        tool = None
                    if tool is None:
                        add("error", f"Tool '{slug}' does not exist", nid)
                    elif not getattr(tool, "enabled", True):
                        add("error", f"Tool '{slug}' is disabled", nid)
            if ntype == "condition":
                subject = cfg.get("subject") or cfg.get("path")
                op = cfg.get("operator") or "exists"
                if not subject:
                    add("error", f"Condition node '{nid}' needs config.subject", nid)
                if op not in CONDITION_OPS:
                    add("error", f"Condition node '{nid}' uses unsupported operator '{op}'", nid)
                if not out_edges.get(nid):
                    add("warning", f"Condition node '{nid}' has no outgoing edges", nid)
            if ntype == "human_approval" and not (cfg.get("prompt") or cfg.get("message")):
                add("warning", f"Approval node '{nid}' has no prompt configured; a default will be shown", nid)
            if ntype == "subflow":
                target = cfg.get("workflow") or cfg.get("target")
                if not target:
                    add("error", f"Subflow node '{nid}' needs config.workflow", nid)
                else:
                    try:
                        sub = self.platform.defs.by_slug("workflows", target)
                    except Exception:
                        sub = None
                    if sub is None:
                        add("error", f"Subflow target '{target}' does not exist", nid)
            if ntype == "delay":
                try:
                    float(cfg.get("seconds") or 0)
                except (TypeError, ValueError):
                    add("error", f"Delay node '{nid}' needs numeric config.seconds", nid)
            if ntype == "join" and len(in_edges.get(nid, [])) < 2:
                add("warning", f"Join node '{nid}' has fewer than two incoming branches", nid)

        # No unconditional path from a start to an end?
        end_reachable = False
        for end in ends:
            seen = set()
            stack = [end]
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                if cur in starts:
                    end_reachable = True
                for edge in in_edges.get(cur, []):
                    src = str(edge.get("source") or "")
                    if src in id_set and src not in seen:
                        stack.append(src)
        if ends and starts and not end_reachable:
            add("error", "No end node is reachable from a start node")

        errors = [x for x in issues if x["severity"] == "error"]
        return {
            "valid": not errors,
            "issues": issues,
            "errors": errors,
            "warnings": [x for x in issues if x["severity"] == "warning"],
            "node_count": len(nodes),
            "edge_count": len(edges),
        }

    # ── execution ────────────────────────────────────────────────────────

    async def execute(self, run: Run) -> None:
        snapshot = run.definition_snapshot or {}
        outcome = await self._execute_graph_legacy(run, snapshot)
        await self._finalize_run(run, snapshot, outcome)

    async def _finalize_run(self, run: Run, snapshot: dict[str, Any], outcome: dict[str, Any]) -> dict[str, Any]:
        """Write the final result + artifact for a raw graph outcome."""
        final_text = str(outcome.get("text") or "")
        run.result = {
            "text": final_text,
            "final_result": final_text,
            "format": "markdown",
            # Counts work nodes that finished successfully. Structural start/end
            # nodes are bookkeeping, not completed work, and skipped branches
            # are reported separately below.
            "completed_nodes": int(outcome.get("completed_nodes") or 0),
            "skipped_nodes": list(outcome.get("skipped_nodes") or []),
        }
        art = await self.rm.add_artifact(
            run.id, "workflow-result.md", final_text, media_type="text/markdown",
            description="Final workflow result",
        )
        run.result["artifact_id"] = getattr(art, "id", None)
        self.rm.record_progress(run.id, 98, summary="Workflow completed; finalizing result")
        return run.result

    async def _execute_graph_legacy(self, run: Run, snapshot: dict[str, Any]) -> dict[str, Any]:
        """Platform-native DAG loop. Also serves as the explicit fallback runtime."""
        nodes = snapshot.get("nodes") or []
        edges = snapshot.get("edges") or []
        if not nodes:
            raise AppError("invalid_workflow", "Workflow snapshot has no nodes", 422)
        node_map = {str(n["id"]): n for n in nodes}
        for node in nodes:
            if node.get("type") == "agent":
                if node.get("agent") not in (snapshot.get("_resolved") or {}).get("agents", {}):
                    raise AppError(
                        "invalid_workflow",
                        f"Agent '{node.get('agent')}' referenced by node '{node.get('id')}' is not in this run's snapshot",
                        422,
                    )
            if node.get("type") == "tool":
                if node.get("tool") not in (snapshot.get("_resolved") or {}).get("tools", {}):
                    raise AppError(
                        "invalid_workflow",
                        f"Tool '{node.get('tool')}' referenced by node '{node.get('id')}' is not in this run's snapshot",
                        422,
                    )

        edge_map = {str(e["id"]): e for e in edges}
        out_edges: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_map}
        in_edges: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_map}
        edge_state: dict[str, str] = {eid: "pending" for eid in edge_map}
        for e in edges:
            out_edges.setdefault(str(e["source"]), []).append(e)
            in_edges.setdefault(str(e["target"]), []).append(e)
        node_state: dict[str, str] = {nid: "pending" for nid in node_map}
        outputs: dict[str, dict[str, Any]] = {}
        completion_order: list[str] = []
        total = max(1, len(node_map))
        parallel_limit = max(1, int(self.config.get("runtime.max_parallel_nodes", 3)))
        sem = asyncio.Semaphore(parallel_limit)

        async def progress() -> None:
            done = sum(1 for s in node_state.values() if s in TERMINAL_NODE_STATES)
            value = min(95, int(done / total * 90))
            self.rm.record_progress(run.id, value, summary=f"Workflow progress · {done}/{total} nodes")

        async def record_skipped(node: dict[str, Any], reason: str) -> None:
            nid = str(node["id"])
            node_state[nid] = "skipped"
            outputs[nid] = {"text": "", "output": {"skipped": True, "reason": reason}}
            for edge in out_edges.get(nid, []):
                edge_state[str(edge["id"])] = "blocked"
            if node.get("type") not in ("start", "end"):
                try:
                    step = await self.rm.start_step(
                        run.id, name=node.get("name") or nid, step_type="workflow",
                        node_id=nid, input={"skipped": True, "reason": reason},
                    )
                    self.rm.finish_step(
                        run.id, step.id, StepStatus.SKIPPED,
                        output={"skipped": True, "reason": reason},
                        summary=f"Skipped: {node.get('name') or nid} ({reason})",
                    )
                except RunCancelled:
                    raise
            self.rm._emit(
                run.id, "workflow.node.skipped", status="skipped",
                summary=f"Skipped node: {node.get('name') or nid}",
                payload={"node_id": nid, "reason": reason},
            )

        async def propagate_skips() -> None:
            changed = True
            while changed:
                changed = False
                for nid, node in node_map.items():
                    if node_state.get(nid) != "pending":
                        continue
                    incoming = in_edges.get(nid, [])
                    if incoming and all(edge_state.get(str(e["id"])) == "blocked" for e in incoming):
                        await record_skipped(node, "all incoming branches were not selected")
                        changed = True

        def active_incoming(nid: str) -> list[dict[str, Any]]:
            return [e for e in in_edges.get(nid, []) if edge_state.get(str(e["id"])) == "active"]

        def ready_nodes() -> list[dict[str, Any]]:
            ready: list[dict[str, Any]] = []
            for nid, node in node_map.items():
                if node_state.get(nid) != "pending":
                    continue
                incoming = in_edges.get(nid, [])
                if not incoming:
                    ready.append(node)
                    continue
                states = [edge_state.get(str(e["id"])) for e in incoming]
                if all(s != "pending" for s in states) and any(s == "active" for s in states):
                    ready.append(node)
            return ready

        def activate_outgoing(node: dict[str, Any], result: dict[str, Any]) -> None:
            nid = str(node["id"])
            if node.get("type") == "condition":
                truth = bool(result.get("condition"))
                for edge in out_edges.get(nid, []):
                    cond = str(edge.get("condition") or "").strip().lower()
                    if not cond:
                        active = True
                    elif cond in ("true", "yes", "1", "pass"):
                        active = truth
                    elif cond in ("false", "no", "0", "fail"):
                        active = not truth
                    else:
                        active = False
                    edge_state[str(edge["id"])] = "active" if active else "blocked"
            else:
                for edge in out_edges.get(nid, []):
                    edge_state[str(edge["id"])] = "active"

        while True:
            await self.rm.gate(run.id)
            await propagate_skips()
            if all(s in TERMINAL_NODE_STATES for s in node_state.values()):
                break
            ready = ready_nodes()
            if not ready:
                pending = [nid for nid, s in node_state.items() if s == "pending"]
                raise AppError(
                    "workflow_deadlock",
                    f"Workflow stalled with pending nodes: {', '.join(pending)}",
                    422,
                )
            for node in ready:
                node_state[str(node["id"])] = "running"
            prepared = {str(node["id"]): self._prepare_node(run, node, outputs, in_edges, edge_state) for node in ready}

            async def run_one(node: dict[str, Any]) -> None:
                nid = str(node["id"])
                async with sem:
                    await self.rm.gate(run.id)
                    try:
                        result = await self._run_with_retry(run, node, prepared[nid])
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        node_state[nid] = "failed"
                        raise
                outputs[nid] = result
                node_state[nid] = "done"
                completion_order.append(nid)
                activate_outgoing(node, result)
                await progress()

            tasks = [asyncio.create_task(run_one(node)) for node in ready]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
                first_exc = None
                for task in done:
                    if task.cancelled():
                        continue
                    exc = task.exception()
                    if exc is not None:
                        first_exc = exc
                        break
                if first_exc is not None:
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    if isinstance(first_exc, (KeyboardInterrupt, SystemExit)):
                        raise first_exc
                    raise first_exc
                await asyncio.gather(*tasks)
            except BaseException:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise

        final_text = self._final_text(snapshot, node_map, outputs, completion_order, node_state)
        return {
            "text": final_text,
            "completed_nodes": sum(
                1
                for nid, state in node_state.items()
                if state == "done" and node_map[nid].get("type") not in ("start", "end")
            ),
            "skipped_nodes": sorted(k for k, v in node_state.items() if v == "skipped"),
            "outputs": outputs,
            "node_state": node_state,
            "edge_state": edge_state,
            "completion_order": completion_order,
        }

    def _prepare_node(
        self,
        run: Run,
        node: dict[str, Any],
        outputs: dict[str, dict[str, Any]],
        in_edges: dict[str, list[dict[str, Any]]],
        edge_state: dict[str, str],
    ) -> dict[str, Any]:
        nid = str(node["id"])
        mapped: dict[str, Any] = {}
        for key, value in (node.get("input_mapping") or {}).items():
            mapped[key] = self._resolve(value, run, outputs)
        active = [e for e in in_edges.get(nid, []) if edge_state.get(str(e["id"])) == "active"]
        previous: dict[str, str] = {}
        for edge in active:
            src = str(edge.get("source") or "")
            text = (outputs.get(src) or {}).get("text") or ""
            if text:
                # label from source node name isn't available here; id is stable and readable
                previous[src] = text[:3200]
        return {
            "mapped": mapped,
            "previous": previous,
            "upstream_texts": [(str(e.get("source")), (outputs.get(str(e.get("source"))) or {}).get("text") or "")
                               for e in active],
            # Keep the live output map on the prepared node so every node type
            # (conditions, tool arguments, templates, result_from) can resolve
            # references such as {{ nodes.<id>.text }}.
            "outputs": outputs,
        }

    async def _run_with_retry(self, run: Run, node: dict[str, Any], prep: dict[str, Any]) -> dict[str, Any]:
        retry = node.get("retry_policy") or {}
        max_retries = max(0, int(retry.get("max_retries") or 0))
        backoff = float(retry.get("backoff_seconds") or 0.5)
        timeout = float(node.get("timeout_seconds") or 180)
        last_error: BaseException | None = None
        for attempt in range(max_retries + 1):
            await self.rm.gate(run.id)
            try:
                return await asyncio.wait_for(
                    self._execute_node_once(run, node, prep), timeout=timeout
                )
            except RunCancelled:
                raise
            except asyncio.CancelledError:
                raise
            except (KeyboardInterrupt, SystemExit):
                raise
            except TimeoutError as exc:
                last_error = AppError(
                    "node_timeout",
                    f"Node '{node.get('name') or node.get('id')}' exceeded its {int(timeout)}s timeout",
                    408,
                )
                last_error.__cause__ = exc
            except Exception as exc:  # noqa: BLE001
                last_error = exc
            code = last_error.code if isinstance(last_error, AppError) else "node_failed"
            if code in ("approval_rejected", "policy_denied", "budget_exceeded", "model_budget_exceeded"):
                break
            if attempt < max_retries:
                self.rm._emit(
                    run.id, "step.retrying",
                    summary=f"Retrying node: {node.get('name') or node.get('id')} (attempt {attempt + 1}/{max_retries})",
                    payload={"node_id": node.get("id"), "attempt": attempt + 1, "error": snippet(str(last_error), 400)},
                )
                await self.rm.pace(run.id, max(0.1, min(5.0, backoff * (attempt + 1))))
        if isinstance(last_error, AppError):
            raise last_error
        if isinstance(last_error, TimeoutError):
            raise AppError("node_timeout", f"Node '{node.get('name') or node.get('id')}' timed out", 408)
        raise AppError("node_failed", str(last_error) or f"Node '{node.get('name') or node.get('id')}' failed", 500) from last_error

    async def _execute_node_once(self, run: Run, node: dict[str, Any], prep: dict[str, Any]) -> dict[str, Any]:
        nid = str(node["id"])
        ntype = str(node.get("type"))
        cfg = node.get("config") or {}
        name = node.get("name") or nid
        mapped: dict[str, Any] = prep["mapped"]
        previous: dict[str, str] = prep["previous"]

        if ntype in ("start", "end"):
            if ntype == "end" and cfg.get("result_from"):
                value = self._resolve(cfg["result_from"], run, prep["outputs"])
                return {"text": str(value or ""), "output": {"result_from": cfg["result_from"]}}
            return {"text": "", "output": {}}

        if ntype in ("parallel", "join"):
            step = await self.rm.start_step(
                run.id, name=name, step_type="workflow", node_id=nid,
                input={"node_type": ntype, "inputs": self._clip(mapped)},
            )
            if ntype == "join":
                text = "\n\n---\n\n".join(
                    f"### {src}\n{txt}" for src, txt in prep["upstream_texts"] if txt
                )
            else:
                text = ""
            await self.rm.pace(run.id)
            self.rm.finish_step(
                run.id, step.id, StepStatus.COMPLETED,
                output={"text": snippet(text, 4000)},
                summary=f"{'Joined' if ntype == 'join' else 'Fanned out'}: {name}",
            )
            return {"text": text, "output": {**mapped}}

        if ntype == "condition":
            subject_expr = cfg.get("subject") or cfg.get("path") or ""
            subject = self._resolve_loose(subject_expr, run, prep["outputs"]) if isinstance(subject_expr, str) else subject_expr
            op = str(cfg.get("operator") or "exists")
            value = cfg.get("value")
            truth, detail = self._eval_condition(subject, op, value)
            step = await self.rm.start_step(
                run.id, name=name, step_type="condition", node_id=nid,
                input={
                    "subject": snippet(str(subject), 900), "operator": op,
                    "value": snippet(str(value), 400) if value is not None else None,
                },
            )
            await self.rm.pace(run.id)
            self.rm.finish_step(
                run.id, step.id, StepStatus.COMPLETED,
                output={"condition": truth, "detail": detail, "text": "true" if truth else "false"},
                summary=f"Condition {'met' if truth else 'not met'}: {name} — {detail}",
            )
            return {"text": "true" if truth else "false", "output": {"condition": truth, "detail": detail}, "condition": truth}

        if ntype == "human_approval":
            prompt = str(cfg.get("prompt") or cfg.get("message") or f"Approve step: {name}")
            step = await self.rm.start_step(
                run.id, name=name, step_type="approval", node_id=nid,
                actor=Actor(type="system", name="Crewvane approval gate"),
                input={"prompt": prompt, "details": cfg.get("details") or {}},
            )
            approved = await self.rm.request_approval(
                run.id, step.id, prompt,
                {"node_id": nid, "node_name": name, "details": cfg.get("details") or {}},
            )
            if not approved:
                self.rm.finish_step(
                    run.id, step.id, StepStatus.FAILED,
                    error="Rejected by the user", summary=f"Approval rejected: {name}",
                )
                raise AppError("approval_rejected", f"Approval gate '{name}' was rejected", 422)
            self.rm.finish_step(
                run.id, step.id, StepStatus.COMPLETED,
                output={"approved": True, "text": "Approved"},
                summary=f"Approval granted: {name}",
            )
            return {"text": "Approved", "output": {"approved": True}}

        if ntype == "tool":
            tool_slug = str(node.get("tool") or "")
            args = self._resolve(cfg.get("arguments") or {}, run, prep["outputs"])
            if not isinstance(args, dict):
                args = {}
            args = {**args, **mapped}
            result = await self.platform.tool_runtime.execute(
                run.id, tool_slug, args, agent=None, node_id=nid, step_name=name,
            )
            if not result.get("ok"):
                raise AppError(
                    result.get("code") or "tool_failed",
                    f"Tool node '{name}' failed: {result.get('error') or 'unknown error'}",
                    500,
                )
            out = result.get("output")
            if isinstance(out, str):
                text = out
            elif isinstance(out, dict) and isinstance(out.get("content"), str):
                text = out["content"]
            else:
                text = json.dumps(out, ensure_ascii=False, indent=2, default=str)
            return {"text": text, "output": out if isinstance(out, dict) else {"result": out}}

        if ntype == "transform":
            step = await self.rm.start_step(
                run.id, name=name, step_type="workflow", node_id=nid,
                input={"inputs": self._clip(mapped)},
            )
            # `template` is the documented field; `text` is accepted as a
            # convenient alias for simple echo/format transform nodes.
            template = cfg.get("template")
            if template is None:
                template = cfg.get("text")
            if template is not None:
                text = str(self._resolve(template, run, prep["outputs"]))
            elif cfg.get("operation") == "join":
                text = "\n\n".join(txt for _, txt in prep["upstream_texts"] if txt)
            else:
                text = str(mapped.get("text") or mapped.get("result") or "")
            await self.rm.pace(run.id)
            self.rm.finish_step(
                run.id, step.id, StepStatus.COMPLETED, output={"text": snippet(text, 4000)},
                summary=f"Transformed data: {name}",
            )
            return {"text": text, "output": {"text": text}}

        if ntype == "delay":
            seconds = max(0.0, min(30.0, float(cfg.get("seconds") or 0)))
            step = await self.rm.start_step(
                run.id, name=name, step_type="workflow", node_id=nid,
                input={"seconds": seconds},
            )
            if seconds > 0:
                await self.rm.pace(run.id, seconds=seconds)
            self.rm.finish_step(
                run.id, step.id, StepStatus.COMPLETED, output={"waited_seconds": seconds},
                summary=f"Waited {seconds:g}s: {name}",
            )
            return {"text": "", "output": {"waited_seconds": seconds}}

        if ntype == "subflow":
            return await self._execute_subflow(run, node, prep)

        if ntype == "agent":
            agent_slug = str(node.get("agent") or "")
            agent = (run.definition_snapshot.get("_resolved") or {}).get("agents", {}).get(agent_slug)
            if not agent:
                raise AppError("agent_not_found", f"Agent '{agent_slug}' is not in the run snapshot", 404)
            instructions = (
                mapped.get("task") or cfg.get("objective") or cfg.get("instruction")
                or cfg.get("instructions") or cfg.get("prompt") or cfg.get("task")
                or f"{name}: contribute to the overall goal"
            )
            task_text = str(self._resolve(instructions, run, prep["outputs"]))
            inputs = {**(run.input or {}), **mapped}
            context: dict[str, Any] = {
                "goal": run.task,
                "brief": task_text,
                "task": task_text,
                "inputs": inputs,
                "step_name": name,
                "workflow": True,
                "previous": previous,
                "constraints": (run.input or {}).get("constraints") or [],
                "data": (run.input or {}).get("data"),
                "original_request": run.task,
            }
            result = await self.platform.agent_executor.run_agent(
                run.id, agent, task_text, context,
                phase="workflow", node_id=nid, step_name=name,
                engine_overrides={
                    "copilot_model": cfg.get("copilot_model"),
                    "copilot_reasoning_effort": cfg.get("copilot_reasoning_effort"),
                    "copilot_context_tier": cfg.get("copilot_context_tier"),
                },
            )
            text = result["text"]
            base_output = {"text": text, "usage": result.get("usage") or {}, "model_calls": result.get("model_calls"),
                           "tool_calls": result.get("tool_calls")}
            output_extra = self._output_mapping(node, run, {nid: {"text": text, "output": base_output}}, base_output)
            output = {**base_output, **output_extra}
            try:
                await self.rm.add_artifact(
                    run.id, f"{nid}-{name}.md".replace("/", "-")[:120], text,
                    media_type="text/markdown", step_id=result["step_id"],
                    description=f"Output of workflow node: {name}",
                )
            except Exception:
                logger.exception("Could not save workflow node artifact for %s", nid)
            return {"text": text, "output": output}

        raise AppError("invalid_workflow", f"Unsupported node type '{ntype}'", 422)

    async def _execute_subflow(self, run: Run, node: dict[str, Any], prep: dict[str, Any]) -> dict[str, Any]:
        nid = str(node["id"])
        cfg = node.get("config") or {}
        name = node.get("name") or nid
        slug = str(cfg.get("workflow") or cfg.get("target") or "").strip()
        if not slug:
            raise AppError("invalid_workflow", f"Subflow node '{nid}' needs config.workflow", 422)
        resolved = (run.definition_snapshot or {}).get("_resolved") or {}
        child_def = (resolved.get("workflows") or {}).get(slug)
        if child_def is None:
            raise AppError(
                "subflow_not_found",
                f"Subflow '{slug}' is not in this run's definition snapshot",
                422,
            )
        depth = int(_SUBFLOW_DEPTH.get())
        max_depth = max(1, int(self.config.get("runtime.max_subflow_depth", 4)))
        if depth >= max_depth:
            raise AppError(
                "subflow_depth_exceeded",
                f"Subflow depth limit ({max_depth}) exceeded while entering '{slug}'",
                422,
            )

        # Prefix child node/edge ids so their step/event trace stays distinct
        # from the parent graph, and rewrite only internal 'nodes.<id>' refs.
        prefix = f"{nid}__"
        child_snapshot = self._prefix_snapshot(child_def, prefix)
        child_snapshot["_resolved"] = resolved
        child_input: dict[str, Any] = dict(run.input or {})
        child_input.update(child_def.get("default_input") or {})
        extra = cfg.get("input") or cfg.get("inputs") or {}
        if isinstance(extra, dict):
            child_input.update(self._resolve(extra, run, prep["outputs"]))
        child_input.update(prep.get("mapped") or {})
        task_template = cfg.get("task") or cfg.get("instruction")
        child_task = (
            str(self._resolve(task_template, run, prep["outputs"])) if task_template else run.task
        ) or str(child_def.get("description") or slug)
        child_input["task"] = child_task
        child_run = run.model_copy(
            update={"task": child_task, "input": child_input, "definition_snapshot": child_snapshot}
        )

        step = await self.rm.start_step(
            run.id, name=name, step_type="subflow", node_id=nid,
            input={"workflow": slug, "task": snippet(child_task, 1200)},
        )
        token = _SUBFLOW_DEPTH.set(depth + 1)
        try:
            await self.rm.gate(run.id)
            outcome = await self._execute_subflow_graph(
                child_run, child_snapshot, thread_id=f"{run.id}:sub:{prefix}",
            )
        except Exception as exc:  # noqa: BLE001
            self.rm.finish_step(
                run.id, step.id, StepStatus.FAILED, error=str(exc),
                summary=f"Subflow failed: {name}",
            )
            raise
        finally:
            _SUBFLOW_DEPTH.reset(token)

        text = str(outcome.get("text") or "")
        output = {
            "workflow": slug,
            "text": text,
            "completed_nodes": int(outcome.get("completed_nodes") or 0),
            "skipped_nodes": list(outcome.get("skipped_nodes") or []),
        }
        self.rm.finish_step(
            run.id, step.id, StepStatus.COMPLETED,
            output={"text": snippet(text, 4000), **{k: v for k, v in output.items() if k != "text"}},
            summary=f"Subflow completed: {name} ({output['completed_nodes']} nodes)",
        )
        try:
            await self.rm.add_artifact(
                run.id, f"{nid}-{name}-subflow.md".replace("/", "-")[:120], text,
                media_type="text/markdown", step_id=step.id,
                description=f"Result of subflow: {slug}",
            )
        except Exception:
            logger.exception("Could not save subflow artifact for %s", nid)
        return {"text": text, "output": output}

    async def _execute_subflow_graph(
        self, child_run: Run, child_snapshot: dict[str, Any], *, thread_id: str,
    ) -> dict[str, Any]:
        """Execute a child graph; LangGraph-backed engines override this hook."""
        return await self._execute_graph_legacy(child_run, child_snapshot)

    @staticmethod
    def _prefix_snapshot(snapshot: dict[str, Any], prefix: str) -> dict[str, Any]:
        """Deep-copy a subflow snapshot and namespace its internal node ids."""
        data = json.loads(json.dumps(snapshot))
        nodes = data.get("nodes") or []
        id_map = {str(item.get("id") or ""): prefix + str(item.get("id") or "") for item in nodes}
        pattern = re.compile(r"nodes\.([A-Za-z0-9_-]+)")

        def rewrite(value: Any) -> Any:
            if isinstance(value, str):
                return pattern.sub(
                    lambda match: "nodes." + id_map.get(match.group(1), match.group(1)), value,
                )
            if isinstance(value, dict):
                return {key: rewrite(item) for key, item in value.items()}
            if isinstance(value, list):
                return [rewrite(item) for item in value]
            return value

        for item in nodes:
            old = str(item.get("id") or "")
            item["id"] = id_map.get(old, prefix + old)
            for key in ("config", "input_mapping", "output_mapping"):
                if item.get(key) is not None:
                    item[key] = rewrite(item[key])
        for edge in data.get("edges") or []:
            old_id = str(edge.get("id") or "")
            edge["id"] = prefix + old_id
            edge["source"] = id_map.get(str(edge.get("source") or ""), str(edge.get("source") or ""))
            edge["target"] = id_map.get(str(edge.get("target") or ""), str(edge.get("target") or ""))
        return data

    # ── expression helpers (restricted: paths + templates, never eval) ───

    def _lookup(self, expr: str, run: Run, outputs: dict[str, dict[str, Any]]) -> Any:
        expr = expr.strip()
        parts = expr.split(".")
        try:
            if parts[0] == "task":
                return run.task
            if parts[0] in ("input", "inputs"):
                cur: Any = run.input or {}
                for p in parts[1:]:
                    cur = cur[p] if isinstance(cur, dict) else cur[int(p)]
                return cur
            if parts[0] == "nodes" and len(parts) >= 3:
                node_out = outputs.get(parts[1]) or {}
                if parts[2] == "text":
                    return node_out.get("text")
                if parts[2] == "output":
                    cur = node_out.get("output") or {}
                    for p in parts[3:]:
                        cur = cur[p] if isinstance(cur, dict) else cur[int(p)]
                    return cur
                cur = node_out.get(parts[2])
                for p in parts[3:]:
                    cur = cur[p] if isinstance(cur, dict) else cur[int(p)]
                return cur
            if parts[0] == "run":
                return getattr(run, ".".join(parts[1:]), None) if len(parts) == 2 else None
        except (KeyError, IndexError, TypeError, ValueError):
            return None
        return None

    def _resolve(self, value: Any, run: Run, outputs: dict[str, dict[str, Any]]) -> Any:
        if isinstance(value, dict):
            return {k: self._resolve(v, run, outputs) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve(v, run, outputs) for v in value]
        if not isinstance(value, str):
            return value
        full = re.fullmatch(r"\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}", value)
        if full:
            return self._lookup(full.group(1), run, outputs)
        def repl(match: re.Match[str]) -> str:
            got = self._lookup(match.group(1), run, outputs)
            return "" if got is None else (got if isinstance(got, str) else json.dumps(got, ensure_ascii=False))
        return re.sub(r"\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}", repl, value)

    def _resolve_loose(self, expression: str, run: Run, outputs: dict[str, dict[str, Any]]) -> Any:
        value = self._resolve(expression, run, outputs)
        return value

    def _output_mapping(
        self, node: dict[str, Any], run: Run, outputs: dict[str, dict[str, Any]],
        base_output: dict[str, Any],
    ) -> dict[str, Any]:
        mapping = node.get("output_mapping") or {}
        if not mapping:
            return {}
        extra: dict[str, Any] = {}
        for key, template in mapping.items():
            if isinstance(template, str):
                def repl(match: re.Match[str]) -> str:
                    expr = match.group(1)
                    if expr.startswith("text"):
                        return str(base_output.get("text", ""))
                    if expr.startswith("output."):
                        cur: Any = base_output
                        try:
                            for p in expr.split(".")[1:]:
                                cur = cur[p]
                        except Exception:
                            return ""
                        return cur if isinstance(cur, str) else json.dumps(cur, ensure_ascii=False)
                    got = self._lookup(expr, run, outputs)
                    return "" if got is None else (got if isinstance(got, str) else json.dumps(got, ensure_ascii=False))
                extra[key] = re.sub(r"\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}", repl, template)
            else:
                extra[key] = template
        return extra

    @staticmethod
    def _eval_condition(subject: Any, op: str, value: Any) -> tuple[bool, str]:
        if op == "exists":
            truth = subject not in (None, "", [], {})
        elif op == "is_empty":
            truth = subject in (None, "") or (isinstance(subject, (list, dict)) and len(subject) == 0)
        else:
            text = "" if subject is None else (subject if isinstance(subject, str) else json.dumps(subject, ensure_ascii=False, default=str))
            expected = "" if value is None else (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
            if op == "contains":
                truth = expected.lower() in text.lower()
            elif op == "not_contains":
                truth = expected.lower() not in text.lower()
            elif op == "equals":
                truth = text.strip().lower() == expected.strip().lower()
            elif op == "not_equals":
                truth = text.strip().lower() != expected.strip().lower()
            elif op == "starts_with":
                truth = text.lower().startswith(expected.lower())
            elif op == "ends_with":
                truth = text.lower().endswith(expected.lower())
            elif op == "greater_than":
                try:
                    truth = float(subject) > float(value)
                except (TypeError, ValueError):
                    truth = False
            elif op == "less_than":
                try:
                    truth = float(subject) < float(value)
                except (TypeError, ValueError):
                    truth = False
            elif op == "matches":
                try:
                    truth = re.search(expected, text) is not None
                except re.error:
                    truth = False
            else:
                truth = False
        label = "true" if truth else "false"
        return truth, f"'{op}' evaluated {label}"

    @staticmethod
    def _clip(value: Any, limit: int = 900) -> Any:
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except Exception:
            text = str(value)
        return value if len(text) <= limit else text[:limit] + "…"

    def _final_text(
        self, snapshot: dict[str, Any], node_map: dict[str, dict[str, Any]],
        outputs: dict[str, dict[str, Any]], completion_order: list[str], node_state: dict[str, str],
    ) -> str:
        ends = [nid for nid, n in node_map.items() if n.get("type") == "end" and node_state.get(nid) == "done"]
        for end in ends:
            cfg = node_map[end].get("config") or {}
            if cfg.get("result_from"):
                ref = str(cfg["result_from"]).replace("{{", "").replace("}}", "").strip()
                if ref.startswith("nodes."):
                    parts = ref.split(".")
                    if len(parts) >= 3:
                        val = (outputs.get(parts[1]) or {}).get("text")
                        if val:
                            return str(val)
        for nid in reversed(completion_order):
            text = (outputs.get(nid) or {}).get("text")
            if isinstance(text, str) and text.strip():
                return text
        return "Workflow completed, but no node produced textual output."
