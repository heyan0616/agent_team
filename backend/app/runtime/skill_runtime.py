"""Skill runtime: validation, progressive-disclosure metadata and safe execution.

Three execution modes are intentionally separate:

* ``instructions`` — prompt-only skill; the executor injects the playbook.
* ``inline`` — a tiny Python function (``run(args)``) executed in a child
  process with a restricted import table, safe builtins, a memory cap, CPU
  limit and hard wall-clock timeout.  It cannot open files or the network.
* ``handler`` — a trusted server-side function from the audited registry.

Inline scripts are for small, pure transformations.  Anything needing I/O,
network, secrets or third-party packages belongs in a reviewed handler.
"""
from __future__ import annotations

import ast
import asyncio
import base64
import binascii
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

try:  # POSIX only — Windows uses a Job Object in the child harness instead.
    import resource
except ImportError:  # pragma: no cover - exercised on Windows
    resource = None  # type: ignore[assignment]

import jsonschema

from app.core.errors import AppError
from app.domain.models import Actor, StepStatus

# Modules that have no filesystem, process, network or native-code escape
# hatch.  Any I/O-style module (os, sys, io, pathlib, subprocess, socket,
# urllib, importlib, builtins...) is deliberately absent.
SAFE_IMPORTS: frozenset[str] = frozenset({
    "math", "statistics", "decimal", "fractions", "json", "re", "datetime",
    "collections", "itertools", "functools", "operator", "textwrap", "string",
    "unicodedata", "base64", "binascii", "hashlib", "hmac", "csv", "random",
    "uuid", "zoneinfo", "html", "typing", "dataclasses", "enum",
})

SAFE_BUILTIN_NAMES: frozenset[str] = frozenset({
    "abs", "all", "any", "bool", "bytes", "chr", "dict", "divmod", "enumerate",
    "filter", "float", "format", "frozenset", "hash", "hex", "int", "isinstance",
    "len", "list", "map", "max", "min", "next", "oct", "ord", "pow", "print",
    "range", "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum",
    "tuple", "zip", "Exception", "ValueError", "TypeError", "KeyError", "IndexError",
    "ZeroDivisionError", "StopIteration", "ArithmeticError", "UnicodeError",
    "OverflowError", "RuntimeError",
})

SKILL_FILE_ROOTS = ("references", "scripts", "assets")
MAX_FILE_BYTES = 256 * 1024
MAX_INLINE_SOURCE = 64 * 1024
MAX_TIMEOUT_SECONDS = 30
INLINE_MEMORY_LIMIT = 384 * 1024 * 1024


def _inline_process_env() -> dict[str, str]:
    """Return the small environment the isolated inline-skill child needs."""
    if sys.platform == "win32":
        # Python needs SystemRoot for its Windows runtime; the previous
        # POSIX-only PATH/LANG values made the child fail before user code.
        names = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "TEMP", "TMP")
        return {name: os.environ[name] for name in names if name in os.environ}
    return {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}


def normalize_skill_path(value: str) -> str:
    """Return a canonical POSIX path under references/, scripts/ or assets/."""
    raw = str(value or "").replace("\\", "/").strip()
    if not raw:
        raise ValueError("File path is empty")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise ValueError("File paths must be relative to the skill root")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise ValueError("File path may not contain '..'")
    root = parts[0]
    if root not in SKILL_FILE_ROOTS:
        raise ValueError("Files must be under references/, scripts/ or assets/")
    if len(parts) < 2:
        raise ValueError("A file path needs a name inside the folder")
    return "/".join(parts)


def inline_source_issues(source: str) -> list[str]:
    """Static guard for inline Python.  This is defence-in-depth, not a jail."""
    issues: list[str] = []
    if len(source) > MAX_INLINE_SOURCE:
        issues.append(f"Inline code exceeds {MAX_INLINE_SOURCE // 1024} KB")
    try:
        tree = ast.parse(source or "")
    except SyntaxError as exc:
        return [f"Python syntax error: {exc.msg} (line {exc.lineno or '?'})"]

    class Guard(ast.NodeVisitor):
        def visit_Import(self, node: ast.Import) -> None:  # noqa: N802
            for alias in node.names:
                if alias.name not in SAFE_IMPORTS:
                    issues.append(f"Import '{alias.name}' is not allowed in inline skills")
            # do not recurse: nothing else in an import needs checking

        def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
            if node.level:
                issues.append("Relative imports are not allowed in inline skills")
            elif not node.module or node.module not in SAFE_IMPORTS:
                issues.append(f"Import '{node.module or ''}' is not allowed in inline skills")

        def visit_Attribute(self, node: ast.Attribute) -> None:  # noqa: N802
            if node.attr.startswith("_"):
                issues.append(f"Access to private attribute '.{node.attr}' is not allowed")
            self.generic_visit(node)

        def visit_Name(self, node: ast.Name) -> None:  # noqa: N802
            if node.id.startswith("__"):
                issues.append(f"Name '{node.id}' is not allowed in inline skills")

    Guard().visit(tree)
    # Run without executing anything to validate code objects.
    try:
        compile(tree, "skill_inline.py", "exec")
    except (SyntaxError, ValueError) as exc:
        issues.append(f"Python compile error: {exc}")
    return issues


_HARNESS_SOURCE = r'''
import builtins
import json
import sys
import traceback
from pathlib import Path

JOB_HANDLE = None


def _install_windows_job(timeout_seconds):
    """Create and bind a Windows Job Object before any user code runs.

    This is trusted harness code.  It runs before the entrypoint is read or
    executed.  Any failure is reported to the parent (which maps it to
    runtime_unavailable) instead of allowing unconstrained execution.
    """
    try:
        import win32job
        import win32process
    except Exception as exc:  # pywin32 is an optional, Windows-only dependency
        return "pywin32 is unavailable: " + repr(exc)

    job = None
    try:
        job = win32job.CreateJobObject(None, "")
        job_class = getattr(win32job, "JobObjectExtendedLimitInformation", 9)
        info = win32job.QueryInformationJobObject(job, job_class)
        basic = info["BasicLimitInformation"]
        flags = int(basic.get("LimitFlags") or 0)
        # JOB_OBJECT_LIMIT_JOB_TIME | PROCESS_MEMORY | JOB_MEMORY | KILL_ON_JOB_CLOSE
        flags |= 0x4 | 0x100 | 0x200 | 0x2000
        basic["LimitFlags"] = flags
        basic["PerJobUserTimeLimit"] = int(timeout_seconds) * 10000000
        info["ProcessMemoryLimit"] = 384 * 1024 * 1024
        info["JobMemoryLimit"] = 384 * 1024 * 1024
        win32job.SetInformationJobObject(job, job_class, info)
        win32job.AssignProcessToJobObject(job, win32process.GetCurrentProcess())
    except Exception as exc:
        if job is not None:
            try:
                job.Close()
            except Exception:
                pass
        return "Windows Job Object setup failed: " + repr(exc)

    global JOB_HANDLE
    # Hold the handle for the lifetime of this process.  When the harness
    # exits (normally or by a parent-enforced kill), Windows closes the handle
    # and terminates any descendants still in the job.
    JOB_HANDLE = job
    return ""


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level != 0 or name not in ALLOWED_IMPORTS:
        raise ImportError("Import not allowed in inline skill: " + str(name))
    return builtins.__import__(name, globals, locals, fromlist, level)


def _safe_builtins():
    values = {}
    for key in SAFE_BUILTIN_NAMES:
        if hasattr(builtins, key):
            values[key] = getattr(builtins, key)
    values["__import__"] = _safe_import
    return values


def _error_payload(exc):
    return "__SKILL_ERROR__:" + type(exc).__name__ + ": " + str(exc)


def main():
    global ALLOWED_IMPORTS, SAFE_BUILTIN_NAMES
    if len(sys.argv) != 5:
        print("harness requires <entrypoint> <allowed-imports-json> <allowed-builtins-json> <timeout>")
        return 2
    entry = Path(sys.argv[1])
    ALLOWED_IMPORTS = set(json.loads(sys.argv[2]))
    SAFE_BUILTIN_NAMES = set(json.loads(sys.argv[3]))
    real_stdout = sys.stdout
    if sys.platform == "win32":
        job_error = _install_windows_job(float(sys.argv[4]))
        if job_error:
            print("__SKILL_UNAVAILABLE__:" + job_error)
            return 3
    sys.stdout = sys.stderr
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            raise TypeError("run(args) receives a JSON object")
        source = entry.read_text(encoding="utf-8")
        code = compile(source, str(entry), "exec")
        namespace = {"__builtins__": _safe_builtins(), "__name__": "__skill__"}
        exec(code, namespace)
        function = namespace.get("run")
        if not callable(function):
            raise TypeError("The entrypoint must define run(args)")
        result = function(payload)
        # Force serialisation inside the sandbox so errors are reported cleanly.
        text = json.dumps(result, ensure_ascii=False)
        sys.stdout = real_stdout
        print("__SKILL_OK__:" + text)
        return 0
    except BaseException as exc:  # noqa: BLE001 - report any user-code failure
        traceback.print_exc(file=sys.stderr)
        sys.stdout = real_stdout
        print(_error_payload(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


@dataclass
class SkillHandler:
    id: str
    label: str
    description: str
    input_schema: dict[str, Any]
    example: dict[str, Any]
    function: Callable[[dict[str, Any]], Any] = field(repr=False)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "input_schema": self.input_schema,
            "example": self.example,
        }


HANDLERS: dict[str, SkillHandler] = {}


def skill_handler(*, id: str, label: str, description: str,
                  input_schema: dict[str, Any], example: dict[str, Any]):
    """Register a trusted, audited Python handler for ``execution.mode=handler``."""

    def decorate(function: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], Any]:
        if id in HANDLERS:
            raise RuntimeError(f"Duplicate skill handler id: {id}")
        HANDLERS[id] = SkillHandler(id, label, description, input_schema, example, function)
        return function

    return decorate


# ── Built-in handlers (pure, dependency-free; extend here in reviewed PRs) ──


@skill_handler(
    id="text.keyword_frequency",
    label="Text · keyword frequency",
    description="Count the most frequent terms in a passage. Useful for briefs and research notes.",
    input_schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to analyse", "minLength": 1},
            "top_n": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20},
        },
        "required": ["text"],
    },
    example={"text": "Agents plan, act and check their work.", "top_n": 5},
)
def keyword_frequency(args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("text") or "")
    top_n = max(1, min(20, int(args.get("top_n") or 5)))
    terms = re.findall(r"[a-z0-9][a-z0-9'_-]+|[\u4e00-\u9fff]", text.lower())
    counts: dict[str, int] = {}
    for term in terms:
        counts[term] = counts.get(term, 0) + 1
    top = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top_n]
    return {
        "total_terms": len(terms),
        "unique_terms": len(counts),
        "top_terms": [{"term": term, "count": count} for term, count in top],
    }


@skill_handler(
    id="text.markdown_outline",
    label="Markdown · heading outline",
    description="Extract headings from Markdown to turn notes into a structured outline.",
    input_schema={
        "type": "object",
        "properties": {
            "markdown": {"type": "string", "description": "Markdown document", "minLength": 1},
            "max_items": {"type": "integer", "default": 30, "minimum": 1, "maximum": 200},
        },
        "required": ["markdown"],
    },
    example={"markdown": "# Launch brief\n\n## Audience\n\n## Channels", "max_items": 30},
)
def markdown_outline(args: dict[str, Any]) -> dict[str, Any]:
    markdown = str(args.get("markdown") or "")
    limit = max(1, min(200, int(args.get("max_items") or 30)))
    headings = []
    for line_no, line in enumerate(markdown.splitlines(), start=1):
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if match:
            headings.append({"level": len(match.group(1)), "title": match.group(2), "line": line_no})
    return {"count": len(headings), "items": headings[:limit]}


@skill_handler(
    id="data.csv_profile",
    label="CSV · profile columns",
    description="Summarise a small CSV: row count, columns and missing cells per column.",
    input_schema={
        "type": "object",
        "properties": {
            "csv": {"type": "string", "description": "CSV text with a header row", "minLength": 1},
            "delimiter": {"type": "string", "default": ",", "minLength": 1, "maxLength": 1},
        },
        "required": ["csv"],
    },
    example={"csv": "name,role\nAda,Lead\nLin,Reviewer\n", "delimiter": ","},
)
def csv_profile(args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("csv") or "")
    delimiter = str(args.get("delimiter") or ",")
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    columns = list(reader.fieldnames or [])
    rows = list(reader)
    missing = {column: 0 for column in columns}
    for row in rows:
        for column in columns:
            if not str(row.get(column) or "").strip():
                missing[column] += 1
    return {"rows": len(rows), "columns": columns, "missing": missing}


# ── Runtime ──────────────────────────────────────────────────────────────


def skill_tool_name(slug: str) -> str:
    """Name of the synthetic tool exposed to an agent for executable skills."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", slug or "skill").strip("_") or "skill"
    return f"skill__{cleaned}"


class SkillRuntime:
    """Deterministic, server-side skill validation and execution service."""

    def __init__(self, platform: Any):
        self.platform = platform

    def handlers(self) -> list[dict[str, Any]]:
        return [handler.public() for handler in HANDLERS.values()]

    # ── validation ──────────────────────────────────────────────────────

    @staticmethod
    def _data(skill: Any) -> dict[str, Any]:
        if hasattr(skill, "model_dump"):
            return skill.model_dump(mode="json")
        return dict(skill or {})

    def validate(self, skill: Any) -> dict[str, Any]:
        data = self._data(skill)
        issues: list[dict[str, Any]] = []

        def add(severity: str, message: str, target: str = "skill") -> None:
            issues.append({"severity": severity, "message": message, "target": target})

        slug = str(data.get("slug") or "")
        if slug and not re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", slug):
            add("error", "Skill name must use lowercase letters, digits and single hyphens.", "slug")
        if len(slug) > 64:
            add("error", "Skill name must be 64 characters or fewer.", "slug")
        description = str(data.get("description") or "").strip()
        if not description:
            add("error", "Description is required: say what the skill does and when to use it.", "description")
        elif len(description) > 1024:
            add("error", "Description must be 1024 characters or fewer (Agent Skills spec).", "description")
        if len(str(data.get("compatibility") or "")) > 500:
            add("error", "Compatibility must be 500 characters or fewer.", "compatibility")
        metadata = data.get("metadata") or {}
        if not isinstance(metadata, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in metadata.items()):
            add("error", "Metadata must be a string-to-string map.", "metadata")
        instructions = str(data.get("instructions") or "")
        if not instructions.strip():
            add("warning", "The playbook is empty. Add step-by-step guidance for the agent.", "instructions")
        if len(instructions.splitlines()) > 500:
            add("warning", "The playbook is longer than 500 lines; consider moving details into references/.", "instructions")

        files = data.get("files") or []
        script_paths: set[str] = set()
        seen: set[str] = set()
        for index, item in enumerate(files):
            raw_path = str((item or {}).get("path") or "")
            target = raw_path or f"files[{index}]"
            try:
                path = normalize_skill_path(raw_path)
            except ValueError as exc:
                add("error", str(exc), target)
                continue
            if path in seen:
                add("error", f"Duplicate file path: {path}", path)
            seen.add(path)
            if path.startswith("scripts/") and path.endswith(".py"):
                script_paths.add(path)
            content = str((item or {}).get("content") or "")
            encoding = str((item or {}).get("encoding") or "utf-8")
            if encoding not in ("utf-8", "base64"):
                add("error", "File encoding must be 'utf-8' or 'base64'.", path)
            elif encoding == "base64":
                if path.startswith("scripts/"):
                    add("error", "Python scripts must be UTF-8 text; base64 is only for assets and references.", path)
                try:
                    raw = base64.b64decode(content, validate=True)
                except (binascii.Error, ValueError):
                    add("error", f"{path} is not valid base64 content.", path)
                else:
                    if len(raw) > MAX_FILE_BYTES:
                        add("error", f"{path} exceeds the {MAX_FILE_BYTES // 1024} KB per-file limit.", path)
            elif len(content.encode("utf-8")) > MAX_FILE_BYTES:
                add("error", f"{path} exceeds the {MAX_FILE_BYTES // 1024} KB per-file limit.", path)

        execution = data.get("execution") or {}
        mode = execution.get("mode") or "instructions"
        if mode not in ("instructions", "inline", "handler"):
            add("error", f"Unknown execution mode: {mode}", "execution.mode")
        elif mode == "inline":
            entry = str(execution.get("entrypoint") or "")
            if not entry:
                add("error", "Choose a Python entrypoint for inline execution.", "execution.entrypoint")
            else:
                try:
                    entry = normalize_skill_path(entry)
                except ValueError as exc:
                    add("error", str(exc), "execution.entrypoint")
                else:
                    if not entry.endswith(".py"):
                        add("error", "Inline entrypoints must be Python files under scripts/.", "execution.entrypoint")
                    entry_item = next(
                        (item for item in files
                         if str((item or {}).get("path") or "").replace("\\", "/") == entry),
                        None,
                    )
                    if entry_item is None:
                        add("error", f"Entrypoint {entry} is not one of this skill's files.", "execution.entrypoint")
                    elif str(entry_item.get("encoding") or "utf-8") != "utf-8":
                        add("error", "Inline entrypoints must be UTF-8 text.", "execution.entrypoint")
                    else:
                        source = str(entry_item.get("content") or "")
                        for issue in inline_source_issues(source):
                            add("error", issue, entry)
        elif mode == "handler":
            handler = str(execution.get("handler") or "")
            if not handler:
                add("error", "Choose a backend handler for this skill.", "execution.handler")
            elif handler not in HANDLERS:
                add("error", f"Unknown skill handler: {handler}", "execution.handler")
        timeout = execution.get("timeout_seconds", 8)
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_TIMEOUT_SECONDS:
            add("error", f"Timeout must be between 1 and {MAX_TIMEOUT_SECONDS} seconds.", "execution.timeout_seconds")
        schema = execution.get("input_schema") or {"type": "object", "properties": {}}
        if not isinstance(schema, dict) or schema.get("type", "object") != "object":
            add("error", "Input schema must be a JSON Schema object.", "execution.input_schema")
        else:
            try:
                jsonschema.Draft202012Validator.check_schema(schema)
            except jsonschema.SchemaError as exc:
                add("error", f"Invalid input schema: {exc.message}", "execution.input_schema")

        errors = [issue for issue in issues if issue["severity"] == "error"]
        warnings = [issue for issue in issues if issue["severity"] == "warning"]
        return {"valid": not errors, "errors": errors, "warnings": warnings, "issues": issues}

    # ── execution ───────────────────────────────────────────────────────

    def _result(self, *, ok: bool, mode: str, result: Any = None, error: str = "",
                logs: str = "", started: float, code: str = "") -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": ok, "mode": mode, "duration_ms": int((time.perf_counter() - started) * 1000),
            "result": result, "logs": logs[-4000:],
        }
        if not ok:
            payload["error"] = error or "Skill execution failed"
            if code:
                payload["code"] = code
        return payload

    async def run(
        self, skill: Any, arguments: dict[str, Any] | None = None,
        *, enforce_schema: bool = True,
    ) -> dict[str, Any]:
        """Execute a skill and return a UI-friendly, JSON-serialisable result.

        This method reports user-code failures as ``ok: false`` instead of
        raising; malformed API payloads are handled by the route layer.
        """
        started = time.perf_counter()
        data = self._data(skill)
        execution = data.get("execution") or {}
        mode = str(execution.get("mode") or "instructions")
        args = arguments if isinstance(arguments, dict) else {}
        if arguments is not None and not isinstance(arguments, dict):
            return self._result(ok=False, mode=mode, error="Arguments must be a JSON object.",
                                started=started, code="invalid_arguments")

        if mode == "instructions":
            return self._result(ok=False, mode=mode, started=started, code="not_executable",
                                error="This is a prompt-only skill. Switch to Inline Python or a backend handler to run it.")
        if mode not in ("inline", "handler"):
            return self._result(ok=False, mode=mode, started=started, code="execution_mismatch",
                                error=f"Unknown execution mode: {mode}")

        schema = execution.get("input_schema")
        if enforce_schema and isinstance(schema, dict) and schema:
            if schema.get("type", "object") != "object":
                return self._result(ok=False, mode=mode, started=started, code="invalid_schema",
                                    error="Skill input schema must have type object.")
            try:
                jsonschema.validate(instance=args, schema=schema)
            except jsonschema.ValidationError as exc:
                return self._result(ok=False, mode=mode, started=started, code="invalid_arguments",
                                    error=f"Invalid arguments: {exc.message}")
            except jsonschema.SchemaError as exc:
                return self._result(ok=False, mode=mode, started=started, code="invalid_schema",
                                    error=f"Invalid input schema: {exc.message}")

        if mode == "handler":
            handler = HANDLERS.get(str(execution.get("handler") or ""))
            if handler is None:
                return self._result(ok=False, mode=mode, started=started, code="unknown_handler",
                                    error=f"Unknown skill handler: {execution.get('handler')}")
            try:
                result = handler.function(args)
            except Exception as exc:  # noqa: BLE001 - show the author a useful error
                return self._result(ok=False, mode=mode, started=started, code="handler_error",
                                    error=f"{type(exc).__name__}: {exc}")
            try:
                json.dumps(result)
            except TypeError as exc:
                return self._result(ok=False, mode=mode, started=started, code="non_serializable_result",
                                    error=f"Handler result is not JSON serialisable: {exc}")
            return self._result(ok=True, mode=mode, result=result, started=started)

        return await self._run_inline(data, args, started)

    async def run_for_agent(
        self,
        run_id: str,
        skill: Any,
        arguments: dict[str, Any] | None = None,
        *,
        parent_step_id: str | None = None,
        node_id: str = "",
        round_index: int | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """Run an executable skill for an agent and record an auditable step.

        Normal tools go through ``ToolRuntime.execute`` and leave a ``tool``
        step in the run timeline.  Skill tools are executed by the skill
        runtime, so they need the same start/finish bookkeeping here.
        """
        from app.runtime.tool_runtime import _clip_value

        run_manager = self.platform.run_manager
        data = self._data(skill)
        skill_slug = str(data.get("slug") or data.get("id") or "")
        skill_name = str(data.get("name") or skill_slug or "Skill")
        args = arguments if isinstance(arguments, dict) else {}
        max_chars = int(self.platform.config.get("runtime.max_inline_payload_chars", 8000))
        actor = Actor(type="tool", id=str(data.get("id") or ""), name=skill_name)
        step = await run_manager.start_step(
            run_id,
            name=f"Skill · {skill_name}",
            step_type="tool",
            node_id=node_id,
            parent_step_id=parent_step_id,
            actor=actor,
            input={"skill": skill_slug, "arguments": _clip_value(args, max_chars)},
            round_index=round_index,
            task_id=task_id,
        )
        await run_manager.gate(run_id)
        result = await self.run(skill, arguments)
        if result.get("ok"):
            run_manager.finish_step(
                run_id,
                step.id,
                StepStatus.COMPLETED,
                output={"result": _clip_value(result.get("result"), max_chars)},
                summary=f"Skill completed: {skill_name}",
            )
        else:
            run_manager.finish_step(
                run_id,
                step.id,
                StepStatus.FAILED,
                error=str(result.get("error") or "Skill execution failed"),
                summary=f"Skill failed: {skill_name}",
            )
        return result

    async def _run_inline(self, data: dict[str, Any], args: dict[str, Any], started: float) -> dict[str, Any]:
        execution = data.get("execution") or {}
        entry = str(execution.get("entrypoint") or "")
        try:
            entry = normalize_skill_path(entry)
        except ValueError as exc:
            return self._result(ok=False, mode="inline", started=started, code="invalid_entrypoint", error=str(exc))
        if not entry.endswith(".py"):
            return self._result(ok=False, mode="inline", started=started, code="invalid_entrypoint",
                                error="Inline entrypoints must be Python files under scripts/.")
        item = next((f for f in (data.get("files") or [])
                     if str(f.get("path") or "").replace("\\", "/") == entry), None)
        if item is None:
            return self._result(ok=False, mode="inline", started=started, code="missing_entrypoint",
                                error=f"Entrypoint {entry} is not in this skill's files.")
        source = str(item.get("content") or "")
        issues = inline_source_issues(source)
        if issues:
            return self._result(ok=False, mode="inline", started=started, code="invalid_source",
                                error="; ".join(issues[:6]))
        try:
            timeout = int(execution.get("timeout_seconds") or 8)
        except (TypeError, ValueError):
            timeout = 8
        timeout = max(1, min(MAX_TIMEOUT_SECONDS, timeout))

        payload = json.dumps(args, ensure_ascii=False).encode("utf-8")
        with tempfile.TemporaryDirectory(prefix="nexus-skill-") as folder:
            root = Path(folder)
            entry_path = root / "entry.py"
            harness_path = root / "harness.py"
            entry_path.write_text(source, encoding="utf-8")
            harness_path.write_text(_HARNESS_SOURCE, encoding="utf-8")

            child_kwargs: dict[str, Any] = {}
            if sys.platform == "win32":
                child_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            else:
                if resource is None:  # pragma: no cover - only unusual platforms
                    return self._result(ok=False, mode="inline", started=started, code="runtime_unavailable",
                                        error="No supported resource-limit mechanism is available.")

                def _limit() -> None:  # pragma: no cover - runs in the child before exec
                    # RLIMIT_AS cannot be lowered reliably on macOS (it raises
                    # ValueError even below the current usage), which is why
                    # these were best-effort historically.  Windows does not
                    # take this path: its Job Object binding is fail-closed.
                    try:
                        resource.setrlimit(resource.RLIMIT_CPU, (timeout, timeout))
                    except (ValueError, OSError):
                        pass
                    try:
                        resource.setrlimit(
                            resource.RLIMIT_AS, (INLINE_MEMORY_LIMIT, INLINE_MEMORY_LIMIT)
                        )
                    except (ValueError, OSError):
                        pass

                child_kwargs["start_new_session"] = True
                child_kwargs["preexec_fn"] = _limit

            try:
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-X", "utf8", "-I", str(harness_path), str(entry_path),
                    json.dumps(sorted(SAFE_IMPORTS)), json.dumps(sorted(SAFE_BUILTIN_NAMES)),
                    str(timeout),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, cwd=folder, env=_inline_process_env(),
                    **child_kwargs,
                )
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                return self._result(ok=False, mode="inline", started=started, code="runtime_unavailable",
                                    error=f"Could not start the Python sandbox: {exc}")
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(payload), timeout=timeout + 1.0)
            except asyncio.TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                try:
                    stdout, stderr = await process.communicate()
                except Exception:  # pragma: no cover
                    stdout, stderr = b"", b""
                return self._result(ok=False, mode="inline", started=started, code="timeout",
                                    error=f"Execution timed out after {timeout}s", logs=self._decode(stderr))
            logs = self._decode(stderr)
            out = self._decode(stdout).strip()
            if out.startswith("__SKILL_UNAVAILABLE__:"):
                return self._result(ok=False, mode="inline", started=started, code="runtime_unavailable",
                                    error=out[len("__SKILL_UNAVAILABLE__:"):].strip(), logs=logs)
            if out.startswith("__SKILL_OK__:"):
                try:
                    result = json.loads(out[len("__SKILL_OK__:"):])
                except json.JSONDecodeError as exc:
                    return self._result(ok=False, mode="inline", started=started, code="invalid_result",
                                        error=f"Result could not be decoded: {exc}", logs=logs)
                return self._result(ok=True, mode="inline", result=result, logs=logs, started=started)
            if out.startswith("__SKILL_ERROR__:"):
                return self._result(ok=False, mode="inline", started=started, code="execution_failed",
                                    error=out[len("__SKILL_ERROR__:"):].strip(), logs=logs)
            detail = logs.strip().splitlines()[-1] if logs.strip() else "The script produced no result."
            return self._result(ok=False, mode="inline", started=started, code="execution_failed",
                                error=f"Execution failed (exit {process.returncode}): {detail}", logs=logs)

    @staticmethod
    def _decode(blob: bytes | None) -> str:
        return (blob or b"").decode("utf-8", "replace")


def require_skill_or_422(skill: Any) -> None:
    """Convenience for route code."""
    if skill is None:
        raise AppError("validation_error", "Skill payload is required", 422)
