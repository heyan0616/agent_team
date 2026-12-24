"""Authentication/authorization primitives shared by HTTP, WebSocket and services."""
from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any

from app.core.errors import AppError
from app.domain.models import Principal

READ = "read"
WRITE = "write"
RUN = "run"
SECURITY_MANAGE = "security:manage"
ALL_SCOPES = (READ, WRITE, RUN, SECURITY_MANAGE)

ROLE_DEFAULT_SCOPES: dict[str, list[str]] = {
    "admin": ["*"],
    "operator": [READ, WRITE, RUN],
    "viewer": [READ],
}
ROLE_ALLOWED_SCOPES: dict[str, set[str]] = {
    "admin": set(ALL_SCOPES),
    "operator": {READ, WRITE, RUN},
    "viewer": {READ},
}

_current_principal: ContextVar[Principal | None] = ContextVar("nexus_principal", default=None)


def current_principal() -> Principal | None:
    """Return the principal of the current async context, if any."""

    return _current_principal.get()


def set_current_principal(principal: Principal | None) -> Token:
    return _current_principal.set(principal)


def reset_current_principal(token: Token) -> None:
    _current_principal.reset(token)


def has_scope(principal: Principal | None, scope: str) -> bool:
    return principal is not None and principal.has(scope)


def require_scope(principal: Principal | None, scope: str) -> Principal:
    if principal is None:
        raise unauthorized()
    if not principal.has(scope):
        raise AppError(
            "forbidden",
            f"Missing required scope: {scope}",
            403,
            {"required_scope": scope, "role": principal.role},
        )
    return principal


def unauthorized(message: str = "A valid API token is required", code: str = "authentication_required") -> AppError:
    return AppError(code, message, 401, {"scheme": "Bearer"})


def forbidden(message: str = "You do not have permission to perform this action", details: dict[str, Any] | None = None) -> AppError:
    return AppError("forbidden", message, 403, details or {})


def normalized_token_scopes(role: str, requested: list[str] | None) -> list[str]:
    """Validate a requested token scope list against the role's allowed scopes.

    Admin tokens default to the ``*`` wildcard; any explicit list is a genuine
    narrowing. Operators and viewers can never receive the security scope.
    """
    allowed = ROLE_ALLOWED_SCOPES.get(role, set())
    if requested is None:
        return list(ROLE_DEFAULT_SCOPES.get(role, [READ]))
    if not requested:
        raise AppError("validation_error", "scopes must include at least one scope", 422, {"allowed_scopes": sorted(allowed)})
    if "*" in requested:
        if role != "admin":
            raise forbidden("Only an admin can create a wildcard-scoped token", {"role": role})
        if len(set(requested)) != 1:
            raise AppError("validation_error", "The * wildcard cannot be combined with explicit scopes", 422)
        return ["*"]
    unknown = sorted(set(requested) - set(ALL_SCOPES))
    if unknown:
        raise AppError("validation_error", "Unknown scope requested", 422, {"unknown_scopes": unknown, "allowed_scopes": sorted(allowed)})
    not_allowed = sorted(set(requested) - allowed)
    if not_allowed:
        raise forbidden(
            "Requested scopes exceed the role's permissions",
            {"role": role, "disallowed_scopes": not_allowed, "allowed_scopes": sorted(allowed)},
        )
    return [scope for scope in ALL_SCOPES if scope in set(requested)]


def request_scope(method: str, path: str, prefix: str = "/api/v1") -> str:
    """Map an HTTP method/path to the one permission scope it requires."""
    rel = path[len(prefix):] if prefix and path.startswith(prefix) else path
    if rel == "/security" or rel.startswith("/security/"):
        return SECURITY_MANAGE
    if method.upper() in ("GET", "HEAD", "OPTIONS"):
        return READ
    if rel == "/runs" or rel.startswith("/runs/"):
        return RUN
    return WRITE
