"""Deterministic evaluation corpus and benchmark endpoints."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request, Response

from app.domain.models import EvaluationResult, EvaluationRunRequest

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


@router.get("/corpus")
def evaluation_corpus(request: Request) -> dict[str, Any]:
    corpus = request.app.state.platform.evaluation_service.corpus()
    return {
        "version": corpus["version"],
        "task_count": corpus["task_count"],
        "tasks": [task.model_dump(mode="json") for task in corpus["tasks"]],
    }


@router.post("/run", response_model=EvaluationResult)
async def run_evaluation(payload: EvaluationRunRequest, request: Request) -> EvaluationResult:
    return await request.app.state.platform.evaluation_service.run(payload)


@router.get("")
def list_evaluations(request: Request, limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    items = request.app.state.platform.evaluation_service.list_results(limit)
    return {"items": [item.model_dump(mode="json") for item in items], "total": len(items)}


@router.get("/{eval_id}", response_model=EvaluationResult)
def get_evaluation(eval_id: str, request: Request) -> EvaluationResult:
    return request.app.state.platform.evaluation_service.get(eval_id)


@router.get("/{eval_id}/export")
def export_evaluation(eval_id: str, request: Request) -> Response:
    content = request.app.state.platform.evaluation_service.export_jsonl(eval_id)
    return Response(
        content=content,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="evaluation-{eval_id}.jsonl"'},
    )
