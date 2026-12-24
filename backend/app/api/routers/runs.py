"""Run lifecycle, events, approvals and artifact delivery."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import FileResponse

from app.api.deps import get_platform
from app.domain.models import ApprovalDecision, RunControl, RunCreate, RunInputSubmit
from app.platform import Platform

router = APIRouter(tags=["runs"])


@router.get("/runs")
def list_runs(
    status: str | None = Query(None),
    mode: str | None = Query(None),
    orchestration_type: str | None = Query(None),
    search: str | None = Query(None),
    target_id: str | None = Query(None),
    source: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    summaries = platform.services.runs.summaries(
        status=status, orchestration_type=orchestration_type or mode, search=search,
        target_id=target_id, source=source,
    )
    total = len(summaries)
    return {"items": summaries[offset:offset + limit], "total": total, "limit": limit, "offset": offset}


@router.post("/runs", status_code=201)
async def start_run(payload: RunCreate = Body(...), platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    run = await platform.services.runs.start(payload)
    return platform.services.runs.snapshot(run)


@router.get("/runs/{run_id}")
def get_run(run_id: str, platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.services.runs.snapshot_by_id(run_id)


@router.get("/runs/{run_id}/events")
def get_run_events(
    run_id: str,
    after_sequence: int = Query(0, ge=0),
    limit: int | None = Query(None, ge=1, le=5000),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    page = platform.services.runs.events_page(run_id, after_sequence=after_sequence, limit=limit)
    return {
        "items": [RunService.serialize_event(e) for e in page["items"]],
        "run_id": page["run_id"], "after_sequence": page["after_sequence"],
        "last_sequence": page["last_sequence"], "total": len(page["items"]),
    }


@router.post("/runs/{run_id}/control")
async def control_run(run_id: str, payload: RunControl = Body(...),
                      platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    run = await platform.services.runs.control(run_id, payload.action, payload.note)
    return platform.services.runs.snapshot(run)


@router.post("/runs/{run_id}/input")
async def submit_run_input(run_id: str, payload: RunInputSubmit = Body(...),
                           platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    run = await platform.services.runs.input(run_id, payload.data)
    return platform.services.runs.snapshot(run)


@router.post("/runs/{run_id}/approvals/{approval_id}")
async def decide_approval(
    run_id: str, approval_id: str, payload: ApprovalDecision = Body(...),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    await platform.services.runs.approve(run_id, approval_id, payload.decision, payload.note)
    return platform.services.runs.snapshot_by_id(run_id)


@router.get("/artifacts/{artifact_id}")
def get_artifact(artifact_id: str, platform: Platform = Depends(get_platform)) -> Any:
    return platform.services.runs.artifact_path_ok(artifact_id)


@router.get("/artifacts/{artifact_id}/content")
def get_artifact_content(artifact_id: str, platform: Platform = Depends(get_platform)):
    artifact = platform.services.runs.artifact_path_ok(artifact_id)
    path, _ = platform.artifacts.content_path(artifact_id)
    return FileResponse(
        path, media_type=artifact.media_type, filename=artifact.name,
        content_disposition_type="inline",
    )


# Imported late only to avoid a circular import at module import time.
from app.services.run_service import RunService  # noqa: E402
