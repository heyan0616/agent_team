"""Inbound webhook triggers and signed outbound run notifications.

Triggers and subscriptions are scoped to the principal's workspace.  Signing
secrets never enter the normal state snapshot: generated secrets live in a
0600 ``secrets.json`` beside the state, while ``secret_env`` references only
store the environment variable name.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from app.core.auth import (
    current_principal,
    reset_current_principal,
    set_current_principal,
)
from app.core.errors import AppError, not_found, validation_error
from app.core.tenancy import app_root, current_scope
from app.core.utils import utcnow
from app.domain.models import (
    Principal,
    Run,
    RunCreate,
    WebhookDelivery,
    WebhookSubscription,
    WebhookSubscriptionCreate,
    WebhookSubscriptionCreated,
    WebhookTrigger,
    WebhookTriggerCreate,
    WebhookTriggerCreated,
)
from app.services.security_service import _atomic_private_write

logger = logging.getLogger("nexus.webhooks")

SIGNATURE_HEADER = "X-Nexus-Signature"
TIMESTAMP_HEADER = "X-Nexus-Timestamp"
DELIVERY_HEADER = "X-Nexus-Delivery"
EVENT_HEADER = "X-Nexus-Event"
VALID_EVENTS = {"run.completed", "run.failed", "run.cancelled"}
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_TARGET_KINDS = {"agent": "agents", "workflow": "workflows", "hive": "hives"}


class WebhookState(BaseModel):
    version: int = 1
    triggers: list[WebhookTrigger] = Field(default_factory=list)
    subscriptions: list[WebhookSubscription] = Field(default_factory=list)
    deliveries: list[WebhookDelivery] = Field(default_factory=list)


def sign_webhook(secret: str, timestamp: str, body: bytes) -> str:
    """Return the signature shared by inbound verification and outbound sends."""
    digest = hmac.new(
        secret.encode("utf-8"), timestamp.encode("ascii") + b"." + body, hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"


class WebhookService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self._states: dict[str, WebhookState] = {}
        self._secret_maps: dict[str, dict[str, str]] = {}
        self._delivery_tasks: set[asyncio.Task[Any]] = set()
        # General-scope state is created eagerly for legacy deployments.
        _ = self.state

    # ── persistence ─────────────────────────────────────────────────────

    @property
    def root(self) -> Path:
        scope = current_scope()
        if scope is None:
            return Path(self.platform.workspace) / "webhooks"
        return app_root(self.platform.workspace, scope) / "webhooks"

    @property
    def state_path(self) -> Path:
        return self.root / "state.json"

    @property
    def secrets_path(self) -> Path:
        return self.root / "secrets.json"

    def _ensure_root(self) -> None:
        root = self.root
        root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(root, 0o700)
        except OSError:  # pragma: no cover - platform dependent
            pass

    @property
    def state(self) -> WebhookState:
        path = self.state_path
        key = str(path)
        if key not in self._states:
            self._ensure_root()
            self._states[key] = self._load_state()
            if not path.exists():
                self._save_state()
        return self._states[key]

    @property
    def _secrets(self) -> dict[str, str]:
        path = self.secrets_path
        key = str(path)
        if key not in self._secret_maps:
            self._ensure_root()
            self._secret_maps[key] = self._load_secrets()
        return self._secret_maps[key]

    def _load_state(self) -> WebhookState:
        if not self.state_path.exists():
            return WebhookState()
        try:
            return WebhookState.model_validate_json(self.state_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - corrupt integration state fails closed
            logger.error("Unreadable webhook state %s: %s", self.state_path, exc)
            raise RuntimeError(f"Webhook state is unreadable: {self.state_path}") from exc

    def _load_secrets(self) -> dict[str, str]:
        if not self.secrets_path.exists():
            return {}
        try:
            raw = json.loads(self.secrets_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("expected an object")
            return {str(k): str(v) for k, v in raw.items()}
        except Exception as exc:  # noqa: BLE001
            logger.error("Unreadable webhook secrets %s: %s", self.secrets_path, exc)
            raise RuntimeError(f"Webhook secrets are unreadable: {self.secrets_path}") from exc

    def _save_state(self) -> None:
        _atomic_private_write(self.state_path, self.state.model_dump_json(indent=2))

    def _save_secrets(self) -> None:
        _atomic_private_write(
            self.secrets_path,
            json.dumps(self._secrets, indent=2, sort_keys=True),
        )

    # ── workspace scope ─────────────────────────────────────────────────

    @staticmethod
    def _actor() -> tuple[str, str]:
        principal = current_principal()
        if principal is None:
            return "ws_default", ""
        return principal.workspace_id, principal.user_id

    def _visible(self, item: WebhookTrigger | WebhookSubscription | WebhookDelivery) -> bool:
        principal = current_principal()
        return principal is None or item.workspace_id == principal.workspace_id

    def _require_visible(
        self, items: list[Any], item_id: str, kind: str,
    ) -> Any:
        item = next((entry for entry in items if entry.id == item_id), None)
        if item is None or not self._visible(item):
            raise not_found(kind, item_id)
        return item

    def list_triggers(self) -> list[WebhookTrigger]:
        return [item for item in self.state.triggers if self._visible(item)]

    def list_subscriptions(self) -> list[WebhookSubscription]:
        return [item for item in self.state.subscriptions if self._visible(item)]

    def list_deliveries(self, *, limit: int = 100) -> list[WebhookDelivery]:
        items = [item for item in self.state.deliveries if self._visible(item)]
        return list(reversed(items[-max(1, limit):]))

    # ── secrets ─────────────────────────────────────────────────────────

    def _prepare_secret(self, secret_env: str | None) -> tuple[str, str | None]:
        if secret_env:
            env_name = secret_env.strip()
            if not _ENV_NAME.match(env_name):
                raise validation_error("secret_env must be an environment variable name")
            if self._resolve_env(env_name) is None:
                raise AppError(
                    "webhook_secret_missing",
                    f"Environment variable {env_name} is not set.",
                    422,
                )
            return f"env:{env_name}", None
        secret = "whsec_" + secrets.token_urlsafe(32)
        return "generated", secret

    def _resolve_env(self, name: str) -> str | None:
        value = os.environ.get(name)
        if value:
            return value
        env = getattr(self.platform.config, "env", {}) or {}
        if env.get(name):
            return str(env[name])
        try:
            value = self.platform.config.get(f"env.{name}", None)
        except Exception:  # noqa: BLE001
            value = None
        return str(value) if value else None

    def _secret_for(self, owner_id: str, source: str) -> str | None:
        if source == "generated":
            return self._secrets.get(owner_id)
        if source.startswith("env:"):
            return self._resolve_env(source[4:])
        return None

    def signing_secret_for(self, trigger_or_subscription: Any) -> str | None:
        kind = "trigger" if isinstance(trigger_or_subscription, WebhookTrigger) else "subscription"
        item = self._require_visible(
            self.state.triggers if kind == "trigger" else self.state.subscriptions,
            trigger_or_subscription.id, f"webhook {kind}",
        )
        return self._secret_for(item.id, item.secret_source)

    # ── URL safety ──────────────────────────────────────────────────────

    def _allow_private(self) -> bool:
        return bool(self.platform.config.get("security.allow_private_webhook_hosts", False))

    def _validate_url(self, url: str) -> None:
        try:
            parsed = urlparse(url)
            port = parsed.port
        except ValueError as exc:
            raise validation_error("Webhook URL is not valid") from exc
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise validation_error("Webhook URL must be an absolute http(s) URL")
        if parsed.username or parsed.password:
            raise validation_error("Webhook URL must not contain embedded credentials")
        port = port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
        except (socket.gaierror, OSError) as exc:
            raise validation_error("Webhook host could not be resolved") from exc
        allow_private = self._allow_private()
        for info in infos:
            address = info[4][0]
            try:
                ip = ipaddress.ip_address(address)
            except ValueError:
                continue
            if not ip.is_global and not allow_private:
                raise validation_error(
                    "Webhook URL must target a public internet address "
                    "(set security.allow_private_webhook_hosts for local development)"
                )

    # ── trigger management ──────────────────────────────────────────────

    def create_trigger(self, payload: WebhookTriggerCreate) -> WebhookTriggerCreated:
        target = None
        try:
            target = self.platform.registry_service.get(
                _TARGET_KINDS[payload.target_type], payload.target_id,
            )
        except AppError:
            try:
                target = self.platform.registry_service.get(
                    _TARGET_KINDS[payload.target_type], payload.target_id, by_slug=True,
                )
            except AppError as exc:
                raise not_found(payload.target_type, payload.target_id) from exc
        if not payload.name.strip():
            raise validation_error("Webhook trigger name is required")
        workspace_id, created_by = self._actor()
        secret_source, raw_secret = self._prepare_secret(payload.secret_env)
        trigger = WebhookTrigger(
            name=payload.name.strip(),
            description=payload.description,
            target_type=payload.target_type,
            target_id=target.id,
            secret_source=secret_source,
            enabled=payload.enabled,
            created_by=created_by,
            workspace_id=workspace_id,
        )
        self.state.triggers.append(trigger)
        if raw_secret:
            self._secrets[trigger.id] = raw_secret
            self._save_secrets()
        self._save_state()
        self._audit(
            "webhook.trigger_created", workspace_id, "webhook_trigger", trigger.id,
            detail={"target_type": trigger.target_type, "target_id": trigger.target_id},
        )
        return WebhookTriggerCreated(
            trigger=trigger,
            signing_secret=raw_secret,
            signature_header=SIGNATURE_HEADER,
            timestamp_header=TIMESTAMP_HEADER,
        )

    def delete_trigger(self, trigger_id: str) -> WebhookTrigger:
        trigger = self._require_visible(
            self.state.triggers, trigger_id, "webhook trigger",
        )
        self.state.triggers = [t for t in self.state.triggers if t.id != trigger_id]
        if self._secrets.pop(trigger_id, None) is not None:
            self._save_secrets()
        self._save_state()
        self._audit(
            "webhook.trigger_deleted", trigger.workspace_id, "webhook_trigger", trigger.id,
        )
        return trigger

    # ── subscription management ─────────────────────────────────────────

    def create_subscription(
        self, payload: WebhookSubscriptionCreate,
    ) -> WebhookSubscriptionCreated:
        if not payload.events:
            raise validation_error("Choose at least one webhook event")
        if any(event not in VALID_EVENTS for event in payload.events):
            raise validation_error("Unknown webhook event")
        self._validate_url(payload.url)
        workspace_id, created_by = self._actor()
        secret_source, raw_secret = self._prepare_secret(payload.secret_env)
        subscription = WebhookSubscription(
            url=payload.url,
            events=list(dict.fromkeys(payload.events)),
            description=payload.description,
            secret_source=secret_source,
            enabled=payload.enabled,
            created_by=created_by,
            workspace_id=workspace_id,
        )
        self.state.subscriptions.append(subscription)
        if raw_secret:
            self._secrets[subscription.id] = raw_secret
            self._save_secrets()
        self._save_state()
        self._audit(
            "webhook.subscription_created", workspace_id, "webhook_subscription",
            subscription.id, detail={"events": subscription.events},
        )
        return WebhookSubscriptionCreated(
            subscription=subscription,
            signing_secret=raw_secret,
            signature_header=SIGNATURE_HEADER,
            timestamp_header=TIMESTAMP_HEADER,
        )

    def delete_subscription(self, subscription_id: str) -> WebhookSubscription:
        subscription = self._require_visible(
            self.state.subscriptions, subscription_id, "webhook subscription",
        )
        self.state.subscriptions = [
            s for s in self.state.subscriptions if s.id != subscription_id
        ]
        if self._secrets.pop(subscription_id, None) is not None:
            self._save_secrets()
        self._save_state()
        self._audit(
            "webhook.subscription_deleted", subscription.workspace_id,
            "webhook_subscription", subscription.id,
        )
        return subscription

    # ── inbound delivery ────────────────────────────────────────────────

    def verify_inbound(
        self, trigger_id: str, body: bytes, signature: str | None,
        timestamp: str | None, *, now: float | None = None,
    ) -> WebhookTrigger:
        trigger = next((t for t in self.state.triggers if t.id == trigger_id), None)
        if trigger is None:
            raise not_found("webhook trigger", trigger_id)
        if not trigger.enabled:
            raise AppError("webhook_disabled", "This webhook trigger is disabled.", 403)
        secret = self._secret_for(trigger.id, trigger.secret_source)
        if not secret:
            raise AppError(
                "webhook_secret_unavailable",
                "The signing secret for this webhook trigger is not available.",
                503,
            )
        if not signature or not timestamp:
            raise AppError(
                "webhook_signature_required",
                "X-Nexus-Signature and X-Nexus-Timestamp headers are required.",
                401,
            )
        try:
            timestamp_int = int(timestamp)
        except (TypeError, ValueError) as exc:
            raise AppError("invalid_webhook_timestamp", "Invalid webhook timestamp.", 401) from exc
        tolerance = int(self.platform.config.get("security.webhook_tolerance_seconds", 300))
        current = int(now if now is not None else time.time())
        if abs(current - timestamp_int) > tolerance:
            raise AppError(
                "webhook_timestamp_out_of_window",
                "The webhook timestamp is outside the accepted window.",
                401,
            )
        expected = sign_webhook(secret, str(timestamp_int), body)
        if not hmac.compare_digest(expected, signature.strip()):
            raise AppError("invalid_webhook_signature", "Webhook signature verification failed.", 401)
        return trigger

    async def receive(
        self, trigger_id: str, body: bytes, signature: str | None, timestamp: str | None,
    ) -> Run:
        trigger = self.verify_inbound(trigger_id, body, signature, timestamp)
        data: dict[str, Any] = {}
        if body:
            try:
                decoded = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise validation_error("Webhook body must be valid JSON") from exc
            if isinstance(decoded, dict):
                data = decoded
            else:
                data = {"input": {"value": decoded}}
        supplied_input = data.get("input")
        if isinstance(supplied_input, dict):
            run_input = dict(supplied_input)
        else:
            run_input = {
                key: value for key, value in data.items() if key not in ("task", "title")
            }
        task = data.get("task") or data.get("prompt") or trigger.description
        if not isinstance(task, str):
            task = str(task)
        task = task or f"Triggered by webhook: {trigger.name}"
        title = data.get("title") if isinstance(data.get("title"), str) else None

        # Use the trigger's creator/workspace only for this start operation.
        actor = Principal(
            user_id=trigger.created_by or "usr_local_admin",
            name="Webhook trigger",
            role="operator",
            workspace_id=trigger.workspace_id,
            scopes=["read", "write", "run"],
            via="webhook",
        )
        token = set_current_principal(actor)
        try:
            target = self.platform.registry_service.get(
                _TARGET_KINDS[trigger.target_type], trigger.target_id,
            )
            run = await self.platform.run_manager.start(RunCreate(
                orchestration_type=trigger.target_type,
                target_id=target.id,
                target_slug=target.slug,
                task=task,
                title=title,
                input=run_input,
                source="webhook",
            ))
        finally:
            reset_current_principal(token)
        self._audit(
            "webhook.trigger_received", trigger.workspace_id, "webhook_trigger",
            trigger.id, detail={"run_id": run.id, "event": "inbound"},
        )
        return run

    # ── outbound delivery ───────────────────────────────────────────────

    def dispatch_run_event(self, run: Run, event: str) -> list[str]:
        if event not in VALID_EVENTS:
            return []
        subscriptions = [
            sub for sub in self.state.subscriptions
            if sub.enabled and sub.workspace_id == run.workspace_id and event in sub.events
        ]
        if not subscriptions:
            return []
        payload = {
            "id": run.id,
            "title": run.title,
            "orchestration_type": str(run.orchestration_type),
            "status": str(run.status),
            "target_id": run.target_id,
            "target_slug": run.target_slug,
            "target_name": run.target_name,
            "source": run.source,
            "result": run.result,
            "error": run.error,
            "workspace_id": run.workspace_id,
            "created_at": run.created_at,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
        }
        deliveries: list[tuple[WebhookDelivery, WebhookSubscription]] = []
        for subscription in subscriptions:
            delivery = WebhookDelivery(
                subscription_id=subscription.id,
                workspace_id=subscription.workspace_id,
                event=event,
            )
            self.state.deliveries.append(delivery)
            deliveries.append((delivery, subscription))
        # Keep the operationally useful tail while bounding the state file.
        if len(self.state.deliveries) > 500:
            self.state.deliveries = self.state.deliveries[-500:]
        self._save_state()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # pragma: no cover - normally called from a run task
            for delivery, _ in deliveries:
                delivery.status = "failed"
                delivery.error = "no_running_event_loop"
                delivery.delivered_at = utcnow()
            self._save_state()
            return [delivery.id for delivery, _ in deliveries]
        for delivery, subscription in deliveries:
            task = loop.create_task(
                self._deliver(delivery.id, subscription.id, event, payload),
                name=f"nexus-webhook-{delivery.id}",
            )
            self._delivery_tasks.add(task)
            task.add_done_callback(self._delivery_tasks.discard)
        return [delivery.id for delivery, _ in deliveries]

    async def _deliver(
        self, delivery_id: str, subscription_id: str, event: str,
        run_payload: dict[str, Any],
    ) -> None:
        delivery = next((d for d in self.state.deliveries if d.id == delivery_id), None)
        subscription = next(
            (s for s in self.state.subscriptions if s.id == subscription_id), None,
        )
        if delivery is None or subscription is None:
            return
        try:
            await asyncio.to_thread(self._validate_url, subscription.url)
            secret = self._secret_for(subscription.id, subscription.secret_source)
            if not secret:
                raise AppError(
                    "webhook_secret_unavailable",
                    "The signing secret for this webhook subscription is not available.",
                    503,
                )
            timestamp = str(int(time.time()))
            envelope = {
                "event": event,
                "timestamp": int(timestamp),
                "delivery_id": delivery.id,
                "data": run_payload,
            }
            body = json.dumps(
                envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                default=str,
            ).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "Nexus-Webhook/1.0",
                EVENT_HEADER: event,
                DELIVERY_HEADER: delivery.id,
                TIMESTAMP_HEADER: timestamp,
                SIGNATURE_HEADER: sign_webhook(secret, timestamp, body),
            }
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(5.0), follow_redirects=False,
            ) as client:
                response = await client.post(subscription.url, content=body, headers=headers)
            delivery.response_status = response.status_code
            if 200 <= response.status_code < 300:
                delivery.status = "success"
                outcome = "success"
            else:
                delivery.status = "failed"
                delivery.error = f"HTTP {response.status_code}"
                outcome = "failure"
        except AppError as exc:
            delivery.status = "failed"
            delivery.error = exc.message[:250]
            outcome = "failure"
        except Exception as exc:  # noqa: BLE001 - delivery failures stay in delivery state
            delivery.status = "failed"
            delivery.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            outcome = "failure"
        delivery.delivered_at = utcnow()
        self._save_state()
        self._audit(
            "webhook.delivery_succeeded" if outcome == "success" else "webhook.delivery_failed",
            delivery.workspace_id,
            "webhook_delivery",
            delivery.id,
            outcome=outcome,
            detail={
                "event": event,
                "subscription_id": delivery.subscription_id,
                "response_status": delivery.response_status,
            },
        )

    async def wait_for_deliveries(self, timeout: float = 2.0) -> None:
        """Await scheduled outbound deliveries (used by tests and shutdown)."""
        tasks = list(self._delivery_tasks)
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, timeout=timeout)
        for task in done:
            try:
                task.result()
            except Exception:  # noqa: BLE001 - _deliver already records failures
                logger.exception("Webhook delivery task failed")
        # Do not cancel still-running HTTP calls on timeout; they own their
        # finally paths.  Callers can inspect pending delivery records later.
        _ = pending

    # ── audit ───────────────────────────────────────────────────────────

    def _audit(
        self, action: str, workspace_id: str, resource_type: str, resource_id: str,
        *, outcome: str = "success", detail: dict[str, Any] | None = None,
    ) -> None:
        service = getattr(self.platform, "security_service", None)
        if service is None:
            return
        try:
            service.audit(
                action,
                workspace_id=workspace_id,
                resource_type=resource_type,
                resource_id=resource_id,
                outcome=outcome,
                detail=detail or {},
                actor_type="system",
            )
        except Exception:  # noqa: BLE001 - audit must not break webhook delivery
            logger.exception("Audit write failed for %s", action)


__all__ = [
    "WebhookService", "WebhookState", "sign_webhook", "SIGNATURE_HEADER",
    "TIMESTAMP_HEADER", "DELIVERY_HEADER", "EVENT_HEADER", "VALID_EVENTS",
]
