"""Cross-run agent memory with explicit namespaces and bounded recall.

The filesystem store is intentionally small and inspectable: one JSON document
per namespace under ``<workspace>/memory``. A namespace is only used when an
agent opts in through ``memory_policy.namespace``; there is no implicit shared
memory across unrelated agents. The policy's ``retention`` bounds how many
records are kept and ``max_chars`` bounds both stored snippets and the context
that may be injected into a later run.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.core.errors import AppError
from app.core.tenancy import app_root, current_scope
from app.core.utils import utcnow
from app.domain.models import MemoryEntry, MemoryNamespace

logger = logging.getLogger("nexus.memory")

DEFAULT_RETENTION = 20
MAX_RETENTION = 200
DEFAULT_MAX_CHARS = 4000
MIN_MAX_CHARS = 200
MAX_MAX_CHARS = 20000


def _clip(text: str, limit: int) -> str:
    text = str(text or "").strip()
    if limit <= 0:
        return ""
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + "…"


class MemoryService:
    """Namespace-scoped, bounded history of successful agent outputs."""

    def __init__(self, platform: Any):
        self.platform = platform
        self.root = Path(platform.workspace) / "memory"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _scope_root(self) -> Path:
        """Memory is private to the App currently executing; general otherwise."""
        scope = current_scope()
        if scope is None:
            return self.root
        return app_root(self.platform.workspace, scope) / "memory"

    # ── path/format helpers ──────────────────────────────────────────────
    @staticmethod
    def _clean_namespace(namespace: str) -> str:
        cleaned = " ".join(str(namespace or "").strip().split())
        if not cleaned:
            raise AppError("validation_error", "A memory namespace is required", 422)
        if len(cleaned) > 120:
            raise AppError("validation_error", "Memory namespaces are limited to 120 characters", 422)
        return cleaned

    def _path(self, namespace: str) -> Path:
        # Percent-encoding makes arbitrary human namespaces filesystem-safe and
        # collision-free without letting them escape the memory directory.
        return self._scope_root() / f"{quote(namespace, safe='')}.json"

    def _read(self, namespace: str) -> dict[str, Any]:
        path = self._path(namespace)
        if not path.exists():
            return {"namespace": namespace, "retention": DEFAULT_RETENTION,
                    "max_chars": DEFAULT_MAX_CHARS, "items": []}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("memory document is not an object")
            raw.setdefault("namespace", namespace)
            raw.setdefault("retention", DEFAULT_RETENTION)
            raw.setdefault("max_chars", DEFAULT_MAX_CHARS)
            raw.setdefault("items", [])
            return raw
        except (OSError, ValueError) as exc:
            logger.warning("Ignoring unreadable memory namespace %s: %s", namespace, exc)
            return {"namespace": namespace, "retention": DEFAULT_RETENTION,
                    "max_chars": DEFAULT_MAX_CHARS, "items": []}

    def _entries(self, namespace: str) -> list[MemoryEntry]:
        entries: list[MemoryEntry] = []
        for item in self._read(namespace).get("items") or []:
            try:
                entries.append(MemoryEntry.model_validate(item))
            except Exception:  # noqa: BLE001 - corrupt records should not break recall
                continue
        return entries

    def _write(self, namespace: str, entries: list[MemoryEntry], *, retention: int, max_chars: int) -> None:
        document = {
            "namespace": namespace,
            "retention": retention,
            "max_chars": max_chars,
            "updated_at": utcnow().isoformat(),
            "items": [entry.model_dump(mode="json") for entry in entries],
        }
        path = self._path(namespace)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)

    # ── writes ───────────────────────────────────────────────────────────
    def remember(
        self,
        namespace: str,
        text: str,
        *,
        run_id: str,
        agent_id: str = "",
        agent_name: str = "",
        task: str = "",
        retention: int = DEFAULT_RETENTION,
        max_chars: int = DEFAULT_MAX_CHARS,
    ) -> MemoryEntry | None:
        ns = self._clean_namespace(namespace)
        retention = max(1, min(MAX_RETENTION, int(retention or DEFAULT_RETENTION)))
        max_chars = max(MIN_MAX_CHARS, min(MAX_MAX_CHARS, int(max_chars or DEFAULT_MAX_CHARS)))
        stored = _clip(text, max_chars)
        if not stored:
            return None
        agent_key = agent_id or agent_name or "agent"
        with self._lock:
            entries = self._entries(ns)
            # A team can call the same agent many times inside one run. Keep
            # the latest contribution for that agent in this run, rather than
            # filling the next run's context with duplicates.
            entries = [e for e in entries if not (e.run_id == run_id and (e.agent_id or e.agent_name or "agent") == agent_key)]
            entry = MemoryEntry(
                namespace=ns,
                run_id=run_id,
                agent_id=agent_id,
                agent_name=agent_name,
                task=_clip(task, 500),
                text=stored,
            )
            entries.append(entry)
            entries = entries[-retention:]
            self._write(ns, entries, retention=retention, max_chars=max_chars)
        return entry

    def clear(self, namespace: str) -> int:
        ns = self._clean_namespace(namespace)
        with self._lock:
            entries = self._entries(ns)
            path = self._path(ns)
            if path.exists():
                path.unlink()
            return len(entries)

    # ── reads ────────────────────────────────────────────────────────────
    def namespaces(self) -> list[MemoryNamespace]:
        result: list[MemoryNamespace] = []
        root = self._scope_root()
        if not root.exists():
            return result
        for path in sorted(root.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                ns = str(raw.get("namespace") or "")
                if not ns:
                    continue
                entries = list(raw.get("items") or [])
                updated = entries[-1].get("created_at") if entries else None
                result.append(MemoryNamespace(
                    namespace=ns,
                    count=len(entries),
                    retention=int(raw.get("retention") or DEFAULT_RETENTION),
                    max_chars=int(raw.get("max_chars") or DEFAULT_MAX_CHARS),
                    updated_at=updated,
                ))
            except (OSError, ValueError, TypeError):
                continue
        return sorted(result, key=lambda item: item.namespace)

    def list_items(self, namespace: str, *, limit: int = 100) -> list[MemoryEntry]:
        ns = self._clean_namespace(namespace)
        entries = self._entries(ns)
        return list(reversed(entries))[: max(1, min(500, int(limit or 100)))]

    def recall(
        self,
        namespace: str,
        *,
        limit: int = 5,
        max_chars: int = 2000,
        exclude_run_id: str = "",
        query: str = "",
    ) -> list[MemoryEntry]:
        """Return newest relevant memories within an explicit character budget."""
        ns = self._clean_namespace(namespace)
        limit = max(1, min(50, int(limit or 5)))
        budget = max(MIN_MAX_CHARS, min(MAX_MAX_CHARS, int(max_chars or 2000)))
        needle = str(query or "").strip().lower()
        selected: list[MemoryEntry] = []
        used = 0
        with self._lock:
            entries = self._entries(ns)
            for entry in reversed(entries):
                if not entry.text.strip() or (exclude_run_id and entry.run_id == exclude_run_id):
                    continue
                if needle and needle not in f"{entry.task}\n{entry.text}".lower():
                    continue
                remaining = budget - used
                if remaining < 20:
                    break
                text = _clip(entry.text, remaining)
                if not text:
                    break
                selected.append(entry.model_copy(update={"text": text}))
                used += len(text)
                if len(selected) >= limit:
                    break
        return selected

    def stats(self) -> dict[str, Any]:
        namespaces = self.namespaces()
        return {
            "namespaces": len(namespaces),
            "entries": sum(item.count for item in namespaces),
            "names": [item.namespace for item in namespaces],
        }
