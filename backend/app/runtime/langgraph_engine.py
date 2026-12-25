"""LangGraph-backed workflow execution.

The platform keeps its own validation and node implementations.  This module
only replaces the hand-written scheduling loop with a LangGraph StateGraph, so
that condition routing, parallel fan-out, joins and approval waits become
durable graph steps that can be resumed from a checkpoint after a restart.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Annotated, Any, TypedDict

from app.core.errors import AppError
from app.core.tenancy import app_root, current_scope
from app.domain.models import StepStatus
from app.runtime.workflow_engine import (
    TERMINAL_NODE_STATES,
    WorkflowEngine,
)

logger = logging.getLogger(__name__)

try:  # Imported lazily enough for the dependency to remain an optional extra.
    from langgraph.graph import END, START, StateGraph
except Exception:  # pragma: no cover - Platform only instantiates this class when available
    END = START = StateGraph = None  # type: ignore[assignment]


def _merge_dict(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    return {**(left or {}), **(right or {})}


def _append(left: list[str] | None, right: list[str] | None) -> list[str]:
    return [*(left or []), *(right or [])]


class WorkflowGraphState(TypedDict, total=False):
    """Serializable state persisted by LangGraph at every graph super-step.

    ``outputs`` holds the result dictionaries already produced by nodes,
    ``node_state``/``edge_state`` mirror the legacy engine's scheduler state,
    and ``next_ready`` is the routing decision made by the central route node.
    """

    node_state: Annotated[dict[str, str], _merge_dict]
    edge_state: Annotated[dict[str, str], _merge_dict]
    outputs: Annotated[dict[str, dict[str, Any]], _merge_dict]
    completion_order: Annotated[list[str], _append]
    next_ready: list[str]


class LangGraphWorkflowEngine(WorkflowEngine):
    """Workflow executor whose graph loop is driven by LangGraph."""

    runtime_name = "langgraph"

    def __init__(self, platform: Any):
        super().__init__(platform)
        # One saver per scope/path.  Runs remain isolated by their run id as
        # the graph thread id, while each App gets its own checkpoint file.
        self._savers: dict[str, Any] = {}
        self._saver_cms: dict[str, Any] = {}
        self._saver_lock = asyncio.Lock()
        self._progress_seen: dict[str, int] = {}

    # ── lifecycle ────────────────────────────────────────────────────────

    @property
    def persistence_backend(self) -> str:
        return str(self.config.get("storage.checkpoints.backend", "memory")).strip().lower()

    @property
    def supports_resume(self) -> bool:
        return self.persistence_backend not in ("", "memory", "inmemory", "in_memory")

    def _checkpoint_path(self) -> Path:
        raw = str(self.config.get("storage.checkpoints.path", "./checkpoints/langgraph.sqlite"))
        path = Path(raw).expanduser()
        scope = current_scope()
        if scope is not None:
            base = app_root(self.platform.workspace, scope)
            # An absolute configured filename is reduced to its basename inside
            # the App so a global absolute path cannot silently share state.
            path = (base / "checkpoints" / path.name) if path.is_absolute() else (base / raw)
        elif not path.is_absolute():
            path = self.platform.workspace / raw
        return path

    async def _checkpointer(self) -> Any:
        backend = self.persistence_backend
        if backend in ("", "memory", "inmemory", "in_memory"):
            key = "memory"
            existing = self._savers.get(key)
            if existing is not None:
                return existing
            async with self._saver_lock:
                existing = self._savers.get(key)
                if existing is not None:
                    return existing
                from langgraph.checkpoint.memory import InMemorySaver

                saver = InMemorySaver()
                self._savers[key] = saver
                return saver
        if "sqlite" not in backend:
            raise AppError(
                "checkpoint_backend_unsupported",
                f"Unsupported LangGraph checkpoint backend: {backend}",
                500,
            )
        path = self._checkpoint_path()
        key = str(path)
        existing = self._savers.get(key)
        if existing is not None:
            return existing
        async with self._saver_lock:
            existing = self._savers.get(key)
            if existing is not None:
                return existing
            from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

            path.parent.mkdir(parents=True, exist_ok=True)
            ctx = AsyncSqliteSaver.from_conn_string(str(path))
            saver = await ctx.__aenter__()
            self._saver_cms[key] = ctx
            self._savers[key] = saver
            logger.info("LangGraph checkpoint store opened at %s", path)
            return saver

    async def shutdown(self) -> None:
        """Close the checkpoint connection (called from Platform.shutdown)."""
        async with self._saver_lock:
            contexts = list(self._saver_cms.values())
            self._saver_cms.clear()
            self._savers.clear()
        for ctx in contexts:
            try:
                await ctx.__aexit__(None, None, None)
            except Exception:  # pragma: no cover - defensive shutdown
                logger.exception("Could not close the LangGraph checkpoint store")

    # ── public execution ─────────────────────────────────────────────────

    async def execute(self, run: Any) -> None:
        snapshot = run.definition_snapshot or {}
        outcome = await self._invoke_graph(run, snapshot, thread_id=run.id)
        await self._finalize_run(run, snapshot, outcome)

    async def _execute_subflow_graph(
        self, child_run: Any, child_snapshot: dict[str, Any], *, thread_id: str,
    ) -> dict[str, Any]:
        return await self._invoke_graph(child_run, child_snapshot, thread_id=thread_id)

    # ── graph construction ───────────────────────────────────────────────

    @staticmethod
    def _validate_nodes(snapshot: dict[str, Any]) -> None:
        nodes = snapshot.get("nodes") or []
        resolved = snapshot.get("_resolved") or {}
        for node in nodes:
            if node.get("type") == "agent":
                if node.get("agent") not in resolved.get("agents", {}):
                    raise AppError(
                        "invalid_workflow",
                        f"Agent '{node.get('agent')}' referenced by node '{node.get('id')}' is not in this run's snapshot",
                        422,
                    )
            if node.get("type") == "tool":
                if node.get("tool") not in resolved.get("tools", {}):
                    raise AppError(
                        "invalid_workflow",
                        f"Tool '{node.get('tool')}' referenced by node '{node.get('id')}' is not in this run's snapshot",
                        422,
                    )

    def _build_graph(
        self, run: Any, snapshot: dict[str, Any], *, checkpointer: Any,
    ) -> Any:
        if StateGraph is None:  # pragma: no cover
            raise AppError("langgraph_unavailable", "LangGraph is not installed", 500)

        nodes = snapshot.get("nodes") or []
        edges = snapshot.get("edges") or []
        node_map = {str(n["id"]): n for n in nodes}
        out_edges: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_map}
        in_edges: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_map}
        for edge in edges:
            out_edges.setdefault(str(edge["source"]), []).append(edge)
            in_edges.setdefault(str(edge["target"]), []).append(edge)

        names = {nid: f"node_{index}" for index, nid in enumerate(node_map)}
        total = max(1, len(node_map))
        rm = self.rm

        async def route_node(state: WorkflowGraphState) -> dict[str, Any]:
            await rm.gate(run.id)
            node_state = dict(state.get("node_state") or {})
            edge_state = dict(state.get("edge_state") or {})
            outputs = dict(state.get("outputs") or {})

            # Skip propagation mirrors WorkflowEngine._execute_graph_legacy.
            changed = True
            while changed:
                changed = False
                for nid, node in node_map.items():
                    if node_state.get(nid) != "pending":
                        continue
                    incoming = in_edges.get(nid, [])
                    if incoming and all(edge_state.get(str(e["id"])) == "blocked" for e in incoming):
                        reason = "all incoming branches were not selected"
                        node_state[nid] = "skipped"
                        outputs[nid] = {"text": "", "output": {"skipped": True, "reason": reason}}
                        for edge in out_edges.get(nid, []):
                            edge_state[str(edge["id"])] = "blocked"
                        if node.get("type") not in ("start", "end"):
                            try:
                                step = await rm.start_step(
                                    run.id, name=node.get("name") or nid, step_type="workflow",
                                    node_id=nid, input={"skipped": True, "reason": reason},
                                )
                                rm.finish_step(
                                    run.id, step.id, StepStatus.SKIPPED,
                                    output={"skipped": True, "reason": reason},
                                    summary=f"Skipped: {node.get('name') or nid} ({reason})",
                                )
                            except Exception:
                                # RunCancelled must abort the graph; other errors
                                # also abort so the scheduler can retry/fail.
                                raise
                        rm._emit(
                            run.id, "workflow.node.skipped", status="skipped",
                            summary=f"Skipped node: {node.get('name') or nid}",
                            payload={"node_id": nid, "reason": reason},
                        )
                        changed = True

            if all(s in TERMINAL_NODE_STATES for s in node_state.values()):
                return {
                    "node_state": node_state,
                    "edge_state": edge_state,
                    "outputs": outputs,
                    "next_ready": [],
                }

            ready: list[str] = []
            for nid in node_map:
                if node_state.get(nid) != "pending":
                    continue
                incoming = in_edges.get(nid, [])
                if not incoming:
                    ready.append(nid)
                    continue
                states = [edge_state.get(str(e["id"])) for e in incoming]
                if all(s != "pending" for s in states) and any(s == "active" for s in states):
                    ready.append(nid)
            if not ready:
                pending = [nid for nid, state in node_state.items() if state == "pending"]
                raise AppError(
                    "workflow_deadlock",
                    f"Workflow stalled with pending nodes: {', '.join(pending)}",
                    422,
                )
            max_parallel = max(1, int(self.config.get("runtime.max_parallel_nodes", 3) or 3))
            ready = ready[:max_parallel]
            for nid in ready:
                node_state[nid] = "running"
            return {
                "node_state": node_state,
                "edge_state": edge_state,
                "outputs": outputs,
                "next_ready": ready,
            }

        def make_node_fn(node: dict[str, Any]):
            nid = str(node["id"])

            async def graph_node(state: WorkflowGraphState) -> dict[str, Any]:
                await rm.gate(run.id)
                node_state = dict(state.get("node_state") or {})
                edge_state = dict(state.get("edge_state") or {})
                outputs = dict(state.get("outputs") or {})
                prep = self._prepare_node(run, node, outputs, in_edges, edge_state)
                try:
                    result = await self._run_with_retry(run, node, prep)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # The graph aborts; the RunManager records the run failure.
                    raise

                # Return only the edges this node owns.  In a parallel branch
                # both nodes start from the same state snapshot; returning the
                # full map would let one branch's reducer write erase the
                # sibling's active/blocked decisions.
                changed_edges: dict[str, str] = {}
                if node.get("type") == "condition":
                    truth = bool(result.get("condition"))
                    for edge in out_edges.get(nid, []):
                        condition = str(edge.get("condition") or "").strip().lower()
                        if not condition:
                            active = True
                        elif condition in ("true", "yes", "1", "pass"):
                            active = truth
                        elif condition in ("false", "no", "0", "fail"):
                            active = not truth
                        else:
                            active = False
                        changed_edges[str(edge["id"])] = "active" if active else "blocked"
                else:
                    for edge in out_edges.get(nid, []):
                        changed_edges[str(edge["id"])] = "active"

                new_node_state = dict(node_state)
                new_node_state[nid] = "done"
                new_outputs = dict(outputs)
                new_outputs[nid] = result

                done = sum(1 for s in new_node_state.values() if s in TERMINAL_NODE_STATES)
                value = min(95, int(done / total * 90))
                value = max(value, self._progress_seen.get(run.id, 0))
                self._progress_seen[run.id] = value
                rm.record_progress(
                    run.id, value,
                    summary=f"Workflow progress · {done}/{total} nodes",
                )
                return {
                    "outputs": {nid: result},
                    "node_state": {nid: "done"},
                    "edge_state": changed_edges,
                    "completion_order": [nid],
                }

            return graph_node

        builder = StateGraph(WorkflowGraphState)
        builder.add_node("route", route_node)
        builder.add_edge(START, "route")
        for nid, node in node_map.items():
            builder.add_node(names[nid], make_node_fn(node))
            builder.add_edge(names[nid], "route")

        def path_from_route(state: WorkflowGraphState) -> list[str]:
            ready = state.get("next_ready") or []
            return [names[nid] for nid in ready if nid in names] or ["__done__"]

        path_map = {names[nid]: names[nid] for nid in node_map}
        path_map["__done__"] = END
        builder.add_conditional_edges("route", path_from_route, path_map)
        return builder.compile(checkpointer=checkpointer)

    async def _invoke_graph(
        self, run: Any, snapshot: dict[str, Any], *, thread_id: str,
    ) -> dict[str, Any]:
        nodes = snapshot.get("nodes") or []
        if not nodes:
            raise AppError("invalid_workflow", "Workflow snapshot has no nodes", 422)
        self._validate_nodes(snapshot)
        node_map = {str(n["id"]): n for n in nodes}
        node_state = {nid: "pending" for nid in node_map}
        edge_state = {str(edge["id"]): "pending" for edge in (snapshot.get("edges") or [])}
        checkpointer = await self._checkpointer()
        app = self._build_graph(run, snapshot, checkpointer=checkpointer)
        config = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": max(50, 4 * len(node_map) + 20),
        }
        prior = await app.aget_state(config)
        prior_values = prior.values or {}
        if prior_values.get("node_state"):
            # A checkpoint exists.  LangGraph's `None` input resumes from the
            # saved `next` tasks; a node that was interrupted while running is
            # re-executed from its beginning, while completed nodes are kept.
            final = await app.ainvoke(None, config)
        else:
            initial: WorkflowGraphState = {
                "node_state": node_state,
                "edge_state": edge_state,
                "outputs": {},
                "completion_order": [],
                "next_ready": [],
            }
            final = await app.ainvoke(initial, config)

        final_state = dict(final or {})
        final_node_state = dict(final_state.get("node_state") or {})
        final_outputs = dict(final_state.get("outputs") or {})
        final_order = list(final_state.get("completion_order") or [])
        self._progress_seen.pop(run.id, None)
        text = self._final_text(snapshot, node_map, final_outputs, final_order, final_node_state)
        return {
            "text": text,
            "completed_nodes": sum(
                1 for nid, state in final_node_state.items()
                if state == "done" and node_map[nid].get("type") not in ("start", "end")
            ),
            "skipped_nodes": sorted(k for k, v in final_node_state.items() if v == "skipped"),
            "outputs": final_outputs,
            "node_state": final_node_state,
            "completion_order": final_order,
        }
