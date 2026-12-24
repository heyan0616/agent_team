from __future__ import annotations

import json
import re
import secrets
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(value: str, fallback: str = "item") -> str:
    s = _SLUG_RE.sub("-", value.strip().lower()).strip("-")
    if not s:
        s = fallback
    return s[:60]


def safe_filename(name: str, fallback: str = "file") -> str:
    name = Path(name).name
    name = re.sub(r"[^A-Za-z0-9._\- ]+", "-", name).strip(" .-")
    return (name or fallback)[:120]


def jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    return value


def dumps(value: Any, **kwargs: Any) -> str:
    return json.dumps(jsonable(value), ensure_ascii=False, **kwargs)


def snippet(text: str, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def random_token(n: int = 8) -> str:
    return uuid.uuid4().hex[:n]

