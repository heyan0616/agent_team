"""Heuristic Team Building Consultant (Phase 1, no model call required).

The consultant turns a natural-language goal into a practical, editable team
blueprint. It is intentionally deterministic: every suggestion cites agents,
skills and tools that actually exist in the workspace, so the resulting plan is
immediately runnable instead of a decorative proposal.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from app.core.errors import AppError, validation_error
from app.core.utils import slugify
from app.domain.models import (
    BlueprintAgent,
    Hive,
    HiveBudget,
    HiveCollaboration,
    HiveMember,
    HiveOutput,
    TeamBlueprint,
    WorkflowEdge,
    WorkflowNode,
)

DOMAIN_KEYWORDS: dict[str, list[str]] = {
    "engineering": [
        "code", "software", "app", "api", "architecture", "debug", "bug", "refactor",
        "backend", "frontend", "database", "deploy", "engineering", "developer",
        "代码", "软件", "架构", "开发", "程序", "接口", "数据库", "工程", "上线", "重构",
    ],
    "research": [
        "research", "study", "analysis", "report", "survey", "market", "competitor",
        "literature", "insight", "evidence", "paper", "研究", "调查", "分析", "报告",
        "论文", "调研", "洞察", "市场", "竞品", "文献", "证据",
    ],
    "product": [
        "launch", "marketing", "campaign", "landing", "brand", "content", "article",
        "product", "copy", "blog", "social", "promotion", "product", "发布", "营销",
        "推广", "文案", "内容", "品牌", "产品", "活动", "宣传", "文章", "小红书",
    ],
    "operations": [
        "operations", "process", "plan", "workflow", "schedule", "ops", "sop",
        "logistics", "event", "timeline", "budget", "运营", "流程", "计划", "排期",
        "活动策划", "执行", "预算", "时间表", "项目计划",
    ],
    "education": [
        "learn", "study plan", "course", "tutorial", "curriculum", "lesson", "teach",
        "学习", "课程", "教程", "教学", "培训", "知识体系", "入学", "备考",
    ],
}

DOMAIN_AGENTS: dict[str, list[str]] = {
    "engineering": ["forge-engineer", "frame-product-manager", "atlas-strategist", "lens-reviewer"],
    "research": ["probe-researcher", "atlas-strategist", "frame-product-manager", "lens-reviewer"],
    "product": ["atlas-strategist", "spark-ideator", "quill-copywriter", "lens-reviewer"],
    "operations": ["ledger-ops", "frame-product-manager", "atlas-strategist", "lens-reviewer"],
    "education": ["atlas-strategist", "probe-researcher", "quill-copywriter", "lens-reviewer"],
    "general": ["atlas-strategist", "probe-researcher", "frame-product-manager", "lens-reviewer"],
}

DOMAIN_LABEL = {
    "engineering": "software delivery", "research": "research and synthesis",
    "product": "content and go-to-market", "operations": "operations planning",
    "education": "learning design", "general": "cross-functional work",
}

DOMAIN_RESPONSIBILITY = {
    "engineering": {
        "forge-engineer": "Own the technical design and implementation, naming trade-offs, dependencies and validation steps.",
        "frame-product-manager": "Define the user problem, scope and acceptance criteria so engineering effort stays outcome-focused.",
        "atlas-strategist": "Frame the plan, success measures and key risks; keep the team aligned on decisions.",
        "lens-reviewer": "Challenge assumptions, check soundness and completeness, and list concrete revisions.",
    },
    "research": {
        "probe-researcher": "Gather evidence, distinguish facts from assumptions, and synthesize findings with sources.",
        "atlas-strategist": "Frame the research question, priority themes and decision implications.",
        "frame-product-manager": "Turn findings into user-relevant opportunities and clear next steps.",
        "lens-reviewer": "Pressure-test evidence quality, reasoning gaps and overclaims before publication.",
    },
    "product": {
        "atlas-strategist": "Own positioning, audience, messaging hierarchy and the plan's success measures.",
        "spark-ideator": "Generate distinctive concepts and creative directions with clear differentiation.",
        "quill-copywriter": "Draft polished, channel-ready copy in the requested tone and length.",
        "lens-reviewer": "Review clarity, claims, brand fit and audience impact; propose concrete edits.",
    },
    "operations": {
        "ledger-ops": "Build an executable plan with owners, timelines, dependencies and contingencies.",
        "frame-product-manager": "Clarify scope, stakeholders and what success looks like.",
        "atlas-strategist": "Set priorities, sequencing and risk guardrails for the plan.",
        "lens-reviewer": "Check feasibility, overlooked dependencies and operational risks.",
    },
    "education": {
        "atlas-strategist": "Frame learning objectives, sequence and the assessment approach.",
        "probe-researcher": "Curate accurate concepts, examples and source-worthy explanations.",
        "quill-copywriter": "Make explanations clear, engaging and appropriate for the learner.",
        "lens-reviewer": "Check accuracy, progression and whether exercises actually test the objectives.",
    },
    "general": {
        "atlas-strategist": "Clarify the goal, constraints and definition of done; synthesize the team's work.",
        "probe-researcher": "Gather useful facts and evidence and separate them from assumptions.",
        "frame-product-manager": "Translate the goal into a concrete plan and acceptance criteria.",
        "lens-reviewer": "Review the result critically and list required improvements before delivery.",
    },
}

DOMAIN_CRITERIA = {
    "product": ["Audience and value proposition are explicit", "The deliverable is concrete, channel-ready and internally consistent", "Risks, assumptions and open questions are surfaced"],
    "research": ["Claims are supported by evidence or clearly marked as assumptions", "Findings answer the original question and note limitations", "Implications and recommended next steps are actionable"],
    "engineering": ["Scope and acceptance criteria are explicit", "Key technical decisions and trade-offs are recorded", "Risks and validation steps are named"],
    "operations": ["Owners, timeline and dependencies are clear", "Risks and contingencies are covered", "The plan is realistic with the stated constraints"],
    "education": ["Objectives, sequence and checks for understanding line up", "Examples and activities fit the audience", "Misconceptions and pace risks are addressed"],
    "general": ["The deliverable directly answers the brief", "Important assumptions and risks are made visible", "Next steps are concrete enough to act on"],
}


class ConsultantService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self.store = platform.defs

    # ── generation ──────────────────────────────────────────────────────

    def generate(
        self, prompt: str, conversation_id: str | None = None,
        previous_prompts: list[str] | None = None,
    ) -> TeamBlueprint:
        prompt = (prompt or "").strip()
        if not prompt:
            raise validation_error("A team goal prompt is required")
        history = [str(p).strip() for p in (previous_prompts or []) if str(p).strip()]
        # A follow-up answer ("for founders, 12 posts") only makes sense with
        # the earlier brief. Keep the analysis context, but title the draft
        # after the first goal so it remains stable across clarification turns.
        brief_parts = [*history[-8:], prompt]
        brief = "\n\n".join(brief_parts)[-12000:]
        intent = brief.lower()
        domain = max(DOMAIN_KEYWORDS, key=lambda d: sum(1 for k in DOMAIN_KEYWORDS[d] if k in intent))
        if not any(any(k in intent for k in kws) for kws in DOMAIN_KEYWORDS.values()):
            domain = "general"

        wants_workflow = any(k in intent for k in ["workflow", "pipeline", "step-by-step", "step by step", "工作流", "流水线", "一步步", "按步骤"])
        wants_debate = any(k in intent for k in ["debate", "roundtable", "peer review", "challenge each other", "辩论", "圆桌", "互相评审", "对抗"])
        wants_parallel = any(k in intent for k in ["parallel", "in parallel", "并行", "同时进行"])
        mode = "workflow" if wants_workflow else "hive"
        topology = "review_debate" if wants_debate else ("parallel_specialist" if wants_parallel else "coordinator")

        agents = self._team_agents(domain)
        if len(agents) < 2:
            agents = self._team_agents("general")
        if not agents:
            raise AppError("no_agents", "No agents are available to build a team. Create or restore the seeded agents first.", 409)

        title = self._title(history[0] if history else prompt)
        blueprint_agents = []
        for i, agent in enumerate(agents):
            resp = DOMAIN_RESPONSIBILITY[domain].get(agent.slug) or (
                agent.description or f"Contribute {agent.role or 'expertise'} to the team goal."
            )
            if mode == "workflow":
                resp = f"Complete this stage of the pipeline, then hand off clear, complete work to the next stage. {resp}"
            blueprint_agents.append(BlueprintAgent(
                name=agent.name, role=agent.role or "Specialist", responsibility=resp,
                agent_slug=agent.slug, skills=list(agent.skills or []), tools=list(agent.tools or []),
                avatar=agent.avatar,
            ))

        skills = sorted({s for a in agents for s in (a.skills or [])})
        tools = sorted({t for a in agents for t in (a.tools or [])})
        criteria = list(DOMAIN_CRITERIA[domain])
        if wants_debate:
            criteria.insert(1, "At least two perspectives genuinely disagree and the disagreement is resolved or recorded")

        test_task = self._test_task(brief, domain)
        summary = (
            f"A {DOMAIN_LABEL[domain]} team of {len(agents)} specialists to turn the request into a reviewed, "
            f"{'step-by-step pipeline' if mode == 'workflow' else 'coordinated team'} deliverable."
        )

        bp = TeamBlueprint(
            title=title,
            summary=summary,
            prompt=brief,
            domain=domain,
            mode=mode,
            topology=topology,
            success_criteria=criteria,
            agents=blueprint_agents,
            skills=skills,
            tools=tools,
            assumptions=[
                "Phase 1 runs with the configured demo provider unless you configure a real model provider.",
                "The team starts from this brief; it does not have access to private files unless a tool is enabled for it.",
            ],
            open_questions=self._open_questions(brief),
            risks=[
                "Ambiguous requirements may produce broad, generic output — add concrete constraints to the brief.",
                "Claims should be verified before external publication.",
            ],
            approval_points=["Before any write, workspace write or external side-effect tool is used."],
            test_task=test_task,
        )
        if mode == "workflow":
            bp.workflow_draft = self._workflow_draft(bp)
        return bp

    def apply(self, blueprint: TeamBlueprint, mode: str | None = None) -> dict[str, Any]:
        kind = (mode or blueprint.mode or "hive").lower()
        if kind not in ("hive", "workflow"):
            raise validation_error("mode must be 'hive' or 'workflow'")
        if not blueprint.agents:
            raise validation_error("The blueprint has no agents to apply")

        if kind == "hive":
            return self._apply_hive(blueprint)
        return self._apply_workflow(blueprint)

    # ── helpers ─────────────────────────────────────────────────────────

    @staticmethod
    def _open_questions(prompt: str) -> list[str]:
        """Ask only about conditions the brief does not already answer.

        The blueprint is always an editable draft; these questions make missing
        audience, constraints, source material and scope explicit so a second
        consultant turn can refine the same idea.
        """
        text = f" {prompt.lower()} "
        questions: list[str] = []
        audience = ("audience", "for my", "for a ", "for an ", "target", "customer", "reader", "user",
                    "受众", "读者", "用户", "客户", "面向", "面向谁")
        constraints = (" within ", " by ", "deadline", "budget", " word", " words", "page", "pages",
                       " minute", "minutes", "second", "seconds", "day", "days", "week", "weeks",
                       "month", "months", "constraint", "limit", "字", "页", "分钟", "天", "周", "月",
                       "预算", "截止", "期限", "限制", "不超过")
        sources = ("file", "link", "data", "brief", "report", "source", "research", "material",
                   "example", "资料", "文件", "链接", "数据", "报告", "来源", "材料", "附件")
        scope = ("deliverable", "outcome", "output", "result", "format", "not include", "out of scope",
                 "交付", "产出", "格式", "范围", "不包括")
        if not any(k in text for k in audience):
            questions.append("Who is the primary audience or decision-maker?")
        if not any(k in text for k in constraints):
            questions.append("Are there hard constraints (length, deadline, channels, budget) the team must respect?")
        if not any(k in text for k in sources):
            questions.append("What source material, examples, or access should the team use?")
        if not any(k in text for k in scope):
            questions.append("What would a great result look like, and what is explicitly out of scope?")
        return questions

    def _team_agents(self, domain: str) -> list[Any]:
        wanted = DOMAIN_AGENTS.get(domain, DOMAIN_AGENTS["general"])
        found: list[Any] = []
        for slug in wanted:
            agent = self.store.by_slug("agents", slug)
            if agent is not None and getattr(agent, "enabled", True):
                found.append(agent)
        if found:
            return found
        # Workspace was customised: use enabled agents in a sensible order.
        enabled = [a for a in self.store.list("agents") if getattr(a, "enabled", True)]
        enabled.sort(key=lambda a: (0 if "lead" in (a.role or "").lower() or "strateg" in (a.role or "").lower() else 1, a.name))
        return enabled[:4]

    def _title(self, prompt: str) -> str:
        cleaned = re.sub(r"\s+", " ", prompt).strip()
        cleaned = re.sub(r"^(please\s+|help me\s+|i need\s+|请|帮我|我想|我需要)+", "", cleaned, flags=re.I).strip(" .。!！?？")
        if len(cleaned) <= 64:
            return cleaned or "New team plan"
        # Prefer a boundary near a sensible length.
        candidate = cleaned[:64]
        if " " in candidate:
            candidate = candidate.rsplit(" ", 1)[0]
        return candidate.rstrip(" ,，、") + "…"

    def _test_task(self, prompt: str, domain: str) -> str:
        goal = re.sub(r"\s+", " ", prompt).strip()
        if len(goal) > 280:
            goal = goal[:277] + "..."
        deliverable = {
            "product": "a concise launch-ready deliverable with audience, key messages and review notes",
            "research": "a structured research brief with evidence, findings and recommendations",
            "engineering": "a technical plan with scope, design decisions, risks and validation steps",
            "operations": "an executable plan with owners, timeline, dependencies and risks",
            "education": "a lesson plan with objectives, examples, practice and checks for understanding",
            "general": "a reviewed deliverable with recommendations and next steps",
        }[domain]
        return (
            f"Using the user's brief below, produce {deliverable}. Keep it focused and actionable.\n\n"
            f"USER BRIEF:\n{goal}"
        )

    def _workflow_draft(self, bp: TeamBlueprint) -> dict[str, Any]:
        nodes: list[dict[str, Any]] = [{
            "id": "start", "type": "start", "name": "Start",
            "config": {"description": "Receives the task brief"}, "position": {"x": 40, "y": 160},
        }]
        edges: list[dict[str, Any]] = []
        previous = "start"
        for i, agent in enumerate(bp.agents):
            node_id = f"agent-{i + 1}"
            nodes.append({
                "id": node_id, "type": "agent", "name": agent.role or agent.name or f"Step {i + 1}",
                "agent": agent.agent_slug or "",
                "config": {"instruction": agent.responsibility or "Complete your assigned part of the task using the brief and upstream work."},
                "position": {"x": 280 + i * 250, "y": 160},
            })
            edges.append({"id": f"e-{previous}-{node_id}", "source": previous, "target": node_id})
            previous = node_id
        nodes.append({
            "id": "end", "type": "end", "name": "Finish",
            "config": {}, "position": {"x": 280 + len(bp.agents) * 250, "y": 160},
        })
        edges.append({"id": f"e-{previous}-end", "source": previous, "target": "end"})
        return {
            "name": bp.title, "description": bp.summary, "category": bp.domain,
            "nodes": nodes, "edges": edges, "default_input": {"task": bp.test_task},
            "viewport": {"x": 0, "y": 0, "zoom": 1},
        }

    def _unique_slug(self, kind: str, name: str) -> str:
        base = slugify(name) or f"team-{hashlib.sha1(name.encode('utf-8')).hexdigest()[:6]}"
        if base.startswith("ai-team-") is False and len(base) > 48:
            base = base[:48].rstrip("-")
        slugs = {getattr(item, "slug", "") for item in self.store.list(kind)}
        candidate = base
        n = 2
        while candidate in slugs:
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    def _apply_hive(self, bp: TeamBlueprint) -> dict[str, Any]:
        # Blueprint agents may reference an existing agent library entry or be
        # custom (agent_slug empty). For custom roles we create a lightweight
        # reusable Agent definition so the Hive stays editable.
        resolved = []
        for index, ba in enumerate(bp.agents):
            slug = (ba.agent_slug or "").strip()
            agent = self.store.by_slug("agents", slug) if slug else None
            if agent is None:
                slug = self._unique_slug("agents", f"{ba.name}-{ba.role}" if ba.name else f"team-member-{index + 1}")
                try:
                    agent = self.store.create("agents", {
                        "slug": slug, "name": ba.name or f"Team member {index + 1}",
                        "role": ba.role or "Specialist",
                        "description": ba.responsibility[:500],
                        "category": bp.domain,
                        "system_prompt": f"You are {ba.name or 'a specialist'}, the {ba.role or 'specialist'} on a team. {ba.responsibility}\nWork from the brief, respect upstream contributions, and be explicit about assumptions and open questions.",
                        "skills": ba.skills, "tools": ba.tools,
                        "avatar": ba.avatar.model_dump(mode="json"),
                    })
                except Exception:  # noqa: BLE001
                    existing = self.store.by_slug("agents", slug)
                    if existing is None:
                        raise
                    agent = existing
            resolved.append((agent, ba))

        if not resolved:
            raise validation_error("The blueprint has no valid agents")
        lead_agent, lead_bp = resolved[0]
        reviewer = None
        for agent, ba in resolved:
            tokens = f"{agent.slug} {ba.role} {agent.name}".lower()
            if any(k in tokens for k in ["review", "critic", "auditor", "审阅", "评审", "批判"]):
                reviewer = agent
                break
        if reviewer is None and len(resolved) > 1:
            reviewer = resolved[-1][0]
        if reviewer is not None and reviewer.slug == lead_agent.slug and len(resolved) > 1:
            reviewer = resolved[1][0]
        members = [
            HiveMember(agent=agent.slug, responsibility=ba.responsibility or agent.role or "Contribute your expertise")
            for agent, ba in resolved if agent.slug != lead_agent.slug
        ]
        if not members:
            # A hive needs at least one member; keep the lead as the sole member
            # if the blueprint truly described a one-person team.
            members = [HiveMember(agent=lead_agent.slug, responsibility=lead_bp.responsibility or "Lead the work")]

        name = bp.title or "AI Team"
        hive = Hive(
            slug=self._unique_slug("hives", name), name=name,
            description=bp.summary or bp.prompt[:400], category=bp.domain,
            status="published",
            topology=bp.topology if bp.topology in ("coordinator", "parallel_specialist", "review_debate") else "coordinator",
            coordinator=lead_agent.slug,
            members=members,
            collaboration=HiveCollaboration(
                max_rounds=2, max_parallel_tasks=2, max_tasks=6, max_parallel_members=3,
                require_task_acceptance_criteria=True, review_required=True,
                reviewer=reviewer.slug if reviewer is not None else None,
                final_aggregator=lead_agent.slug,
            ),
            budget=HiveBudget(max_total_steps=30, max_runtime_seconds=360, max_model_calls=24),
            output=HiveOutput(format="markdown", required_sections=["Executive summary", "Findings", "Risks & open questions"]),
            default_input={"task": bp.test_task},
            tags=[bp.domain, "consultant-built"],
        )
        created = self.store.create("hives", hive.model_dump(mode="json", exclude={"id", "created_at", "updated_at", "version"}))
        return {"kind": "hive", "id": created.id, "slug": created.slug, "name": created.name}

    def _apply_workflow(self, bp: TeamBlueprint) -> dict[str, Any]:
        draft = bp.workflow_draft or self._workflow_draft(bp)
        # Resolve every stage. Custom blueprint agents create an Agent so the
        # workflow remains editable in the canvas.
        agents: dict[str, Any] = {}
        index = 0
        for node in draft.get("nodes", []):
            if node.get("type") != "agent":
                continue
            ba = bp.agents[index] if index < len(bp.agents) else None
            index += 1
            slug = node.get("agent") or (ba.agent_slug if ba else "") or ""
            agent = self.store.by_slug("agents", slug) if slug else None
            if agent is None and ba is not None:
                new_slug = self._unique_slug("agents", f"{ba.name}-{ba.role}" if ba.name else "team-member")
                agent = self.store.create("agents", {
                    "slug": new_slug, "name": ba.name or "Team member", "role": ba.role or "Specialist",
                    "description": ba.responsibility[:500], "category": bp.domain,
                    "system_prompt": f"You are {ba.name or 'a specialist'}, the {ba.role or 'specialist'} on a team. {ba.responsibility}\nWork from the brief and upstream contributions. Be explicit about assumptions and open questions.",
                    "skills": ba.skills, "tools": ba.tools,
                })
                slug = agent.slug
            if agent is not None:
                node["agent"] = agent.slug
                agents[agent.slug] = agent
            if ba is not None and not node.get("name"):
                node["name"] = ba.role or ba.name or "Agent step"
            if ba is not None and not (node.get("config") or {}).get("instruction"):
                node.setdefault("config", {})["instruction"] = ba.responsibility

        nodes = []
        for raw in draft.get("nodes", []):
            nodes.append(WorkflowNode.model_validate(raw))
        edges = [WorkflowEdge.model_validate(e) for e in draft.get("edges", [])]
        name = bp.title or "Workflow"
        wf_data = {
            "slug": self._unique_slug("workflows", name), "name": name,
            "description": bp.summary or bp.prompt[:400], "category": bp.domain,
            "status": "published", "nodes": nodes, "edges": edges,
            "default_input": draft.get("default_input") or {"task": bp.test_task},
            "viewport": draft.get("viewport") or {"x": 0, "y": 0, "zoom": 1},
            "tags": [bp.domain, "consultant-built"],
        }
        created = self.store.create("workflows", wf_data)
        return {"kind": "workflow", "id": created.id, "slug": created.slug, "name": created.name}
