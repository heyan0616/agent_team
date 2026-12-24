"""Cross-run agent memory inspection and bounded recall."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.domain.models import MemoryNamespace, MemoryRecallRequest

router = APIRouter(prefix="/memory", tags=["memory"])


@router.get("/namespaces", response_model=list[MemoryNamespace])
def list_namespaces(request: Request) -> list[MemoryNamespace]:
    return request.app.state.platform.memory_service.namespaces()


@router.get("/items")
def list_items(
    request: Request,
    namespace: str = Query(...),
    limit: int = Query(100, ge=1, le=500),
) -> dict[str, Any]:
    service = request.app.state.platform.memory_service
    items = service.list_items(namespace, limit=limit)
    namespaces = {item.namespace: item for item in service.namespaces()}
    info = namespaces.get(namespace)
    return {
        "namespace": namespace,
        "items": items,
        "count": len(items),
        "total": info.count if info else len(items),
        "retention": info.retention if info else 0,
        "max_chars": info.max_chars if info else 0,
    }


@router.post("/recall")
def recall(payload: MemoryRecallRequest, request: Request) -> dict[str, Any]:
    items = request.app.state.platform.memory_service.recall(
        payload.namespace,
        limit=payload.limit,
        max_chars=payload.max_chars,
        query=payload.query,
    )
    return {
        "namespace": payload.namespace,
        "items": items,
        "count": len(items),
        "chars": sum(len(item.text) for item in items),
    }


@router.delete("/namespaces/{namespace:path}")
def clear_namespace(namespace: str, request: Request) -> dict[str, Any]:
    deleted = request.app.state.platform.memory_service.clear(namespace)
    return {"deleted": deleted, "namespace": namespace}


@router.get("/stats")
def memory_stats(request: Request) -> dict[str, Any]:
    return request.app.state.platform.memory_service.stats()
