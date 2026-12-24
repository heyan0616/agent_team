from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from app.api.deps import get_platform
from app.platform import Platform

router = APIRouter(tags=["system"])


@router.get("/health")
def health(platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return {"status": "ok", "version": platform.system_service.status()["app"]["version"]}


@router.get("/system/status")
def system_status(platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.system_service.status()


@router.get("/system/config")
def system_config(platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.system_service.config_view()


@router.get("/system/config/effective")
def system_config_effective_alias(platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.system_service.config_view()


@router.put("/system/config")
def update_system_config(patch: dict[str, Any] = Body(...), platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.system_service.update_config(patch)
