from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, convert_to_openai_messages
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool, StructuredTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

from app.core.errors import AppError
from app.core.utils import snippet
from app.domain.models import Actor, StepStatus
from app.runtime.models import ModelResponse
from app.runtime.tool_runtime import compact_tool_result

logger = logging.getLogger("nexus.deep_agents")

# Names of tools owned by the Deep Agents framework. They are never exposed to
# a Nexus agent: every tool call must go through ToolRuntime's allowlist,
# permission, approval, validation and audit pipeline. The harness profile
# strips them after all middleware has contributed its tools.
FRAMEWORK_TOOLS = frozenset(
    {
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "delete",
        "glob",
        "grep",
        "execute",
        "task",
        "write_todos",
        "compact_conversation",
    }
)
_PROVIDER_KEY = "nexus_deep_agent"
_INSTALL_HINT = "Install the optional Deep Agents dependencies with: uv pip install -e '.[deepagents]'"


def deep_agents_available() -> bool:
    """Return whether the optional Deep Agents runtime can be imported."""
    import importlib.util

    return importlib.util.find_spec("deepagents") is not None


def _text_content(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts)
    if content is None:
        return ""
    return str(content)


def _usage_from_message(message: Any) -> dict[str, int]:
    usage_metadata = getattr(message, "usage_metadata", None) or {}
    if usage_metadata:
        return {
            "prompt_tokens": int(usage_metadata.get("input_tokens") or 0),
            "completion_tokens": int(usage_metadata.get("output_tokens") or 0),
            "total_tokens": int(usage_metadata.get("total_tokens") or 0),
        }
    response_metadata = getattr(message, "response_metadata", None) or {}
    token_usage = response_metadata.get("token_usage") or response_metadata.get("usage") or {}
    return {
        "prompt_tokens": int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0),
        "completion_tokens": int(token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0),
        "total_tokens": int(token_usage.get("total_tokens") or 0),
    }


def _normalise_usage(usage: dict[str, int]) -> dict[str, int]:
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    total = int(usage.get("total_tokens") or prompt + completion)
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": total}


def _tool_call_from_response(item: dict[str, Any], index: int) -> dict[str, Any]:
    arguments = item.get("arguments", item.get("args", {}))
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}
    return {
        "name": str(item.get("name") or ""),
        "args": arguments,
        "id": str(item.get("id") or f"call_{index}"),
        "type": "tool_call",
    }


def _aimessage_from_model_response(response: ModelResponse) -> AIMessage:
    tool_calls = [_tool_call_from_response(tc, index) for index, tc in enumerate(response.tool_calls or [])]
    usage = _normalise_usage(response.usage or {})
    return AIMessage(
        content=response.content or "",
        tool_calls=tool_calls,
        usage_metadata={
            "input_tokens": usage["prompt_tokens"],
            "output_tokens": usage["completion_tokens"],
            "total_tokens": usage["total_tokens"],
        },
        response_metadata={
            "provider_id": response.provider_id,
            "provider_label": response.provider_label,
            "model": response.model,
            "is_demo": response.is_demo,
            "latency_ms": response.latency_ms,
            "finish_reason": "tool_calls" if tool_calls else "stop",
        },
    )


class NexusDeepAgentChatModel(BaseChatModel):
    """LangChain chat-model boundary for the Deep Agents harness.

    Studio profiles are executed offline by the deterministic Studio demo
    provider. OpenAI-compatible profiles delegate to a real `ChatOpenAI`
    instance. Every model call goes through the platform budget/step accounting
    hook, so the Deep Agents loop has the same observability and limits as the
    native loop.
    """

    model_config = {"arbitrary_types_allowed": True, "extra": "ignore"}

    router: Any
    provider_id: str
    provider_cfg: dict[str, Any]
    profile_cfg: dict[str, Any]
    model_name: str
    demo_context: dict[str, Any] = Field(default_factory=dict)
    hooks: Any = None
    studio_tools: list[dict[str, Any]] = Field(default_factory=list)
    offered_tool_names: list[str] = Field(default_factory=list)
    delegate: Any = None

    @property
    def _llm_type(self) -> str:
        return "nexus-deepagent-chat"

    def _get_ls_params(self, **kwargs: Any) -> dict[str, Any]:
        return {"ls_provider": _PROVIDER_KEY, "ls_model_name": self.model_name, "ls_model_type": "chat"}

    def bind_tools(
        self,
        tools: Sequence[BaseTool | dict[str, Any]] | None,
        *,
        tool_choice: Any = None,
        **kwargs: Any,
    ) -> Any:
        bound_tools = list(tools or [])
        if self.delegate is not None:
            delegate = self.delegate.bind_tools(bound_tools, tool_choice=tool_choice, **kwargs)
            return self.model_copy(
                update={"delegate": delegate, "offered_tool_names": [getattr(t, "name", "") for t in bound_tools]}
            )
        schemas: list[dict[str, Any]] = []
        names: list[str] = []
        for tool in bound_tools:
            schema = convert_to_openai_tool(tool)
            schemas.append(schema)
            names.append(str(schema.get("function", {}).get("name") or getattr(tool, "name", "")))
        return self.model_copy(update={"studio_tools": schemas, "offered_tool_names": names})

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        raise RuntimeError("Deep Agents chat model only supports async execution")

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.hooks is None:
            raise RuntimeError("Deep Agents model was invoked without a platform hook")

        async def _call() -> AIMessage:
            if self.delegate is not None:
                return await self.delegate.ainvoke(messages)
            openai_messages = convert_to_openai_messages(messages)
            response: ModelResponse = self.router.demo.complete(
                provider_cfg=self.provider_cfg,
                profile_cfg=self.profile_cfg,
                messages=openai_messages,
                tools=self.studio_tools or None,
                demo_context=self.demo_context,
            )
            return _aimessage_from_model_response(response)

        message = await self.hooks.call_model(self, messages, _call)
        return ChatResult(generations=[ChatGeneration(message=message)])


@dataclass
class _RunHooks:
    executor: Any
    run: Any
    agent: dict[str, Any]
    agent_name: str
    agent_step: Any
    actor: Actor
    profile: str
    phase: str
    node_id: str
    round_index: int | None
    task_id: str | None
    max_steps: int
    max_tool_calls: int
    max_model_calls: int | None
    deadline: float
    timeout: float
    provider_id: str
    provider_label: str
    provider_is_demo: bool
    configured_model: str
    calls_made: int = 0
    tool_calls_made: int = 0
    usage: dict[str, int] = None  # type: ignore[assignment]
    provider: dict[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self.provider = {}

    async def call_model(
        self,
        model: NexusDeepAgentChatModel,
        messages: list[BaseMessage],
        call: Callable[[], Awaitable[AIMessage]],
    ) -> AIMessage:
        executor = self.executor
        if self.calls_made >= self.max_steps:
            raise AppError(
                "agent_max_steps_reached",
                f"Agent '{self.agent_name}' reached its model-call limit ({self.max_steps}) without a final response",
                422,
            )
        await executor.rm.gate(self.run.id)
        await executor.rm.pace(self.run.id)
        if time.monotonic() >= self.deadline:
            raise AppError("agent_timeout", f"Agent '{self.agent_name}' exceeded its {int(self.timeout)}s time limit", 408)
        executor._consume_model_budget(self.run, self.agent_name, absolute_limit=self.max_model_calls)
        self.calls_made += 1
        loop_index = self.calls_made - 1
        started = time.monotonic()
        model_step = await executor.rm.start_step(
            self.run.id,
            name=f"Thinking · {self.agent_name}" if loop_index == 0 else f"Refining · {self.agent_name}",
            step_type="model",
            node_id=self.node_id,
            parent_step_id=self.agent_step.id,
            actor=self.actor,
            input={
                "phase": self.phase,
                "messages": len(messages),
                "tools_offered": list(getattr(model, "offered_tool_names", []) or []),
                "model_profile": self.profile,
                "harness": "deep_agents",
            },
            round_index=self.round_index,
            task_id=self.task_id,
            model_profile=self.profile,
        )
        try:
            message = await call()
        except AppError as exc:
            executor.rm.finish_step(
                self.run.id,
                model_step.id,
                StepStatus.FAILED,
                error=exc.message,
                summary=f"Model call failed: {self.agent_name}",
            )
            raise
        except Exception as exc:  # noqa: BLE001 - convert provider errors into an actionable run failure
            executor.rm.finish_step(
                self.run.id,
                model_step.id,
                StepStatus.FAILED,
                error=str(exc) or exc.__class__.__name__,
                summary=f"Model call failed: {self.agent_name}",
            )
            raise
        usage = _usage_from_message(message)
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            self.usage[key] += int(usage.get(key, 0))
        response_metadata = getattr(message, "response_metadata", None) or {}
        provider = {
            "provider_id": response_metadata.get("provider_id") or self.provider_id,
            "provider_label": response_metadata.get("provider_label") or self.provider_label,
            "model": response_metadata.get("model")
            or response_metadata.get("model_name")
            or self.configured_model,
            "is_demo": response_metadata.get("is_demo", self.provider_is_demo),
            "latency_ms": response_metadata.get("latency_ms")
            or int((time.monotonic() - started) * 1000),
            "profile": self.profile,
        }
        self.provider = provider
        budget = dict(self.run.budget_usage or {})
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            budget[key] = int(budget.get(key, 0)) + int(usage.get(key, 0))
        budget["last_provider"] = provider["provider_label"]
        budget["last_model"] = provider["model"]
        budget["last_profile"] = self.profile
        budget["is_demo"] = provider["is_demo"]
        self.run.budget_usage = budget
        executor._accumulate_cost(self.run, self.profile, usage)
        tool_calls = getattr(message, "tool_calls", None) or []
        executor.rm.finish_step(
            self.run.id,
            model_step.id,
            StepStatus.COMPLETED,
            output={
                "content": snippet(_text_content(message), 2500),
                "tool_calls": [
                    {
                        "name": tc.get("name"),
                        "arguments": snippet(json.dumps(tc.get("args", {}), ensure_ascii=False), 800),
                    }
                    for tc in tool_calls
                ],
                "provider": provider["provider_label"],
                "is_demo": provider["is_demo"],
                "usage": usage,
                "harness": "deep_agents",
            },
            summary=(
                f"{self.agent_name} requested {len(tool_calls)} tool call(s)"
                if tool_calls
                else f"{self.agent_name} drafted a response"
            ),
        )
        return message


class DeepAgentsHarness:
    """Executes one Nexus agent through the real `deepagents` runtime."""

    def __init__(self, executor: Any):
        self.executor = executor

    async def run(
        self,
        *,
        run: Any,
        agent: dict[str, Any],
        agent_step: Any,
        actor: Actor,
        system_prompt: str,
        user_prompt: str,
        demo_base: dict[str, Any],
        profile: str,
        phase: str,
        node_id: str,
        round_index: int | None,
        task_id: str | None,
        timeout: float,
        max_steps: int,
        max_tool_calls: int,
        tool_defs: list[dict[str, Any]],
        max_model_calls: int | None,
        skill_tools: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        try:
            from deepagents import (
                GeneralPurposeSubagentProfile,
                HarnessProfile,
                create_deep_agent,
                register_harness_profile,
            )
        except ImportError as exc:  # pragma: no cover - exercised by the missing-dependency test
            raise AppError("deep_agents_unavailable", f"Deep Agents harness is not installed. {_INSTALL_HINT}", 503) from exc

        executor = self.executor
        provider_id, provider_cfg, profile_cfg = executor.config.provider_for(profile)
        provider_type = provider_cfg.get("type")
        if provider_type not in ("studio_demo", "openai_compatible"):
            raise AppError("model_unavailable", f"Unsupported provider type for profile {profile}", 503)

        hooks = _RunHooks(
            executor=executor,
            run=run,
            agent=agent,
            agent_name=agent.get("name") or "Agent",
            agent_step=agent_step,
            actor=actor,
            profile=profile,
            phase=phase,
            node_id=node_id,
            round_index=round_index,
            task_id=task_id,
            max_steps=max_steps,
            max_tool_calls=max_tool_calls,
            max_model_calls=max_model_calls,
            deadline=time.monotonic() + timeout,
            timeout=timeout,
            provider_id=provider_id,
            provider_label=provider_cfg.get("label", provider_id),
            provider_is_demo=provider_type == "studio_demo",
            configured_model=str(profile_cfg.get("model") or ""),
        )
        model = self._build_model(
            hooks=hooks,
            provider_id=provider_id,
            provider_cfg=provider_cfg,
            profile_cfg=profile_cfg,
            profile=profile,
            demo_context={**demo_base, "harness": "deep_agents"},
        )

        harness_profile = HarnessProfile(
            excluded_tools=FRAMEWORK_TOOLS,
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
        )
        register_harness_profile(f"{_PROVIDER_KEY}:{profile}", harness_profile)
        tools = self._build_tools(hooks, tool_defs, agent, skill_tools or {})
        graph = create_deep_agent(model=model, tools=tools, system_prompt=system_prompt)

        async def _invoke(input_state: dict[str, Any]) -> dict[str, Any]:
            remaining = hooks.deadline - time.monotonic()
            if remaining <= 0:
                raise AppError("agent_timeout", f"Agent '{hooks.agent_name}' exceeded its {int(timeout)}s time limit", 408)
            try:
                return await asyncio.wait_for(graph.ainvoke(input_state), timeout=remaining)
            except TimeoutError as exc:
                raise AppError(
                    "agent_timeout",
                    f"Agent '{hooks.agent_name}' exceeded its {int(timeout)}s time limit",
                    408,
                ) from exc

        result = await _invoke({"messages": [HumanMessage(content=user_prompt)]})
        final_text = self._last_ai_text(result)
        output_schema = agent.get("output_schema")
        if output_schema:
            ok, error = executor._validate_output(output_schema, final_text)
            if not ok:
                result = await _invoke(
                    {
                        "messages": [
                            *list(result.get("messages") or []),
                            HumanMessage(
                                content=(
                                    "Your answer did not satisfy the required output schema. Error: "
                                    + error
                                    + "\nReturn only a corrected final answer."
                                )
                            ),
                        ]
                    }
                )
                final_text = self._last_ai_text(result)
                ok, error = executor._validate_output(output_schema, final_text)
                if not ok:
                    raise AppError(
                        "agent_output_invalid",
                        f"Agent '{hooks.agent_name}' did not return JSON that satisfies its output schema: {error}",
                        422,
                    )

        if not final_text.strip():
            raise AppError("agent_empty_response", f"Agent '{hooks.agent_name}' returned an empty response", 502)

        executor.rm.finish_step(
            run.id,
            agent_step.id,
            StepStatus.COMPLETED,
            output={
                "text": snippet(final_text, 4000),
                "model_calls": hooks.calls_made,
                "tool_calls": hooks.tool_calls_made,
                "provider": hooks.provider,
                "usage": hooks.usage,
                "harness": "deep_agents",
            },
            summary=f"{hooks.agent_name} completed via Deep Agents",
        )
        run.model_provider = hooks.provider.get("provider_label") or run.model_provider
        return {
            "text": final_text,
            "usage": hooks.usage,
            "model_calls": hooks.calls_made,
            "tool_calls": hooks.tool_calls_made,
            "step_id": agent_step.id,
            "provider": hooks.provider,
        }

    def _build_model(
        self,
        *,
        hooks: _RunHooks,
        provider_id: str,
        provider_cfg: dict[str, Any],
        profile_cfg: dict[str, Any],
        profile: str,
        demo_context: dict[str, Any],
    ) -> NexusDeepAgentChatModel:
        if provider_cfg.get("type") == "studio_demo":
            return NexusDeepAgentChatModel(
                router=self.executor.router,
                provider_id=provider_id,
                provider_cfg=provider_cfg,
                profile_cfg=profile_cfg,
                model_name=profile,
                demo_context=demo_context,
                hooks=hooks,
            )

        import os

        env_name = provider_cfg.get("api_key_env") or "LLM_API_KEY"
        api_key = os.environ.get(env_name, "")
        if not api_key:
            raise AppError(
                "model_unavailable",
                f"Model provider is not configured: environment variable {env_name} is missing.",
                503,
                {"provider": "openai_compatible", "api_key_env": env_name},
            )
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise AppError(
                "deep_agents_unavailable",
                f"OpenAI-compatible Deep Agents models require langchain-openai. {_INSTALL_HINT}",
                503,
            ) from exc
        params = profile_cfg.get("parameters") or {}
        model_name = os.environ.get("LLM_MODEL") or profile_cfg.get("model") or "gpt-4.1-mini"
        kwargs: dict[str, Any] = {
            "model": model_name,
            "api_key": api_key,
            "base_url": str(provider_cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/"),
            "timeout": float(provider_cfg.get("timeout_seconds", 120)),
            "max_retries": int(provider_cfg.get("max_retries", 2)),
        }
        if "temperature" in params:
            kwargs["temperature"] = params["temperature"]
        if "max_tokens" in params:
            kwargs["max_tokens"] = params["max_tokens"]
        delegate = ChatOpenAI(**kwargs)
        return NexusDeepAgentChatModel(
            router=self.executor.router,
            provider_id=provider_id,
            provider_cfg=provider_cfg,
            profile_cfg=profile_cfg,
            model_name=profile,
            demo_context=demo_context,
            hooks=hooks,
            delegate=delegate,
        )

    def _build_tools(
        self,
        hooks: _RunHooks,
        tool_defs: list[dict[str, Any]],
        agent: dict[str, Any],
        skill_tools: dict[str, dict[str, Any]] | None = None,
    ) -> list[BaseTool]:
        tools: list[BaseTool] = []
        skill_tools = skill_tools or {}
        for definition in tool_defs:
            function = definition.get("function") or {}
            slug = str(function.get("name") or "")
            if not slug or slug in FRAMEWORK_TOOLS:
                continue
            description = str(function.get("description") or slug)
            schema = function.get("parameters") or {"type": "object"}

            def _make_coroutine(tool_slug: str, skill: dict[str, Any] | None = None) -> Callable[..., Awaitable[str]]:
                async def _call(**arguments: Any) -> str:
                    if hooks.tool_calls_made >= hooks.max_tool_calls:
                        return compact_tool_result(
                            {
                                "ok": False,
                                "code": "tool_budget_exhausted",
                                "error": (
                                    f"Tool-call budget for {hooks.agent_name} is exhausted. "
                                    "Answer with the information you already have."
                                ),
                            }
                        )
                    hooks.tool_calls_made += 1
                    if skill is not None:
                        result = await self.executor.platform.skill_runtime.run_for_agent(
                            hooks.run.id,
                            skill,
                            arguments,
                            parent_step_id=hooks.agent_step.id,
                            node_id=hooks.node_id,
                            round_index=hooks.round_index,
                            task_id=hooks.task_id,
                        )
                    else:
                        result = await self.executor.tools.execute(
                            hooks.run.id,
                            tool_slug,
                            arguments,
                            agent=agent,
                            parent_step_id=hooks.agent_step.id,
                            node_id=hooks.node_id,
                            round_index=hooks.round_index,
                            task_id=hooks.task_id,
                        )
                    return compact_tool_result(result)

                return _call

            tools.append(
                StructuredTool.from_function(
                    coroutine=_make_coroutine(slug, skill_tools.get(slug)),
                    name=slug,
                    description=description,
                    args_schema=schema,
                    infer_schema=False,
                    handle_validation_error=True,
                )
            )
        return tools

    @staticmethod
    def _last_ai_text(result: dict[str, Any]) -> str:
        messages = list(result.get("messages") or [])
        for message in reversed(messages):
            if not isinstance(message, AIMessage):
                continue
            if getattr(message, "tool_calls", None):
                continue
            text = _text_content(message).strip()
            if text:
                return text
        return ""
