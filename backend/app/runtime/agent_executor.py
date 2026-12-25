from __future__ import annotations

import json
import logging
import time
from typing import Any

import jsonschema

from app.core.errors import AppError
from app.core.utils import snippet
from app.domain.models import Actor, Run, StepStatus
from app.runtime.models import ModelResponse
from app.runtime.skill_runtime import skill_tool_name
from app.runtime.tool_runtime import compact_tool_result

logger = logging.getLogger("nexus.agent")


def _json_text(value: Any, limit: int) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return text if len(text) <= limit else text[:limit].rstrip() + "\n… [truncated]"


class AgentExecutor:
    """Runs an agent's ReAct-style loop with bounded steps, tools and budget."""

    def __init__(self, platform: Any):
        self.platform = platform
        self.rm = platform.run_manager
        self.router = platform.model_router
        self.tools = platform.tool_runtime
        self.config = platform.config

    # ── single-agent entry point ─────────────────────────────────────────

    async def execute(self, run: Run) -> None:
        snapshot = run.definition_snapshot or {}
        agent = snapshot.get("_resolved", {}).get("agents", {}).get(run.target_slug) or snapshot
        context: dict[str, Any] = {
            "goal": run.task,
            "inputs": run.input,
            "brief": run.task,
            "constraints": (run.input or {}).get("constraints") or [],
            "data": (run.input or {}).get("data"),
        }
        result = await self.run_agent(
            run.id, agent, run.task, context, phase="agent", node_id="agent", auto_tools=True
        )
        run.result = {
            "text": result["text"],
            "final_result": result["text"],
            "format": "markdown",
            "provider": result.get("provider"),
            "usage": result.get("usage"),
            "memory_recalls": result.get("memory_recalls", 0),
            "quality_gate": result.get("quality_gate"),
        }
        # The result is also a durable, downloadable artifact.
        try:
            art = await self.rm.add_artifact(
                run.id,
                name="result.md",
                content=result["text"],
                media_type="text/markdown",
                step_id=result["step_id"],
                description="Final agent result",
            )
            run.result["artifact_id"] = getattr(art, "id", None)
        except Exception:  # pragma: no cover - artifact persistence is best-effort for the result body
            logger.exception("Could not persist final result artifact for %s", run.id)

    # ── reusable agent invocation (single, workflow, hive) ───────────────

    async def run_agent(
        self,
        run_id: str,
        agent: dict[str, Any],
        task: str,
        context: dict[str, Any] | None = None,
        *,
        phase: str = "task",
        node_id: str = "",
        parent_step_id: str | None = None,
        round_index: int | None = None,
        task_id: str | None = None,
        step_name: str | None = None,
        auto_tools: bool = True,
        max_model_calls: int | None = None,
        engine_overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        context = dict(context or {})
        run = self.rm.store.require(run_id)
        agent = agent or {"name": "Agent", "role": "Specialist", "model_profile": "default_reasoning"}
        agent_name = agent.get("name") or "Agent"
        profile = agent.get("model_profile") or "default_reasoning"
        exec_policy = agent.get("execution_policy") or {}
        max_steps = max(1, int(exec_policy.get("max_steps") or 6))
        max_tool_calls = max(0, int(exec_policy.get("max_tool_calls") or 6))
        timeout = float(exec_policy.get("timeout_seconds") or exec_policy.get("timeout") or 120)
        deadline = time.monotonic() + timeout
        context_policy = agent.get("context_policy") or {}
        max_input_chars = max(1000, int(context_policy.get("max_input_chars") or 6000))
        memory_policy = agent.get("memory_policy") or {}
        memory_namespace = str(memory_policy.get("namespace") or "").strip()
        memory_recalled = 0
        if memory_namespace and memory_policy.get("enabled") is not False:
            memory_service = getattr(self.platform, "memory_service", None)
            if memory_service is not None:
                try:
                    recalled = memory_service.recall(
                        memory_namespace,
                        limit=int(memory_policy.get("recall_limit") or 5),
                        max_chars=int(memory_policy.get("max_chars") or 2000),
                        exclude_run_id=run_id,
                    )
                except Exception:  # noqa: BLE001 - memory is advisory, never break a run
                    logger.exception("Memory recall failed for namespace %s", memory_namespace)
                    recalled = []
                if recalled:
                    context["memory"] = {
                        "namespace": memory_namespace,
                        "items": [item.model_dump(mode="json") for item in recalled],
                    }
                    memory_recalled = len(recalled)
                    usage = dict(run.budget_usage or {})
                    usage["memory_recalls"] = int(usage.get("memory_recalls", 0)) + memory_recalled
                    usage["memory_chars"] = int(usage.get("memory_chars", 0)) + sum(len(item.text) for item in recalled)
                    run.budget_usage = usage

        snapshot = run.definition_snapshot or {}
        resolved = snapshot.get("_resolved", {})
        tools_map = resolved.get("tools", {})
        skills_map = resolved.get("skills", {})
        allowed_slugs = list(agent.get("tools") or [])
        tool_defs: list[dict[str, Any]] = []
        auto_slugs: list[str] = []
        policy = agent.get("tool_policy") or {}
        denied_perms = set(policy.get("denied_permissions") or [])
        approval_perms = set(policy.get("require_approval_for") or ["write", "external_side_effect"])
        for slug in allowed_slugs:
            tool = tools_map.get(slug)
            if not tool or not tool.get("enabled", True):
                continue
            tool_defs.append(
                {
                    "type": "function",
                    "function": {
                        "name": slug,
                        "description": tool.get("description") or tool.get("name") or slug,
                        "parameters": tool.get("input_schema") or {"type": "object"},
                    },
                }
            )
            perm = tool.get("permission") or "read"
            if (
                auto_tools
                and perm not in denied_perms
                and perm not in approval_perms
                and not tool.get("requires_approval")
            ):
                auto_slugs.append(slug)

        # Executable skills are exposed as synthetic tools.  Assignment on the
        # agent is the allow-list; prompt-only skills stay in the playbook.
        skill_tools: dict[str, dict[str, Any]] = {}
        existing_names = {(d.get("function") or {}).get("name") for d in tool_defs}
        for slug in agent.get("skills") or []:
            skill = skills_map.get(slug)
            if not isinstance(skill, dict) or not skill.get("enabled", True):
                continue
            execution = skill.get("execution") or {}
            if execution.get("mode") not in ("inline", "handler"):
                continue
            name = skill_tool_name(slug)
            if name in existing_names:
                continue
            description = str(skill.get("description") or skill.get("name") or slug).strip()
            skill_tools[name] = skill
            tool_defs.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": f"Run skill '{skill.get('name') or slug}': {description}",
                    "parameters": execution.get("input_schema") or {"type": "object", "properties": {}},
                },
            })
            if auto_tools:
                auto_slugs.append(name)

        actor = Actor(type="agent", id=agent.get("id") or agent.get("slug") or "", name=agent_name)
        agent_step = await self.rm.start_step(
            run_id,
            name=step_name or agent_name,
            step_type="agent",
            node_id=node_id,
            parent_step_id=parent_step_id,
            actor=actor,
            input={
                "task": snippet(task, 900),
                "phase": phase,
                "context_keys": list(context.keys()),
                "skills": list(agent.get("skills") or []),
                "tools": allowed_slugs,
            },
            round_index=round_index,
            task_id=task_id,
            model_profile=profile,
        )

        try:
            system_prompt = self._system_prompt(agent, skills_map)
            user_prompt = self._user_prompt(task, context, max_input_chars)
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
            demo_base = {
                "agent": agent,
                "task": task,
                "context": context,
                "phase": phase,
                "auto_tools": auto_slugs,
                "brief": context.get("coordination_brief") or context.get("brief") or "",
                "data": context.get("data"),
            }
            if getattr(self.platform, "agent_engine", "native") == "copilot":
                copilot = self.platform.copilot_engine
                # Validate the resolved options before consuming model budget;
                # the CLI adapter resolves the same values again at call time.
                copilot.resolve_options(agent, engine_overrides)
                self._consume_model_budget(run, agent_name, absolute_limit=max_model_calls)
                result = await copilot.run_agent(
                    run=run,
                    agent=agent,
                    agent_step=agent_step,
                    agent_name=agent_name,
                    actor=actor,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    phase=phase,
                    node_id=node_id,
                    round_index=round_index,
                    task_id=task_id,
                    timeout=timeout,
                    engine_overrides=engine_overrides,
                )
                self._record_copilot_usage(run, result)
                quality_issues = self._quality_issues(agent.get("quality_gate"), str(result.get("text") or ""))
                if quality_issues:
                    raise AppError(
                        "quality_gate_failed",
                        f"Agent '{agent_name}' response did not meet the quality gate: " + "; ".join(quality_issues),
                        422,
                    )
                self._remember_memory(run, agent, task, str(result.get("text") or ""))
                result["memory_recalls"] = memory_recalled
                if agent.get("quality_gate"):
                    result["quality_gate"] = {"status": "passed", "attempts": 1}
                self.rm.finish_step(
                    run_id,
                    agent_step.id,
                    StepStatus.COMPLETED,
                    output={
                        "text": snippet(str(result.get("text") or ""), 4000),
                        "model_calls": 1,
                        "tool_calls": result.get("tool_calls", 0),
                        "provider": result.get("provider") or {},
                        "usage": result.get("usage") or {},
                        "engine": "copilot-cli",
                    },
                    summary=f"{agent_name} completed via Copilot CLI",
                )
                run.model_provider = (
                    (result.get("provider") or {}).get("provider_label") or run.model_provider
                )
                return result
            if agent.get("harness") == "deep_agents":
                try:
                    from app.runtime.deep_agents_harness import DeepAgentsHarness
                except ImportError as exc:
                    raise AppError(
                        "deep_agents_unavailable",
                        "Deep Agents harness requires the optional deepagents package. "
                        "Install it with: uv pip install -e '.[deepagents]'",
                        503,
                    ) from exc
                result = await DeepAgentsHarness(self).run(
                    run=run,
                    agent=agent,
                    agent_step=agent_step,
                    actor=actor,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    demo_base=demo_base,
                    profile=profile,
                    phase=phase,
                    node_id=node_id,
                    round_index=round_index,
                    task_id=task_id,
                    timeout=timeout,
                    max_steps=max_steps,
                    max_tool_calls=max_tool_calls,
                    tool_defs=tool_defs,
                    skill_tools=skill_tools,
                    max_model_calls=max_model_calls,
                )
                quality_issues = self._quality_issues(agent.get("quality_gate"), str(result.get("text") or ""))
                if quality_issues:
                    raise AppError(
                        "quality_gate_failed",
                        f"Agent '{agent_name}' response did not meet the quality gate: " + "; ".join(quality_issues),
                        422,
                    )
                self._remember_memory(run, agent, task, str(result.get("text") or ""))
                result["memory_recalls"] = memory_recalled
                if agent.get("quality_gate"):
                    result["quality_gate"] = {"status": "passed", "attempts": 1}
                return result
            total_calls = 0
            tool_calls_made = 0
            final_text = ""
            usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            output_schema = agent.get("output_schema")
            schema_retry_used = False
            quality_attempts = 0
            quality_payload: dict[str, Any] | None = None
            last_provider: dict[str, Any] = {}

            for loop_index in range(max_steps):
                await self.rm.gate(run_id)
                await self.rm.pace(run_id)
                if time.monotonic() >= deadline:
                    raise AppError("agent_timeout", f"Agent '{agent_name}' exceeded its {int(timeout)}s time limit", 408)
                total_calls += 1
                self._consume_model_budget(run, agent_name, absolute_limit=max_model_calls)

                can_use_tools = tool_calls_made < max_tool_calls
                offered_tools = tool_defs if can_use_tools else None
                model_step = await self.rm.start_step(
                    run_id,
                    name=f"Thinking · {agent_name}" if loop_index == 0 else f"Refining · {agent_name}",
                    step_type="model",
                    node_id=node_id,
                    parent_step_id=agent_step.id,
                    actor=actor,
                    input={
                        "phase": phase,
                        "messages": len(messages),
                        "tools_offered": [t["function"]["name"] for t in (offered_tools or [])],
                        "model_profile": profile,
                    },
                    round_index=round_index,
                    task_id=task_id,
                    model_profile=profile,
                )
                remaining = deadline - time.monotonic()
                try:
                    response: ModelResponse = await self._call_model(
                        profile, messages, offered_tools, demo_base,
                        timeout=max(1.0, remaining),
                        run=run,
                        agent_name=agent_name,
                        fallback_profiles=list(agent.get("fallback_profiles") or []),
                        deadline=deadline,
                    )
                except AppError as exc:
                    self.rm.finish_step(run_id, model_step.id, StepStatus.FAILED, error=exc.message, summary=f"Model call failed: {agent_name}")
                    raise
                except TimeoutError as exc:
                    self.rm.finish_step(run_id, model_step.id, StepStatus.FAILED, error="Model call timed out", summary=f"Model call timed out: {agent_name}")
                    raise AppError("agent_timeout", f"Agent '{agent_name}' timed out waiting for the model", 408) from exc

                usage["prompt_tokens"] += int(response.usage.get("prompt_tokens", 0))
                usage["completion_tokens"] += int(response.usage.get("completion_tokens", 0))
                usage["total_tokens"] += int(response.usage.get("total_tokens", 0))
                last_provider = {
                    "provider_id": response.provider_id,
                    "provider_label": response.provider_label,
                    "model": response.model,
                    "is_demo": response.is_demo,
                    "latency_ms": response.latency_ms,
                    "profile": response.profile or profile,
                }
                self._record_usage(run, response, last_provider)

                assistant_content = response.content or ""
                # Validate structured output before accepting the final answer.
                if output_schema and not response.tool_calls and not schema_retry_used:
                    ok, err = self._validate_output(output_schema, assistant_content)
                    if not ok:
                        schema_retry_used = True
                        self.rm.finish_step(
                            run_id, model_step.id, StepStatus.COMPLETED,
                            output={"content": snippet(assistant_content, 1200), "schema_valid": False},
                            summary=f"Output schema mismatch — asking {agent_name} to repair",
                        )
                        messages.append({"role": "assistant", "content": assistant_content})
                        messages.append({
                            "role": "user",
                            "content": "Your answer did not satisfy the required output schema. Error: "
                                       + err + "\nReturn only a corrected final answer.",
                        })
                        continue

                self.rm.finish_step(
                    run_id,
                    model_step.id,
                    StepStatus.COMPLETED,
                    output={
                        "content": snippet(assistant_content, 2500),
                        "tool_calls": [
                            {"name": tc.get("name"), "arguments": snippet(json.dumps(tc.get("arguments", {}), ensure_ascii=False), 800)}
                            for tc in (response.tool_calls or [])
                        ],
                        "provider": response.provider_label,
                        "is_demo": response.is_demo,
                        "usage": response.usage,
                    },
                    summary=(
                        f"{agent_name} requested {len(response.tool_calls)} tool call(s)"
                        if response.tool_calls
                        else f"{agent_name} drafted a response"
                    ),
                )

                if response.tool_calls:
                    assistant_msg: dict[str, Any] = {
                        "role": "assistant",
                        "content": assistant_content,
                        "tool_calls": [
                            {
                                "id": tc.get("id") or f"call_{loop_index}_{i}",
                                "type": "function",
                                "function": {
                                    "name": tc.get("name", ""),
                                    "arguments": json.dumps(tc.get("arguments", {}), ensure_ascii=False),
                                },
                            }
                            for i, tc in enumerate(response.tool_calls)
                        ],
                    }
                    messages.append(assistant_msg)
                    for i, tc in enumerate(response.tool_calls):
                        call_id = tc.get("id") or assistant_msg["tool_calls"][i]["id"]
                        tool_name = str(tc.get("name") or "")
                        arguments = tc.get("arguments")
                        if isinstance(arguments, str):
                            try:
                                arguments = json.loads(arguments)
                            except ValueError:
                                arguments = None
                        if tool_calls_made >= max_tool_calls:
                            result = {
                                "ok": False, "code": "tool_budget_exhausted",
                                "error": f"Tool-call budget for {agent_name} is exhausted. Answer with the information you already have.",
                            }
                        elif arguments is None or not isinstance(arguments, dict):
                            result = {"ok": False, "code": "tool_input_invalid",
                                      "error": "The tool arguments were not a valid JSON object."}
                        else:
                            tool_calls_made += 1
                            if tool_name in skill_tools:
                                result = await self.platform.skill_runtime.run_for_agent(
                                    run_id,
                                    skill_tools[tool_name],
                                    arguments,
                                    parent_step_id=agent_step.id,
                                    node_id=node_id,
                                    round_index=round_index,
                                    task_id=task_id,
                                )
                            else:
                                result = await self.tools.execute(
                                    run_id,
                                    tool_name,
                                    arguments,
                                    agent=agent,
                                    parent_step_id=agent_step.id,
                                    node_id=node_id,
                                    round_index=round_index,
                                    task_id=task_id,
                                )
                        messages.append({
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": tool_name,
                            "content": compact_tool_result(result),
                        })
                    continue

                quality_attempts += 1
                quality_issues = self._quality_issues(agent.get("quality_gate"), assistant_content)
                if quality_issues:
                    gate = agent.get("quality_gate") or {}
                    max_attempts = max(1, int(gate.get("max_attempts") or 2))
                    if quality_attempts < max_attempts:
                        messages.append({"role": "assistant", "content": assistant_content})
                        hint = str(gate.get("revision_hint") or "").strip()
                        feedback = (
                            "Your previous answer did not meet the quality gate. "
                            "Return a revised final answer that fixes every item below."
                            + (f"\nGuidance: {hint}" if hint else "")
                            + "\n" + "\n".join(f"- {issue}" for issue in quality_issues)
                        )
                        messages.append({"role": "user", "content": feedback})
                        continue
                    raise AppError(
                        "quality_gate_failed",
                        f"Agent '{agent_name}' response did not meet the quality gate: " + "; ".join(quality_issues),
                        422,
                    )
                if agent.get("quality_gate"):
                    quality_payload = {
                        "status": "passed",
                        "attempts": max(1, quality_attempts),
                        "checks": len(self._quality_terms(agent.get("quality_gate"))),
                    }

                final_text = assistant_content
                break
            else:
                raise AppError(
                    "agent_max_steps_reached",
                    f"Agent '{agent_name}' reached its model-call limit ({max_steps}) without a final response",
                    422,
                )

            if not final_text.strip():
                raise AppError("agent_empty_response", f"Agent '{agent_name}' returned an empty response", 502)

            self.rm.finish_step(
                run_id,
                agent_step.id,
                StepStatus.COMPLETED,
                output={
                    "text": snippet(final_text, 4000),
                    "model_calls": total_calls,
                    "tool_calls": tool_calls_made,
                    "provider": last_provider,
                    "usage": usage,
                },
                summary=f"{agent_name} completed",
            )
            run.model_provider = last_provider.get("provider_label") or run.model_provider
            self._remember_memory(run, agent, task, final_text)
            return {
                "text": final_text,
                "usage": usage,
                "model_calls": total_calls,
                "tool_calls": tool_calls_made,
                "step_id": agent_step.id,
                "provider": last_provider,
                "memory_recalls": memory_recalled,
                "quality_gate": quality_payload,
            }
        except BaseException as exc:
            run_now = self.rm.store.get(run_id)
            step_now = next((s for s in run_now.steps if s.id == agent_step.id), None) if run_now else None
            if step_now is not None and step_now.status in (StepStatus.RUNNING, StepStatus.WAITING):
                try:
                    self.rm.finish_step(
                        run_id, agent_step.id, StepStatus.FAILED,
                        error=getattr(exc, "message", None) or str(exc) or "Agent did not complete",
                        summary=f"{agent_name} stopped",
                    )
                except Exception:
                    pass
            raise

    async def _call_model(
        self,
        profile: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        demo_base: dict[str, Any],
        *,
        timeout: float,
        run: Run | None = None,
        agent_name: str = "Agent",
        fallback_profiles: list[str] | None = None,
        deadline: float | None = None,
    ) -> ModelResponse:
        import asyncio

        candidates: list[str] = []
        for candidate in [profile, *(fallback_profiles or [])]:
            if candidate and candidate not in candidates:
                candidates.append(candidate)
        last_exc: BaseException | None = None
        for index, candidate in enumerate(candidates):
            if index > 0 and run is not None:
                # Each fallback is a fresh provider call and consumes budget.
                self._consume_model_budget(run, agent_name)
            wait_for = max(0.05, (deadline - time.monotonic())) if deadline is not None else timeout
            try:
                response = await asyncio.wait_for(
                    self.router.complete(
                        profile=candidate, messages=messages, tools=tools, demo_context=demo_base
                    ),
                    timeout=wait_for,
                )
            except (AppError, TimeoutError) as exc:
                last_exc = exc
                if index >= len(candidates) - 1:
                    raise
                if run is not None:
                    self._record_fallback(run, candidate, candidates[index + 1], str(getattr(exc, "message", "") or exc))
                continue
            response.profile = candidate
            if run is not None:
                self._accumulate_cost(run, candidate, response.usage)
            return response
        if last_exc is not None:
            raise last_exc
        raise AppError("model_unavailable", "No model profiles are available for this agent", 503)

    def _record_fallback(self, run: Run, primary: str, fallback: str, reason: str) -> None:
        usage = dict(run.budget_usage or {})
        entries = list(usage.get("fallbacks") or [])
        entries.append({"from": primary, "to": fallback, "reason": reason[:300]})
        usage["fallbacks"] = entries[-20:]
        run.budget_usage = usage
        try:
            self.rm._emit(
                run.id,
                "model.fallback",
                summary=f"Model fallback: {primary} → {fallback}",
                payload={"from": primary, "to": fallback, "reason": reason[:300]},
            )
        except Exception:  # noqa: BLE001 - fallback telemetry must not break the run
            logger.exception("Could not emit model fallback event for %s", run.id)

    def _accumulate_cost(self, run: Run, profile: str, usage: dict[str, Any]) -> None:
        profiles = self.config.model_profiles()
        pricing = (profiles.get(profile) or {}).get("pricing") or {}
        try:
            prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
            completion_tokens = int(usage.get("completion_tokens", 0) or 0)
            cost = (
                prompt_tokens / 1000 * float(pricing.get("input_per_1k_usd", 0) or 0)
                + completion_tokens / 1000 * float(pricing.get("output_per_1k_usd", 0) or 0)
            )
        except (TypeError, ValueError):
            cost = 0.0
        budget = dict(run.budget_usage or {})
        budget["estimated_cost_usd"] = round(float(budget.get("estimated_cost_usd", 0) or 0) + cost, 8)
        budget["last_profile"] = profile
        run.budget_usage = budget

    @staticmethod
    def _quality_terms(gate: Any) -> list[str]:
        if not isinstance(gate, dict) or gate.get("enabled", True) is False:
            return []
        terms: list[str] = []
        for key in ("required_terms", "required_keywords"):
            raw = gate.get(key) or []
            if isinstance(raw, str):
                raw = [raw]
            for value in raw:
                term = str(value).strip()
                if term and term not in terms:
                    terms.append(term)
        return terms

    @classmethod
    def _quality_issues(cls, gate: Any, text: str) -> list[str]:
        if not isinstance(gate, dict) or not gate or gate.get("enabled", True) is False:
            return []
        content = (text or "").strip()
        issues: list[str] = []
        lowered = content.lower()
        for term in cls._quality_terms(gate):
            if term.lower() not in lowered:
                issues.append(f"missing required term '{term}'")
        any_terms = gate.get("required_any") or []
        if isinstance(any_terms, str):
            any_terms = [any_terms]
        alternatives = [str(term).strip() for term in any_terms if str(term).strip()]
        if alternatives and not any(term.lower() in lowered for term in alternatives):
            issues.append("missing at least one of: " + ", ".join(f"'{term}'" for term in alternatives))
        forbidden = gate.get("must_not_contain") or []
        if isinstance(forbidden, str):
            forbidden = [forbidden]
        for term in forbidden:
            phrase = str(term).strip()
            if phrase and phrase.lower() in lowered:
                issues.append(f"contains forbidden phrase '{phrase}'")
        min_chars = int(gate.get("min_chars") or 0)
        if min_chars and len(content) < min_chars:
            issues.append(f"response too short ({len(content)} < {min_chars} chars)")
        min_words = int(gate.get("min_words") or 0)
        words = len(content.split())
        if min_words and words < min_words:
            issues.append(f"response too short ({words} < {min_words} words)")
        return issues

    def _remember_memory(
        self, run: Run, agent: dict[str, Any], task: str, text: str
    ) -> None:
        policy = agent.get("memory_policy") or {}
        namespace = str(policy.get("namespace") or "").strip()
        if not namespace or policy.get("enabled") is False or not str(text or "").strip():
            return
        service = getattr(self.platform, "memory_service", None)
        if service is None:
            return
        try:
            service.remember(
                namespace,
                str(text),
                run_id=run.id,
                agent_id=str(agent.get("id") or agent.get("slug") or ""),
                agent_name=str(agent.get("name") or ""),
                task=task,
                retention=int(policy.get("retention") or 20),
                max_chars=int(policy.get("max_chars") or 4000),
            )
        except Exception:  # noqa: BLE001 - memory persistence is best-effort
            logger.exception("Could not remember output for namespace %s", namespace)

    def _consume_model_budget(self, run: Run, agent_name: str, *, absolute_limit: int | None = None) -> None:
        usage = run.budget_usage or {}
        used = int(usage.get("model_calls", 0))
        limit = int(self.config.get("runtime.max_model_calls_per_run", 100))
        if absolute_limit is not None:
            limit = min(limit, max(0, int(absolute_limit)))
        if used >= limit:
            raise AppError(
                "model_budget_exceeded",
                f"Run reached its model-call budget ({limit}) before {agent_name} could finish",
                422,
            )
        usage["model_calls"] = used + 1
        run.budget_usage = usage

    @staticmethod
    def _record_usage(run: Run, response: ModelResponse, provider: dict[str, Any]) -> None:
        usage = run.budget_usage or {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            usage[key] = int(usage.get(key, 0)) + int(response.usage.get(key, 0))
        usage["last_provider"] = provider.get("provider_label")
        usage["last_model"] = provider.get("model")
        usage["last_profile"] = provider.get("profile")
        usage["is_demo"] = provider.get("is_demo")
        run.budget_usage = usage

    @staticmethod
    def _record_copilot_usage(run: Run, result: dict[str, Any]) -> None:
        """Fold Copilot CLI usage (tokens + premium requests) into the run budget."""
        usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        budget = dict(run.budget_usage or {})
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            budget[key] = int(budget.get(key, 0)) + int(usage.get(key, 0) or 0)
        provider = result.get("provider") or {}
        budget["last_provider"] = provider.get("provider_label") or "GitHub Copilot CLI"
        budget["last_model"] = provider.get("model")
        budget["last_profile"] = "copilot"
        budget["is_demo"] = False
        premium = int(usage.get("premium_requests", 0) or 0)
        if premium:
            budget["copilot_premium_requests"] = int(budget.get("copilot_premium_requests", 0) or 0) + premium
        run.budget_usage = budget

    @staticmethod
    def _validate_output(schema: Any, text: str) -> tuple[bool, str]:
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            return False, f"not valid JSON ({exc.msg})"
        try:
            jsonschema.validate(instance=parsed, schema=schema)
        except jsonschema.ValidationError as exc:
            return False, exc.message
        except jsonschema.SchemaError:
            return True, ""
        return True, ""

    # ── prompt construction ──────────────────────────────────────────────

    def _system_prompt(self, agent: dict[str, Any], skills_map: dict[str, Any]) -> str:
        name = agent.get("name") or "Agent"
        role = agent.get("role") or "Specialist"
        persona = agent.get("persona") or {}
        style = persona.get("style") or "clear, concise and evidence-aware"
        principles = persona.get("principles") or []
        base = agent.get("system_prompt") or f"You are {name}, {role}."
        parts = [base.strip()]
        parts.append(f"# Identity\nName: {name}\nRole: {role}")
        parts.append(f"Working style: {style}")
        if principles:
            parts.append("Principles:\n" + "\n".join(f"- {p}" for p in principles[:10]))
        if agent.get("description"):
            parts.append(f"Purpose: {agent['description']}")

        skills_text: list[str] = []
        for slug in agent.get("skills") or []:
            skill = skills_map.get(slug)
            if not skill:
                continue
            instruction = str(skill.get("instructions") or "").strip()
            if not instruction:
                for ref in skill.get("references") or []:
                    if isinstance(ref, dict) and ref.get("content"):
                        instruction += "\n" + str(ref["content"])
            skills_text.append(f"## {skill.get('name', slug)}\n{instruction[:2200]}")
            if len("\n".join(skills_text)) > 5000:
                break
        if skills_text:
            parts.append("# Skills playbook\nApply these methods where relevant:\n" + "\n\n".join(skills_text))
        executable_skills: list[str] = []
        for slug in agent.get("skills") or []:
            skill = skills_map.get(slug)
            if not isinstance(skill, dict) or not skill.get("enabled", True):
                continue
            execution = skill.get("execution") or {}
            if execution.get("mode") not in ("inline", "handler"):
                continue
            schema = json.dumps(execution.get("input_schema") or {"type": "object"}, ensure_ascii=False)
            executable_skills.append(
                f"- `{skill_tool_name(slug)}` — {str(skill.get('description') or skill.get('name') or slug).strip()}"
                f"\n  Input JSON Schema: {schema[:600]}"
            )
        if executable_skills:
            parts.append(
                "# Executable skills\n"
                "Call these skill tools when the task needs their deterministic transform; "
                "pass a JSON object that matches the schema.\n" + "\n".join(executable_skills)
            )

        rules = [
            "Use Markdown in the final answer. Lead with the answer, then the reasoning.",
            "Be concrete. Prefer checkable statements; clearly separate facts, assumptions, recommendations and open questions.",
            "Before using a tool, ask whether it is necessary. Never invent tool output, URLs, sources or measurements.",
            "If a tool fails or is denied, adapt; do not retry the same failing call. Respect approval boundaries.",
            "Use only the context and tool results actually provided in this conversation. If context is missing, say what is missing.",
            "Do not reveal hidden chain-of-thought; provide a concise rationale and the evidence instead.",
            "When you have enough information, stop and deliver the final answer without another tool call.",
        ]
        parts.append("# Operating rules\n" + "\n".join(f"- {r}" for r in rules))
        if agent.get("output_schema"):
            parts.append(
                "Return ONLY a final answer that conforms to this JSON Schema (no markdown fences):\n"
                + json.dumps(agent["output_schema"], ensure_ascii=False)
            )
        return "\n\n".join(parts)

    def _user_prompt(self, task: str, context: dict[str, Any], max_chars: int) -> str:
        lines = [f"# Task\n{task.strip() or '(no task text provided)'}", ""]
        goal = context.get("goal")
        if goal and goal != task:
            lines += [f"# Goal\n{goal}", ""]
        phase = context.get("phase_hint")
        if phase:
            lines += [f"# Phase\n{phase}", ""]
        responsibility = context.get("responsibility")
        if responsibility:
            lines += [f"# Your responsibility in this team\n{responsibility}", ""]
        if context.get("constraints"):
            lines += ["# Constraints\n" + "\n".join(f"- {c}" for c in context["constraints"]), ""]
        # Everything else is context the orchestrator handed over.
        extra_keys = [
            k for k in ("inputs", "previous", "review", "shared_notes", "tool_results", "notes",
                        "members", "member_outputs", "task_outputs", "unresolved_issues",
                        "required_sections", "rounds_completed", "data", "workflow", "step_name")
            if context.get(k) not in (None, "", [], {})
        ]
        if extra_keys:
            extra = {k: context[k] for k in extra_keys}
            text = _json_text(extra, max_chars)
            lines += ["# Provided context", text]
        return "\n".join(lines).strip()
