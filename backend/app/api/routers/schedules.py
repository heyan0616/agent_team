"""Schedule CRUD and manual runs."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query

from app.api.deps import get_platform
from app.domain.models import ScheduleCreate
from app.platform import Platform

router = APIRouter(tags=["schedules"])


@router.get("/schedules")
def list_schedules(
    search: str | None = Query(None),
    target_type: str | None = Query(None),
    enabled: bool | None = Query(None),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    items = platform.services.schedules.list(search=search, target_type=target_type, enabled=enabled)
    return {"items": items, "total": len(items)}


@router.post("/schedules", status_code=201)
def create_schedule(payload: ScheduleCreate = Body(...), platform: Platform = Depends(get_platform)) -> Any:
    return platform.services.schedules.create(payload)


@router.get("/schedules/{schedule_id}")
def get_schedule(schedule_id: str, platform: Platform = Depends(get_platform)) -> Any:
    return platform.services.schedules.get(schedule_id)


@router.put("/schedules/{schedule_id}")
@router.patch("/schedules/{schedule_id}")
def update_schedule(schedule_id: str, payload: dict[str, Any] = Body(...),
                    platform: Platform = Depends(get_platform)) -> Any:
    return platform.services.schedules.update(schedule_id, payload)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str, platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    platform.services.schedules.delete(schedule_id)
    return {"deleted": True, "id": schedule_id}


@router.post("/schedules/{schedule_id}/run-now", status_code=201)
async def run_schedule_now(schedule_id: str, platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    run = await platform.services.schedules.run_now(schedule_id)
    return platform.services.runs.snapshot(run)
