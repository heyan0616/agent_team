from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel

from app.core.errors import AppError, conflict, not_found
from app.core.utils import new_id, slugify, utcnow
from app.domain.models import (
    Agent,
    Hive,
    Run,
    Schedule,
    Skill,
    TemplatePack,
    Tool,
    Workflow,
)

logger = logging.getLogger("nexus.repo")
M = TypeVar("M", bound=BaseModel)

KINDS: dict[str, type[BaseModel]] = {
    "agents": Agent,
    "skills": Skill,
    "tools": Tool,
    "workflows": Workflow,
    "hives": Hive,
    "schedules": Schedule,
    "templates": TemplatePack,
}
ID_PREFIX = {
    "agents": "agt",
    "skills": "skl",
    "tools": "tol",
    "workflows": "wf",
    "hives": "hive",
    "schedules": "sch",
    "templates": "tpl",
}
VERSIONED = {"agents", "workflows", "hives"}
# Skills use a semantic string version; schedules/templates are unversioned.


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class FilesystemDefinitionStore:
    """Human-readable YAML definitions with validation and optimistic version bump."""

    def __init__(self, workspace_dir: Path):
        self.root = Path(workspace_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        for folder in ("agents", "skills", "tools", "workflows", "hives", "schedules", "templates"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)

    # ── path helpers ─────────────────────────────────────────────────────

    def _path_for(self, kind: str, model: BaseModel) -> Path:
        data = model.model_dump()
        category = slugify(str(data.get("category") or "general"), "general")
        slug = data.get("slug") or slugify(str(data.get("name") or "item"))
        if kind == "skills":
            return self.root / "skills" / category / slug / "skill.yaml"
        return self.root / kind / category / f"{slug}.yaml"

    def _iter_files(self, kind: str) -> list[Path]:
        folder = self.root / kind
        if not folder.exists():
            return []
        if kind == "skills":
            return [p for p in folder.rglob("skill.yaml") if p.is_file()]
        if kind == "templates":
            return []
        return [p for p in folder.rglob("*.yaml") if p.is_file() and not p.name.startswith(".")]

    def _load(self, kind: str, path: Path) -> BaseModel | None:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return None
            if kind == "skills":
                md = path.parent / "SKILL.md"
                if md.exists() and not raw.get("instructions"):
                    raw["instructions"] = md.read_text(encoding="utf-8")
            model = KINDS[kind].model_validate(raw)
            if kind == "templates" and not model.id:
                model.id = new_id("tpl")
            return model
        except Exception as exc:  # noqa: BLE001 - malformed files should not kill boot
            logger.warning("Skipping invalid %s definition %s: %s", kind, path, exc)
            return None

    # ── public API ───────────────────────────────────────────────────────

    def list(self, kind: str) -> list[BaseModel]:
        self._check_kind(kind)
        if kind == "templates":
            return self._list_templates()
        models: list[BaseModel] = []
        seen: set[str] = set()
        for path in self._iter_files(kind):
            model = self._load(kind, path)
            if model is not None and model.id not in seen:  # type: ignore[attr-defined]
                models.append(model)
                seen.add(model.id)  # type: ignore[attr-defined]
        if kind == "schedules":
            models.sort(key=lambda m: m.name.lower())  # type: ignore[attr-defined]
        return models

    def get(self, kind: str, ident: str) -> BaseModel | None:
        models = self.list(kind)
        for model in models:
            if model.id == ident:  # type: ignore[attr-defined]
                return model
        # HTTP routes accept either the stable id or the human-friendly slug.
        for model in models:
            if getattr(model, "slug", None) == ident:
                return model
        return None

    def by_slug(self, kind: str, slug: str) -> BaseModel | None:
        for model in self.list(kind):
            if getattr(model, "slug", None) == slug:
                return model
        return None

    def _ensure_unique(self, kind: str, data: dict[str, Any], exclude_id: str | None = None) -> None:
        slug = data.get("slug")
        for model in self.list(kind):
            if getattr(model, "slug", None) == slug and model.id != exclude_id:  # type: ignore[attr-defined]
                raise conflict(
                    "slug_conflict",
                    f"{kind[:-1].capitalize()} slug '{slug}' is already in use",
                    {"kind": kind, "slug": slug, "existing_id": model.id},  # type: ignore[attr-defined]
                )

    def create(self, kind: str, payload: BaseModel | dict[str, Any]) -> BaseModel:
        self._check_kind(kind)
        raw = payload.model_dump() if isinstance(payload, BaseModel) else dict(payload)
        if kind == "templates":
            raw.setdefault("id", new_id("tpl"))
            model = TemplatePack.model_validate(raw)
            self._save_template(model)
            return model
        raw.setdefault("id", new_id(ID_PREFIX[kind]))
        name = raw.get("name") or kind[:-1].capitalize()
        raw["name"] = name
        raw["slug"] = slugify(raw.get("slug") or name, kind[:-1])
        now = utcnow()
        if kind == "skills":
            raw.setdefault("version", "1.0.0")
        elif kind in VERSIONED:
            raw["version"] = 1
        if kind != "skills":
            raw.setdefault("created_at", now)
            raw.setdefault("updated_at", now)
        else:
            raw.setdefault("created_at", now)
            raw.setdefault("updated_at", now)
        model = KINDS[kind].model_validate(raw)
        self._ensure_unique(kind, model.model_dump())
        self._write(kind, model, previous_path=None)
        return model

    def update(self, kind: str, ident: str, patch: BaseModel | dict[str, Any]) -> BaseModel:
        self._check_kind(kind)
        if kind == "templates":
            raise AppError("method_not_allowed", "Templates are read-only", 405)
        existing = self.get(kind, ident)
        if existing is None:
            raise not_found(kind[:-1], ident)
        old_data = existing.model_dump()
        new_data = patch.model_dump() if isinstance(patch, BaseModel) else dict(patch)
        merged = {**old_data, **new_data}
        merged["id"] = existing.id  # type: ignore[attr-defined]
        merged["created_at"] = existing.created_at  # type: ignore[attr-defined]
        merged["updated_at"] = utcnow()
        merged["slug"] = slugify(merged.get("slug") or existing.name)  # type: ignore[attr-defined]
        if kind in VERSIONED:
            merged["version"] = int(getattr(existing, "version", 1)) + 1
        elif kind == "skills":
            merged["version"] = merged.get("version") or getattr(existing, "version", "1.0.0")
        model = KINDS[kind].model_validate(merged)
        self._ensure_unique(kind, model.model_dump(), exclude_id=existing.id)
        previous = self._path_for(kind, existing)
        self._write(kind, model, previous_path=previous)
        return model

    def delete(self, kind: str, ident: str) -> BaseModel:
        self._check_kind(kind)
        if kind == "templates":
            template = next((t for t in self.list("templates") if t.id == ident), None)
            if template is None:
                raise not_found("template", ident)
            remaining = [t for t in self.list("templates") if t.id != ident]
            self._write_templates(remaining)
            return template
        existing = self.get(kind, ident)
        if existing is None:
            raise not_found(kind[:-1], ident)
        path = self._path_for(kind, existing)
        if path.exists():
            path.unlink()
        if kind == "skills":
            folder = path.parent
            if folder.exists() and folder.is_dir():
                shutil.rmtree(folder)
        return existing

    # ── template persistence ─────────────────────────────────────────────

    @property
    def _templates_path(self) -> Path:
        return self.root / "templates" / "templates.json"

    def _list_templates(self) -> list[TemplatePack]:
        path = self._templates_path
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            items = raw.get("items", raw) if isinstance(raw, dict) else raw
            return [TemplatePack.model_validate(item) for item in items]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read templates file: %s", exc)
            return []

    def _write_templates(self, items: list[BaseModel]) -> None:
        payload = {"items": [t.model_dump(mode="json") for t in items], "updated_at": utcnow().isoformat()}
        _atomic_write(self._templates_path, json.dumps(payload, indent=2, ensure_ascii=False))

    def _save_template(self, template: TemplatePack) -> None:
        items = [t for t in self._list_templates() if t.id != template.id]
        items.append(template)
        self._write_templates(items)

    def replace_templates(self, items: list[TemplatePack]) -> None:
        self._write_templates(items)

    # ── writes ───────────────────────────────────────────────────────────

    def _write(self, kind: str, model: BaseModel, previous_path: Path | None) -> None:
        path = self._path_for(kind, model)
        data = model.model_dump(mode="json")
        if kind == "skills":
            instructions = data.pop("instructions", "") or ""
            data["instructions"] = instructions  # kept in yaml as well for portability
            header = f"# {data.get('name', '')}\n\n{instructions}\n"
            _atomic_write(path.parent / "SKILL.md", header)
            data["instructions"] = instructions
        if previous_path and previous_path.resolve() != path.resolve() and previous_path.exists():
            previous_path.unlink()
            if kind == "skills":
                try:
                    previous_path.parent.rmdir()
                except OSError:
                    pass
        _atomic_write(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100))

    # ── misc ─────────────────────────────────────────────────────────────

    @staticmethod
    def _check_kind(kind: str) -> None:
        if kind not in KINDS:
            raise AppError("unknown_kind", f"Unknown definition kind: {kind}", 400)

    def find_by_name(self, kind: str, name: str) -> BaseModel | None:
        for model in self.list(kind):
            if getattr(model, "name", "") == name or getattr(model, "slug", "") == name:
                return model
        return None



# ── persisted runtime repositories ────────────────────────────────────────


class FilesystemRunRepository:
    """JSON + JSONL journal run repository. Runs survive server restarts."""

    def __init__(self, workspace_dir: Path | str):
        from collections import defaultdict

        from app.domain.models import RunEvent

        self.workspace = Path(workspace_dir)
        self.root = self.workspace / "runs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.runs: dict[str, Run] = {}
        self.events: dict[str, list[RunEvent]] = defaultdict(list)
        self._run_signatures: dict[str, tuple[int, int] | None] = {}
        self._event_signatures: dict[str, tuple[int, int] | None] = {}
        self._path_run_ids: dict[Path, str] = {}
        self._load()

    def _folder(self, run_id: str) -> Path:
        from app.core.utils import safe_filename

        return self.root / safe_filename(run_id, "run")

    @staticmethod
    def _signature(path: Path) -> tuple[int, int] | None:
        try:
            stat = path.stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def _load(self) -> None:
        from app.domain.models import Run, RunEvent

        for run_file in sorted(self.root.glob("*/run.json")):
            try:
                run = Run.model_validate_json(run_file.read_text(encoding="utf-8"))
                self.runs[run.id] = run
                events_file = run_file.with_name("events.jsonl")
                self._path_run_ids[run_file] = run.id
                self._run_signatures[run.id] = self._signature(run_file)
                self._event_signatures[run.id] = self._signature(events_file)
                if events_file.exists():
                    for line in events_file.read_text(encoding="utf-8").splitlines():
                        line = line.strip()
                        if line:
                            try:
                                self.events[run.id].append(RunEvent.model_validate_json(line))
                            except Exception:  # noqa: BLE001
                                logger.warning("Skipping corrupt event line in %s", events_file)
            except Exception:  # noqa: BLE001
                logger.exception("Could not load persisted run %s", run_file)

    def _refresh_run(self, run_id: str) -> None:
        """Pick up a run written by another process (API ↔ worker)."""
        from app.domain.models import Run

        run_file = self._folder(run_id) / "run.json"
        signature = self._signature(run_file)
        if signature is None:
            return
        if run_id in self.runs and self._run_signatures.get(run_id) == signature:
            return
        try:
            run = Run.model_validate_json(run_file.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            logger.exception("Could not refresh persisted run %s", run_file)
            return
        self.runs[run.id] = run
        self._path_run_ids[run_file] = run.id
        self._run_signatures[run.id] = signature

    def _refresh_events(self, run_id: str) -> None:
        """Reload a run's event list only if another process changed it."""
        from app.domain.models import RunEvent

        events_file = self._folder(run_id) / "events.jsonl"
        signature = self._signature(events_file)
        if self._event_signatures.get(run_id) == signature:
            return
        items: list[RunEvent] = []
        if signature is not None:
            for line in events_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    items.append(RunEvent.model_validate_json(line))
                except Exception:  # noqa: BLE001
                    logger.warning("Skipping corrupt event line in %s", events_file)
        self.events[run_id] = items
        self._event_signatures[run_id] = signature

    def _refresh_all(self) -> None:
        from app.domain.models import Run

        for run_file in sorted(self.root.glob("*/run.json")):
            signature = self._signature(run_file)
            run_id = self._path_run_ids.get(run_file)
            if run_id is not None and self._run_signatures.get(run_id) == signature:
                continue
            try:
                run = Run.model_validate_json(run_file.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                logger.exception("Could not refresh persisted run %s", run_file)
                continue
            self.runs[run.id] = run
            self._path_run_ids[run_file] = run.id
            self._run_signatures[run.id] = signature
            self._refresh_events(run.id)

    def save(self, run: "Run") -> None:
        self.runs[run.id] = run
        folder = self._folder(run.id)
        folder.mkdir(parents=True, exist_ok=True)
        run_file = folder / "run.json"
        _atomic_write(run_file, run.model_dump_json(indent=2))
        self._path_run_ids[run_file] = run.id
        self._run_signatures[run.id] = self._signature(run_file)

    def get(self, run_id: str):
        self._refresh_run(run_id)
        return self.runs.get(run_id)

    def require(self, run_id: str):
        self._refresh_run(run_id)
        run = self.runs.get(run_id)
        if run is None:
            raise not_found("run", run_id)
        return run

    def list(self):
        self._refresh_all()
        return sorted(self.runs.values(), key=lambda r: r.created_at, reverse=True)

    def append_event(self, event) -> None:
        self._refresh_events(event.run_id)
        self.events[event.run_id].append(event)
        folder = self._folder(event.run_id)
        folder.mkdir(parents=True, exist_ok=True)
        events_file = folder / "events.jsonl"
        with events_file.open("a", encoding="utf-8") as fh:
            fh.write(event.model_dump_json() + "\n")
        self._event_signatures[event.run_id] = self._signature(events_file)

    def get_events(self, run_id: str, after_sequence: int = 0, limit: int | None = None):
        self._refresh_events(run_id)
        items = [e for e in self.events.get(run_id, []) if e.sequence > after_sequence]
        return items[:limit] if limit is not None else items

    def last_sequence(self, run_id: str) -> int:
        self._refresh_events(run_id)
        items = self.events.get(run_id, [])
        return items[-1].sequence if items else 0

    def find_artifact(self, artifact_id: str):
        self._refresh_all()
        for run in self.runs.values():
            for artifact in run.artifacts:
                if artifact.id == artifact_id:
                    return artifact
        return None

    def find_approval(self, approval_id: str):
        self._refresh_all()
        for run in self.runs.values():
            for approval in run.approvals:
                if approval.id == approval_id:
                    return approval, run
        return None, None


class FilesystemConversationRepository:
    """Persist conversations and messages under workspace/conversations."""

    def __init__(self, workspace_dir: Path | str):
        self.workspace = Path(workspace_dir)
        self.root = self.workspace / "conversations"
        self.root.mkdir(parents=True, exist_ok=True)
        self.conversations: dict[str, Any] = {}
        self.messages: dict[str, list[Any]] = {}
        self._load()

    def _folder(self, conversation_id: str) -> Path:
        from app.core.utils import safe_filename

        return self.root / safe_filename(conversation_id, "conversation")

    def _load(self) -> None:
        from app.domain.models import Conversation, Message

        for folder in sorted(self.root.glob("*")):
            conv_file = folder / "conversation.json"
            if not conv_file.exists():
                continue
            try:
                conv = Conversation.model_validate_json(conv_file.read_text(encoding="utf-8"))
                self.conversations[conv.id] = conv
                messages: list[Message] = []
                msg_file = folder / "messages.jsonl"
                if msg_file.exists():
                    for line in msg_file.read_text(encoding="utf-8").splitlines():
                        if not line.strip():
                            continue
                        try:
                            messages.append(Message.model_validate_json(line))
                        except Exception:  # noqa: BLE001
                            logger.warning("Skipping corrupt message line in %s", msg_file)
                self.messages[conv.id] = messages
            except Exception:  # noqa: BLE001
                logger.exception("Could not load persisted conversation %s", conv_file)

    def _save_conversation(self, conv) -> None:
        folder = self._folder(conv.id)
        folder.mkdir(parents=True, exist_ok=True)
        _atomic_write(folder / "conversation.json", conv.model_dump_json(indent=2))

    def create(self, payload, target_name: str | None = None):
        from app.domain.models import Conversation

        conv = Conversation(
            title=payload.title, conversation_type=payload.conversation_type,
            target_type=payload.target_type, target_id=payload.target_id,
            target_name=target_name, metadata=payload.metadata,
        )
        self.conversations[conv.id] = conv
        self.messages[conv.id] = []
        self._save_conversation(conv)
        return conv

    def get(self, conversation_id: str):
        return self.conversations.get(conversation_id)

    def require(self, conversation_id: str):
        conv = self.conversations.get(conversation_id)
        if conv is None:
            raise not_found("conversation", conversation_id)
        return conv

    def list(self):
        return sorted(self.conversations.values(), key=lambda c: c.updated_at, reverse=True)

    def delete(self, conversation_id: str) -> None:
        self.require(conversation_id)
        self.messages.pop(conversation_id, None)
        del self.conversations[conversation_id]
        shutil.rmtree(self._folder(conversation_id), ignore_errors=True)

    def add_message(self, message):
        from app.core.utils import utcnow

        if not message.conversation_id:
            raise ValueError("message needs conversation_id")
        conv = self.require(message.conversation_id)
        self.messages.setdefault(conv.id, []).append(message)
        conv.updated_at = utcnow()
        conv.message_count = len(self.messages[conv.id])
        preview = message.content.replace("\n", " ").strip()
        conv.last_message_preview = preview[:160]
        if conv.title in ("New conversation", "新对话", "") and message.role == "user":
            conv.title = preview[:56] or "New conversation"
        folder = self._folder(conv.id)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "messages.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(message.model_dump_json() + "\n")
        self._save_conversation(conv)
        return message

    def get_messages(self, conversation_id: str):
        self.require(conversation_id)
        return list(self.messages.get(conversation_id, []))
