"""MCP server registry: discover tools and call them without leaking secrets.

The MCP SDK is optional.  Installing the ``integrations`` extra enables both
stdio and Streamable HTTP transports; the rest of the platform and its
built-in demo mode keep working without it.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from app.core.auth import current_principal
from app.core.errors import AppError, not_found, validation_error
from app.core.tenancy import app_root, current_scope, scope_or_general
from app.core.utils import slugify
from app.domain.models import (
    McpImportOptions,
    McpServer,
    McpServerCreate,
    Tool,
    ToolInput,
)
from app.services.security_service import _atomic_private_write

logger = logging.getLogger("nexus.mcp")

_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_SAFE_ENV_KEYS = (
    "PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TEMP", "TMP", "SHELL",
    "LANG", "LC_ALL", "LC_CTYPE", "VIRTUAL_ENV", "SYSTEMROOT", "COMSPEC",
)


class McpState(BaseModel):
    version: int = 1
    servers: list[McpServer] = Field(default_factory=list)


def _sdk_unavailable(exc: Exception | None = None) -> AppError:
    return AppError(
        "mcp_unavailable",
        "MCP support is not installed. Install the backend ``integrations`` extra.",
        503,
        {"reason": type(exc).__name__ if exc else "missing_optional_dependency"},
    )


def _tool_summary(tool: Any) -> dict[str, Any]:
    return {
        "name": str(getattr(tool, "name", "")),
        "title": str(getattr(tool, "title", "") or getattr(tool, "name", "")),
        "description": str(getattr(tool, "description", "") or ""),
        "input_schema": getattr(tool, "input_schema", None) or {
            "type": "object", "properties": {}, "additionalProperties": True,
        },
        "output_schema": getattr(tool, "output_schema", None),
    }


class McpService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self._states: dict[str, McpState] = {}
        # General-scope state is still created eagerly for legacy deployments.
        _ = self.state

    # ── persistence and scope ───────────────────────────────────────────

    @property
    def root(self) -> Path:
        scope = current_scope()
        if scope is None:
            return Path(self.platform.workspace) / "mcp"
        return app_root(self.platform.workspace, scope) / "mcp"

    @property
    def state_path(self) -> Path:
        return self.root / "state.json"

    @property
    def state(self) -> McpState:
        path = self.state_path
        key = str(path)
        if key not in self._states:
            self.root.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(self.root, 0o700)
            except OSError:  # pragma: no cover - platform dependent
                pass
            self._states[key] = self._load_state()
            if not path.exists():
                self._save_state()
        return self._states[key]

    def _save_state(self) -> None:
        _atomic_private_write(self.state_path, self.state.model_dump_json(indent=2))

    def _load_state(self) -> McpState:
        if not self.state_path.exists():
            return McpState()
        try:
            return McpState.model_validate_json(self.state_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            logger.error("Unreadable MCP state %s: %s", self.state_path, exc)
            raise RuntimeError(f"MCP state is unreadable: {self.state_path}") from exc

    def _visible(self, server: McpServer) -> bool:
        principal = current_principal()
        return principal is None or server.workspace_id == principal.workspace_id

    def list_servers(self) -> list[McpServer]:
        return [server for server in self.state.servers if self._visible(server)]

    def get_server(self, server_id: str) -> McpServer:
        server = next((s for s in self.state.servers if s.id == server_id), None)
        if server is None or not self._visible(server):
            raise not_found("MCP server", server_id)
        return server

    # ── environment references ──────────────────────────────────────────

    def _resolve_env(self, name: str) -> str | None:
        value = os.environ.get(name)
        if value:
            return value
        env = getattr(self.platform.config, "env", {}) or {}
        if env.get(name):
            return str(env[name])
        try:
            value = self.platform.config.get(f"env.{name}", None)
        except Exception:  # noqa: BLE001
            value = None
        return str(value) if value else None

    def _stdio_env(self, server: McpServer) -> dict[str, str]:
        env = {key: os.environ[key] for key in _SAFE_ENV_KEYS if key in os.environ}
        for remote, source in server.env_refs.items():
            if not _ENV_NAME.match(remote) or not _ENV_NAME.match(source):
                raise validation_error("MCP env_refs must map valid variable names")
            value = self._resolve_env(source)
            if value is None:
                raise AppError(
                    "mcp_secret_missing",
                    f"Environment variable {source} is not set for MCP server {server.name}.",
                    503,
                )
            env[remote] = value
        env["PYTHONUNBUFFERED"] = "1"
        return env

    # ── persisted configuration ─────────────────────────────────────────

    def create_server(self, payload: McpServerCreate) -> McpServer:
        if not payload.name.strip():
            raise validation_error("MCP server name is required")
        if payload.transport == "stdio":
            if not payload.command.strip():
                raise validation_error("A stdio MCP server needs a command")
            if payload.url:
                raise validation_error("A stdio MCP server must not include url")
            for remote, source in payload.env_refs.items():
                if not _ENV_NAME.match(remote) or not _ENV_NAME.match(source):
                    raise validation_error("MCP env_refs must map valid variable names")
        else:
            parsed = urlparse(payload.url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise validation_error("A Streamable HTTP MCP server needs an http(s) URL")
            if parsed.username or parsed.password:
                raise validation_error(
                    "Do not embed credentials in the MCP URL; use auth_token_env instead"
                )
            if payload.command:
                raise validation_error("A Streamable HTTP MCP server must not include command")
        if payload.auth_token_env and not _ENV_NAME.match(payload.auth_token_env):
            raise validation_error("auth_token_env must be an environment variable name")
        principal = current_principal()
        server = McpServer(
            name=payload.name.strip(),
            description=payload.description,
            transport=payload.transport,
            command=payload.command if payload.transport == "stdio" else "",
            args=payload.args if payload.transport == "stdio" else [],
            env_refs=dict(payload.env_refs) if payload.transport == "stdio" else {},
            url=payload.url if payload.transport == "streamable_http" else "",
            auth_token_env=payload.auth_token_env or None,
            enabled=payload.enabled,
            created_by=principal.user_id if principal else "",
            workspace_id=principal.workspace_id if principal else "ws_default",
        )
        self.state.servers.append(server)
        self._save_state()
        self._audit("mcp.server_created", server, detail={"transport": server.transport})
        return server

    def delete_server(self, server_id: str) -> McpServer:
        server = self.get_server(server_id)
        self.state.servers = [s for s in self.state.servers if s.id != server_id]
        self._save_state()
        self._audit("mcp.server_deleted", server)
        return server

    # ── SDK bridge ──────────────────────────────────────────────────────

    @asynccontextmanager
    async def _session(self, server: McpServer):
        try:
            import httpx2
            from mcp import ClientSession
            from mcp.client.stdio import StdioServerParameters, stdio_client
            from mcp.client.streamable_http import streamable_http_client
        except ImportError as exc:  # pragma: no cover - depends on optional extras
            raise _sdk_unavailable(exc) from exc
        if server.transport == "stdio":
            params = StdioServerParameters(
                command=server.command,
                args=list(server.args),
                env=self._stdio_env(server),
                cwd=str(app_root(self.platform.workspace, scope_or_general())),
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
            return
        headers: dict[str, str] = {}
        if server.auth_token_env:
            token = self._resolve_env(server.auth_token_env)
            if token is None:
                raise AppError(
                    "mcp_secret_missing",
                    f"Environment variable {server.auth_token_env} is not set.",
                    503,
                )
            headers["Authorization"] = f"Bearer {token}"
        timeout_seconds = max(1.0, float(self.platform.config.get("runtime.mcp_timeout_seconds", 20)))
        async with httpx2.AsyncClient(headers=headers, timeout=timeout_seconds) as client:
            async with streamable_http_client(server.url, http_client=client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session

    def _require_sdk(self) -> None:
        try:
            import mcp  # noqa: F401
        except ImportError as exc:  # pragma: no cover
            raise _sdk_unavailable(exc) from exc

    def _sdk_timeout(self, tool_timeout: int | None = None) -> float:
        configured = float(
            self.platform.config.get("runtime.mcp_timeout_seconds", 20) or 20
        )
        if tool_timeout:
            configured = min(configured, float(tool_timeout))
        return max(1.0, configured)

    async def _discover_sdk(self, server: McpServer) -> list[dict[str, Any]]:
        async with self._session(server) as session:
            result = await session.list_tools()
            return [_tool_summary(tool) for tool in result.tools]

    async def discover_tools(self, server_id: str) -> dict[str, Any]:
        server = self.get_server(server_id)
        if not server.enabled:
            raise AppError("mcp_server_disabled", "This MCP server is disabled.", 409)
        self._require_sdk()
        try:
            tools = await asyncio.wait_for(self._discover_sdk(server), timeout=self._sdk_timeout())
        except TimeoutError as exc:
            raise AppError("mcp_timeout", "Timed out while discovering MCP tools.", 504) from exc
        except AppError:
            raise
        except Exception as exc:  # noqa: BLE001 - transport errors become API errors
            raise AppError(
                "mcp_connection_failed",
                f"Could not discover tools from MCP server {server.name}: {type(exc).__name__}",
                502,
            ) from exc
        self._audit(
            "mcp.tools_discovered", server,
            detail={"count": len(tools), "names": [t["name"] for t in tools][:100]},
        )
        return {
            "server_id": server.id, "server_name": server.name,
            "tools": tools, "count": len(tools),
        }

    async def import_tools(
        self, server_id: str, options: McpImportOptions | None = None,
        selected: list[str] | None = None,
    ) -> list[Tool]:
        server = self.get_server(server_id)
        options = options or McpImportOptions()
        discovered = await self.discover_tools(server_id)
        tools = discovered["tools"]
        if selected is not None:
            wanted = set(selected)
            known = {tool["name"] for tool in tools}
            unknown = sorted(wanted - known)
            if unknown:
                raise validation_error(
                    f"Unknown MCP tool(s): {', '.join(unknown[:10])}",
                    {"unknown": unknown},
                )
            tools = [tool for tool in tools if tool["name"] in wanted]
        registry = self.platform.registry_service
        existing_tools = registry.list("tools")
        imported: list[Tool] = []
        for meta in tools:
            existing = next((
                item for item in existing_tools
                if item.implementation_type == "mcp"
                and item.config.get("server_id") == server.id
                and item.config.get("tool_name") == meta["name"]
            ), None)
            slug = existing.slug if existing else self._make_slug(server, meta["name"])
            payload = {
                "slug": slug,
                "name": f"{server.name}: {meta['name']}"[:120],
                "description": meta["description"][:2000],
                "category": "mcp",
                "implementation_type": "mcp",
                "handler": "",
                "input_schema": meta["input_schema"],
                "output_schema": meta["output_schema"],
                "timeout_seconds": min(int(self._sdk_timeout()), 120),
                "permission": options.permission,
                "requires_approval": options.requires_approval,
                "enabled": options.enabled,
                "tags": ["mcp", server.name],
                "config": {
                    "server_id": server.id,
                    "server_name": server.name,
                    "tool_name": meta["name"],
                },
            }
            if existing:
                imported.append(registry.update("tools", existing.id, payload))
            else:
                imported.append(registry.create("tools", ToolInput(**payload)))
        self._audit(
            "mcp.tools_imported", server,
            detail={"count": len(imported), "slugs": [tool.slug for tool in imported]},
        )
        return imported

    @staticmethod
    def _make_slug(server: McpServer, tool_name: str) -> str:
        base = f"mcp-{slugify(server.name, 'server')}-{slugify(tool_name, 'tool')}"
        digest = hashlib.sha256(f"{server.id}:{tool_name}".encode("utf-8")).hexdigest()[:6]
        prefix = base[: 60 - len(digest) - 1].rstrip("-")
        return f"{prefix}-{digest}"[:60]

    async def _call_sdk(
        self, server: McpServer, tool_name: str, arguments: dict[str, Any],
    ) -> dict[str, Any]:
        async with self._session(server) as session:
            result = await session.call_tool(tool_name, arguments=arguments)
        raw = result.model_dump(mode="json") if hasattr(result, "model_dump") else dict(result)
        is_error = bool(getattr(result, "is_error", False) or raw.get("is_error"))
        if is_error:
            texts: list[str] = []
            for item in raw.get("content", []) or []:
                if isinstance(item, dict) and item.get("type") == "text":
                    texts.append(str(item.get("text", "")))
            message = "\n".join(t for t in texts if t).strip() or "MCP tool reported an error"
            raise AppError("tool_execution_failed", message[:2000], 422)
        return {
            "tool": tool_name,
            "content": raw.get("content", []),
            "structured_content": raw.get("structured_content"),
        }

    async def call_tool_for_definition(
        self, tool: Tool | dict[str, Any], arguments: dict[str, Any],
    ) -> dict[str, Any]:
        config = (tool.config if isinstance(tool, Tool) else tool.get("config")) or {}
        server_id = str(config.get("server_id") or "")
        tool_name = str(config.get("tool_name") or "")
        if not server_id or not tool_name:
            raise AppError("tool_unavailable", "This MCP tool definition is incomplete.", 422)
        server = next((s for s in self.state.servers if s.id == server_id), None)
        if server is None:
            raise AppError("mcp_server_not_found", "The MCP server for this tool no longer exists.", 424)
        if not server.enabled:
            raise AppError("mcp_server_disabled", "The MCP server for this tool is disabled.", 409)
        self._require_sdk()
        timeout = self._sdk_timeout(
            getattr(tool, "timeout_seconds", None) or (tool.get("timeout_seconds") if isinstance(tool, dict) else None),
        )
        try:
            return await asyncio.wait_for(
                self._call_sdk(server, tool_name, arguments), timeout=timeout,
            )
        except TimeoutError as exc:
            raise AppError("mcp_timeout", f"MCP tool {tool_name} timed out.", 504) from exc
        except AppError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise AppError(
                "mcp_connection_failed",
                f"MCP tool {tool_name} failed: {type(exc).__name__}",
                502,
            ) from exc

    # ── audit ───────────────────────────────────────────────────────────

    def _audit(
        self, action: str, server: McpServer, *, detail: dict[str, Any] | None = None,
        outcome: str = "success",
    ) -> None:
        security = getattr(self.platform, "security_service", None)
        if security is None:
            return
        try:
            security.audit(
                action,
                workspace_id=server.workspace_id,
                resource_type="mcp_server",
                resource_id=server.id,
                outcome=outcome,
                detail=detail or {},
                actor_type="system",
            )
        except Exception:  # noqa: BLE001
            logger.exception("Audit write failed for %s", action)


__all__ = ["McpService", "McpState", "_sdk_unavailable"]
