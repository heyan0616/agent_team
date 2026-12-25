"""Run Nexus agents through the locally installed GitHub Copilot CLI.

The CLI adapter is intentionally an engine-level adapter: when the platform is
started with ``runtime.agent_engine=copilot`` every agent invocation (direct,
workflow node, or HIVE member) is delegated to ``copilot -p`` instead of the
in-process model loop.  Nexus keeps ownership of runs, steps, budgets, memory
and artifacts; the CLI owns model selection and its own tool execution.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from app.core.errors import AppError
from app.core.tenancy import app_root, current_scope
from app.core.utils import snippet
from app.domain.models import StepStatus

logger = logging.getLogger("nexus.copilot")

NATIVE_ENGINE = "native"
COPILOT_ENGINE = "copilot"
ENGINE_CHOICES = (NATIVE_ENGINE, COPILOT_ENGINE)
REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
CONTEXT_TIERS = ("default", "long_context")
DEFAULT_MODEL_OPTIONS = (
    "auto",
    "mai-code-2-flash",
    "gpt-6.2-sol",
    "gpt-5.3-codex",
    "claude-sonnet-5.5",
    "gemini-4-neon",
)


def resolve_agent_engine(config: Any) -> str:
    """Return the validated global agent engine (native or copilot)."""
    raw = str(config.get("runtime.agent_engine", NATIVE_ENGINE) or NATIVE_ENGINE).strip().lower()
    if raw not in ENGINE_CHOICES:
        raise AppError(
            "agent_engine_invalid",
            f"Unknown agent engine '{raw}'. Use 'native' or 'copilot'.",
            500,
        )
    return raw


def _content_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
        return "".join(parts)
    return str(value or "")


def parse_copilot_jsonl(stdout: str) -> dict[str, Any]:
    """Reduce Copilot CLI ``--output-format json`` NDJSON to Nexus fields.

    The CLI emits dozens of large events (tool lists, prompt-cache details).
    Only the final assistant content, usage and errors are kept.
    """
    messages: list[dict[str, Any]] = []
    deltas: list[str] = []
    errors: list[str] = []
    usage_checkpoints: list[dict[str, Any]] = []
    session: dict[str, Any] = {}
    auto: dict[str, Any] = {}
    result: dict[str, Any] = {}
    model_calls = 0
    event_count = 0

    for raw in (stdout or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except (TypeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        event_count += 1
        typ = str(obj.get("type") or "")
        data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
        if typ == "session.start":
            session = data
        elif typ == "session.auto_mode_resolved":
            auto = data
        elif typ == "session.usage_checkpoint":
            usage_checkpoints.append(data)
        elif typ == "session.error":
            errors.append(str(data.get("message") or data.get("errorType") or "Copilot CLI session error"))
        elif typ == "assistant.message":
            messages.append(data)
        elif typ == "assistant.message_delta":
            deltas.append(str(data.get("deltaContent") or ""))
        elif typ == "model.call_start":
            model_calls += 1
        elif typ == "result":
            # `result` is the one Copilot event whose fields live at the top
            # level (exitCode, usage) instead of under `data`.
            result = dict(data or {})
            for key in ("exitCode", "usage", "error", "message"):
                if key in obj and key not in result:
                    result[key] = obj[key]
        elif typ in ("error",) and obj.get("message"):
            errors.append(str(obj.get("message")))

    final_messages = [
        _content_text(m.get("content"))
        for m in messages
        if str(m.get("phase") or "") == "final_answer" and _content_text(m.get("content")).strip()
    ]
    if final_messages:
        text = final_messages[-1]
    else:
        contents = [_content_text(m.get("content")) for m in messages if _content_text(m.get("content")).strip()]
        text = contents[-1] if contents else "".join(deltas)

    resolved_model = (
        str(auto.get("chosenModel") or "")
        or str((messages[-1] if messages else {}).get("model") or "")
        or str(auto.get("selectedModel") or session.get("selectedModel") or "")
    )
    exit_code = result.get("exitCode")
    try:
        exit_code_int = int(exit_code) if exit_code is not None else None
    except (TypeError, ValueError):
        exit_code_int = None
    if not errors and result.get("error"):
        errors.append(str(result.get("error")))
    if not errors and exit_code_int not in (None, 0):
        errors.append(f"Copilot CLI exited with code {exit_code_int}")

    result_usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    last_usage = usage_checkpoints[-1] if usage_checkpoints else {}
    premium = result_usage.get("premiumRequests")
    if premium is None:
        premium = last_usage.get("totalPremiumRequests")
    completion_tokens = sum(int(m.get("outputTokens") or 0) for m in messages)
    prompt_tokens = int(last_usage.get("prompt_tokens") or 0)
    if not prompt_tokens:
        # Available context is reported per model inside the cache-break
        # state of each usage checkpoint.
        for break_state in last_usage.get("promptCacheBreakState") or []:
            models = break_state.get("models") if isinstance(break_state, dict) else None
            if not isinstance(models, dict):
                continue
            for model_state in models.values():
                if isinstance(model_state, dict):
                    prompt_tokens += int(model_state.get("prompt_tokens") or 0)
    tool_requests = sum(len(m.get("toolRequests") or []) for m in messages if isinstance(m.get("toolRequests"), list))
    return {
        "text": text,
        "model": resolved_model,
        "model_calls": model_calls,
        "tool_calls": tool_requests,
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "premium_requests": int(premium or 0),
            "api_duration_ms": int(result_usage.get("totalApiDurationMs") or 0),
            "session_duration_ms": int(result_usage.get("sessionDurationMs") or 0),
        },
        "exit_code": exit_code_int,
        "error": "; ".join(e for e in errors if e),
        "event_count": event_count,
        "has_result": bool(result),
    }


class CopilotCliEngine:
    """Adapter for the local ``copilot`` CLI (GitHub Copilot)."""

    def __init__(self, platform: Any):
        self.platform = platform
        self.rm = platform.run_manager
        self.config = platform.config
        self._version_cache: dict[str, str | None] = {}

    # ── configuration / status ──────────────────────────────────────────

    def _cfg(self, key: str, default: Any = "") -> Any:
        value = self.config.get(f"runtime.copilot.{key}", default)
        return default if value is None else value

    def _cfg_bool(self, key: str, default: bool) -> bool:
        value = self._cfg(key, default)
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)

    def executable(self) -> str | None:
        configured = str(self._cfg("executable", "copilot") or "copilot").strip()
        if not configured:
            return None
        if os.sep in configured or (os.altsep and os.altsep in configured):
            path = Path(configured).expanduser()
            return str(path) if path.is_file() else None
        return shutil.which(configured)

    def _version(self, executable: str | None) -> str | None:
        if not executable:
            return None
        if executable in self._version_cache:
            return self._version_cache[executable]
        version: str | None = None
        try:
            proc = subprocess.run(
                [executable, "--version"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if proc.returncode == 0:
                output = (proc.stdout or proc.stderr or "").strip()
                match = re.search(r"\b(\d+\.\d+(?:\.\d+)?(?:[-+][\w.-]+)?)\b", output)
                version = match.group(1) if match else (output.splitlines()[0].strip() if output else None)
        except (OSError, subprocess.SubprocessError):
            version = None
        self._version_cache[executable] = version
        return version

    def model_options(self) -> list[str]:
        raw = self._cfg("model_options", None)
        values: list[str] = []
        if isinstance(raw, list):
            values = [str(v).strip() for v in raw if str(v).strip()]
        if not values:
            values = list(DEFAULT_MODEL_OPTIONS)
        return list(dict.fromkeys(values))

    def status(self) -> dict[str, Any]:
        engine = getattr(self.platform, "agent_engine", NATIVE_ENGINE)
        if engine != COPILOT_ENGINE:
            return {
                "id": NATIVE_ENGINE,
                "label": "Crewvane Native Runtime",
                "short_label": "Native Runtime",
                "kind": "in-process",
                "available": True,
                "version": None,
                "executable": None,
                "description": "Built-in native agent loop with LangGraph workflows.",
                "model_options": [],
                "reasoning_efforts": [],
                "context_tiers": [],
                "requires_model": False,
            }
        executable = self.executable()
        return {
            "id": COPILOT_ENGINE,
            "label": "GitHub Copilot CLI",
            "short_label": "Copilot CLI",
            "kind": "cli",
            "available": bool(executable),
            "version": self._version(executable),
            "executable": executable or str(self._cfg("executable", "copilot") or "copilot"),
            "description": "Each agent call runs through the local GitHub Copilot CLI.",
            "model_options": self.model_options(),
            "reasoning_efforts": list(REASONING_EFFORTS),
            "context_tiers": list(CONTEXT_TIERS),
            "requires_model": True,
            "default_model": str(self._cfg("default_model", "") or ""),
            "default_reasoning_effort": str(self._cfg("default_reasoning_effort", "") or ""),
            "default_context_tier": str(self._cfg("default_context_tier", "") or ""),
        }

    # ── option validation ────────────────────────────────────────────────

    @staticmethod
    def _first(*values: Any) -> Any:
        for value in values:
            if value is not None and str(value).strip():
                return value
        return None

    def resolve_options(
        self,
        agent: dict[str, Any],
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve model/effort/context: node override → agent → runtime default."""
        if hasattr(agent, "model_dump"):
            agent = agent.model_dump(mode="json")
        elif not isinstance(agent, dict):
            agent = dict(agent or {})
        overrides = overrides or {}
        model = str(self._first(
            overrides.get("copilot_model"),
            agent.get("copilot_model"),
            self._cfg("default_model", ""),
        ) or "").strip()
        if not model:
            raise AppError(
                "copilot_model_required",
                "Copilot engine needs a model. Set 'copilot_model' on the agent or workflow node "
                "(or runtime.copilot.default_model in configs/runtime.yaml).",
                400,
            )
        effort = str(self._first(
            overrides.get("copilot_reasoning_effort"),
            agent.get("copilot_reasoning_effort"),
            self._cfg("default_reasoning_effort", ""),
        ) or "").strip().lower()
        context = str(self._first(
            overrides.get("copilot_context_tier"),
            agent.get("copilot_context_tier"),
            self._cfg("default_context_tier", ""),
        ) or "").strip().lower()
        if effort and effort not in REASONING_EFFORTS:
            raise AppError(
                "copilot_invalid_effort",
                f"Unsupported Copilot reasoning effort '{effort}'. "
                f"Use one of: {', '.join(REASONING_EFFORTS)}.",
                400,
            )
        if context and context not in CONTEXT_TIERS:
            raise AppError(
                "copilot_invalid_context_tier",
                f"Unsupported Copilot context tier '{context}'. Use one of: {', '.join(CONTEXT_TIERS)}.",
                400,
            )
        # Auto cannot be combined with reasoning effort; let Copilot choose both.
        if model.lower() == "auto":
            effort = ""
        return {"model": model, "reasoning_effort": effort, "context_tier": context}

    def validate_agent(
        self,
        agent: dict[str, Any],
        overrides: dict[str, Any] | None = None,
    ) -> list[str]:
        try:
            self.resolve_options(agent, overrides)
        except AppError as exc:
            return [exc.message]
        return []

    # ── command construction ─────────────────────────────────────────────

    def execution_cwd(self) -> Path:
        scope = current_scope()
        root = app_root(self.platform.workspace, scope) if scope else self.platform.workspace
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        return root

    def build_command(
        self,
        prompt: str,
        options: dict[str, Any],
        *,
        cwd: Path,
        executable: str | None = None,
    ) -> list[str]:
        exe = executable or self.executable()
        if not exe:
            configured = str(self._cfg("executable", "copilot") or "copilot")
            raise AppError(
                "copilot_unavailable",
                f"GitHub Copilot CLI executable '{configured}' was not found. "
                "Install the Copilot CLI or set runtime.copilot.executable.",
                503,
            )
        cmd = [
            exe,
            "-p", prompt,
            "--model", str(options["model"]),
            "--output-format", "json",
            "--no-color",
            "--no-auto-update",
            "-C", str(cwd),
        ]
        effort = str(options.get("reasoning_effort") or "").strip()
        if effort:
            cmd.extend(["--reasoning-effort", effort])
        context = str(options.get("context_tier") or "").strip()
        if context:
            cmd.extend(["--context", context])
        if self._cfg_bool("allow_all_tools", True):
            cmd.append("--allow-all-tools")
        if self._cfg_bool("allow_all_paths", True):
            cmd.append("--allow-all-paths")
        if self._cfg_bool("allow_all_urls", True):
            cmd.append("--allow-all-urls")
        if self._cfg_bool("no_ask_user", True):
            cmd.append("--no-ask-user")
        if not self._cfg_bool("use_custom_instructions", False):
            cmd.append("--no-custom-instructions")
        extra = self._cfg("extra_args", [])
        if isinstance(extra, list):
            cmd.extend(str(item) for item in extra if str(item).strip())
        return cmd

    # ── execution ────────────────────────────────────────────────────────

    async def run_agent(
        self,
        *,
        run: Any,
        agent: dict[str, Any],
        agent_step: Any,
        agent_name: str,
        actor: Any,
        system_prompt: str,
        user_prompt: str,
        phase: str = "task",
        node_id: str = "",
        round_index: int | None = None,
        task_id: str | None = None,
        timeout: float = 120.0,
        engine_overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        options = self.resolve_options(agent, engine_overrides)
        cwd = self.execution_cwd()
        prompt = f"{system_prompt}\n\n---\n\n{user_prompt}".strip()
        model_step = await self.rm.start_step(
            run.id,
            name=f"Copilot CLI · {agent_name}",
            step_type="model",
            node_id=node_id,
            parent_step_id=agent_step.id,
            actor=actor,
            input={
                "engine": "copilot-cli",
                "model": options["model"],
                "reasoning_effort": options["reasoning_effort"] or None,
                "context_tier": options["context_tier"] or None,
                "phase": phase,
                "cwd": str(cwd),
            },
            round_index=round_index,
            task_id=task_id,
            model_profile="copilot",
        )
        command = self.build_command(prompt, options, cwd=cwd)
        started = time.monotonic()
        proc: asyncio.subprocess.Process | None = None
        try:
            await self.rm.gate(run.id)
            await self.rm.pace(run.id)
            try:
                proc = await asyncio.create_subprocess_exec(
                    *command,
                    cwd=str(cwd),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            except FileNotFoundError as exc:
                raise AppError(
                    "copilot_unavailable",
                    "GitHub Copilot CLI executable was not found. Install it or set runtime.copilot.executable.",
                    503,
                ) from exc
            except OSError as exc:
                raise AppError("copilot_unavailable", f"Could not start Copilot CLI: {exc}", 503) from exc

            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=max(1.0, float(timeout)))
            except asyncio.TimeoutError as exc:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
                raise AppError(
                    "agent_timeout",
                    f"Agent '{agent_name}' exceeded its {int(timeout)}s time limit while waiting for Copilot CLI",
                    408,
                ) from exc

            stdout = (stdout_b or b"").decode("utf-8", errors="replace")
            stderr = (stderr_b or b"").decode("utf-8", errors="replace")
            parsed = parse_copilot_jsonl(stdout)
            exit_code = parsed.get("exit_code")
            if exit_code is None:
                exit_code = proc.returncode
            success = exit_code == 0 and not parsed.get("error")
            if not success:
                detail = str(parsed.get("error") or "").strip()
                if not detail:
                    detail = snippet(stderr, 1200) or f"Copilot CLI exited with code {exit_code}"
                else:
                    detail = snippet(detail, 1200)
                raise AppError(
                    "copilot_cli_failed",
                    f"Copilot CLI failed for '{agent_name}': {detail}",
                    502,
                    {
                        "exit_code": exit_code,
                        "stderr": snippet(stderr, 1200),
                    },
                )
            text = str(parsed.get("text") or "").strip()
            if not text:
                raise AppError(
                    "copilot_empty_response",
                    f"Copilot CLI for '{agent_name}' completed without a final response",
                    502,
                )

            elapsed_ms = int((time.monotonic() - started) * 1000)
            usage = dict(parsed.get("usage") or {})
            provider = {
                "provider_id": "copilot",
                "provider_label": "GitHub Copilot CLI",
                "model": parsed.get("model") or options["model"],
                "is_demo": False,
                "latency_ms": elapsed_ms,
                "profile": "copilot",
            }
            self.rm.finish_step(
                run.id,
                model_step.id,
                StepStatus.COMPLETED,
                output={
                    "text": snippet(text, 4000),
                    "model": provider["model"],
                    "requested_model": options["model"],
                    "reasoning_effort": options["reasoning_effort"] or None,
                    "context_tier": options["context_tier"] or None,
                    "usage": usage,
                    "events": parsed.get("event_count", 0),
                },
                summary=f"{agent_name} answered via Copilot CLI",
            )
            if provider.get("provider_label"):
                run.model_provider = provider["provider_label"]
            return {
                "text": text,
                "usage": usage,
                "model_calls": 1,
                "tool_calls": int(parsed.get("tool_calls") or 0),
                "step_id": model_step.id,
                "provider": provider,
                "memory_recalls": 0,
                "quality_gate": None,
            }
        except BaseException as exc:
            step_now = next((s for s in run.steps if s.id == model_step.id), None) if run is not None else None
            if step_now is not None and step_now.status in (StepStatus.RUNNING, StepStatus.WAITING):
                try:
                    self.rm.finish_step(
                        run.id,
                        model_step.id,
                        StepStatus.FAILED,
                        error=getattr(exc, "message", None) or str(exc) or "Copilot CLI did not complete",
                        summary=f"Copilot CLI stopped: {agent_name}",
                    )
                except Exception:  # noqa: BLE001 - preserve the original error
                    pass
            raise
