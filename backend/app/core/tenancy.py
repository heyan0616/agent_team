"""Tenant and App execution scope.

A request selects an app with ``X-Tenant-Id`` and ``X-App-Id``.  The scope is
kept in a :mod:`contextvars` variable so every repository/runtime helper in
that request (and in asyncio tasks created from it) sees the same boundary.
With no headers the platform keeps its legacy single-workspace behaviour and
reads only the shared ("general") catalog.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

GENERAL_SCOPE = "general"
TENANT_HEADER = "X-Tenant-Id"
APP_HEADER = "X-App-Id"
_SAFE_PART = re.compile(r"[^A-Za-z0-9_-]+")


@dataclass(frozen=True)
class Scope:
    tenant_id: str
    app_id: str

    @property
    def is_general(self) -> bool:
        return self.tenant_id == GENERAL_SCOPE and self.app_id == GENERAL_SCOPE


_CURRENT_SCOPE: ContextVar[Scope | None] = ContextVar("nexus_app_scope", default=None)


def current_scope() -> Scope | None:
    """Return the explicit App scope of the current request/task, if any."""
    return _CURRENT_SCOPE.get()


def scope_or_general() -> Scope:
    return current_scope() or Scope(GENERAL_SCOPE, GENERAL_SCOPE)


@contextmanager
def use_scope(scope: Scope | None) -> Iterator[None]:
    token = _CURRENT_SCOPE.set(scope)
    try:
        yield
    finally:
        _CURRENT_SCOPE.reset(token)


def safe_part(value: str) -> str:
    cleaned = _SAFE_PART.sub("_", value)[:96].strip("_")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("invalid scope identifier")
    return cleaned


def app_root(workspace: Path | str, scope: Scope) -> Path:
    """Private filesystem root for one App (never shared with another App)."""
    base = Path(workspace)
    if scope.is_general:
        return base
    return base / "tenants" / safe_part(scope.tenant_id) / "apps" / safe_part(scope.app_id)
