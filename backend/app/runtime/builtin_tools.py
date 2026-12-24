from __future__ import annotations

import json
import math
import os
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.errors import AppError
from app.core.utils import snippet
from app.safety.guard import check_http_url


class BuiltinToolbox:
    """Small, auditable tools. No shell, no eval, no unrestricted network."""

    HANDLERS = {
        "workspace.list",
        "workspace.read",
        "workspace.write",
        "research.lookup",
        "data.analyze",
        "text.summarize",
        "text.outline",
        "datetime.now",
        "http.fetch",
        "artifact.write",
        "json.transform",
        "web.fetch",
    }

    def __init__(self, platform: Any):
        self.platform = platform
        self.guard = platform.path_guard
        self.safety = platform.config.section("safety")

    @classmethod
    def catalog(cls) -> list[dict[str, Any]]:
        """Safe, UI-friendly descriptions of the trusted builtin handlers."""
        return [{**item, "arguments": list(item["arguments"])} for item in HANDLER_CATALOG]

    async def execute(
        self, handler: str, arguments: dict[str, Any], *, tool: dict[str, Any], run_id: str, step_id: str | None
    ) -> Any:
        handler = handler or tool.get("handler", "")
        if handler not in self.HANDLERS:
            raise AppError("tool_unavailable", f"Unsupported builtin handler: {handler}", 422)
        if handler == "workspace.list":
            return self._workspace_list(arguments)
        if handler == "workspace.read":
            return self._workspace_read(arguments)
        if handler == "workspace.write":
            return self._workspace_write(arguments)
        if handler == "research.lookup":
            return self._research_lookup(arguments)
        if handler == "data.analyze":
            return self._data_analyze(arguments)
        if handler == "text.summarize":
            return self._text_summarize(arguments)
        if handler == "text.outline":
            return self._text_outline(arguments)
        if handler == "datetime.now":
            now = datetime.now(UTC)
            return {"iso": now.isoformat(), "date": now.date().isoformat(), "weekday": now.strftime("%A")}
        if handler == "json.transform":
            return self._json_transform(arguments)
        if handler == "artifact.write":
            return await self._artifact_write(arguments, tool, run_id, step_id)
        if handler in ("http.fetch", "web.fetch"):
            return await self._http_fetch(arguments, tool)
        raise AppError("tool_unavailable", f"Unsupported handler {handler}", 422)

    # ── workspace ────────────────────────────────────────────────────────

    def _workspace_list(self, args: dict[str, Any]) -> dict[str, Any]:
        path = self.guard.resolve(args.get("path", ""))
        if path.is_file():
            return {"path": self.guard.relative(path), "entries": [{"name": path.name, "type": "file", "size": path.stat().st_size}]}
        if not path.exists():
            raise AppError("file_not_found", f"Directory not found: {args.get('path', '')}", 404)
        entries = []
        for child in sorted(path.iterdir(), key=lambda p: p.name)[:200]:
            if child.name.startswith("."):
                continue
            entries.append(
                {"name": child.name, "type": "dir" if child.is_dir() else "file",
                 "size": child.stat().st_size if child.is_file() else None}
            )
        return {"path": self.guard.relative(path), "entries": entries}

    def _workspace_read(self, args: dict[str, Any]) -> dict[str, Any]:
        path = self.guard.resolve(args.get("path", ""), must_exist=True)
        if not path.is_file():
            raise AppError("file_not_found", "Path is not a file", 404)
        size = path.stat().st_size
        self.guard.check_size(size)
        text = path.read_text(encoding="utf-8", errors="replace")
        max_chars = int(args.get("max_chars") or 12000)
        return {"path": self.guard.relative(path), "size_bytes": size, "truncated": len(text) > max_chars,
                "content": text[:max_chars]}

    def _workspace_write(self, args: dict[str, Any]) -> dict[str, Any]:
        rel = str(args.get("path", "")).strip()
        if not rel or rel.endswith("/"):
            raise AppError("validation_error", "A file path is required", 422)
        path = self.guard.resolve(rel)
        content = str(args.get("content", ""))
        data = content.encode("utf-8")
        self.guard.check_size(len(data))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return {"path": self.guard.relative(path), "bytes_written": len(data)}

    # ── offline research helpers ─────────────────────────────────────────

    def _research_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or args.get("topic") or "").strip()
        if not query:
            raise AppError("validation_error", "query is required", 422)
        context = str(args.get("context") or "")[:800]
        return {
            "query": query,
            "mode": "offline_demo",
            "summary": f"Structured working notes for: {snippet(query, 160)}",
            "notes": [
                {
                    "theme": "Scope",
                    "observation": "Clarify the decision this work should enable and the audience who will act on it.",
                    "why_it_matters": "A precise decision keeps research from expanding into an unfocused survey.",
                },
                {
                    "theme": "Evidence",
                    "observation": "Map each important claim to a source, an assumption or a validation step.",
                    "why_it_matters": "This keeps confidence calibrated and makes follow-up cheap.",
                },
                {
                    "theme": "Trade-offs",
                    "observation": "Compare options on speed, confidence, cost and reversibility rather than one headline metric.",
                    "why_it_matters": "The best recommendation depends on which trade-off the decision owner can tolerate.",
                },
                {
                    "theme": "Next check",
                    "observation": "Pick the assumption with the highest downside and design the smallest test that could falsify it.",
                    "why_it_matters": "Testing the riskiest belief first reduces wasted effort.",
                },
            ],
            "context_carried": snippet(context, 240) if context else "",
            "limitations": "Studio Demo Engine did not access the internet or a knowledge base. These are reasoning prompts, not verified facts or citations.",
        }

    def _data_analyze(self, args: dict[str, Any]) -> dict[str, Any]:
        data = args.get("data")
        question = str(args.get("question") or "").strip()
        numbers: list[float] = []
        if isinstance(data, list):
            for item in data:
                try:
                    if isinstance(item, (int, float)) and not isinstance(item, bool):
                        numbers.append(float(item))
                    elif isinstance(item, dict):
                        for v in item.values():
                            if isinstance(v, (int, float)) and not isinstance(v, bool):
                                numbers.append(float(v))
                except (TypeError, ValueError):
                    continue
        elif isinstance(data, dict):
            for v in data.values():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    numbers.append(float(v))
        if numbers:
            mean = sum(numbers) / len(numbers)
            variance = sum((x - mean) ** 2 for x in numbers) / len(numbers)
            return {
                "mode": "numeric_summary",
                "question": question,
                "count": len(numbers),
                "min": min(numbers),
                "max": max(numbers),
                "mean": round(mean, 4),
                "std_dev": round(math.sqrt(variance), 4),
                "note": "Descriptive statistics only; correlation is not evidence of causation.",
            }
        return {
            "mode": "qualitative_analysis_guide",
            "question": question,
            "structure": [
                "Define the decision and the metric that would change it.",
                "Segment the observations before comparing aggregates.",
                "State the comparison baseline and the time window.",
                "Separate an observed pattern from a proposed explanation.",
                "Name the cheapest follow-up measurement that could falsify the explanation.",
            ],
            "limitations": "No structured numeric data was supplied; this is a thinking scaffold from the Studio Demo Engine, not a statistical result.",
        }

    @staticmethod
    def _text_summarize(args: dict[str, Any]) -> dict[str, Any]:
        text = str(args.get("text") or "").strip()
        if not text:
            raise AppError("validation_error", "text is required", 422)
        max_points = min(max(int(args.get("max_points") or 5), 1), 12)
        sentences = re.split(r"(?<=[.!?。！？])\s+|\n+", text)
        scored = []
        for i, s in enumerate(sentences):
            s = s.strip()
            if len(s) < 24:
                continue
            # A tiny deterministic extractive heuristic: prefer complete,
            # information-dense sentences; no hidden model required.
            score = min(len(s), 240) / 240 + (0.25 if re.search(r"\b(recommend|should|must|risk|because)\b", s.lower()) else 0)
            scored.append((score, i, s))
        picked = [s for _, _, s in sorted(scored, key=lambda t: (-t[0], t[1]))[:max_points]]
        return {"word_count": len(text.split()), "char_count": len(text), "summary_points": picked or [snippet(text, 300)]}

    @staticmethod
    def _text_outline(args: dict[str, Any]) -> dict[str, Any]:
        topic = str(args.get("topic") or args.get("text") or "").strip()
        if not topic:
            raise AppError("validation_error", "topic is required", 422)
        audience = str(args.get("audience") or "a busy decision maker")
        outline = [
            f"# {snippet(topic, 90)}",
            f"_For {audience}_",
            "",
            "1. **Opening — why this matters now.** One sentence on the problem and the decision.",
            "2. **Three core points.** Each with a claim, a supporting observation and an implication.",
            "3. **Objection & response.** Address the strongest counter-argument fairly.",
            "4. **What to do next.** One owner, one action, one way to check it worked.",
        ]
        return {"topic": topic, "audience": audience, "outline_markdown": "\n".join(outline)}

    @staticmethod
    def _json_transform(args: dict[str, Any]) -> dict[str, Any]:
        value = args.get("value", args.get("data"))
        operation = args.get("operation", "keys")
        if operation == "keys" and isinstance(value, dict):
            return {"keys": list(value.keys())}
        if operation == "length" and isinstance(value, (list, dict, str)):
            return {"length": len(value)}
        if operation == "pretty":
            return {"pretty": json.dumps(value, indent=2, ensure_ascii=False)}
        return {"value": value}

    # ── artifacts & HTTP ─────────────────────────────────────────────────

    async def _artifact_write(
        self, args: dict[str, Any], tool: dict[str, Any], run_id: str, step_id: str | None
    ) -> dict[str, Any]:

        name = str(args.get("name") or "artifact.md").strip()
        content = str(args.get("content") or "")
        if len(content) > 2_000_000:
            raise AppError("policy_denied", "Artifact content is too large", 413)
        media_type = args.get("media_type") or ("text/markdown" if name.endswith(".md") else "text/plain")
        artifact = await self.platform.run_manager.add_artifact(
            run_id, name, content, media_type=media_type, step_id=step_id, description="Written by artifact.write tool"
        )
        return {"artifact_id": artifact.id, "name": artifact.name, "size_bytes": artifact.size_bytes}

    def _resolve_http_value(self, value: str) -> str:
        """Expand ``${ENV_VAR}`` references in operator-owned HTTP config."""
        pattern = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            resolved = os.environ.get(name)
            if not resolved:
                env = getattr(self.platform.config, "env", {}) or {}
                resolved = env.get(name)
            if not resolved:
                raise AppError(
                    "tool_secret_missing",
                    f"Environment variable {name} is not configured for this tool.",
                    422,
                )
            return str(resolved)

        return pattern.sub(replace, value)

    async def _http_fetch(self, args: dict[str, Any], tool: dict[str, Any]) -> dict[str, Any]:
        config = tool.get("config") or {}
        url = str(args.get("url") or config.get("url") or "").strip()
        if not url:
            raise AppError("validation_error", "url is required", 422)
        allowed = self.safety.get("allowed_http_domains", [])
        timeout = int(config.get("timeout_seconds") or self.safety.get("http_timeout_seconds", 15))
        max_bytes = int(self.safety.get("max_http_response_bytes", 500_000))
        url, timeout, max_bytes = check_http_url(url, allowed, timeout=timeout, max_bytes=max_bytes)
        method = str(config.get("method") or "GET").upper()
        if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"):
            raise AppError("validation_error", "Unsupported HTTP method in tool config", 422)
        headers: dict[str, str] = {}
        raw_headers = config.get("headers") or {}
        if isinstance(raw_headers, dict):
            for raw_name, raw_value in raw_headers.items():
                name = str(raw_name).strip()
                if not name or not re.match(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$", name):
                    raise AppError("validation_error", "Invalid HTTP header name in tool config", 422)
                value = self._resolve_http_value(str(raw_value))
                if "\r" in value or "\n" in value:
                    raise AppError("validation_error", "Invalid HTTP header value in tool config", 422)
                headers[name] = value
        headers.setdefault("User-Agent", "Nexus-HttpTool/1.0")
        # Query parameters can be supplied as arguments by the model, or fixed
        # in the operator-owned tool config; neither is used to hold secrets.
        params: dict[str, Any] = {}
        if isinstance(config.get("params"), dict):
            params.update({str(k): v for k, v in config["params"].items()})
        if isinstance(args.get("params"), dict):
            params.update({str(k): v for k, v in args["params"].items()})
        request_kwargs: dict[str, Any] = {}
        if params:
            request_kwargs["params"] = params
        body: Any = None
        if "body" in args:
            body = args.get("body")
        elif "json" in args:
            body = args.get("json")
        elif "body" in config:
            body = config.get("body")
        if body is not None and method not in ("GET", "HEAD"):
            if isinstance(body, (dict, list)):
                request_kwargs["json"] = body
            else:
                request_kwargs["content"] = str(body).encode("utf-8")
                headers.setdefault("Content-Type", "text/plain; charset=utf-8")
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                response = await client.request(
                    method, url, headers=headers or None, **request_kwargs,
                )
        except httpx.HTTPError as exc:
            raise AppError(
                "tool_execution_failed",
                f"HTTP request failed: {type(exc).__name__}",
                502,
            ) from exc
        if response.status_code >= 400:
            raise AppError("tool_execution_failed", f"HTTP {response.status_code} from {urlparse(url).hostname}", 502)
        raw = response.content[: max_bytes + 1]
        if len(raw) > max_bytes:
            raw = raw[:max_bytes]
            truncated = True
        else:
            truncated = False
        text = raw.decode("utf-8", errors="replace")
        return {"url": url, "status": response.status_code, "method": method,
                "content_type": response.headers.get("content-type", ""),
                "truncated": truncated, "content": text}


# Keep this list beside the implementation it documents.  The runtime's
# ``HANDLERS`` set remains the authority for what can execute.
HANDLER_CATALOG: list[dict[str, Any]] = [
    {
        "name": "workspace.list",
        "label": "List workspace files",
        "group": "Workspace",
        "description": "List files and subdirectories in the guarded workspace; use before reading or writing a path.",
        "arguments": ["path"],
    },
    {
        "name": "workspace.read",
        "label": "Read a workspace file",
        "group": "Workspace",
        "description": "Read a UTF-8 file from the guarded workspace with an optional character limit.",
        "arguments": ["path", "max_chars"],
    },
    {
        "name": "workspace.write",
        "label": "Write a workspace file",
        "group": "Workspace",
        "description": "Create or overwrite a UTF-8 file inside the guarded workspace.",
        "arguments": ["path", "content"],
    },
    {
        "name": "research.lookup",
        "label": "Look up research notes",
        "group": "Research",
        "description": "Return structured offline working notes for a topic; useful for a quick demonstrative research pass.",
        "arguments": ["query", "context"],
    },
    {
        "name": "data.analyze",
        "label": "Analyze tabular data",
        "group": "Data",
        "description": "Summarize the shape, columns and numeric ranges of JSON tabular data.",
        "arguments": ["data", "question"],
    },
    {
        "name": "text.summarize",
        "label": "Summarize text",
        "group": "Text",
        "description": "Create a short extractive summary of supplied text as up to twelve bullet points.",
        "arguments": ["text", "max_points"],
    },
    {
        "name": "text.outline",
        "label": "Build an outline",
        "group": "Text",
        "description": "Turn a topic or supplied text into a concise outline for a chosen audience.",
        "arguments": ["topic", "text", "audience"],
    },
    {
        "name": "datetime.now",
        "label": "Current date and time",
        "group": "Time",
        "description": "Return the current UTC ISO timestamp, date and weekday.",
        "arguments": [],
    },
    {
        "name": "json.transform",
        "label": "Transform JSON",
        "group": "Data",
        "description": "Run a small JSON operation: keys, length or pretty-print.",
        "arguments": ["value", "operation"],
    },
    {
        "name": "artifact.write",
        "label": "Write a run artifact",
        "group": "Artifacts",
        "description": "Save a text artifact into the current run's guarded artifact directory.",
        "arguments": ["name", "content", "media_type"],
    },
    {
        "name": "http.fetch",
        "label": "Fetch an allowlisted URL",
        "group": "Integration",
        "description": "Call an allowlisted HTTP endpoint using static tool config. Credentials stay in ${ENV_VAR} headers.",
        "arguments": ["url", "params", "body", "json"],
    },
    {
        "name": "web.fetch",
        "label": "Fetch a web page",
        "group": "Integration",
        "description": "Fetch an allowlisted public web page; same guarded behaviour as http.fetch.",
        "arguments": ["url", "params", "body", "json"],
    },
]
