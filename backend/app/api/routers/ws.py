"""WebSocket streams for run events and conversations."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.auth import READ, reset_current_principal, set_current_principal
from app.core.errors import AppError
from app.core.tenancy import Scope, use_scope

logger = logging.getLogger("nexus.ws")
router = APIRouter(tags=["ws"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _error_frame(exc: AppError) -> dict[str, Any]:
    return {"type": "error", "error": {"code": exc.code, "message": exc.message, "details": exc.details}}

def _bearer_from_ws(ws: WebSocket) -> str | None:
    raw = ws.query_params.get("token")
    if raw:
        return raw.strip()
    authorization = ws.headers.get("authorization")
    if authorization:
        parts = authorization.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()
    return None


def _requested_scope(ws: WebSocket, security: Any, principal: Any) -> Scope | None:
    """Resolve an optional App scope from WebSocket query parameters.

    Browsers cannot attach custom headers to a WebSocket handshake, so the same
    tenant/app ids accepted as HTTP headers are accepted as query parameters.
    """
    tenant_id = (ws.query_params.get("tenant_id") or "").strip()
    app_id = (ws.query_params.get("app_id") or "").strip()
    if not tenant_id and not app_id:
        return None
    if not tenant_id or not app_id:
        raise AppError("scope_required", "Send both tenant_id and app_id to select an App.", 400)
    allowed = {w.id for w in security.list_workspaces(actor=principal)}
    if tenant_id not in allowed:
        raise AppError("scope_forbidden", "You are not a member of this tenant", 403)
    app = next((a for a in security.state.apps if a.id == app_id), None)
    if app is None or app.tenant_id != tenant_id:
        raise AppError("app_not_found", "This App does not exist in the selected tenant", 404)
    if not app.enabled:
        raise AppError("app_disabled", "This App is disabled", 403)
    return Scope(tenant_id=tenant_id, app_id=app_id)


async def _authorize_ws(ws: WebSocket, scope: str) -> Any:
    """Authenticate a WebSocket before its endpoint starts.

    Returns ``(principal_token, app_scope)`` on success and ``None`` when an
    error frame has already been sent. Browsers cannot set an Authorization
    header on WebSocket connections, so a
    ``?token=`` query parameter is accepted as well.  Returns the contextvar
    token on success and ``None`` when an error frame was already sent.
    """
    platform = ws.app.state.platform
    security = getattr(platform, "security_service", None)
    if security is None:
        return None
    try:
        principal = security.resolve_request_principal(_bearer_from_ws(ws))
        if not principal.has(scope):
            raise AppError("forbidden", f"Missing required scope: {scope}", 403, {"required_scope": scope})
        app_scope = _requested_scope(ws, security, principal)
    except AppError as exc:
        try:
            security.audit(
                "auth.failed" if exc.status == 401 else "auth.forbidden",
                workspace_id=None, resource_type="websocket", outcome="denied",
                actor_type="anonymous", detail={"path": ws.url.path, "code": exc.code},
            )
        except Exception:  # noqa: BLE001
            pass
        await ws.accept()
        await ws.send_json(_error_frame(exc))
        await ws.close(code=1008)
        return None
    return set_current_principal(principal), app_scope



async def _run_endpoint(ws: WebSocket, run_id: str, last_sequence: int) -> None:
    platform = ws.app.state.platform
    services = platform.services
    await ws.accept()
    try:
        services.runs.get(run_id)
    except AppError as exc:
        await ws.send_json(_error_frame(exc))
        await ws.close(code=1008)
        return

    queue = platform.bus.subscribe(run_id)
    cursor = {"value": max(0, int(last_sequence or 0))}
    seq_lock = asyncio.Lock()
    out: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    async def queue_journal(after: int | None = None) -> None:
        """Send persisted events after the cursor, moving over internal ones."""
        async with seq_lock:
            start_at = cursor["value"] if after is None else max(0, after)
            for event in platform.runs.get_events(run_id, after_sequence=start_at):
                if event.sequence <= cursor["value"]:
                    continue
                cursor["value"] = event.sequence
                if event.visibility == "public":
                    out.put_nowait({"type": "event", "data": event.model_dump(mode="json")})

    async def pump_live() -> None:
        while True:
            event = await queue.get()
            async with seq_lock:
                if event.sequence <= cursor["value"]:
                    continue
                cursor["value"] = event.sequence
                if event.visibility == "public":
                    out.put_nowait({"type": "event", "data": event.model_dump(mode="json")})

    async def sender() -> None:
        while True:
            try:
                frame = await asyncio.wait_for(out.get(), timeout=15)
            except asyncio.TimeoutError:
                await ws.send_json({"type": "heartbeat", "ts": _now_iso()})
                continue
            await ws.send_json(frame)

    tasks: list[asyncio.Task[Any]] = []
    try:
        await ws.send_json({"type": "snapshot", "data": services.runs.snapshot_by_id(run_id)})
        await queue_journal()
        tasks = [asyncio.create_task(pump_live()), asyncio.create_task(sender())]
        # Keep receive handling in this task so a normal client disconnect
        # unwinds without racing an unrelated done task in asyncio.wait.
        while True:
            message = await ws.receive_json()
            if not isinstance(message, dict):
                continue
            mtype = message.get("type")
            if mtype == "ping":
                out.put_nowait({"type": "heartbeat", "ts": _now_iso()})
            elif mtype == "sync":
                requested = message.get("last_sequence")
                try:
                    requested = max(0, int(requested)) if requested is not None else cursor["value"]
                except (TypeError, ValueError):
                    requested = cursor["value"]
                out.put_nowait({"type": "snapshot", "data": services.runs.snapshot_by_id(run_id)})
                await queue_journal(requested)
    except WebSocketDisconnect:
        pass
    except AppError as exc:
        try:
            await ws.send_json(_error_frame(exc))
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        logger.debug("Run websocket ended: %r", exc)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        platform.bus.unsubscribe(run_id, queue)


@router.websocket("/ws/runs/{run_id}")
async def run_websocket(ws: WebSocket, run_id: str, last_sequence: int = Query(0)) -> None:
    # Accept any integer here and clamp in the endpoint: a malformed cursor
    # should still receive the JSON error/snapshot protocol instead of a bare
    # handshake rejection.
    principal_token = await _authorize_ws(ws, READ)
    if principal_token is None:
        return
    principal_token, app_scope = principal_token
    try:
        with use_scope(app_scope):
            await _run_endpoint(ws, run_id, max(0, int(last_sequence or 0)))
    finally:
        reset_current_principal(principal_token)


async def _conversation_endpoint(ws: WebSocket, conversation_id: str) -> None:
    platform = ws.app.state.platform
    services = platform.services
    await ws.accept()
    try:
        services.conversations.get(conversation_id)
    except AppError as exc:
        await ws.send_json(_error_frame(exc))
        await ws.close(code=1008)
        return

    queue = platform.bus.subscribe_conversation(conversation_id)
    out: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    def snapshot() -> dict[str, Any]:
        return {
            "type": "snapshot",
            "data": {
                "conversation": services.conversations.get(conversation_id).model_dump(mode="json"),
                "messages": [m.model_dump(mode="json") for m in services.conversations.messages(conversation_id)],
            },
        }

    async def pump_live() -> None:
        while True:
            frame = await queue.get()
            out.put_nowait(frame if isinstance(frame, dict) else {"type": "message.created", "data": frame})

    async def sender() -> None:
        while True:
            try:
                frame = await asyncio.wait_for(out.get(), timeout=15)
            except asyncio.TimeoutError:
                await ws.send_json({"type": "heartbeat", "ts": _now_iso()})
                continue
            await ws.send_json(frame)

    tasks: list[asyncio.Task[Any]] = []
    try:
        await ws.send_json(snapshot())
        tasks = [asyncio.create_task(pump_live()), asyncio.create_task(sender())]
        while True:
            message = await ws.receive_json()
            if not isinstance(message, dict):
                continue
            if message.get("type") == "ping":
                out.put_nowait({"type": "heartbeat", "ts": _now_iso()})
            elif message.get("type") == "sync":
                out.put_nowait(snapshot())
    except WebSocketDisconnect:
        pass
    except AppError as exc:
        try:
            await ws.send_json(_error_frame(exc))
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        logger.debug("Conversation websocket ended: %r", exc)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        platform.bus.unsubscribe_conversation(conversation_id, queue)


@router.websocket("/ws/conversations/{conversation_id}")
async def conversation_websocket(ws: WebSocket, conversation_id: str) -> None:
    principal_token = await _authorize_ws(ws, READ)
    if principal_token is None:
        return
    principal_token, app_scope = principal_token
    try:
        with use_scope(app_scope):
            await _conversation_endpoint(ws, conversation_id)
    finally:
        reset_current_principal(principal_token)
