"""Shared FastAPI dependencies."""
from __future__ import annotations

from fastapi import Request

from app.platform import Platform


def get_platform(request: Request) -> Platform:
    platform = getattr(request.app.state, "platform", None)
    if platform is None:  # pragma: no cover - startup should always set this
        from app.platform import get_platform as _get

        platform = _get()
    return platform


def platform_of(request: Request) -> Platform:
    return get_platform(request)
