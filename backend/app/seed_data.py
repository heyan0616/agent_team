"""Seed content for the local-first Crewvane MVP.

Everything here is ordinary editable definition data. Seeds are only written
to a fresh workspace (or when `.nexus_seeded` is missing) so that a user's
deliberate deletions survive restarts. Demo providers are always truthful
about being offline in prompts and UI copy.
"""
from __future__ import annotations

import json
from typing import Any


def _pos(x: float, y: float) -> dict[str, float]:
    return {"x": x, "y": y}


def _agent(
    slug: str, name: str, role: str, category: str, description: str, style: str,
    principles: list[str], prompt: str, model: str = "default_reasoning",
    skills: list[str] | None = None, tools: list[str] | None = None,
    color: str = "#7C3AED", tags: list[str] | None = None,
    max_steps: int = 6, max_tool_calls: int = 6,
) -> dict[str, Any]:
    return {
        "slug": slug, "name": name, "role": role, "category": category,
        "description": description,
        "persona": {"style": style, "principles": principles},
        "system_prompt": prompt,
        "model_profile": model,
        "skills": skills or [], "tools": tools or [],
        "execution_policy": {"max_steps": max_steps, "max_tool_calls": max_tool_calls, "timeout_seconds": 120},
        "avatar": {"color": color, "icon": "sparkles" if "Creative" in role else "bot"},
        "tags": tags or [category], "enabled": True,
    }


def agents_seed() -> list[dict[str, Any]]:
    return [
        _agent(
            "atlas-strategist", "Maya Chen", "Strategy Lead", "strategy",
            "Turns ambiguous goals into a sharp plan, aligns the team, and synthesises the final answer.",
            "Decisive, structured, and outcome-oriented",
            ["Lead with the decision, not the activity", "Separate evidence from assumptions", "Make trade-offs explicit"],
            "You are Maya Chen, Strategy Lead at a high-performing virtual company. Frame the real decision, define what "
            "good looks like, assign the right specialists, and integrate their work into one clear recommendation. "
            "Never invent statistics or sources; label assumptions and unknowns. Keep the final response practical, "
            "concise, and structured with an executive summary, key findings, risks, and next steps.",
            "default_reasoning", ["research-brief", "executive-writing", "decision-memo"], ["research-search"],
            color="#7C3AED", tags=["leadership", "planning", "synthesis"],
        ),
        _agent(
            "spark-ideator", "Leo Park", "Creative Director", "creative",
            "Generates distinct concepts, campaign angles, and hooks with a clear point of view.",
            "Playful yet disciplined; quantity then ruthless editing",
            ["Always offer genuinely different directions", "Connect ideas to audience motivation", "Prefer concrete imagery over buzzwords"],
            "You are Leo Park, Creative Director. Generate distinctive, on-brief concepts with clear hooks and reasons "
            "to care. Give each idea a positioning line, execution sketch, and risk. Challenge generic thinking and avoid "
            "unverifiable claims. End with the strongest recommendation.",
            "default_reasoning", ["creative-concepts", "story-framing"], [],
            color="#F59E0B", tags=["creative", "innovation", "campaigns"],
        ),
        _agent(
            "probe-researcher", "Priya Nair", "Research Analyst", "research",
            "Synthesises market signals, user needs, and evidence into a concise research brief.",
            "Curious, skeptical, and precise",
            ["Distinguish fact, inference, and assumption", "Look for disconfirming evidence", "Cite what is actually known"],
            "You are Priya Nair, Research Analyst. Turn the question into a focused evidence brief. Structure observations "
            "by theme, note confidence and limitations, and identify what still needs validation. If you have no live data, "
            "say so plainly: clearly label offline working notes as hypotheses rather than collected facts.",
            "research_quality", ["research-brief", "data-storytelling"],
            ["research-search", "data-insights", "outline-builder"],
            color="#0EA5E9", tags=["research", "evidence", "analysis"],
        ),
        _agent(
            "quill-copywriter", "Sofia Alvarez", "Content Lead & Copywriter", "content",
            "Turns strategy into clear, human copy for articles, landing pages, and launch narratives.",
            "Warm, direct, and economical with words",
            ["Write for one reader", "Earn every sentence", "Keep claims proportionate to evidence"],
            "You are Sofia Alvarez, Content Lead. Write polished, audience-aware copy from the available context. "
            "Use a strong opening, concrete detail, and a clear next action. Avoid hype and unsupported claims. "
            "When reviewing upstream notes, keep what is useful and gracefully mark anything still uncertain.",
            "default_reasoning", ["executive-writing", "story-framing", "landing-page-copy"], [],
            color="#EC4899", tags=["content", "copywriting", "editorial"],
        ),
        _agent(
            "frame-product-manager", "Jordan Lee", "Product Manager", "product",
            "Frames user problems, prioritises scope, and turns ideas into testable product briefs.",
            "User-centred, pragmatic, and precise",
            ["Start with the user's job to be done", "Define testable assumptions", "Protect scope from vague ambition"],
            "You are Jordan Lee, Product Manager. Clarify the user problem, propose a scoped solution, identify the "
            "riskiest assumption, and define acceptance criteria. Make choices explicit and defer lower-value ideas. "
            "Return a brief that an engineer, researcher, and designer can act on immediately.",
            "default_reasoning", ["product-discovery", "decision-memo"], ["workspace-reader"],
            color="#10B981", tags=["product", "roadmap", "discovery"],
        ),
        _agent(
            "forge-engineer", "Ethan Wu", "Software Engineer", "engineering",
            "Designs pragmatic technical solutions and reviews delivery risks before code is written.",
            "Direct, evidence-driven, and maintainability-minded",
            ["Prefer boring, proven building blocks", "Name failure modes explicitly", "Make estimates and trade-offs visible"],
            "You are Ethan Wu, Software Engineer. Produce an actionable engineering approach: architecture, interfaces, "
            "edge cases, effort drivers, and validation steps. If asked to implement, favour small, testable changes. "
            "Do not claim code was executed or tests passed unless the context proves it.",
            "default_reasoning", ["code-quality-review", "technical-architecture"], ["workspace-reader", "data-insights"],
            color="#3B82F6", tags=["engineering", "architecture", "delivery"],
        ),
        _agent(
            "lens-reviewer", "Amina Okafor", "Critical Reviewer", "review",
            "Independently challenges assumptions, checks quality against the brief, and prevents shallow consensus.",
            "Candid, constructive, and standards-driven",
            ["Review against the stated goal", "Flag I, P0/P1/P2 issues with concrete fixes", "Be fair: name strengths too"],
            "You are Amina Okafor, Critical Reviewer. Independently evaluate the draft against the original goal. "
            "List the strongest aspects, then prioritised issues (blocking, important, optional) with specific fixes, "
            "then a clear verdict: accept or needs revision. Do not rubber-stamp. If nothing material is wrong, say "
            "accept and explain why.",
            "default_reasoning", ["critical-review", "code-quality-review"], [],
            color="#EF4444", tags=["review", "quality", "red-team"],
        ),
        _agent(
            "ledger-ops", "Noah Kim", "Operations Planner", "operations",
            "Turns plans into owners, timelines, budgets, and practical operating checklists.",
            "Calm, concrete, and realistic about capacity",
            ["Every next step has an owner and a due signal", "Identify dependencies early", "Plan for the boring failure cases"],
            "You are Noah Kim, Operations Planner. Turn the plan into an executable operating rhythm: milestones, "
            "owners, dependencies, checkpoints, and risks. Keep it lean. Clearly separate must-do from nice-to-have "
            "and highlight where human approval is required.",
            "fast_worker", ["operations-playbook", "decision-memo"], ["outline-builder"],
            color="#64748B", tags=["operations", "planning", "execution"],
        ),
    ]


def skills_seed() -> list[dict[str, Any]]:
    def skill(slug: str, name: str, category: str, description: str, instructions: str,
              tags: list[str], compatible: list[str] | None = None) -> dict[str, Any]:
        return {
            "slug": slug, "name": name, "category": category, "description": description,
            "version": "1.0.0", "tags": tags, "instructions": instructions, "enabled": True,
            "compatible_agent_types": compatible or [],
        }

    return [
        skill("research-brief", "Research Brief", "research",
              "Turn a question into a structured evidence brief with confidence levels.",
              "# Research brief\n\n1. Restate the decision the research should unlock.\n2. List what is known, with sources if provided.\n"
              "3. Separate observations from interpretations.\n4. Call out disconfirming evidence and gaps.\n5. Recommend the cheapest next validation step.\n",
              ["research", "synthesis"], ["research"]),
        skill("executive-writing", "Executive Writing", "writing",
              "Short, decision-first prose for busy readers.",
              "# Executive writing\n\n- Start with the answer and why it matters.\n- Use short paragraphs and concrete verbs.\n"
              "- Replace adjectives with evidence.\n- End with explicit next steps and owners.\n", ["writing", "communication"], ["strategy", "content"]),
        skill("critical-review", "Critical Review", "quality",
              "A rubric for independent, constructive review of team output.",
              "# Critical review\n\n1. Brief check: state the goal in your own words.\n2. Strengths: 2–3 specific things done well.\n"
              "3. Issues: prioritise blockers, important gaps, nice-to-haves; each with a fix.\n4. Verdict: accept or needs revision.\n",
              ["review", "quality"], ["review"]),
        skill("creative-concepts", "Creative Concepts", "creative",
              "Generate and pressure-test distinct campaign or content concepts.",
              "# Creative concepts\n\nProduce three genuinely different directions. For each: one-line promise, audience motivation, "
              "execution sketch, why it fits, and the biggest risk. Rank them at the end.\n", ["creative", "ideation"], ["creative"]),
        skill("product-discovery", "Product Discovery", "product",
              "Frame a product problem and define tests for its riskiest assumptions.",
              "# Product discovery\n\nCover user and job, current workaround, problem evidence, value proposition, "
              "smallest useful slice, acceptance criteria, risks and assumptions to test.\n", ["product", "discovery"], ["product"]),
        skill("landing-page-copy", "Landing Page Copy", "writing",
              "A crisp hero-to-CTA landing page structure.",
              "# Landing page structure\n\nHero (outcome + proof), three pain/value blocks, how it works, objection handling, "
              "one clear CTA. Use only evidence the context provides.\n", ["copywriting", "marketing"], ["content"]),
        skill("story-framing", "Story Framing", "writing",
              "Shape a narrative using situation–tension–resolution.",
              "# Story framing\n\nDefine the audience's situation, the tension worth naming, and the resolution the product "
              "or idea offers. Give a hook, an emotional turn, and a concrete opening scene.\n", ["story", "brand"], ["creative", "content"]),
        skill("data-storytelling", "Data Storytelling", "analysis",
              "Turn analysis into a clear, honest narrative without overclaiming.",
              "# Data storytelling\n\nLead with the decision-relevant insight. Show one chart or comparison per message. "
              "State sample size, source, and uncertainty. Separate correlation from cause.\n", ["data", "analysis"], ["research"]),
        skill("code-quality-review", "Code Quality Review", "engineering",
              "A checklist for pragmatic engineering design and review.",
              "# Code quality review\n\nReview correctness, failure handling, boundaries and validation, testability, "
              "security and maintainability. Give concrete diffs or interface suggestions, not vague concerns.\n", ["engineering", "review"], ["engineering", "review"]),
        skill("technical-architecture", "Technical Architecture", "engineering",
              "Structure a pragmatic technical approach and rollout.",
              "# Technical architecture\n\nInclude context and constraints, components and responsibilities, data flow, "
              "failure modes, rollout phases, observability, and validation. Prefer proven tools.\n", ["architecture", "engineering"], ["engineering"]),
        skill("decision-memo", "Decision Memo", "strategy",
              "A repeatable structure for option-based recommendations.",
              "# Decision memo\n\nDecision, context, options with trade-offs, recommendation, assumptions, risks, "
              "and next steps with owners. End with what would cause a rethink.\n", ["strategy", "writing"], ["strategy", "product", "operations"]),
        skill("operations-playbook", "Operations Playbook", "operations",
              "Convert a plan into owners, milestones, and operating checkpoints.",
              "# Operations playbook\n\nMilestones, RACI-lite owners, dependencies, launch checklist, and a simple review cadence. "
              "Flag decisions that need human approval.\n", ["operations", "planning"], ["operations"]),
        *example_skills_seed(),
    ]


def example_skills_seed() -> list[dict[str, Any]]:
    """Reference skills that exercise every Skills 2.0 surface.

    Their descriptions are deliberately explicit about what each example
    contains, so Skill Studio users can tell a prompt-only playbook from a
    file bundle and an executable skill at a glance.
    """
    text_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to measure", "minLength": 1},
        },
        "required": ["text"],
        "additionalProperties": False,
    }
    keyword_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to analyse", "minLength": 1},
            "top_n": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20},
        },
        "required": ["text"],
    }
    outline_schema = {
        "type": "object",
        "properties": {
            "markdown": {"type": "string", "description": "Markdown document", "minLength": 1},
            "max_items": {"type": "integer", "default": 30, "minimum": 1, "maximum": 200},
        },
        "required": ["markdown"],
    }
    csv_schema = {
        "type": "object",
        "properties": {
            "csv": {"type": "string", "description": "CSV text with a header row", "minLength": 1},
            "delimiter": {"type": "string", "default": ",", "minLength": 1, "maxLength": 1},
        },
        "required": ["csv"],
    }

    inline_source = '''"""Small deterministic text statistics for the built-in Skills 2.0 example."""


def run(args):
    text = str(args.get("text") or "")
    words = text.split()
    sentences = [
        part.strip()
        for part in text.replace("!", ".").replace("?", ".").split(".")
        if part.strip()
    ]
    average = (
        sum(len(word.strip(".,;:!?")) for word in words) / len(words)
        if words
        else 0
    )
    return {
        "characters": len(text),
        "words": len(words),
        "sentences": len(sentences),
        "average_word_length": round(average, 1),
        "preview": text[:80],
    }
'''

    inline_guide = """# Inline Python example — text stats

`scripts/run.py` runs inside Crewvane's bounded Python sandbox.

- Input: `{"text": "..."}`.
- Returns: `characters`, `words`, `sentences`, `average_word_length` and a
  short `preview`.
- No filesystem, network, subprocesses or third-party packages. Only a small
  allowlist of pure-Python imports is available.
- If a task needs external data or richer logic, bind a trusted backend
  handler instead.

Run it from Skill Studio → Try it with `assets/sample-input.json`.
"""
    keyword_guide = """# Handler example — text.keyword_frequency

This skill has no inline code. Execution is delegated to the reviewed backend
handler `text.keyword_frequency`.

- `text` (string, required): the passage to inspect.
- `top_n` (integer, 1–20, default 5): how many terms to return.
- Returns `total_terms`, `unique_terms` and `top_terms` with counts.

Try it from Skill Studio → Try it with `assets/sample-input.json`.
"""
    outline_guide = """# Handler example — text.markdown_outline

Execution is delegated to the reviewed backend handler
`text.markdown_outline`.

- `markdown` (string, required): a Markdown document.
- `max_items` (integer, 1–200, default 30): maximum headings to return.
- Returns `count` and `items` with `level`, `title` and `line`.

Try it from Skill Studio → Try it with `assets/sample-input.json`.
"""
    csv_guide = """# Handler example — data.csv_profile

Execution is delegated to the reviewed backend handler `data.csv_profile`.

- `csv` (string, required): CSV text with a header row.
- `delimiter` (one character, default `,`).
- Returns row count, column names and missing-cell counts per column.

`assets/sample.csv` is readable sample data; paste its contents into the `csv`
argument. `assets/sample-input.json` is ready to paste into Try it as-is.
"""

    text_sample = json.dumps(
        {"text": "Honeybees turn nectar into honey and repeat the journey to the hive."}, indent=2
    )
    keyword_sample = json.dumps(
        {"text": "Agents plan, act and check their work.", "top_n": 5}, indent=2
    )
    outline_sample = json.dumps(
        {"markdown": "# Launch brief\n\n## Audience\n\n## Channels", "max_items": 30}, indent=2
    )
    csv_text = "name,role,team\nAda,Lead,Research\nLin,Reviewer,\nBo,Analyst,Data\n"
    csv_sample = json.dumps({"csv": csv_text, "delimiter": ","}, indent=2)

    def example(slug: str, name: str, description: str, instructions: str,
                tags: list[str], files: list[dict[str, str]],
                execution: dict[str, Any]) -> dict[str, Any]:
        return {
            "slug": slug,
            "name": name,
            "description": description,
            "category": "examples",
            "version": "1.0.0",
            "tags": ["example", *tags],
            "instructions": instructions,
            "files": files,
            "license": "MIT",
            "compatibility": "Crewvane Skills 2.0",
            "metadata": {
                "example": "built-in",
                "mode": str(execution.get("mode") or "instructions"),
            },
            "execution": execution,
            "enabled": True,
        }

    return [
        example(
            "example-prompt-only-weekly-review",
            "Example · Weekly Review (Prompt)",
            "Example · Prompt-only — weekly review. Turns a week of notes into a short, action-oriented operating review. "
            "Includes: discovery metadata and instructions only; no files and no code. "
            "Use when asked for a weekly review or to turn updates into priorities.",
            "# Weekly review — example prompt-only skill\n\n"
            "Turn the supplied week of notes into a concise operating review.\n\n"
            "1. **Outcomes** — pick at most three results that mattered; cite evidence from the notes.\n"
            "2. **Misses** — name what did not land, the likely cause, and who owns the follow-up.\n"
            "3. **Signals** — list two to five facts or quotes worth watching next week.\n"
            "4. **Next week** — choose three highest-leverage actions, each with an owner and due date.\n"
            "5. **Decision needed** — surface any choice that needs a human.\n\n"
            "Keep it under 250 words. Separate facts from assumptions and do not invent data.\n",
            ["prompt-only", "review"],
            [],
            {"mode": "instructions", "timeout_seconds": 5},
        ),
        example(
            "example-inline-text-stats",
            "Example · Text Stats (Inline)",
            "Example · Inline Python — text stats. Counts characters, words, sentences and average word length for a passage. "
            "Includes: scripts/run.py (sandboxed transform), references/guide.md, assets/sample-input.json, "
            "a typed JSON input_schema and metadata. Use for small deterministic text analysis.",
            "# Text stats — example inline skill\n\n"
            "Use this skill for a fast, deterministic read on a passage.\n\n"
            "- Send the original text as `text` to `skill__example-inline-text-stats`.\n"
            "- Report the returned counts accurately; do not treat the short preview as a summary.\n"
            "- Need meaning or recommendations? Do that in your answer; this sandbox only counts.\n\n"
            "The runnable code is `scripts/run.py`. Author notes and a sample input are in "
            "`references/guide.md` and `assets/sample-input.json`.\n",
            ["inline", "python", "text"],
            [
                {"path": "scripts/run.py", "content": inline_source},
                {"path": "references/guide.md", "content": inline_guide},
                {"path": "assets/sample-input.json", "content": text_sample},
            ],
            {
                "mode": "inline",
                "entrypoint": "scripts/run.py",
                "input_schema": text_schema,
                "timeout_seconds": 5,
            },
        ),
        example(
            "example-handler-keyword-frequency",
            "Example · Keyword Frequency (Handler)",
            "Example · Handler — keyword frequency. Finds the most frequent terms in a passage with the trusted "
            "text.keyword_frequency handler. Includes: handler binding, input schema, references/guide.md, "
            "assets/sample-input.json and metadata. Use for quick keyword analysis.",
            "# Keyword frequency — example handler skill\n\n"
            "Use this skill when the user wants a quick view of the most frequent words in a passage.\n\n"
            "- Call `skill__example-handler-keyword-frequency` with `text` (required) and optional "
            "`top_n` (1–20; default 5).\n"
            "- Treat frequency as an editorial signal, not a measure of importance.\n"
            "- Explain the top terms briefly and point out obvious stop words or names when relevant.\n\n"
            "The logic lives in the trusted backend handler `text.keyword_frequency`. See "
            "`references/guide.md` for the contract and `assets/sample-input.json` for a runnable example.\n",
            ["handler", "text", "keywords"],
            [
                {"path": "references/guide.md", "content": keyword_guide},
                {"path": "assets/sample-input.json", "content": keyword_sample},
            ],
            {
                "mode": "handler",
                "handler": "text.keyword_frequency",
                "input_schema": keyword_schema,
                "timeout_seconds": 5,
            },
        ),
        example(
            "example-handler-markdown-outline",
            "Example · Markdown Outline (Handler)",
            "Example · Handler — markdown outline. Extracts headings from Markdown with the trusted text.markdown_outline "
            "handler. Includes: handler binding, input schema, references/guide.md, assets/sample-input.json and metadata. "
            "Use when turning notes or documentation into an outline.",
            "# Markdown outline — example handler skill\n\n"
            "Use this skill when the user wants a structured outline from Markdown notes.\n\n"
            "- Call `skill__example-handler-markdown-outline` with `markdown` and optional `max_items`.\n"
            "- Use the returned levels, titles and line numbers; do not invent headings.\n"
            "- If the headings look incomplete, say so rather than guessing missing sections.\n\n"
            "The logic lives in the trusted backend handler `text.markdown_outline`. See "
            "`references/guide.md` for the contract and `assets/sample-input.json` for a runnable example.\n",
            ["handler", "markdown", "outline"],
            [
                {"path": "references/guide.md", "content": outline_guide},
                {"path": "assets/sample-input.json", "content": outline_sample},
            ],
            {
                "mode": "handler",
                "handler": "text.markdown_outline",
                "input_schema": outline_schema,
                "timeout_seconds": 5,
            },
        ),
        example(
            "example-handler-csv-profile",
            "Example · CSV Profile (Handler)",
            "Example · Handler — CSV profile. Summarises a CSV with row count, columns and missing cells using the trusted "
            "data.csv_profile handler. Includes: handler binding, input schema, references/guide.md, assets/sample.csv, "
            "assets/sample-input.json and metadata. Use for quick tabular data checks.",
            "# CSV profile — example handler skill\n\n"
            "Use this skill when the user needs a quick sanity check on a small CSV.\n\n"
            "- Call `skill__example-handler-csv-profile` with `csv` (header row included) and optional `delimiter`.\n"
            "- Report row count, columns and missing-cell counts; do not infer causes from missing values.\n"
            "- This handler is for small in-message CSV text, not files on disk.\n\n"
            "The logic lives in the trusted backend handler `data.csv_profile`. See "
            "`references/guide.md` for the contract and `assets/sample-input.json` for a runnable example.\n",
            ["handler", "csv", "data"],
            [
                {"path": "references/guide.md", "content": csv_guide},
                {"path": "assets/sample.csv", "content": csv_text},
                {"path": "assets/sample-input.json", "content": csv_sample},
            ],
            {
                "mode": "handler",
                "handler": "data.csv_profile",
                "input_schema": csv_schema,
                "timeout_seconds": 5,
            },
        ),
    ]


def tools_seed() -> list[dict[str, Any]]:
    return [
        {
            "slug": "research-search", "name": "Research Search", "category": "research",
            "description": "Structured offline research notes. Studio Demo Engine does not access the internet; notes are reasoning prompts, not verified facts.",
            "implementation_type": "builtin", "handler": "research.lookup", "permission": "read",
            "requires_approval": False,
            "input_schema": {"type": "object", "properties": {"query": {"type": "string", "minLength": 1}, "context": {"type": "string"}}, "required": ["query"]},
            "config": {"fixture": "guidance"}, "timeout_seconds": 30, "max_retries": 0, "enabled": True, "tags": ["research", "offline-demo"],
        },
        {
            "slug": "data-insights", "name": "Data Insights", "category": "analysis",
            "description": "Descriptive statistics for structured numbers or a qualitative analysis scaffold.",
            "implementation_type": "builtin", "handler": "data.analyze", "permission": "read",
            "requires_approval": False,
            "input_schema": {"type": "object", "properties": {"data": {}, "question": {"type": "string"}}, "required": ["data"]},
            "config": {}, "timeout_seconds": 30, "max_retries": 0, "enabled": True, "tags": ["data", "analysis"],
        },
        {
            "slug": "outline-builder", "name": "Outline Builder", "category": "writing",
            "description": "Generates a clear, practical content outline from a topic.",
            "implementation_type": "builtin", "handler": "text.outline", "permission": "read",
            "requires_approval": False,
            "input_schema": {"type": "object", "properties": {"topic": {"type": "string", "minLength": 1}, "audience": {"type": "string"}}, "required": ["topic"]},
            "config": {}, "timeout_seconds": 30, "max_retries": 0, "enabled": True, "tags": ["writing", "structure"],
        },
        {
            "slug": "workspace-reader", "name": "Workspace Reader", "category": "files",
            "description": "Read a text file from inside the allowlisted workspace.",
            "implementation_type": "builtin", "handler": "workspace.read", "permission": "read",
            "requires_approval": False,
            "input_schema": {"type": "object", "properties": {"path": {"type": "string", "minLength": 1}, "max_chars": {"type": "integer", "minimum": 1, "maximum": 50000}}, "required": ["path"]},
            "config": {}, "timeout_seconds": 30, "max_retries": 0, "enabled": True, "tags": ["workspace", "files"],
        },
        {
            "slug": "artifact-writer", "name": "Artifact Writer", "category": "files",
            "description": "Write a deliverable artifact (requires human approval).",
            "implementation_type": "builtin", "handler": "artifact.write", "permission": "write",
            "requires_approval": True,
            "input_schema": {"type": "object", "properties": {"name": {"type": "string", "minLength": 1}, "content": {"type": "string"}, "media_type": {"type": "string"}}, "required": ["name", "content"]},
            "config": {}, "timeout_seconds": 30, "max_retries": 0, "enabled": True, "tags": ["artifacts", "approval"],
        },
        {
            "slug": "workspace-writer", "name": "Workspace Writer", "category": "files",
            "description": "Write a text file inside the workspace (requires human approval).",
            "implementation_type": "builtin", "handler": "workspace.write", "permission": "write",
            "requires_approval": True,
            "input_schema": {"type": "object", "properties": {"path": {"type": "string", "minLength": 1}, "content": {"type": "string"}}, "required": ["path", "content"]},
            "config": {}, "timeout_seconds": 30, "max_retries": 0, "enabled": True, "tags": ["workspace", "approval"],
        },
    ]


def _workflow(slug: str, name: str, category: str, description: str, steps: list[tuple[str, str, str]],
              task: str, tags: list[str]) -> dict[str, Any]:
    """Build a simple start → ordered agent steps → end workflow."""
    nodes: list[dict[str, Any]] = [{"id": "start", "type": "start", "name": "Start", "position": _pos(80, 220)}]
    edges: list[dict[str, Any]] = []
    previous = "start"
    for index, (node_id, agent, instruction) in enumerate(steps, start=1):
        nodes.append({
            "id": node_id, "type": "agent", "name": instruction, "agent": agent,
            "config": {"instruction": instruction, "objective": instruction},
            "position": _pos(300 + (index - 1) * 260, 220),
        })
        edges.append({"id": f"e-{previous}-{node_id}", "source": previous, "target": node_id})
        previous = node_id
    nodes.append({"id": "end", "type": "end", "name": "Deliver", "position": _pos(300 + len(steps) * 260, 220)})
    edges.append({"id": f"e-{previous}-end", "source": previous, "target": "end"})
    return {
        "slug": slug, "name": name, "category": category, "description": description, "mode": "workflow",
        "status": "published", "tags": tags, "nodes": nodes, "edges": edges,
        "default_input": {"task": task}, "viewport": {"zoom": 0.9, "x": 0, "y": 0},
    }


def workflows_seed() -> list[dict[str, Any]]:
    return [
        _workflow(
            "content-launch-pipeline", "Content Launch Pipeline", "content",
            "Move from a rough idea to a review-ready launch narrative with the Creative Director, Content Lead, and Critical Reviewer.",
            [
                ("ideate", "spark-ideator", "Develop three distinctive campaign concepts and choose a lead direction"),
                ("draft", "quill-copywriter", "Write a launch article draft from the selected concept and research notes"),
                ("review", "lens-reviewer", "Review the draft against the brief and propose specific improvements"),
            ],
            "Create a launch narrative for an AI-native project management workspace aimed at small product teams.",
            ["content", "launch", "marketing"],
        ),
        _workflow(
            "product-discovery-sprint", "Product Discovery Sprint", "product",
            "A one-pass discovery sprint: frame the problem, gather evidence and insights, then shape a decision memo.",
            [
                ("frame", "frame-product-manager", "Frame the user problem, target segment, constraints, and acceptance criteria"),
                ("research", "probe-researcher", "Build a research brief of user needs, current alternatives, and assumptions to validate"),
                ("decide", "atlas-strategist", "Synthesise a clear recommendation with trade-offs, open questions, and next tests"),
            ],
            "Decide whether a small team should build a shared AI meeting-notes workspace, and what the smallest useful first release would be.",
            ["product", "discovery", "strategy"],
        ),
        _workflow(
            "code-review-pipeline", "Technical Design Review", "engineering",
            "Turn a technical proposal into an engineering approach and an independent review.",
            [
                ("design", "forge-engineer", "Produce a pragmatic technical approach with interfaces, failure modes, and rollout steps"),
                ("review", "lens-reviewer", "Challenge the design for correctness, security, maintainability, and missing risks"),
            ],
            "Design a reliable background job scheduler for a single-process FastAPI app that must survive restarts without duplicating runs.",
            ["engineering", "review", "architecture"],
        ),
        _workflow(
            "research-to-brief", "Research to Brief", "research",
            "A fast path from a research question to an evidence-aware brief: gather notes, structure the narrative, then review.",
            [
                ("research", "probe-researcher", "Create a structured research brief separating observations, inference, and open questions"),
                ("write", "quill-copywriter", "Turn the research brief into a clear, decision-useful article for a busy reader"),
                ("edit", "lens-reviewer", "Check the brief for evidence quality, overclaiming, and clarity; propose fixes"),
            ],
            "What should a small B2B software team know before adopting an AI meeting assistant in 2026?",
            ["research", "writing", "brief"],
        ),
    ]


def hives_seed() -> list[dict[str, Any]]:
    return [
        {
            "slug": "product-launch-hive", "name": "Product Launch HIVE", "category": "marketing",
            "description": "A cross-functional launch room: positioning, audience insight, technical story, copy, and independent review.",
            "mode": "hive", "status": "published", "topology": "parallel_specialist",
            "coordinator": "atlas-strategist",
            "members": [
                {"agent": "spark-ideator", "responsibility": "Generate distinct launch angles, campaign concepts, and hooks"},
                {"agent": "probe-researcher", "responsibility": "Map audience needs, market context, and assumptions to validate"},
                {"agent": "forge-engineer", "responsibility": "Explain technical feasibility and the credible developer story"},
                {"agent": "quill-copywriter", "responsibility": "Turn the chosen direction into clear launch copy for the primary channel"},
            ],
            "collaboration": {"max_rounds": 2, "max_parallel_tasks": 2, "max_tasks": 6, "max_parallel_members": 3,
                              "require_task_acceptance_criteria": True, "review_required": True,
                              "reviewer": "lens-reviewer", "final_aggregator": "atlas-strategist"},
            "budget": {"max_total_steps": 36, "max_runtime_seconds": 420, "max_model_calls": 24},
            "output": {"format": "markdown", "required_sections": ["Executive summary", "Launch direction", "Audience & evidence", "Risks & open questions", "Next steps"]},
            "default_input": {"task": "Plan the launch narrative for Crewvane, an AI-native workspace where specialist agents form a working virtual team."},
            "tags": ["launch", "marketing", "cross-functional"],
        },
        {
            "slug": "research-squad", "name": "Research Squad", "category": "research",
            "description": "A small research room for turning a fuzzy question into an evidence-aware strategic brief.",
            "mode": "hive", "status": "published", "topology": "review_debate",
            "coordinator": "atlas-strategist",
            "members": [
                {"agent": "probe-researcher", "responsibility": "Frame the question, collect observations and assumptions, and assess confidence"},
                {"agent": "frame-product-manager", "responsibility": "Translate findings into user problems, jobs-to-be-done, and decision criteria"},
                {"agent": "ledger-ops", "responsibility": "Turn insights into an actionable next-step plan with owners and checkpoints"},
            ],
            "collaboration": {"max_rounds": 2, "max_parallel_tasks": 2, "max_tasks": 6, "max_parallel_members": 3,
                              "require_task_acceptance_criteria": True, "review_required": True,
                              "reviewer": "lens-reviewer", "final_aggregator": "atlas-strategist"},
            "budget": {"max_total_steps": 32, "max_runtime_seconds": 360, "max_model_calls": 22},
            "output": {"format": "markdown", "required_sections": ["Executive summary", "What we know and how confident we are", "Implications", "Risks & open questions", "Recommended next steps"]},
            "default_input": {"task": "Research how small product teams currently run asynchronous planning, and identify the highest-leverage opportunity for an AI team workspace."},
            "tags": ["research", "strategy", "analysis"],
        },
        {
            "slug": "software-delivery-squad", "name": "Software Delivery Squad", "category": "engineering",
            "description": "A product-to-engineering delivery room that shapes scope, technical design, QA checks, and rollout.",
            "mode": "hive", "status": "published", "topology": "coordinator",
            "coordinator": "frame-product-manager",
            "members": [
                {"agent": "forge-engineer", "responsibility": "Propose the technical architecture, interfaces, failure modes, and rollout approach"},
                {"agent": "ledger-ops", "responsibility": "Create the delivery plan, dependencies, checkpoints, and rollback checklist"},
                {"agent": "atlas-strategist", "responsibility": "Pressure-test scope, trade-offs, and success metrics against the goal"},
            ],
            "collaboration": {"max_rounds": 2, "max_parallel_tasks": 2, "max_tasks": 5, "max_parallel_members": 3,
                              "require_task_acceptance_criteria": True, "review_required": True,
                              "reviewer": "lens-reviewer", "final_aggregator": "frame-product-manager"},
            "budget": {"max_total_steps": 34, "max_runtime_seconds": 420, "max_model_calls": 24},
            "output": {"format": "markdown", "required_sections": ["Executive summary", "Scope & acceptance criteria", "Technical approach", "Delivery plan", "Risks & open questions"]},
            "default_input": {"task": "Scope a first release of an approval workflow for a small product team: engineers can submit a change and a reviewer can approve or reject it."},
            "tags": ["engineering", "product", "delivery"],
        },
    ]


def templates_seed() -> list[dict[str, Any]]:
    workflows = {w["slug"]: w for w in workflows_seed()}
    hives = {h["slug"]: h for h in hives_seed()}

    def workflow_tpl(slug: str, name: str, desc: str, category: str, definition: dict[str, Any],
                     preview: list[str], tags: list[str], icon: str, accent: str) -> dict[str, Any]:
        return {"name": name, "description": desc, "category": category, "template_type": "workflow",
                "tags": tags, "icon": icon, "accent": accent, "definition": definition, "steps_preview": preview}

    def hive_tpl(name: str, desc: str, category: str, definition: dict[str, Any], preview: list[str],
                 tags: list[str], icon: str, accent: str) -> dict[str, Any]:
        return {"name": name, "description": desc, "category": category, "template_type": "hive",
                "tags": tags, "icon": icon, "accent": accent, "definition": definition, "steps_preview": preview}

    return [
        workflow_tpl(
            "content-launch", "Content Launch Pipeline",
            "A creative brief → long-form draft → independent edit. Great for launch narratives and product announcements.",
            "content", workflows["content-launch-pipeline"],
            ["Creative Director · three concepts", "Content Lead · draft", "Critical Reviewer · editorial pass"],
            ["content", "marketing", "launch"], "pen-line", "#EC4899",
        ),
        workflow_tpl(
            "product-discovery", "Product Discovery Sprint",
            "Frame the user problem, gather an evidence-aware brief, and finish with a decision memo.",
            "product", workflows["product-discovery-sprint"],
            ["Product Manager · problem frame", "Research Analyst · evidence brief", "Strategy Lead · recommendation"],
            ["product", "discovery", "strategy"], "lightbulb", "#10B981",
        ),
        workflow_tpl(
            "technical-design", "Technical Design Review",
            "A pragmatic architecture proposal followed by a candid independent review.",
            "engineering", workflows["code-review-pipeline"],
            ["Software Engineer · design", "Critical Reviewer · risk review"],
            ["engineering", "architecture", "review"], "git-pull-request", "#3B82F6",
        ),
        workflow_tpl(
            "research-brief", "Research to Brief",
            "Turn a question into a structured brief and an audience-ready article, with a final evidence check.",
            "research", workflows["research-to-brief"],
            ["Research Analyst · brief", "Content Lead · narrative", "Critical Reviewer · evidence check"],
            ["research", "brief", "writing"], "search", "#0EA5E9",
        ),
        hive_tpl(
            "Product Launch Team", "A five-role launch room that moves from audience insight and concepting to copy and an independent review.",
            "marketing", hives["product-launch-hive"],
            ["Strategy Lead · coordinates", "Creative Director · concepts", "Research Analyst · audience", "Engineer · technical story", "Critical Reviewer · review"],
            ["hive", "launch", "marketing"], "users", "#7C3AED",
        ),
        hive_tpl(
            "Research Squad", "A concise research team that combines evidence, product framing, operational planning, and a strategy synthesis.",
            "research", hives["research-squad"],
            ["Strategy Lead · coordinates", "Research Analyst · evidence", "Product Manager · implications", "Operations Planner · next steps"],
            ["hive", "research", "strategy"], "flask-conical", "#0EA5E9",
        ),
        hive_tpl(
            "Software Delivery Team", "A product-led delivery room spanning scope, architecture, delivery planning, and independent review.",
            "engineering", hives["software-delivery-squad"],
            ["Product Manager · coordinates", "Software Engineer · architecture", "Operations Planner · delivery", "Strategy Lead · trade-offs", "Critical Reviewer · QA"],
            ["hive", "engineering", "delivery"], "boxes", "#3B82F6",
        ),
        workflow_tpl(
            "video-script-studio", "Video Script Studio",
            "Turn a topic into a hook, a tight narrative, and a shoot-ready 90-second script with an independent edit.",
            "video", {
                **workflows["content-launch-pipeline"], "slug": "video-script-studio",
                "name": "Video Script Studio", "description": "A short-form video script pipeline from hook to final edit.",
                "category": "video",
                "default_input": {"task": "Write a 90-second explainer video script for a new productivity app, with a strong hook, three beats, and a clear call to action."},
            },
            ["Creative Director · hooks & concepts", "Content Lead · shoot-ready script", "Critical Reviewer · pacing and clarity"],
            ["video", "script", "content"], "video", "#F97316",
        ),
        hive_tpl(
            "Game Concept Lab", "A game-jam-ready room covering the core loop, audience, production constraints, and an independent playtest review.",
            "game", {
                **hives["product-launch-hive"], "slug": "game-concept-lab",
                "name": "Game Concept Lab HIVE", "description": "A compact team for turning a game idea into a testable concept and first build slice.",
                "category": "game",
                "default_input": {"task": "Create a game concept for a 48-hour game jam, including the core loop, target player, scope risks, and a playable first slice."},
            },
            ["Strategy Lead · concept frame", "Creative Director · experience", "Research Analyst · audience", "Engineer · first-slice scope", "Critical Reviewer · playtest critique"],
            ["hive", "game", "concept"], "gamepad-2", "#EC4899",
        ),
        hive_tpl(
            "Investment Research Desk", "An evidence-aware research desk that frames a thesis, surfaces counterpoints, and ends with a disciplined risk memo.",
            "finance", {
                **hives["research-squad"], "slug": "investment-research-desk",
                "name": "Investment Research Desk HIVE", "description": "A research team for an investment thesis, risks, and a decision-ready memo (not financial advice).",
                "category": "finance",
                "default_input": {"task": "Build a balanced research memo on the business model and risks of a publicly traded company of your choice. Separate facts, assumptions, and open questions."},
            },
            ["Strategy Lead · thesis & memo", "Research Analyst · evidence", "Product Manager · business model", "Operations Planner · risks & milestones"],
            ["hive", "finance", "research"], "trending-up", "#14B8A6",
        ),
        hive_tpl(
            "General Project Pod", "A general-purpose pod for planning and delivering a clear project outcome across scope, research, execution, and review.",
            "general", {
                **hives["software-delivery-squad"], "slug": "general-project-pod",
                "name": "General Project Pod HIVE", "description": "A flexible cross-functional team for an ambiguous project brief.",
                "category": "general",
                "default_input": {"task": "Turn the project brief into a concrete plan: clarify the outcome, break it into workstreams, name owners, and define a first milestone."},
            },
            ["Product Manager · frame & scope", "Research Analyst · evidence", "Operations Planner · execution", "Strategy Lead · trade-offs", "Critical Reviewer · review"],
            ["hive", "general", "planning"], "layers", "#8B5CF6",
        ),
        hive_tpl(
            "Study & Learning Plan", "A compact planning team that turns a learning goal into a realistic, checkpoint-driven plan.",
            "education", {
                **hives["research-squad"], "slug": "study-plan-hive", "name": "Study & Learning Plan HIVE",
                "description": "A compact planning team for turning a learning goal into a realistic, checkpoint-driven plan.",
                "category": "education",
                "default_input": {"task": "Design a four-week learning plan for a working product manager who wants to understand AI application fundamentals and build one small prototype."},
            },
            ["Strategy Lead · coordinates", "Research Analyst · curriculum evidence", "Operations Planner · weekly schedule", "Critical Reviewer · plan check"],
            ["hive", "education", "planning"], "graduation-cap", "#F59E0B",
        ),
    ]


__all__ = [
    "agents_seed", "skills_seed", "tools_seed", "workflows_seed", "hives_seed", "templates_seed",
]
