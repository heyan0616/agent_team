from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from app.core.errors import AppError


def _policy_error(message: str, **details: object) -> AppError:
    return AppError("policy_denied", message, 403, dict(details))


class PathGuard:
    """Confine tool file access to allowlisted workspace roots."""

    def __init__(self, workspace_dir: Path, safety_cfg: dict):
        self.workspace = Path(workspace_dir).resolve()
        roots = safety_cfg.get("workspace_allowlist") or [str(self.workspace)]
        from app.core.config import repo_root

        self.roots: list[Path] = []
        for root in roots:
            p = Path(root)
            if not p.is_absolute():
                p = repo_root() / p
            self.roots.append(p.resolve())
        self.blocked_segments = {str(s).lower() for s in safety_cfg.get("blocked_path_segments", [])}
        self.max_file_bytes = int(safety_cfg.get("max_file_bytes", 2_000_000))

    def resolve(self, relative_path: str | None, *, must_exist: bool = False) -> Path:
        if relative_path is None:
            relative_path = ""
        rel = str(relative_path).strip()
        candidate = Path(rel) if rel else Path()
        if candidate.is_absolute():
            path = candidate
        else:
            path = self.workspace / candidate
        resolved = path.resolve()
        if not any(resolved == root or root in resolved.parents for root in self.roots):
            raise _policy_error("Path is outside the workspace allowlist", path=rel)
        parts = {part.lower() for part in resolved.parts}
        if parts & self.blocked_segments or any(seg in rel.lower().split("/") for seg in self.blocked_segments):
            raise _policy_error("Path contains a blocked segment", path=rel)
        if must_exist and not resolved.exists():
            raise AppError("file_not_found", f"File not found: {rel}", 404, {"path": rel})
        return resolved

    def relative(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(self.workspace))
        except ValueError:
            return str(path)

    def check_size(self, size: int) -> None:
        if size > self.max_file_bytes:
            raise _policy_error(
                f"File exceeds the {self.max_file_bytes} byte limit", size=size, limit=self.max_file_bytes
            )


_SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)\s*[:=]\s*['\"]?([A-Za-z0-9_\-./]{8,})"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
]


def redact(text: str) -> str:
    red = text
    for pattern in _SECRET_PATTERNS:
        red = pattern.sub(lambda m: f"{m.group(1) if m.lastindex and m.lastindex > 1 else 'secret'}: [redacted]", red)
    return red


def check_http_url(url: str, allowed_domains: list[str], *, timeout: int = 15, max_bytes: int = 500_000) -> tuple[str, int, int]:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise _policy_error("Only http and https URLs are allowed", url=url)
    if parsed.username or parsed.password:
        raise _policy_error("URLs with embedded credentials are not allowed")
    host = (parsed.hostname or "").lower().rstrip(".")
    allowed = [d.lower().rstrip(".") for d in allowed_domains]
    if host not in allowed:
        raise _policy_error("Domain is not in the HTTP allowlist", host=host, allowed=allowed)
    return url, timeout, max_bytes

