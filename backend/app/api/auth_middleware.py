"""Bearer-token authentication and per-route scope enforcement."""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.auth import request_scope, reset_current_principal, set_current_principal
from app.core.errors import AppError, error_body
from app.core.tenancy import APP_HEADER, TENANT_HEADER, Scope, use_scope

logger = logging.getLogger("nexus.auth")

# Endpoints that must remain reachable without a bearer token.  Inbound
# webhook deliveries are authenticated separately with their HMAC signature;
# allowing them through here is what makes the signature check reachable.
_PUBLIC_API_PATHS = {"/health"}


class AuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, *, prefix: str) -> None:
        super().__init__(app)
        self.prefix = prefix.rstrip("/")

    @staticmethod
    def _app_scope(security: Any, principal: Any, request: Request) -> Scope | None:
        """Resolve optional tenant/app headers; never trust them without checks."""
        tenant_id = (request.headers.get(TENANT_HEADER) or "").strip()
        app_id = (request.headers.get(APP_HEADER) or "").strip()
        if not tenant_id and not app_id:
            return None
        if not tenant_id or not app_id:
            raise AppError(
                "scope_required",
                f"Send both {TENANT_HEADER} and {APP_HEADER} headers to select an App, or neither for general scope.",
                400,
            )
        allowed = {w.id for w in security.list_workspaces(actor=principal)}
        if tenant_id not in allowed:
            raise AppError("scope_forbidden", "You are not a member of this tenant", 403, {"tenant_id": tenant_id})
        app = next((a for a in security.state.apps if a.id == app_id), None)
        if app is None or app.tenant_id != tenant_id:
            raise AppError("app_not_found", "This App does not exist in the selected tenant", 404, {"app_id": app_id})
        if not app.enabled:
            raise AppError("app_disabled", "This App is disabled", 403, {"app_id": app_id})
        return Scope(tenant_id=tenant_id, app_id=app_id)

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Any]]) -> Any:
        path = request.url.path
        if self.prefix and not (path == self.prefix or path.startswith(self.prefix + "/")):
            return await call_next(request)
        rel = path[len(self.prefix):] if path.startswith(self.prefix) else path
        rel = rel or "/"
        if (
            request.method.upper() == "OPTIONS"
            or rel in _PUBLIC_API_PATHS
            or rel.startswith("/webhooks/inbound/")
        ):
            return await call_next(request)

        platform = getattr(request.app.state, "platform", None)
        security = getattr(platform, "security_service", None) if platform is not None else None
        if security is None:
            # A missing security service should not accidentally open the API
            # when auth is enabled.  If auth is disabled the normal local-only
            # app still works; otherwise fail closed.
            if platform is None or platform.config.get("security.auth_enabled", False):
                return _error_response(AppError("authentication_unavailable", "Authentication is not configured", 503))
            return await call_next(request)

        raw_token: str | None = None
        authorization = request.headers.get("authorization")
        if authorization:
            parts = authorization.split(None, 1)
            if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
                return self._deny(
                    security,
                    AppError("authentication_required", "Use an Authorization: Bearer <token> header", 401, {"scheme": "Bearer"}),
                    requested_path=rel,
                    method=request.method,
                    raw_token=None,
                )
            raw_token = parts[1].strip()

        scope = request_scope(request.method, path, self.prefix)
        try:
            principal = security.resolve_request_principal(raw_token)
            if not principal.has(scope):
                raise AppError(
                    "forbidden",
                    f"Missing required scope: {scope}",
                    403,
                    {"required_scope": scope, "role": principal.role},
                )
        except AppError as exc:
            return self._deny(
                security,
                exc,
                requested_path=rel,
                method=request.method,
                raw_token=raw_token,
                required_scope=scope,
            )

        token = set_current_principal(principal)
        request.state.principal = principal
        try:
            app_scope = self._app_scope(security, principal, request)
        except AppError as exc:
            reset_current_principal(token)
            return self._deny(
                security, exc, requested_path=rel, method=request.method,
                raw_token=raw_token, required_scope=scope,
            )
        request.state.scope = app_scope
        try:
            with use_scope(app_scope):
                response = await call_next(request)
        finally:
            reset_current_principal(token)
        return response

    def _deny(
        self,
        security: Any,
        exc: AppError,
        *,
        requested_path: str,
        method: str,
        raw_token: str | None,
        required_scope: str | None = None,
    ) -> JSONResponse:
        try:
            security.audit(
                "auth.failed" if exc.status == 401 else "auth.forbidden",
                workspace_id=None,
                resource_type="endpoint",
                outcome="denied",
                actor_type="anonymous",
                detail={
                    "method": method,
                    "path": requested_path,
                    "code": exc.code,
                    "required_scope": required_scope,
                    "token_prefix": raw_token[:12] if raw_token else None,
                },
            )
        except Exception:  # noqa: BLE001 - audit issues must not hide the auth response
            logger.exception("Could not audit denied request")
        return _error_response(exc)


def _error_response(exc: AppError) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
    return JSONResponse(
        status_code=exc.status,
        content=error_body(exc.code, exc.message, exc.details),
        headers=headers,
    )
