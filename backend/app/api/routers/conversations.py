"""Conversations, chat messages and the Consultant blueprint flow."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query

from app.api.deps import get_platform
from app.core.errors import validation_error
from app.domain.models import ConversationCreate, MessageCreate, TeamBlueprint
from app.platform import Platform

router = APIRouter(tags=["conversations"])


@router.get("/conversations")
def list_conversations(
    search: str | None = Query(None),
    conversation_type: str | None = Query(None),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    items = platform.services.conversations.list(search=search, conversation_type=conversation_type)
    return {"items": items, "total": len(items)}


@router.post("/conversations", status_code=201)
def create_conversation(payload: ConversationCreate = Body(...),
                        platform: Platform = Depends(get_platform)) -> Any:
    return platform.services.conversations.create(payload)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, platform: Platform = Depends(get_platform)) -> Any:
    return platform.services.conversations.get(conversation_id)


@router.patch("/conversations/{conversation_id}")
@router.put("/conversations/{conversation_id}")
def update_conversation(conversation_id: str, payload: dict[str, Any] = Body(...),
                        platform: Platform = Depends(get_platform)) -> Any:
    title = str(payload.get("title") or payload.get("name") or "").strip()
    if not title:
        raise validation_error("A conversation title is required")
    return platform.services.conversations.update(conversation_id, title)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    platform.services.conversations.delete(conversation_id)
    return {"deleted": True, "id": conversation_id}


@router.get("/conversations/{conversation_id}/messages")
def list_messages(
    conversation_id: str,
    order: str = Query("asc"),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    items = platform.services.conversations.messages(conversation_id, order=order)
    return {"items": items, "total": len(items)}


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def post_message(conversation_id: str, payload: MessageCreate = Body(...),
                       platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return await platform.services.conversations.post_message(conversation_id, payload)


@router.post("/consultant/blueprints")
def generate_blueprint(payload: dict[str, Any] = Body(...),
                       platform: Platform = Depends(get_platform)) -> Any:
    prompt = str(payload.get("prompt") or payload.get("message") or payload.get("goal") or "").strip()
    if not prompt:
        raise validation_error("A team goal prompt is required")
    return platform.services.consultant.generate(prompt, payload.get("conversation_id"))


@router.post("/consultant/blueprints/apply", status_code=201)
def apply_blueprint(payload: dict[str, Any] = Body(...),
                    platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    raw = payload.get("blueprint", payload)
    mode = payload.get("mode")
    try:
        blueprint = TeamBlueprint.model_validate(raw)
    except Exception as exc:  # noqa: BLE001
        raise validation_error(f"Invalid blueprint: {exc}") from exc
    return platform.services.consultant.apply(blueprint, mode)
