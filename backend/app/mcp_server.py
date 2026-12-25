"""Read-only MCP server exposing a safe slice of the Nexus catalog and runs.

Start it with ``nexus mcp-server``.  The default transport is stdio; the
optional Streamable HTTP transport only binds to a loopback host.  Every tool
runs under a viewer principal for the selected workspace so workspace
isolation and read-only intent are enforced by the same services as the API.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from app.core.auth import Principal, reset_current_principal, set_current_principal
from app.core.errors import AppError

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True,
    open_world_hint=False,
)
DefinitionKind = Literal["agents", "skills", "tools", "workflows", "hives", "schedules"]


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    return value


def _clip(text: Any, limit: int = 2000) -> str:
    out = str(text or "")
    return out if len(out) <= limit else out[:limit].rstrip() + "…"


def _definition_summary(kind: str, item: Any) -> dict[str, Any]:
    """Expose catalog metadata without prompts, tool config, or secrets."""
    summary: dict[str, Any] = {
        "kind": kind,
        "id": str(getattr(item, "id", "")),
        "slug": str(getattr(item, "slug", "")),
        "name": str(getattr(item, "name", "")),
        "description": _clip(getattr(item, "description", ""), 800),
        "category": str(getattr(item, "category", "") or ""),
        "version": str(getattr(item, "version", "") or ""),
        "enabled": bool(getattr(item, "enabled", True)),
        "status": str(getattr(item, "status", "") or ""),
        "tags": list(getattr(item, "tags", []) or []),
        "updated_at": _jsonable(getattr(item, "updated_at", None)),
    }
    if kind == "agents":
        summary.update({
            "model": _jsonable(getattr(item, "model", None)),
            "tools": list(getattr(item, "tools", []) or []),
            "skills": list(getattr(item, "skills", []) or []),
        })
    elif kind == "tools":
        summary.update({
            "implementation_type": str(getattr(item, "implementation_type", "")),
            "permission": str(getattr(item, "permission", "")),
            "requires_approval": bool(getattr(item, "requires_approval", False)),
            "input_schema": _jsonable(getattr(item, "input_schema", None)),
            "output_schema": _jsonable(getattr(item, "output_schema", None)),
        })
    elif kind == "workflows":
        nodes = list(getattr(item, "nodes", []) or [])
        edges = list(getattr(item, "edges", []) or [])
        summary.update({
            "node_count": len(nodes),
            "edge_count": len(edges),
            "nodes": [
                {
                    "id": str(getattr(node, "id", "")),
                    "type": str(getattr(node, "type", "")),
                    "name": str(getattr(node, "name", "")),
                    "agent": getattr(node, "agent", None),
                    "tool": getattr(node, "tool", None),
                }
                for node in nodes
            ],
            "edges": [
                {
                    "id": str(getattr(edge, "id", "")),
                    "source": str(getattr(edge, "source", "")),
                    "target": str(getattr(edge, "target", "")),
                    "condition": getattr(edge, "condition", None),
                }
                for edge in edges
            ],
        })
    elif kind == "hives":
        summary.update({
            "topology": str(getattr(item, "topology", "") or ""),
            "member_count": len(getattr(item, "members", []) or []),
            "max_rounds": getattr(item, "max_rounds", None),
        })
    elif kind == "schedules":
        summary.update({
            "target_type": str(getattr(item, "target_type", "")),
            "target_id": str(getattr(item, "target_id", "")),
            "trigger_type": str(getattr(item, "trigger_type", "")),
            "timezone": str(getattr(item, "timezone", "")),
            "next_run_at": _jsonable(getattr(item, "next_run_at", None)),
            "last_run_at": _jsonable(getattr(item, "last_run_at", None)),
        })
    return summary


def _artifact_summary(artifact: Any) -> dict[str, Any]:
    return {
        "id": str(getattr(artifact, "id", "")),
        "run_id": str(getattr(artifact, "run_id", "")),
        "step_id": getattr(artifact, "step_id", None),
        "name": str(getattr(artifact, "name", "")),
        "media_type": str(getattr(artifact, "media_type", "")),
        "size_bytes": int(getattr(artifact, "size_bytes", 0) or 0),
        "description": _clip(getattr(artifact, "description", ""), 500),
        "created_at": _jsonable(getattr(artifact, "created_at", None)),
    }


def _step_summary(step: Any) -> dict[str, Any]:
    return {
        "id": str(getattr(step, "id", "")),
        "node_id": str(getattr(step, "node_id", "")),
        "name": str(getattr(step, "name", "")),
        "step_type": str(getattr(step, "step_type", "")),
        "status": str(getattr(step, "status", "")),
        "error": getattr(step, "error", None),
        "duration_ms": getattr(step, "duration_ms", None),
        "started_at": _jsonable(getattr(step, "started_at", None)),
        "finished_at": _jsonable(getattr(step, "finished_at", None)),
    }


def build_readonly_server(platform: Any, *, workspace_id: str = "ws_default") -> MCPServer:
    server = MCPServer(
        name="nexus-readonly",
        title="Crewvane read-only workspace",
        description=(
            "Inspect Crewvane definitions, workflow shapes and run state. "
            "This server is read-only and exposes metadata, never secrets or file contents."
        ),
        instructions=(
            "Use these tools to inspect the current Crewvane workspace. "
            "Tool calls only read catalog, run and artifact metadata."
        ),
        version="1.0.0",
    )
    principal = Principal(
        user_id="usr_mcp_readonly",
        name="Crewvane MCP read-only client",
        role="viewer",
        workspace_id=workspace_id,
        scopes=["read"],
        via="mcp",
    )

    @contextmanager
    def _as_viewer():
        token = set_current_principal(principal)
        try:
            yield
        finally:
            reset_current_principal(token)

    @server.tool(name="list_definitions", annotations=READ_ONLY)
    async def list_definitions(kind: DefinitionKind) -> dict[str, Any]:
        """List safe metadata for agents, skills, tools, workflows, hives or schedules."""
        with _as_viewer():
            items = platform.registry_service.list(kind)
            return {
                "kind": kind,
                "count": len(items),
                "items": [_definition_summary(kind, item) for item in items],
            }

    @server.tool(name="get_definition", annotations=READ_ONLY)
    async def get_definition(kind: DefinitionKind, ident: str) -> dict[str, Any]:
        """Inspect one definition by id or slug (metadata and safe workflow shape only)."""
        with _as_viewer():
            try:
                item = platform.registry_service.get(kind, ident)
            except AppError:
                item = platform.registry_service.get(kind, ident, by_slug=True)
            return _definition_summary(kind, item)

    @server.tool(name="list_runs", annotations=READ_ONLY)
    async def list_runs(
        limit: int = 20, status: str | None = None,
    ) -> dict[str, Any]:
        """List recent runs in this workspace, newest first (status may be comma-separated)."""
        limit = max(1, min(int(limit), 100))
        with _as_viewer():
            summaries = platform.run_service.summaries(status=status)
            summaries.sort(key=lambda item: item.created_at, reverse=True)
            return {
                "count": len(summaries[:limit]),
                "total": len(summaries),
                "items": [summary.model_dump(mode="json") for summary in summaries[:limit]],
            }

    @server.tool(name="get_run", annotations=READ_ONLY)
    async def get_run(run_id: str) -> dict[str, Any]:
        """Inspect a run's status, safe step metadata, artifacts and a clipped result preview."""
        with _as_viewer():
            run = platform.run_service.get(run_id)
            result_preview = None
            if run.result is not None:
                rendered = json.dumps(_jsonable(run.result), ensure_ascii=False, default=str)
                result_preview = rendered if len(rendered) <= 4000 else rendered[:4000] + "…"
            return {
                "run": platform.run_service.summary(run).model_dump(mode="json"),
                "steps": [_step_summary(step) for step in run.steps],
                "artifacts": [_artifact_summary(item) for item in run.artifacts],
                "result_preview": result_preview,
            }

    @server.tool(name="list_run_events", annotations=READ_ONLY)
    async def list_run_events(
        run_id: str, after_sequence: int = 0, limit: int = 50,
    ) -> dict[str, Any]:
        """List public run events after a sequence number, without private payloads."""
        after_sequence = max(0, int(after_sequence))
        limit = max(1, min(int(limit), 200))
        with _as_viewer():
            events = platform.run_service.events(
                run_id, after_sequence=after_sequence, limit=limit,
                include_internal=False,
            )
            items = [
                {
                    "sequence": event.sequence,
                    "event_type": event.event_type,
                    "status": event.status,
                    "summary": _clip(event.summary, 800),
                    "timestamp": _jsonable(event.timestamp),
                    "step_id": event.step.get("id", "") if isinstance(event.step, dict) else "",
                    "step_name": event.step.get("name", "") if isinstance(event.step, dict) else "",
                }
                for event in events
            ]
            return {
                "run_id": run_id,
                "count": len(items),
                "last_sequence": platform.runs.last_sequence(run_id),
                "items": items,
            }

    @server.tool(name="list_run_artifacts", annotations=READ_ONLY)
    async def list_run_artifacts(run_id: str) -> dict[str, Any]:
        """List metadata for the artifacts produced by a run (never their contents)."""
        with _as_viewer():
            run = platform.run_service.get(run_id)
            items = [_artifact_summary(item) for item in run.artifacts]
            return {"run_id": run_id, "count": len(items), "items": items}

    return server


__all__ = ["build_readonly_server", "READ_ONLY"]
