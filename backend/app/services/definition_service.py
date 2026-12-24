"""Definition registry service: CRUD, safe duplication, impact checks, seeds."""
from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.errors import AppError, conflict, not_found
from app.core.utils import slugify, utcnow
from app.domain.models import (
    TemplatePack,
)
from app.seed_data import (
    agents_seed,
    hives_seed,
    skills_seed,
    templates_seed,
    tools_seed,
    workflows_seed,
)

logger = logging.getLogger("nexus.definitions")

KINDS = ["agents", "skills", "tools", "workflows", "hives", "schedules", "templates"]
DEF_KINDS = {"agents", "skills", "tools", "workflows", "hives"}
SINGULAR = {
    "agents": "agent", "skills": "skill", "tools": "tool", "workflows": "workflow",
    "hives": "hive", "schedules": "schedule", "templates": "template",
}


class DefinitionService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self.store = platform.defs
        self._seed_path = platform.workspace / ".nexus_seeded"

    # ── listing / reading ────────────────────────────────────────────────

    def list(self, kind: str, *, search: str | None = None, tag: str | None = None,
             enabled: bool | None = None, category: str | None = None,
             template_kind: str | None = None) -> list[Any]:
        self._check(kind)
        items = list(self.store.list(kind))
        if search:
            needle = search.strip().lower()
            items = [i for i in items if needle in json.dumps(i.model_dump(mode="json"), default=str).lower()]
        if tag:
            items = [i for i in items if tag in (getattr(i, "tags", None) or [])]
        if category:
            items = [i for i in items if getattr(i, "category", "") == category]
        if kind == "templates" and template_kind:
            items = [i for i in items if getattr(i, "template_type", "") == template_kind]
        if enabled is not None and kind in ("agents", "skills", "tools"):
            items = [i for i in items if bool(getattr(i, "enabled", True)) == enabled]
        if enabled is not None and kind in ("workflows", "hives"):
            want = "published" if enabled else "draft"
            items = [i for i in items if getattr(i, "status", "") == want]
        # Newest definitions first normally; templates keep curated order.
        if kind != "templates":
            items.sort(key=lambda i: getattr(i, "updated_at", None) or getattr(i, "created_at", None), reverse=True)
        return items

    def get(self, kind: str, ident: str, *, by_slug: bool = False) -> Any:
        self._check(kind)
        if kind == "templates":
            return self._template(ident)
        model = self.store.get(kind, ident) if not by_slug else self.store.by_slug(kind, ident)
        if model is None:
            raise not_found(SINGULAR[kind], ident)
        return model

    def _template(self, ident: str) -> TemplatePack:
        for tpl in self.store.list("templates"):
            if tpl.id == ident or tpl.name == ident:
                return tpl
        raise not_found("template", ident)

    # ── writing ─────────────────────────────────────────────────────────

    def create(self, kind: str, payload: BaseModel | dict[str, Any]) -> Any:
        self._check_definition(kind)
        try:
            return self.store.create(kind, payload)
        except ValidationError as exc:
            raise _validation_error(exc) from exc

    def update(self, kind: str, ident: str, patch: BaseModel | dict[str, Any]) -> Any:
        self._check_definition(kind)
        if isinstance(patch, BaseModel):
            patch = patch.model_dump(exclude_unset=True)
        try:
            return self.store.update(kind, ident, patch)
        except ValidationError as exc:
            raise _validation_error(exc) from exc

    def duplicate(self, kind: str, ident: str) -> Any:
        self._check_definition(kind)
        original = self.get(kind, ident)
        data = original.model_dump(mode="json")
        data.pop("id", None)
        data.pop("created_at", None)
        data.pop("updated_at", None)
        data["name"] = f"{data.get('name', 'Untitled')} Copy"
        base_slug = (data.get("slug") or original.slug) if hasattr(original, "slug") else slugify(data["name"])
        existing = {getattr(m, "slug", None) for m in self.store.list(kind)}
        slug = f"{base_slug}-copy"
        n = 2
        while slug in existing:
            slug = f"{base_slug}-copy-{n}"
            n += 1
        data["slug"] = slug
        if kind in ("workflows", "hives"):
            data["status"] = "draft"
        if kind == "agents":
            data["enabled"] = False
        if kind == "tools":
            data["enabled"] = False
        if kind == "skills":
            data["version"] = "1.0.0"
        return self.store.create(kind, data)

    def impact(self, kind: str, ident: str) -> list[dict[str, Any]]:
        """Return a list of references that would be left dangling."""
        self._check_definition(kind)
        target = self.get(kind, ident)
        refs: list[dict[str, Any]] = []

        def add(ref_kind: str, item: Any, field: str) -> None:
            refs.append({
                "kind": ref_kind, "id": item.id, "name": item.name,
                "slug": getattr(item, "slug", ""), "field": field,
            })

        if kind == "agents":
            slug = target.slug
            for hive in self.store.list("hives"):
                if hive.coordinator == slug:
                    add("hives", hive, "coordinator")
                if any(m.agent == slug for m in hive.members):
                    add("hives", hive, "members")
                if hive.collaboration.reviewer == slug:
                    add("hives", hive, "collaboration.reviewer")
                if hive.collaboration.final_aggregator == slug:
                    add("hives", hive, "collaboration.final_aggregator")
            for wf in self.store.list("workflows"):
                if any(n.agent == slug for n in wf.nodes):
                    add("workflows", wf, "nodes.agent")
        elif kind == "skills":
            for agent in self.store.list("agents"):
                if target.slug in (agent.skills or []):
                    add("agents", agent, "skills")
        elif kind == "tools":
            for agent in self.store.list("agents"):
                if target.slug in (agent.tools or []):
                    add("agents", agent, "tools")
            for wf in self.store.list("workflows"):
                if any(n.tool == target.slug for n in wf.nodes):
                    add("workflows", wf, "nodes.tool")
        elif kind in ("workflows", "hives"):
            target_type = "workflow" if kind == "workflows" else "hive"
            for sched in self.store.list("schedules"):
                if getattr(sched, "target_type", None) == target_type and getattr(sched, "target_id", None) == target.id:
                    add("schedules", sched, "target_id")
        return refs

    def delete(self, kind: str, ident: str, *, force: bool = False) -> Any:
        self._check_definition(kind)
        refs = self.impact(kind, ident) if not force else []
        if refs and not force:
            raise AppError(
                "resource_in_use",
                f"{SINGULAR[kind].capitalize()} '{self.get(kind, ident).name}' is still referenced ({len(refs)} references). Remove those references first or confirm force delete.",
                409,
                {"kind": kind, "id": ident, "references": refs},
            )
        return self.store.delete(kind, ident)

    # ── validation ──────────────────────────────────────────────────────

    def validate(self, kind: str, ident: str) -> dict[str, Any]:
        self._check_definition(kind)
        model = self.get(kind, ident)
        if kind == "workflows":
            return self.platform.workflow_engine.validate(model)
        if kind == "hives":
            return self.platform.hive_engine.validate(model)
        if kind == "skills":
            return self.platform.skill_runtime.validate(model)
        issues: list[dict[str, Any]] = []
        if kind == "agents":
            for slug in model.tools or []:
                if self.store.by_slug("tools", slug) is None:
                    issues.append({"severity": "warning", "message": f"Tool '{slug}' does not exist", "target": slug})
            for slug in model.skills or []:
                if self.store.by_slug("skills", slug) is None:
                    issues.append({"severity": "warning", "message": f"Skill '{slug}' does not exist", "target": slug})
            if not (model.system_prompt or "").strip():
                issues.append({"severity": "warning", "message": "No system prompt is configured; the agent will use a default behaviour."})
        if kind == "tools":
            handlers = set(self.platform.tool_runtime.toolbox.HANDLERS)
            config = model.config or {}
            if model.implementation_type == "builtin":
                if model.handler not in handlers:
                    issues.append({"severity": "error", "message": f"Unknown builtin handler '{model.handler}'", "target": "handler"})
            elif model.implementation_type == "http":
                if not str(config.get("url") or "").strip():
                    issues.append({"severity": "error", "message": "HTTP tools need a URL in config.url.", "target": "config.url"})
                if model.handler and model.handler not in ("http.fetch", "web.fetch"):
                    issues.append({"severity": "error", "message": "HTTP tools must use http.fetch or web.fetch.", "target": "handler"})
                if config.get("method") and str(config["method"]).upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"):
                    issues.append({"severity": "error", "message": "Unsupported HTTP method in config.method.", "target": "config.method"})
            elif model.implementation_type == "python":
                code = str(config.get("code") or "")
                if not code.strip():
                    issues.append({"severity": "error", "message": "Python tools need code in config.code; define a run(args) function.", "target": "config.code"})
                else:
                    from app.runtime.skill_runtime import inline_source_issues
                    for message in inline_source_issues(code)[:6]:
                        issues.append({"severity": "error", "message": message, "target": "config.code"})
                    import ast as _ast
                    try:
                        tree = _ast.parse(code)
                    except SyntaxError as exc:
                        issues.append({"severity": "error", "message": f"Python syntax error: {exc.msg}", "target": "config.code"})
                    else:
                        if not any(isinstance(node, _ast.FunctionDef) and node.name == "run" for node in tree.body):
                            issues.append({"severity": "error", "message": "Python tool code must define run(args).", "target": "config.code"})
            elif model.implementation_type == "mcp":
                if not str(config.get("server_id") or "").strip() or not str(config.get("tool_name") or "").strip():
                    issues.append({"severity": "error", "message": "MCP tools need config.server_id and config.tool_name.", "target": "config"})
                elif not any(server.id == config.get("server_id") for server in self.platform.mcp_service.list_servers()):
                    issues.append({"severity": "error", "message": f"MCP server '{config.get('server_id')}' was not found.", "target": "config.server_id"})
        errors = [i for i in issues if i["severity"] == "error"]
        return {"valid": not errors, "errors": errors, "warnings": [i for i in issues if i["severity"] == "warning"], "issues": issues}

    # ── tool testing ────────────────────────────────────────────────────

    async def test_tool(self, ident: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        tool = self.get("tools", ident)
        if not getattr(tool, "enabled", True):
            raise conflict("tool_disabled", "This tool is disabled")
        args = arguments or {}
        try:
            self._validate_schema(tool.input_schema or {"type": "object"}, args)
        except Exception as exc:
            raise AppError("validation_error", f"Arguments do not match the tool schema: {exc}", 422) from exc
        unsafe = (
            str(tool.permission) in ("write", "external_side_effect")
            or bool(tool.requires_approval)
        )
        if unsafe:
            return {
                "status": "approval_required",
                "message": f"This tool requires approval ({tool.permission}); it was not executed. Start a run to approve tool use in context.",
                "permission": str(tool.permission),
                "tool": {"id": tool.id, "name": tool.name, "slug": tool.slug},
            }
        runtime = self.platform.tool_runtime
        implementation = tool.implementation_type or "builtin"
        if implementation == "builtin":
            handler = tool.handler
            if not handler:
                raise conflict("tool_unavailable", "No handler is configured for this tool")
            if handler not in runtime.toolbox.HANDLERS:
                raise conflict("tool_unavailable", f"Unknown builtin handler '{handler}'")
            result = await runtime.toolbox.execute(
                handler, args, tool=tool.model_dump(mode="json"), run_id="tool-test", step_id=None
            )
        elif implementation == "http":
            handler = tool.handler or "http.fetch"
            if handler not in ("http.fetch", "web.fetch"):
                raise AppError("validation_error", "HTTP tools must use http.fetch or web.fetch.", 422)
            result = await runtime.toolbox.execute(
                handler, args, tool=tool.model_dump(mode="json"), run_id="tool-test", step_id=None
            )
        elif implementation == "python":
            result = await runtime.run_python_tool(tool.model_dump(mode="json"), args)
        elif implementation == "mcp":
            mcp_service = getattr(self.platform, "mcp_service", None)
            if mcp_service is None:
                raise AppError("mcp_unavailable", "MCP support is not configured on this platform.", 503)
            result = await mcp_service.call_tool_for_definition(tool.model_dump(mode="json"), args)
        else:
            raise AppError("tool_unavailable", f"Unsupported tool implementation '{implementation}'", 422)
        return {
            "ok": True, "result": result, "permission": str(tool.permission),
            "tool": {"id": tool.id, "name": tool.name, "slug": tool.slug},
        }

    def _validate_schema(self, schema: dict[str, Any], data: Any) -> None:
        import jsonschema

        cls = jsonschema.validators.validator_for(schema)
        cls.check_schema(schema)
        cls(schema).validate(data)

    # ── seeding / system counts ──────────────────────────────────────────

    def seed(self) -> dict[str, int]:
        """Write seed definitions into an empty workspace (idempotent)."""
        if not bool(self.platform.config.get("app.seed_demo", True)):
            return {}
        if self._seed_path.exists():
            return {}
        counts: dict[str, int] = {}
        for kind, items in (
            ("agents", agents_seed()), ("skills", skills_seed()), ("tools", tools_seed()),
            ("workflows", workflows_seed()), ("hives", hives_seed()),
        ):
            created = 0
            for item in items:
                if self.store.by_slug(kind, item["slug"]) is None:
                    try:
                        self.store.create(kind, item)
                        created += 1
                    except Exception:  # noqa: BLE001
                        logger.exception("Could not seed %s/%s", kind, item.get("slug"))
            counts[kind] = created
        if not self.store.list("templates"):
            self.store.replace_templates([TemplatePack.model_validate(t) for t in templates_seed()])
            counts["templates"] = len(self.store.list("templates"))
        self._seed_path.parent.mkdir(parents=True, exist_ok=True)
        self._seed_path.write_text(json.dumps({"seeded_at": utcnow().isoformat(), "counts": counts}, indent=2), encoding="utf-8")
        return counts

    def counts(self) -> dict[str, int]:
        return {k: len(self.store.list(k)) for k in ("agents", "skills", "tools", "workflows", "hives", "templates")}

    # ── helpers ─────────────────────────────────────────────────────────

    @staticmethod
    def _check(kind: str) -> None:
        if kind not in KINDS:
            raise not_found("resource_kind", kind)

    @staticmethod
    def _check_definition(kind: str) -> None:
        if kind not in DEF_KINDS:
            raise AppError("method_not_allowed", f"Definition kind '{kind}' is read-only or unsupported here", 405)


def _validation_error(exc: ValidationError) -> AppError:
    try:
        errors = exc.errors(include_url=False)
    except TypeError:  # pragma: no cover
        errors = exc.errors()
    cleaned = [{"loc": [str(x) for x in e.get("loc", [])], "msg": e.get("msg", ""), "type": e.get("type", "")} for e in errors]
    return AppError("validation_error", "The definition is invalid: " + "; ".join(f"{'.'.join(e['loc'])}: {e['msg']}" for e in cleaned[:5]), 422, {"errors": cleaned})
