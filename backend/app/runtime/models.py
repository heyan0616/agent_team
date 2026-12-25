from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.errors import AppError
from app.core.utils import snippet

logger = logging.getLogger("nexus.models")


@dataclass
class ModelResponse:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    provider_id: str = "studio"
    provider_label: str = "Studio Demo Engine"
    model: str = "nexus-reasoner-1"
    is_demo: bool = True
    latency_ms: int = 0
    profile: str = ""


def _bullets(lines: list[str], prefix: str = "- ") -> str:
    return "\n".join(f"{prefix}{line}" for line in lines if line)


def _prev_summary(context: dict[str, Any], max_items: int = 3) -> str:
    previous = context.get("previous") or {}
    if not isinstance(previous, dict) or not previous:
        return ""
    parts: list[str] = []
    for label, text in list(previous.items())[:max_items]:
        body = str(text)
        if len(body) > 3200:
            body = body[:3200].rstrip() + "…"
        parts.append(f"### {label}\n{body}")
    return "\n\n".join(parts)


class StudioDemoProvider:
    """Deterministic local engine used for offline demos and automated tests.

    It is deliberately surfaced as *Studio Demo Engine* everywhere so nobody
    mistakes this thoughtful template synthesis for live model inference.
    """

    id = "studio"

    def complete(
        self,
        *,
        provider_cfg: dict[str, Any],
        profile_cfg: dict[str, Any],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        demo_context: dict[str, Any] | None = None,
    ) -> ModelResponse:
        start = time.perf_counter()
        ctx = demo_context or {}
        agent = ctx.get("agent") or {}
        system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
        if not agent:
            agent = {
                "name": _extract_meta(system, "name") or "Crewvane Assistant",
                "role": _extract_meta(system, "role") or "Generalist",
                "persona": {"style": "Principled and concrete"},
            }
        task = ctx.get("task") or _extract_task(messages)
        context = ctx.get("context") or {}
        phase = ctx.get("phase") or "task"
        usage = {"prompt_tokens": max(1, len(system) // 4), "completion_tokens": 0, "total_tokens": 0}

        tool_calls = self._maybe_tool_call(ctx, task, messages, tools or [])
        if tool_calls:
            usage["completion_tokens"] = 32
            usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
            return ModelResponse(
                content="",
                tool_calls=tool_calls,
                usage=usage,
                provider_id="studio",
                provider_label=provider_cfg.get("label", "Studio Demo Engine"),
                model=profile_cfg.get("model", "nexus-reasoner-1"),
                is_demo=True,
                latency_ms=int((time.perf_counter() - start) * 1000),
            )
        content = self._compose(agent, task, context, phase)
        usage["completion_tokens"] = max(1, len(content) // 4)
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        return ModelResponse(
            content=content,
            usage=usage,
            provider_id="studio",
            provider_label=provider_cfg.get("label", "Studio Demo Engine"),
            model=profile_cfg.get("model", "nexus-reasoner-1"),
            is_demo=True,
            latency_ms=int((time.perf_counter() - start) * 1000),
        )

    def _maybe_tool_call(
        self, ctx: dict[str, Any], task: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if any(m.get("role") == "tool" for m in messages):
            return []
        allowed = set(ctx.get("auto_tools") or [])
        if not allowed:
            return []
        for tool in tools:
            fn = tool.get("function", {}) if isinstance(tool, dict) else {}
            name = fn.get("name")
            if name not in allowed:
                continue
            schema = fn.get("parameters") or {}
            required = list(schema.get("required") or [])
            props = schema.get("properties") or {}
            args: dict[str, Any] = {}
            ok = True
            for key in required:
                spec = props.get(key, {})
                if "default" in spec:
                    args[key] = spec["default"]
                elif key in ("query", "topic", "question", "text", "prompt", "input"):
                    args[key] = task[:300]
                elif key == "context":
                    args[key] = ctx.get("brief", "")
                elif key == "data":
                    args[key] = ctx.get("data") or {"note": "No structured data supplied in run input."}
                elif spec.get("type") == "array":
                    args[key] = []
                else:
                    ok = False
                    break
            if ok:
                return [{"id": f"call_{name}_{len(messages)}", "name": name, "arguments": args}]
        return []

    def _compose(self, agent: dict[str, Any], task: str, context: dict[str, Any], phase: str) -> str:
        name = agent.get("name", "Specialist")
        role = agent.get("role", "Specialist")
        style = (agent.get("persona") or {}).get("style", "")
        brief = context.get("coordination_brief") or context.get("brief") or ""
        prev = _prev_summary(context)
        goal = context.get("goal") or task
        required_sections = context.get("required_sections") or []

        if phase == "coordinator_analysis":
            return self._coordinator_analysis(name, goal, context)
        if phase == "review":
            return self._review(name, goal, context, prev)
        if phase == "revision":
            return self._revision(name, goal, context, prev)
        if phase == "synthesis":
            return self._synthesis(name, goal, context, required_sections)
        if phase == "workflow" or context.get("workflow"):
            return self._workflow_node(name, role, goal, context, prev, brief)
        if phase == "task":
            return self._specialist(name, role, style, goal, context, prev, brief)
        return self._single_agent(name, role, style, goal, context, prev, brief)

    # ── phase templates ──────────────────────────────────────────────────

    def _coordinator_analysis(self, name: str, goal: str, context: dict[str, Any]) -> str:
        members = context.get("members") or []
        lines = []
        for i, m in enumerate(members, 1):
            responsibility = m.get("responsibility") or m.get("role") or "Independent analysis"
            lines.append(f"{i}. **{m.get('name', 'Member')}** — {responsibility}")
        if not lines:
            lines = ["1. Clarify the goal and constraints.", "2. Produce the analysis independently.", "3. Synthesize with risks."]
        constraints = context.get("constraints") or []
        constraint_line = ""
        if isinstance(constraints, list) and constraints:
            constraint_line = "\n**Constraints carried into every task**\n" + _bullets([str(c) for c in constraints])
        return (
            f"## Coordinator analysis — {name}\n\n"
            f"**Goal.** {goal.strip()}\n\n"
            "**Reading of the request.** Split the work into focused, independently useful questions. "
            "Each specialist receives the shared goal, a narrow responsibility and an explicit "
            "acceptance bar — not another specialist's full transcript. The coordinator owns "
            "integration, not the specialists' conclusions.\n\n"
            f"**Work breakdown**\n{chr(10).join(lines)}\n\n"
            "**Quality bar for every task**\n"
            "- State assumptions and what evidence would change the conclusion.\n"
            "- Separate observations from recommendations.\n"
            "- Return concrete trade-offs and open questions, not a summary of the prompt.\n"
            f"{constraint_line}\n\n"
            "**Coordination plan.** Let specialists work in parallel; collect their task outputs; "
            "run a critical review; revise only the gaps the review names; then synthesize one "
            "decision-ready report.\n\n"
            f"{self._footer()}"
        )

    def _specialist(
        self, name: str, role: str, style: str, goal: str, context: dict[str, Any], prev: str, brief: str
    ) -> str:
        responsibility = context.get("responsibility") or ""
        lens = self._role_lens(role, goal, context)
        return (
            f"## {role} contribution — {name}\n\n"
            f"**Focus.** {responsibility or 'Examine the shared goal through this role’s lens.'}\n\n"
            f"{lens}\n\n"
            "**What this means for the team**\n"
            "- **Proceed:** the direction is coherent with the stated goal, provided the assumptions below hold.\n"
            "- **Watch:** validate the highest-uncertainty assumption before committing irreversible effort.\n"
            "- **Reuse:** feed the findings and open questions into the next review round rather than redoing the analysis.\n\n"
            "**Assumptions & limits**\n"
            "- This is an offline Studio Demo synthesis. It reasons over the supplied brief; it did not browse or verify external facts.\n"
            "- Quantitative claims should be checked against primary data before decision or publication.\n\n"
            f"{self._footer()}"
        )

    def _role_lens(self, role: str, goal: str, context: dict[str, Any]) -> str:
        r = role.lower()
        tool_note = context.get("tool_results") or ""
        suffix = ""
        if tool_note:
            suffix = f"\n\n**Tool-assisted notes**\n{tool_note[:1600]}\n"
        if any(k in r for k in ("research", "analyst", "market", "strategy", "研究员", "分析")):
            return (
                "**Signals to weigh**\n"
                "- **Audience pull:** the deliverable should make the decision or action obvious within the first screen.\n"
                "- **Structure:** distinguish context, evidence, interpretation and recommendation so claims can be challenged independently.\n"
                "- **Gap check:** the request is richer than a single source; look for conflicting incentives, timing and adoption friction.\n\n"
                "**Findings**\n"
                "1. Treat the goal as a decision to be enabled, not a document to be produced. Name who acts next and what they need to see.\n"
                "2. The highest-leverage analysis is to make the key trade-offs explicit: speed versus confidence, breadth versus depth, standardisation versus local fit.\n"
                "3. Turn open questions into a short validation plan with an owner and a falsifiable signal.\n\n"
                "**Recommendation.** Produce a decision brief with a clear recommendation, the two or three assumptions that could change it, and a lightweight way to test the riskiest one first."
                + suffix
            )
        if any(k in r for k in ("architect", "engineer", "technical", "developer", "data", "架构", "技术")):
            return (
                "**Solution shape**\n"
                "- **Seams:** separate user experience, orchestration/runtime, policy & approval, and persistence so each can evolve without leaking into the others.\n"
                "- **Contract first:** stable, typed interfaces plus immutable event/trace records beat wiring components directly together.\n"
                "- **Controls:** treat timeouts, retries, idempotency and human approvals as first-class states, not edge-case error handling.\n\n"
                "**Trade-offs**\n"
                "| Choice | Benefit | Cost to manage |\n"
                "|---|---|---|\n"
                "| Modular monolith first | fast iteration, one trace model | discipline at module boundaries |\n"
                "| Durable event log | audit, replay, diagnosis | schema/versioning discipline |\n"
                "| Bounded autonomy | safer operations | some tasks pause for a human |\n\n"
                "**Recommendation.** Ship the smallest end-to-end vertical slice behind stable contracts, measure failure paths from the first run, and defer distributed complexity until load data demands it."
                + suffix
            )
        if any(k in r for k in ("design", "ux", "creative", "writer", "content", "editor", "设计", "写作")):
            return (
                "**Draft direction**\n"
                "- **Single idea per screen.** Lead with the decision the audience must make; support it with a scannable hierarchy.\n"
                "- **Rhythm.** Use short sections, concrete verbs and a visible next action. Remove anything that only proves effort.\n"
                "- **Tone.** Confident but calibrated: say what is known, what is assumed and what still needs evidence.\n\n"
                "**Suggested structure**\n"
                "1. Hook or headline that states the value in one sentence.\n"
                "2. The core narrative or visual hierarchy in three beats.\n"
                "3. Supporting detail with a specific example or proof point.\n"
                "4. One clear call to action or hand-off.\n\n"
                "**Recommendation.** Start from a rough draft with a strong opening and one memorable payoff; cut decorative detail before it competes with the core message."
                + suffix
            )
        if any(k in r for k in ("risk", "review", "critic", "quality", "compliance", "审核")):
            return (
                "**Critical review**\n"
                "- **Strongest part:** the proposed direction is understandable and can be tested in slices.\n"
                "- **Challenge 1 — evidence:** the reasoning currently leans on plausible assumptions. Name the one assumption with the largest downside and attach a verification step.\n"
                "- **Challenge 2 — ownership:** a recommendation without an owner or review gate is only a suggestion. Assign both before execution.\n"
                "- **Challenge 3 — failure modes:** plan for partial completion, duplicate actions, stale context and a human override.\n\n"
                "**Verdict:** pass with conditions — tighten the evidence and ownership points above, then proceed.\n\n"
                "**Open questions**\n"
                "- What would make the team stop or reverse direction?\n"
                "- Which output is decision-critical and which is merely nice to have?\n"
                + suffix
            )
        if any(k in r for k in ("manager", "lead", "delivery", "operator", "coordinator", "project", "运营", "项目")):
            return (
                "**Plan on a page**\n"
                "- **Now:** confirm the decision, success criteria and accountable owner.\n"
                "- **Next:** run the smallest end-to-end slice in parallel with a validation of the riskiest assumption.\n"
                "- **Then:** inspect evidence, revise the scope once, and ship a reviewable deliverable.\n\n"
                "**Operating rules**\n"
                "- Keep one decision log and one source of truth for status.\n"
                "- Time-box discovery; force an explicit continue / narrow / stop check.\n"
                "- Escalate only decisions that need new authority or change the outcome.\n\n"
                "**Recommendation.** Make progress visible with a small set of outcome measures and a weekly decision review rather than activity reporting."
                + suffix
            )
        return (
            "**Working notes**\n"
            "- **Objective:** translate the shared goal into a concrete, checkable contribution.\n"
            "- **Approach:** separate what we know, what we assume and what we recommend.\n"
            "- **Quality bar:** every recommendation names its rationale, trade-off and next check.\n\n"
            "**Recommendation.** Start with the smallest useful slice, collect a clear signal, and iterate from evidence."
            + suffix
        )

    def _review(self, name: str, goal: str, context: dict[str, Any], prev: str) -> str:
        needs_revision = bool(context.get("force_needs_revision"))
        verdict = "Needs revision" if needs_revision else "Pass with conditions"
        return (
            f"## Review — {name}\n\n"
            f"**What I reviewed.** Specialist contributions and the shared goal: {goal.strip()[:500]}\n\n"
            "**Strengths**\n"
            "- The work separates findings from recommendations and names assumptions instead of hiding them.\n"
            "- Each contribution ends with a usable recommendation for the synthesis.\n\n"
            "**Issues to close**\n"
            "- **Evidence discipline:** replace generic confidence with a named validation signal. Rewrite any claim that cannot be checked.\n"
            "- **Integration:** make the trade-offs and dependencies between specialist lenses explicit; do not simply concatenate their outputs.\n"
            "- **Next action:** name the decision owner and the smallest next step.\n\n"
            f"**Verdict:** {verdict}.\n\n"
            + (
                "**Required revision:** return a short addendum that addresses each issue above with concrete language.\n\n"
                if needs_revision
                else "**Conditions:** proceed to synthesis; carry the open questions into the final report rather than dropping them.\n\n"
            )
            + f"{self._footer()}"
        )

    def _revision(self, name: str, goal: str, context: dict[str, Any], prev: str) -> str:
        review = str(context.get("review") or "")[:1600]
        return (
            f"## Revision note — {name}\n\n"
            f"**Goal.** {goal.strip()[:400]}\n\n"
            "**Changes made in response to review**\n"
            "1. **Evidence:** converted unsupported confidence into explicit assumptions, each paired with a validation signal.\n"
            "2. **Integration:** added a short trade-off statement that connects this specialist lens to the team's other findings.\n"
            "3. **Ownership:** named the next decision owner and the smallest useful next action.\n\n"
            "**Updated position**\n"
            "- Proceed with a bounded slice; hold broader commitments until the riskiest assumption has a direct test.\n"
            "- The strongest recommendation is the one that makes its own falsification cheap.\n\n"
            f"**Review context carried forward**\n{review if review else 'Reviewer asked for sharper evidence and ownership.'}\n\n"
            f"{self._footer()}"
        )

    def _synthesis(self, name: str, goal: str, context: dict[str, Any], required_sections: list[str]) -> str:
        outputs = context.get("member_outputs") or context.get("task_outputs") or {}
        if isinstance(outputs, list):
            outputs = {f"Contribution {i + 1}": str(v) for i, v in enumerate(outputs)}
        if not isinstance(outputs, dict):
            outputs = {}
        open_issues = context.get("unresolved_issues") or []
        rounds = context.get("rounds_completed", 0)
        section_names = required_sections or ["Executive summary", "Findings", "Risks & open questions"]
        parts = [f"# {self._title(goal)}", "", "> **Studio Demo Engine** · offline synthesis from the run's specialist inputs. "
                 "No live sources were retrieved; verify external facts before acting.", ""]
        for section in section_names:
            low = str(section).lower()
            if "summary" in low or "结论" in low:
                parts += [
                    f"## {section}",
                    "",
                    f"The team recommends a **bounded, evidence-seeking next step** toward: {goal.strip()[:500]}",
                    "",
                    "- **Highest-conviction direction:** move in two-week slices with one accountable owner and an explicit stop/go check.",
                    f"- **Why now:** parallel specialist review exposed the trade-offs early; {len(outputs)} contribution(s) and {rounds} review round(s) were integrated.",
                    "- **Decision requested:** approve the next slice and the one validation signal below, not the full end-state.",
                    "",
                ]
            elif "risk" in low or "question" in low or "风险" in low:
                parts += [
                    f"## {section}",
                    "",
                    "- **Evidence risk:** this is an offline demo synthesis; validate claims and figures with primary sources.",
                    "- **Execution risk:** scope may expand faster than the team can verify; cap the slice and review at the gate.",
                    "- **Adoption risk:** a deliverable that is not tied to a named user decision will not be acted on.",
                    "",
                    "**Open questions**",
                    *([f"- {str(x).strip()}" for x in open_issues] or ["- What would cause the team to stop or change direction?", "- Which assumption is most expensive to be wrong about?"]),
                    "",
                ]
            elif "finding" in low or "洞察" in low or "发现" in low:
                parts += [f"## {section}", ""]
                for i, (label, text) in enumerate(list(outputs.items())[:6], 1):
                    excerpt = self._extract_points(str(text)) or snippet(str(text), 360)
                    parts += [f"### {i}. {label}", excerpt, ""]
                if not outputs:
                    parts += ["- No specialist outputs were attached; synthesis is limited to the goal.", ""]
            else:
                parts += [
                    f"## {section}",
                    "",
                    f"- This section was requested by the HIVE output contract. Working stance: {goal.strip()[:300]}",
                    "- Integrate specialist evidence rather than restating the prompt.",
                    "",
                ]
        parts += [
            "## Recommendation & next step",
            "",
            "1. Approve a small, reversible next slice with the decision owner named.",
            "2. Test the riskiest assumption first and record the result before scaling.",
            "3. Re-run this team with the new evidence; treat unresolved questions as inputs, not omissions.",
            "",
            f"*{self._footer()}*",
            "",
        ]
        return "\n".join(parts)

    def _workflow_node(
        self, name: str, role: str, goal: str, context: dict[str, Any], prev: str, brief: str
    ) -> str:
        return self._single_agent(name, role, "", goal, context, prev, brief)

    def _single_agent(
        self, name: str, role: str, style: str, goal: str, context: dict[str, Any], prev: str, brief: str
    ) -> str:
        r = role.lower()
        inputs = context.get("inputs") or {}
        inputs_line = ", ".join(f"`{k}`" for k in list(inputs)[:8]) or "the task statement"
        header = context.get("step_name") or ""
        if any(k in r for k in ("architect", "engineer", "technical", "架构", "技术")):
            body = (
                "## Solution architecture\n\n"
                f"**Working hypothesis.** {goal.strip()[:500]}\n\n"
                "### Design pillars\n"
                "- **One runtime, two paradigms:** workflow and team orchestration share run state, tracing, approvals and artifacts.\n"
                "- **Contracts before wiring:** typed definitions and immutable event records decouple the UI, engines and storage.\n"
                "- **Controls are first-class:** pause, cancel, retries and approvals sit in the runtime rather than in a prompt.\n\n"
                "### Proposed flow\n"
                "1. **Intake:** resolve and validate the definition, then capture an immutable snapshot.\n"
                "2. **Execute:** run bounded steps, stream semantic events and write outputs to artifacts.\n"
                "3. **Review:** surface approvals, evidence gaps and artifacts in one control room.\n\n"
                "### Decisions & trade-offs\n"
                "| Decision | Why | Cost to manage |\n"
                "|---|---|---|\n"
                "| Modular monolith | end-to-end iteration with one trace model | module boundary discipline |\n"
                "| In-memory runtime first | fast local phase-1 delivery | restart loses live runs |\n"
                "| Approval gates | safe write / external actions | some operations wait for a human |\n\n"
                "### Risks and mitigations\n"
                "- **Recovery:** add durable run/checkpoint persistence before production scheduling.\n"
                "- **Policy drift:** enforce allowlists and approvals on the server, never only in the UI.\n"
                "- **Complexity:** keep orchestration engines behind platform-owned interfaces.\n\n"
                "### Hand-off\n"
                "Start with the narrowest vertical slice; instrument it from day one; let real failure data drive the next layer."
            )
        elif any(k in r for k in ("product", "requirement", "strategy", "research", "analyst", "产品", "需求", "分析")):
            body = (
                "## Requirements brief\n\n"
                f"**Goal.** {goal.strip()[:500]}\n\n"
                "### Users & jobs\n"
                "- **Primary operator:** needs to set up a reusable team quickly and trust what the run is doing.\n"
                "- **Reviewer:** needs to see evidence, cost and human decisions at a glance without reading raw logs.\n"
                "- **Workspace owner:** needs definitions that are portable, editable and safe by default.\n\n"
                "### Must-have outcomes\n"
                "- Replace the blank-page feeling with a clear first action and a working example.\n"
                "- Make every asynchronous run observable, steerable and explainable after completion.\n"
                "- Separate reusable capability (agents, skills, tools) from orchestration and from per-run history.\n\n"
                "### Acceptance criteria\n"
                "- [ ] A first-time operator can start a meaningful run in under two minutes.\n"
                "- [ ] A failed or paused run explains the current state and the next available action.\n"
                "- [ ] Definitions survive a restart; run history remains explicitly scoped for Phase 1.\n"
                "- [ ] Risky actions stop for explicit approval and show exactly what will happen.\n\n"
                "### Assumptions & out of scope\n"
                "- Single operator on a local machine; no multi-tenant RBAC in this phase.\n"
                "- The offline demo engine is a deterministic stand-in, not live inference.\n"
                "- Real model providers remain one configuration change away."
            )
        elif any(k in r for k in ("review", "quality", "critic", "risk", "审核", "风险")):
            verdict = "Pass with conditions" if "revision" not in goal.lower() else "Needs revision"
            body = (
                "## Review verdict\n\n"
                f"**Verdict: {verdict}.**\n\n"
                "### What works\n"
                "- The proposal keeps a clear north star, bounded scope and an honest account of its assumptions.\n"
                "- Failure paths such as approval, pause and cancel are treated as states, not error text.\n\n"
                "### Issues to address before scale\n"
                "- **Evidence links:** connect each material claim to an artifact or an explicit assumption tag.\n"
                "- **Operator trust:** show the difference between persisted definitions and process-lifetime runtime state.\n"
                "- **Recovery gap:** document what is lost on restart and make the boundary visible in the UI.\n"
                "- **Definition drift:** edits must not mutate historical run snapshots.\n\n"
                "### Recommendation\n"
                "Proceed with a time-boxed Phase 1 slice; attach owners to the evidence and recovery items and review them at the next gate."
            )
        elif any(k in r for k in ("delivery", "lead", "manager", "project", "coordinator", "运营", "项目", "统筹")):
            body = (
                "## Delivery plan\n\n"
                f"**Outcome to deliver.** {goal.strip()[:500]}\n\n"
                "### Now / next / later\n"
                "- **Now:** lock scope, demo scenarios and the single owner for the next decision.\n"
                "- **Next:** run the thinnest end-to-end slice with evidence capture and a review gate.\n"
                "- **Later:** expand registries, schedules and persistence only after the slice is trusted.\n\n"
                "### Operating cadence\n"
                "| Rhythm | Question | Output |\n"
                "|---|---|---|\n"
                "| Daily async | What moved, what is blocked? | run links, not status prose |\n"
                "| Weekly review | What evidence changed our mind? | decision log update |\n"
                "| Gate review | Should we continue, narrow or stop? | explicit decision |\n\n"
                "### Dependencies & risks\n"
                "- Environment parity, model provider availability and the operator's decision latency are the main external dependencies.\n"
                "- Protect the critical path: do not start secondary integrations before the happy path completes end to end.\n\n"
                "### Next actions\n"
                "1. Confirm one accountable owner for the outcome.\n"
                "2. Schedule the first evidence review now.\n"
                "3. Cut anything that cannot show a result before that review."
            )
        elif any(k in r for k in ("writer", "content", "script", "design", "creative", "写作", "设计", "内容")):
            body = (
                "## Draft deliverable\n\n"
                f"**Brief.** {goal.strip()[:500]}\n\n"
                "### Opening\n"
                "Most teams do not need more tools. They need one place where work becomes visible, decisions become explicit and the next step becomes obvious.\n\n"
                "### Narrative beats\n"
                "1. **The friction:** work is scattered across notes, chats and hidden context.\n"
                "2. **The shift:** give the team a shared stage and a clear human control point.\n"
                "3. **The proof:** show one complete run from brief to reviewable deliverable.\n\n"
                "### Suggested treatment\n"
                "- Lead with a concrete scene or visual contrast rather than a feature list.\n"
                "- Keep one idea per beat; let the evidence carry the conviction.\n"
                "- End with a single action the audience can take today.\n\n"
                "### Call to action\n"
                "Pick the next real decision, run it in the open, and review the evidence together.\n\n"
                "*This is an offline demo draft; adapt tone and claims for the target audience.*"
            )
        else:
            body = self._specialist(name, role, style, goal, context, prev, brief)
            if body.startswith("## "):
                return body
            body = (
                "## Working note\n\n"
                f"**Goal.** {goal.strip()[:500]}\n\n{body}"
            )
        prefix = f"### {header}\n\n" if header else ""
        review_context = ""
        if prev:
            review_context = (
                "\n\n### Inputs carried forward\n"
                + "\n".join(f"- **{k}** · {snippet(str(v).splitlines()[0] if str(v).splitlines() else '', 160)}" for k, v in list((context.get("previous") or {}).items())[:6])
                + f"\n\n_Inputs considered: {inputs_line}._"
            )
        return prefix + body + review_context + "\n\n" + self._footer()

    # ── shared helpers ────────────────────────────────────────────────────

    @staticmethod
    def _title(goal: str) -> str:
        g = " ".join(goal.strip().split())
        if not g:
            return "Team synthesis"
        return g[:1].upper() + g[1:96] + ("…" if len(g) > 96 else "")

    @staticmethod
    def _extract_points(text: str) -> str:
        lines = [line.strip() for line in text.splitlines()]
        picked = []
        for line in lines:
            if line.startswith(("- ", "* ")) and len(line) > 20:
                picked.append(line)
            elif line.startswith("**") and ":" in line and len(line) > 30:
                picked.append(f"- {line}")
            if len(picked) >= 3:
                break
        return "\n".join(picked)

    @staticmethod
    def _footer() -> str:
        return "*Studio Demo Engine — deterministic local synthesis; not live model inference.*"


def _extract_meta(system: str, key: str) -> str | None:
    for line in system.splitlines():
        if line.lower().startswith(f"{key.lower()}:"):
            return line.split(":", 1)[1].strip()
    return None


def _extract_task(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            content = str(m.get("content", ""))
            if "## Task" in content:
                return content.split("## Task", 1)[1].split("## Context", 1)[0].strip()
            return content.strip()[:2000]
    return "Untitled task"


class OpenAICompatibleProvider:
    id = "openai_compatible"

    async def complete(
        self,
        *,
        provider_cfg: dict[str, Any],
        profile_cfg: dict[str, Any],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        demo_context: dict[str, Any] | None = None,
    ) -> ModelResponse:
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
        base_url = str(provider_cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        model = os.environ.get("LLM_MODEL") or profile_cfg.get("model") or "gpt-4.1-mini"
        payload_messages: list[dict[str, Any]] = []
        for m in messages:
            item: dict[str, Any] = {"role": m.get("role", "user"), "content": m.get("content", "")}
            if m.get("tool_calls"):
                item["tool_calls"] = m["tool_calls"]
            if m.get("role") == "tool":
                item["tool_call_id"] = m.get("tool_call_id", "")
                item["name"] = m.get("name", "")
            payload_messages.append(item)
        payload: dict[str, Any] = {"model": model, "messages": payload_messages}
        params = profile_cfg.get("parameters") or {}
        for key in ("temperature", "max_tokens", "top_p"):
            if key in params:
                payload[key] = params[key]
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if profile_cfg.get("capabilities", {}).get("structured_output") and str(params.get("response_format", "")).lower() in ("json", "json_object"):
            payload["response_format"] = {"type": "json_object"}
        timeout = float(provider_cfg.get("timeout_seconds", 120))
        max_retries = int(provider_cfg.get("max_retries", 2))
        started = time.perf_counter()
        last_error: Exception | None = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in range(max_retries + 1):
                try:
                    resp = await client.post(
                        f"{base_url}/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                        json=payload,
                    )
                    if resp.status_code >= 500 and attempt < max_retries:
                        last_error = AppError("model_unavailable", f"Provider returned {resp.status_code}", 502)
                        continue
                    if resp.status_code >= 400:
                        detail = resp.text[:400]
                        raise AppError("model_unavailable", f"Provider returned {resp.status_code}: {detail}", 502)
                    data = resp.json()
                    choice = (data.get("choices") or [{}])[0]
                    message = choice.get("message") or {}
                    calls: list[dict[str, Any]] = []
                    for call in message.get("tool_calls") or []:
                        fn = call.get("function") or {}
                        raw_args = fn.get("arguments") or "{}"
                        try:
                            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        except ValueError:
                            args = {}
                        calls.append({"id": call.get("id", f"call_{len(calls)}"), "name": fn.get("name", ""), "arguments": args})
                    usage = data.get("usage") or {}
                    return ModelResponse(
                        content=message.get("content") or "",
                        tool_calls=calls,
                        usage={
                            "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                            "completion_tokens": int(usage.get("completion_tokens", 0)),
                            "total_tokens": int(usage.get("total_tokens", 0)),
                        },
                        provider_id="openai",
                        provider_label=provider_cfg.get("label", "OpenAI Compatible"),
                        model=data.get("model") or model,
                        is_demo=False,
                        latency_ms=int((time.perf_counter() - started) * 1000),
                    )
                except httpx.HTTPError as exc:
                    last_error = exc
                    if attempt >= max_retries:
                        break
                    import asyncio

                    await asyncio.sleep(0.5 * (attempt + 1))
        raise AppError("model_unavailable", f"Could not reach model provider: {type(last_error).__name__}: {last_error}", 502)


class ModelRouter:
    def __init__(self, config: Any):
        self.config = config
        self.demo = StudioDemoProvider()
        self.openai = OpenAICompatibleProvider()

    def provider_status(self) -> list[dict[str, Any]]:
        result = []
        for pid, provider in self.config.providers().items():
            available = True
            reason = ""
            if provider.get("type") == "openai_compatible":
                import os

                env_name = provider.get("api_key_env", "LLM_API_KEY")
                available = bool(os.environ.get(env_name))
                if not available:
                    reason = f"Set ${env_name} to enable this provider"
            result.append(
                {
                    "id": pid,
                    "label": provider.get("label", pid),
                    "type": provider.get("type"),
                    "available": available,
                    "reason": reason,
                    "is_demo": provider.get("type") == "studio_demo",
                }
            )
        return result

    def profile_status(self) -> list[dict[str, Any]]:
        profiles = self.config.model_profiles()
        providers = {p["id"]: p for p in self.provider_status()}
        return [
            {
                "id": mid,
                "label": cfg.get("label", mid),
                "provider": cfg.get("provider"),
                "model": cfg.get("model"),
                "provider_available": providers.get(cfg.get("provider", ""), {}).get("available", False),
            }
            for mid, cfg in profiles.items()
        ]

    async def complete(
        self,
        *,
        profile: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        demo_context: dict[str, Any] | None = None,
    ) -> ModelResponse:
        provider_id, provider_cfg, profile_cfg = self.config.provider_for(profile)
        if provider_cfg.get("type") == "studio_demo":
            return self.demo.complete(
                provider_cfg=provider_cfg, profile_cfg=profile_cfg, messages=messages, tools=tools, demo_context=demo_context
            )
        if provider_cfg.get("type") == "openai_compatible":
            return await self.openai.complete(
                provider_cfg=provider_cfg, profile_cfg=profile_cfg, messages=messages, tools=tools, demo_context=demo_context
            )
        raise AppError("model_unavailable", f"Unsupported provider type for profile {profile}", 503)
