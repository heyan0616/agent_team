"""Workspace, user, token and audit endpoints (scope: security:manage)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.core.auth import SECURITY_MANAGE, current_principal, forbidden, unauthorized
from app.core.errors import validation_error
from app.core.tenancy import APP_HEADER, TENANT_HEADER
from app.domain.models import (
    App,
    AppCreate,
    AppUpdate,
    AuditEntry,
    Membership,
    MembershipCreate,
    TokenCreate,
    TokenCreated,
    TokenPublic,
    User,
    UserCreate,
    UserUpdate,
    Workspace,
    WorkspaceCreate,
    WorkspaceUpdate,
)

router = APIRouter(prefix="/security", tags=["security"])
auth_router = APIRouter(tags=["auth"])


def security_actor(request: Request) -> Any:
    """Resolve the actor for a security route; never fall back to system admin."""
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise unauthorized()
    if not principal.has(SECURITY_MANAGE):
        raise forbidden("Missing required scope: security:manage", {"required_scope": SECURITY_MANAGE})
    return principal


@auth_router.get("/auth/me")
def whoami(request: Request) -> dict[str, Any]:
    principal = getattr(request.state, "principal", None) or current_principal()
    if principal is None:
        raise unauthorized()
    platform = request.app.state.platform
    return {
        "principal": principal.model_dump(mode="json"),
        "auth_enabled": bool(platform.security_service.auth_enabled),
        "api_prefix": str(platform.config.get("app.api_prefix", "/api/v1")),
        "active_scope": (
            {"tenant_id": request.state.scope.tenant_id, "app_id": request.state.scope.app_id}
            if getattr(request.state, "scope", None) is not None else None
        ),
        "scope_headers": {"tenant": TENANT_HEADER, "app": APP_HEADER},
    }


@router.get("/overview")
def overview(request: Request, actor: Any = Depends(security_actor)) -> dict[str, Any]:
    platform = request.app.state.platform
    security = platform.security_service
    workspace = next((w for w in security.state.workspaces if w.id == actor.workspace_id), None)
    if workspace is None:
        raise unauthorized("Your workspace no longer exists", code="token_inactive")
    return {
        "principal": actor.model_dump(mode="json"),
        "workspace": workspace.model_dump(mode="json"),
        "auth_enabled": bool(security.auth_enabled),
        "token_expiry_days": int(platform.config.get("security.token_default_expiry_days", 30)),
        "scopes": list(actor.scopes),
        "auth_header": "Authorization: Bearer <token>",
    }


@router.get("/users", response_model=list[User])
def list_users(request: Request, actor: Any = Depends(security_actor)) -> list[User]:
    return request.app.state.platform.security_service.list_users(workspace_id=actor.workspace_id)


@router.post("/users", response_model=User, status_code=201)
def create_user(payload: UserCreate, request: Request, actor: Any = Depends(security_actor)) -> User:
    return request.app.state.platform.security_service.create_user(payload, actor=actor)


@router.patch("/users/{user_id}", response_model=User)
def update_user(user_id: str, payload: UserUpdate, request: Request, actor: Any = Depends(security_actor)) -> User:
    return request.app.state.platform.security_service.update_user(user_id, payload, actor=actor)


@router.get("/workspaces", response_model=list[Workspace])
def list_workspaces(request: Request, actor: Any = Depends(security_actor)) -> list[Workspace]:
    return request.app.state.platform.security_service.list_workspaces(actor=actor)


@router.post("/workspaces", response_model=Workspace, status_code=201)
def create_workspace(payload: WorkspaceCreate, request: Request, actor: Any = Depends(security_actor)) -> Workspace:
    return request.app.state.platform.security_service.create_workspace(payload, actor=actor)


@router.patch("/workspaces/{workspace_id}", response_model=Workspace)
def update_workspace(workspace_id: str, payload: WorkspaceUpdate, request: Request,
                     actor: Any = Depends(security_actor)) -> Workspace:
    return request.app.state.platform.security_service.update_workspace(workspace_id, payload, actor=actor)


@router.delete("/workspaces/{workspace_id}", response_model=Workspace)
def delete_workspace(workspace_id: str, request: Request, actor: Any = Depends(security_actor)) -> Workspace:
    return request.app.state.platform.security_service.delete_workspace(workspace_id, actor=actor)


@router.get("/apps", response_model=list[App])
def list_apps(
    request: Request,
    tenant_id: str | None = None,
    actor: Any = Depends(security_actor),
) -> list[App]:
    return request.app.state.platform.security_service.list_apps(tenant_id=tenant_id, actor=actor)


@router.post("/apps", response_model=App, status_code=201)
def create_app(payload: AppCreate, request: Request, actor: Any = Depends(security_actor)) -> App:
    return request.app.state.platform.security_service.create_app(payload, actor=actor)


@router.patch("/apps/{app_id}", response_model=App)
def update_app(app_id: str, payload: AppUpdate, request: Request, actor: Any = Depends(security_actor)) -> App:
    return request.app.state.platform.security_service.update_app(app_id, payload, actor=actor)


@router.delete("/apps/{app_id}", response_model=App)
def delete_app(app_id: str, request: Request, actor: Any = Depends(security_actor)) -> App:
    return request.app.state.platform.security_service.delete_app(app_id, actor=actor)


@router.get("/workspaces/{workspace_id}/members", response_model=list[Membership])
def list_members(workspace_id: str, request: Request, actor: Any = Depends(security_actor)) -> list[Membership]:
    security = request.app.state.platform.security_service
    security._require_same_workspace(actor, workspace_id)
    security._workspace(workspace_id)
    return security.memberships_for(workspace_id)


@router.post("/workspaces/{workspace_id}/members", response_model=Membership, status_code=201)
def set_member(workspace_id: str, payload: MembershipCreate, request: Request, actor: Any = Depends(security_actor)) -> Membership:
    return request.app.state.platform.security_service.add_member(workspace_id, payload, actor=actor)


@router.delete("/workspaces/{workspace_id}/members/{user_id}")
def remove_member(workspace_id: str, user_id: str, request: Request, actor: Any = Depends(security_actor)) -> dict[str, bool]:
    request.app.state.platform.security_service.remove_member(workspace_id, user_id, actor=actor)
    return {"removed": True}


@router.get("/tokens", response_model=list[TokenPublic])
def list_tokens(request: Request, actor: Any = Depends(security_actor)) -> list[TokenPublic]:
    return request.app.state.platform.security_service.list_tokens(workspace_id=actor.workspace_id)


@router.post("/tokens", response_model=TokenCreated, status_code=201)
def create_token(payload: TokenCreate, request: Request, actor: Any = Depends(security_actor)) -> TokenCreated:
    return request.app.state.platform.security_service.create_token(payload, actor=actor)


@router.delete("/tokens/{token_id}", response_model=TokenPublic)
def revoke_token(token_id: str, request: Request, actor: Any = Depends(security_actor)) -> TokenPublic:
    return request.app.state.platform.security_service.revoke_token(token_id, actor=actor)


@router.get("/audit")
def audit_log(
    request: Request,
    workspace_id: str | None = None,
    limit: int = Query(200, ge=1, le=500),
    actor: Any = Depends(security_actor),
) -> dict[str, Any]:
    if workspace_id is not None and workspace_id != actor.workspace_id:
        raise validation_error("You can only read audit entries for your active workspace")
    security = request.app.state.platform.security_service
    items: list[AuditEntry] = security.read_audit(limit=limit, workspace_id=actor.workspace_id)
    # Newest first reads better in the UI/CLI.
    return {"items": [entry.model_dump(mode="json") for entry in reversed(items)], "count": len(items)}
