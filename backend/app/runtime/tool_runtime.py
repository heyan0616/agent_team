from __future__ import annotations

import json
from typing import Any

import jsonschema

from app.core.errors import AppError
from app.domain.models import Actor, StepStatus
from app.runtime.builtin_tools import BuiltinToolbox
from app.runtime.run_manager import RunCancelled


class ToolRuntime:
    """The single, server-side gateway through which every tool invocation passes.

    Model output never grants permissions: allow-lists, JSON-schema validation,
    server-side policy and human approval are all checked here.
    """

    def __init__(self, platform: Any):
        self.platform = platform
        self.run_manager = platform.run_manager
        self.config = platform.config
        self.toolbox = BuiltinToolbox(platform)

    def _clip(self, value: Any) -> Any:
        max_chars = int(self.config.get("runtime.max_inline_payload_chars", 8000))
        return _clip_value(value, max_chars)

    async def run_python_tool(self, tool: dict[str, Any], arguments: dict[str, Any] | None) -> Any:
        """Execute a Python implementation inside the same guarded sandbox as inline skills.

        The source lives in ``config.code`` and must expose ``run(args)``.
        This is deliberately not ``exec`` or a subprocess without limits: it
        uses SkillRuntime's isolated child process with an import/builtin
        allow-list, CPU/memory limits and a wall-clock timeout.
        """
        config = tool.get("config") or {}
        code = str(config.get("code") or "")
        if not code.strip():
            raise AppError("validation_error", "Python tools need Python code in config.code (define run(args)).", 422)
        timeout = max(1, min(30, int(tool.get("timeout_seconds") or 8)))
        shadow_skill = {
            "name": tool.get("name") or "Python tool",
            "slug": tool.get("slug") or "",
            "execution": {
                "mode": "inline",
                "entrypoint": "scripts/tool.py",
                "input_schema": tool.get("input_schema") or {},
                "timeout_seconds": timeout,
            },
            "files": [{"path": "scripts/tool.py", "content": code}],
        }
        result = await self.platform.skill_runtime.run(shadow_skill, arguments or {})
        if not result.get("ok"):
            raise AppError("tool_execution_failed", str(result.get("error") or "Python tool execution failed"), 502)
        return result.get("result")

    def _emit_denied(self, run_id: str, tool: dict[str, Any], actor: Actor, code: str, message: str, summary: str) -> None:
        try:
            self.run_manager._emit(
                run_id,
                "tool.denied" if code == "policy_denied" else "tool.validation_failed",
                actor=actor,
                status="blocked",
                summary=summary,
                payload={"tool": tool.get("slug") or tool.get("name"), "code": code, "message": message},
            )
        except Exception:  # emitting audit must never hide the original error
            pass

    async def execute(
        self,
        run_id: str,
        tool_slug: str,
        arguments: dict[str, Any] | None,
        *,
        agent: dict[str, Any] | None = None,
        parent_step_id: str | None = None,
        node_id: str = "",
        step_name: str | None = None,
        round_index: int | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        run = self.run_manager.store.require(run_id)
        snapshot = run.definition_snapshot or {}
        resolved = snapshot.get("_resolved", {})
        tools = resolved.get("tools", {})
        tool = tools.get(tool_slug)
        actor = Actor(type="tool", id=(tool or {}).get("id", ""), name=(tool or {}).get("name", tool_slug))
        if tool is None:
            raise AppError("tool_not_found", f"Tool '{tool_slug}' is not in this run's snapshot", 404)
        if not tool.get("enabled", True):
            self._emit_denied(run_id, tool, actor, "tool_disabled", "This tool is disabled", f"Tool disabled: {tool.get('name')}")
            return {"ok": False, "code": "tool_disabled", "error": f"Tool '{tool.get('name')}' is disabled."}

        # An agent may only call tools explicitly listed on its definition.
        if agent is not None:
            allowed_slugs = set(agent.get("tools") or [])
            if tool_slug not in allowed_slugs:
                self._emit_denied(
                    run_id, tool, actor, "policy_denied",
                    f"Agent '{agent.get('name')}' may not use tool '{tool_slug}'",
                    f"Blocked tool for {agent.get('name')}: {tool.get('name')}",
                )
                return {"ok": False, "code": "policy_denied",
                        "error": f"Policy denied: tool '{tool_slug}' is not assigned to this agent."}

        # Permission policy (server-side). A client/model can never override this.
        permission = tool.get("permission") or "read"
        policy = (agent or {}).get("tool_policy") or {}
        denied_permissions = set(policy.get("denied_permissions") or [])
        if permission in denied_permissions:
            self._emit_denied(
                run_id, tool, actor, "policy_denied",
                f"Permission '{permission}' is denied by this agent's policy",
                f"Policy denied {permission} tool: {tool.get('name')}",
            )
            return {"ok": False, "code": "policy_denied",
                    "error": f"Policy denied: permission '{permission}' is not allowed for this agent."}

        needs_approval = bool(tool.get("requires_approval")) or permission in set(
            policy.get("require_approval_for") or ["write", "external_side_effect"]
        )

        # Validate model-supplied arguments against the snapshot's JSON schema.
        args: dict[str, Any] = arguments if isinstance(arguments, dict) else {}
        if arguments is not None and not isinstance(arguments, dict):
            self._emit_denied(
                run_id, tool, actor, "tool_input_invalid", "Tool arguments must be a JSON object",
                f"Invalid arguments for {tool.get('name')}",
            )
            return {"ok": False, "code": "tool_input_invalid", "error": "Tool arguments must be a JSON object."}
        schema = tool.get("input_schema") or {"type": "object"}
        try:
            jsonschema.validate(instance=args, schema=schema)
        except jsonschema.ValidationError as exc:
            message = f"Invalid arguments for tool '{tool_slug}': {exc.message}"
            self._emit_denied(run_id, tool, actor, "tool_input_invalid", message,
                              f"Invalid arguments for {tool.get('name')}")
            return {"ok": False, "code": "tool_input_invalid", "error": message}
        except jsonschema.SchemaError:
            return {"ok": False, "code": "tool_input_invalid", "error": "This tool has an invalid input schema."}

        step = await self.run_manager.start_step(
            run_id,
            name=step_name or f"Tool · {tool.get('name', tool_slug)}",
            step_type="tool",
            node_id=node_id,
            parent_step_id=parent_step_id,
            actor=actor,
            input={"tool": tool_slug, "arguments": self._clip(args)},
            round_index=round_index,
            task_id=task_id,
            tool_id=tool.get("id"),
        )
        await self.run_manager.gate(run_id)

        if needs_approval:
            approved = await self.run_manager.request_approval(
                run_id,
                step.id,
                f"Approve tool: {getattr(step, 'name', None) or tool.get('name')} ({permission})",
                {"tool": tool_slug, "permission": permission, "arguments": self._clip(args),
                 "agent": (agent or {}).get("name")},
            )
            if not approved:
                self.run_manager.finish_step(
                    run_id, step.id, StepStatus.FAILED,
                    error="Rejected by the user", summary=f"Approval rejected: {tool.get('name')}",
                )
                return {"ok": False, "code": "approval_rejected",
                        "error": "The user rejected this tool call. Do not retry the same action without changing the plan."}

        await self.run_manager.pace(run_id)
        handler = tool.get("handler") or (tool.get("config") or {}).get("handler") or ""
        implementation = tool.get("implementation_type") or "builtin"
        if implementation == "http" and not handler:
            handler = "http.fetch"
        max_attempts = 1 + max(0, min(int(tool.get("max_retries") or 0),
                                       int(self.config.get("runtime.max_retries", 2))))
        last_error: Exception | None = None
        for attempt in range(max_attempts):
            try:
                if implementation in ("builtin", "http") or handler in BuiltinToolbox.HANDLERS:
                    output = await self.toolbox.execute(handler, args, tool=tool, run_id=run_id, step_id=step.id)
                elif implementation == "python":
                    output = await self.run_python_tool(tool, args)
                elif implementation == "mcp":
                    mcp_service = getattr(self.platform, "mcp_service", None)
                    if mcp_service is None:
                        raise AppError("mcp_unavailable", "MCP support is not configured on this platform.", 503)
                    output = await mcp_service.call_tool_for_definition(tool, args)
                else:
                    raise AppError("tool_unavailable", f"Unsupported implementation: {implementation}", 422)
                last_error = None
                break
            except RunCancelled:
                raise
            except AppError as exc:
                last_error = exc
                if exc.code in ("policy_denied", "tool_unavailable", "validation_error"):
                    break
                if attempt + 1 < max_attempts:
                    await self.run_manager.pace(run_id)
                    continue
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if attempt + 1 < max_attempts:
                    await self.run_manager.pace(run_id)
                    continue
                break

        if last_error is not None:
            message = str(last_error) or last_error.__class__.__name__
            code = last_error.code if isinstance(last_error, AppError) else "tool_execution_failed"
            self.run_manager.finish_step(
                run_id, step.id, StepStatus.FAILED,
                error=message, summary=f"Tool failed: {tool.get('name')}",
            )
            return {"ok": False, "code": code, "error": message}

        clipped = self._clip(output)
        clipped_for_step = self._clip(output)
        self.run_manager.finish_step(
            run_id, step.id, StepStatus.COMPLETED,
            output={"result": clipped_for_step},
            summary=f"Tool completed: {tool.get('name')}",
        )
        return {"ok": True, "output": clipped}


def _clip_value(value: Any, max_chars: int) -> Any:
    if isinstance(value, str):
        return value if len(value) <= max_chars else value[:max_chars].rstrip() + "…"
    if isinstance(value, list):
        return [_clip_value(v, max_chars) for v in value[:40]]
    if isinstance(value, dict):
        return {str(k): _clip_value(v, max_chars) for k, v in value.items()}
    return value


def compact_tool_result(result: dict[str, Any], max_chars: int = 6000) -> str:
    """Serialize a tool result for model context without exploding token usage."""
    if result.get("ok"):
        # Regular tools return ``output``; executable skills return ``result``.
        # Both are one JSON payload to the model, never the transport metadata.
        value = result["output"] if "output" in result else result.get("result")
        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = json.dumps({"error": result.get("error"), "code": result.get("code")}, ensure_ascii=False)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n… [truncated]"
    return text
