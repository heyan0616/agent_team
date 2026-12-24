"""Webhook management and public inbound trigger endpoint."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from app.core.errors import AppError
from app.domain.models import (
    WebhookDelivery,
    WebhookSubscription,
    WebhookSubscriptionCreate,
    WebhookSubscriptionCreated,
    WebhookTrigger,
    WebhookTriggerCreate,
    WebhookTriggerCreated,
)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.get("/triggers", response_model=list[WebhookTrigger])
def list_triggers(request: Request) -> list[WebhookTrigger]:
    return request.app.state.platform.webhook_service.list_triggers()


@router.post("/triggers", response_model=WebhookTriggerCreated, status_code=201)
def create_trigger(payload: WebhookTriggerCreate, request: Request) -> WebhookTriggerCreated:
    return request.app.state.platform.webhook_service.create_trigger(payload)


@router.delete("/triggers/{trigger_id}")
def delete_trigger(trigger_id: str, request: Request) -> dict[str, Any]:
    request.app.state.platform.webhook_service.delete_trigger(trigger_id)
    return {"deleted": True, "id": trigger_id}


@router.get("/subscriptions", response_model=list[WebhookSubscription])
def list_subscriptions(request: Request) -> list[WebhookSubscription]:
    return request.app.state.platform.webhook_service.list_subscriptions()


@router.post("/subscriptions", response_model=WebhookSubscriptionCreated, status_code=201)
def create_subscription(
    payload: WebhookSubscriptionCreate, request: Request,
) -> WebhookSubscriptionCreated:
    return request.app.state.platform.webhook_service.create_subscription(payload)


@router.delete("/subscriptions/{subscription_id}")
def delete_subscription(subscription_id: str, request: Request) -> dict[str, Any]:
    request.app.state.platform.webhook_service.delete_subscription(subscription_id)
    return {"deleted": True, "id": subscription_id}


@router.get("/deliveries", response_model=list[WebhookDelivery])
def list_deliveries(request: Request, limit: int = 100) -> list[WebhookDelivery]:
    return request.app.state.platform.webhook_service.list_deliveries(limit=limit)


@router.post("/inbound/{trigger_id}", status_code=202)
async def inbound_webhook(trigger_id: str, request: Request) -> dict[str, Any]:
    """Verify an HMAC-signed trigger call and start the configured run."""
    body = await request.body()
    if len(body) > 1_000_000:
        raise AppError("payload_too_large", "Webhook payloads are limited to 1 MB.", 413)
    # Inbound callers cannot present a workspace bearer token; authenticity
    # comes from the per-trigger signing secret instead.
    signature = request.headers.get("x-nexus-signature")
    timestamp = request.headers.get("x-nexus-timestamp")
    service = request.app.state.platform.webhook_service
    run = await service.receive(trigger_id, body, signature, timestamp)
    return {
        "accepted": True,
        "run_id": run.id,
        "status": str(run.status),
    }
