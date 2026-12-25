"""Identity, API tokens, workspaces, roles and the append-only audit trail.

Security state lives in ``<workspace>/security/state.json`` and is written with
owner-only permissions.  API tokens are random, single-display values; only a
SHA-256 digest and a short non-secret lookup prefix are persisted.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.core.auth import (
    ROLE_ALLOWED_SCOPES,
    SECURITY_MANAGE,
    forbidden,
    normalized_token_scopes,
    unauthorized,
)
from app.core.errors import AppError, not_found, validation_error
from app.core.utils import slugify, utcnow
from app.domain.models import (
    App,
    AppCreate,
    AppUpdate,
    AuditEntry,
    Membership,
    MembershipCreate,
    Principal,
    Role,
    TokenCreate,
    TokenCreated,
    TokenPublic,
    TokenRecord,
    User,
    UserCreate,
    UserUpdate,
    Workspace,
    WorkspaceCreate,
    WorkspaceUpdate,
)

logger = logging.getLogger("nexus.security")

DEFAULT_WORKSPACE_ID = "ws_default"
DEFAULT_APP_ID = "app_default"
DEFAULT_ADMIN_ID = "usr_local_admin"
_SENSITIVE_PARTS = (
    "token", "secret", "password", "authorization", "api_key", "apikey",
    "cookie", "session", "signature",
)


def _atomic_private_write(path: Path, text: str) -> None:
    """Atomically write a file that only the current user can read/write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:  # pragma: no cover - platform dependent
        pass
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:  # pragma: no cover
            pass


def sanitize_audit_detail(value: Any, depth: int = 0) -> Any:
    """Recursively redact credentials before they can reach the audit log."""
    if depth > 5:
        return "[truncated]"
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            lowered = key_text.lower()
            if any(part in lowered for part in _SENSITIVE_PARTS):
                clean[key_text] = "[redacted]"
            else:
                clean[key_text] = sanitize_audit_detail(item, depth + 1)
        return clean
    if isinstance(value, (list, tuple)):
        return [sanitize_audit_detail(item, depth + 1) for item in value[:100]]
    if isinstance(value, str):
        return value if len(value) <= 600 else value[:600] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:600]


class SecurityState(BaseModel):
    version: int = 1
    workspaces: list[Workspace] = Field(default_factory=list)
    apps: list[App] = Field(default_factory=list)
    users: list[User] = Field(default_factory=list)
    memberships: list[Membership] = Field(default_factory=list)
    tokens: list[TokenRecord] = Field(default_factory=list)


class SecurityService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self.root = Path(platform.workspace) / "security"
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / "state.json"
        self.audit_path = self.root / "audit.jsonl"
        self.state = self._load_state()
        self._ensure_defaults()

    # ── persistence ─────────────────────────────────────────────────────

    def _load_state(self) -> SecurityState:
        if not self.state_path.exists():
            return SecurityState()
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            return SecurityState.model_validate(raw)
        except Exception as exc:  # noqa: BLE001 - corrupt security state must fail closed
            logger.error("Unreadable security state %s: %s", self.state_path, exc)
            raise RuntimeError(f"Security state is unreadable: {self.state_path}") from exc

    def _ensure_defaults(self) -> None:
        changed = False
        if not self.state_path.exists():
            changed = True
        if not any(w.id == DEFAULT_WORKSPACE_ID for w in self.state.workspaces):
            # The default workspace is anchored to a stable id so local runs
            # created before auth was enabled remain addressable.
            self.state.workspaces.append(Workspace(
                id=DEFAULT_WORKSPACE_ID, name="Local workspace", slug="local",
                description="Default local workspace", owner_id=DEFAULT_ADMIN_ID,
            ))
            changed = True
        if not any(u.id == DEFAULT_ADMIN_ID for u in self.state.users):
            self.state.users.append(User(
                id=DEFAULT_ADMIN_ID, name="Local Admin", email="", role="admin",
            ))
            changed = True
        if not any(m.user_id == DEFAULT_ADMIN_ID and m.workspace_id == DEFAULT_WORKSPACE_ID
                   for m in self.state.memberships):
            self.state.memberships.append(Membership(
                user_id=DEFAULT_ADMIN_ID, workspace_id=DEFAULT_WORKSPACE_ID, role="admin",
            ))
            changed = True
        for workspace in self.state.workspaces:
            if not any(a.tenant_id == workspace.id for a in self.state.apps):
                if workspace.id == DEFAULT_WORKSPACE_ID:
                    app = App(id=DEFAULT_APP_ID, app_id=DEFAULT_APP_ID, tenant_id=workspace.id,
                              name="Default App", slug="default",
                              description="Default app for the local workspace")
                else:
                    app = App(tenant_id=workspace.id, name="Default App", slug="default",
                              description="Default app for this tenant")
                self.state.apps.append(app)
                changed = True
        if changed:
            self._save()

    def _save(self) -> None:
        _atomic_private_write(self.state_path, json.dumps(self.state.model_dump(mode="json"), indent=2, ensure_ascii=False))

    # ── lookup helpers ─────────────────────────────────────────────────

    def _user(self, user_id: str) -> User:
        user = next((u for u in self.state.users if u.id == user_id), None)
        if user is None:
            raise not_found("user", user_id)
        return user

    def _workspace(self, workspace_id: str) -> Workspace:
        workspace = next((w for w in self.state.workspaces if w.id == workspace_id), None)
        if workspace is None:
            raise not_found("workspace", workspace_id)
        return workspace

    def _membership(self, user_id: str, workspace_id: str) -> Membership | None:
        return next((m for m in self.state.memberships
                     if m.user_id == user_id and m.workspace_id == workspace_id), None)

    def _require_workspace_admin(self, actor: Principal | None) -> None:
        if actor is None:
            return
        if not actor.has(SECURITY_MANAGE) or actor.role != "admin":
            raise forbidden("Only a workspace admin can perform this action")

    def _require_same_workspace(self, actor: Principal | None, workspace_id: str) -> None:
        if actor is not None and actor.workspace_id != workspace_id:
            raise forbidden("You cannot manage objects outside your active workspace")

    def _has_workspace_admin_membership(self, actor: Principal | None, workspace_id: str) -> bool:
        if actor is None:
            return True
        if actor.workspace_id == workspace_id:
            return actor.role == "admin"
        membership = self._membership(actor.user_id, workspace_id)
        return membership is not None and membership.role == "admin"

    @property
    def auth_enabled(self) -> bool:
        return bool(self.platform.config.get("security.auth_enabled", False))

    # ── authentication ─────────────────────────────────────────────────

    def default_principal(self) -> Principal:
        user = self._user(DEFAULT_ADMIN_ID)
        membership = self._membership(DEFAULT_ADMIN_ID, DEFAULT_WORKSPACE_ID)
        role: Role = membership.role if membership else "admin"
        return Principal(
            user_id=user.id, name=user.name, role=role, workspace_id=DEFAULT_WORKSPACE_ID,
            scopes=["*"], via="local",
        )

    def resolve_request_principal(self, raw_token: str | None) -> Principal:
        """Resolve one request's principal, honouring the opt-in auth setting.

        A supplied token is always validated even when auth is disabled, so
        local deployments can try scoped tokens and role separation without
        locking themselves out.  With auth disabled a missing token falls back
        to the local admin principal.
        """
        if raw_token:
            return self.authenticate_token(raw_token)
        if self.auth_enabled:
            raise unauthorized()
        return self.default_principal()

    def authenticate_token(self, raw_token: str) -> Principal:
        raw = (raw_token or "").strip()
        if not raw:
            raise unauthorized()
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        record = next((r for r in self.state.tokens if hmac.compare_digest(r.token_hash, digest)), None)
        if record is None:
            raise unauthorized("Invalid or expired API token", code="invalid_token")
        now = utcnow()
        if record.revoked_at is not None:
            raise unauthorized("This API token has been revoked", code="token_revoked")
        if record.expires_at is not None and record.expires_at <= now:
            raise unauthorized("This API token has expired", code="token_expired")
        user = next((u for u in self.state.users if u.id == record.user_id), None)
        if user is None or user.disabled:
            raise unauthorized("This API token is no longer active", code="token_inactive")
        membership = self._membership(user.id, record.workspace_id)
        if membership is None:
            raise unauthorized("This token's workspace membership no longer exists", code="token_inactive")
        return Principal(
            user_id=user.id, name=user.name, role=membership.role,
            workspace_id=record.workspace_id, scopes=list(record.scopes),
            token_id=record.id, via="token",
        )

    # ── tokens ─────────────────────────────────────────────────────────

    @staticmethod
    def _public_token(record: TokenRecord) -> TokenPublic:
        now = utcnow()
        active = record.revoked_at is None and (record.expires_at is None or record.expires_at > now)
        return TokenPublic(
            id=record.id, name=record.name, token_prefix=record.token_prefix,
            user_id=record.user_id, workspace_id=record.workspace_id,
            scopes=list(record.scopes), created_at=record.created_at,
            expires_at=record.expires_at, revoked_at=record.revoked_at, active=active,
        )

    def list_tokens(self, *, workspace_id: str | None = None) -> list[TokenPublic]:
        records = self.state.tokens
        if workspace_id:
            records = [r for r in records if r.workspace_id == workspace_id]
        return [self._public_token(r) for r in records]

    def create_token(self, payload: TokenCreate, *, actor: Principal | None = None) -> TokenCreated:
        if actor is not None:
            self._require_workspace_admin(actor)
        user_id = payload.user_id or (actor.user_id if actor is not None else DEFAULT_ADMIN_ID)
        workspace_id = payload.workspace_id or (actor.workspace_id if actor is not None else DEFAULT_WORKSPACE_ID)
        if actor is not None and actor.workspace_id != workspace_id and not self._has_workspace_admin_membership(actor, workspace_id):
            raise forbidden("You are not an admin of the target workspace")
        user = self._user(user_id)
        if user.disabled:
            raise validation_error("A disabled user cannot own an API token")
        self._workspace(workspace_id)
        membership = self._membership(user_id, workspace_id)
        if membership is None:
            raise validation_error("The token user is not a member of this workspace")
        scopes = normalized_token_scopes(membership.role, payload.scopes)
        now = utcnow()
        if payload.expires_in_seconds is not None:
            expires_at = now + timedelta(seconds=float(payload.expires_in_seconds))
        elif payload.expires_in_days is not None:
            expires_at = now + timedelta(days=int(payload.expires_in_days))
        else:
            expires_at = None
        raw = "nxp_" + secrets.token_urlsafe(32)
        record = TokenRecord(
            name=(payload.name or "API token").strip()[:120],
            token_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            token_prefix=raw[:12],
            user_id=user.id,
            workspace_id=workspace_id,
            scopes=scopes,
            expires_at=expires_at,
        )
        self.state.tokens.append(record)
        self._save()
        self.audit(
            "token.created", actor=actor, actor_id=user.id if actor is None else None,
            actor_name=user.name if actor is None else None,
            workspace_id=workspace_id, resource_type="token", resource_id=record.id,
            detail={"name": record.name, "user_id": user.id, "scopes": scopes,
                    "expires_at": expires_at.isoformat() if expires_at else None},
        )
        return TokenCreated(token=raw, record=self._public_token(record))

    def revoke_token(self, token_id: str, *, actor: Principal | None = None) -> TokenPublic:
        if actor is not None:
            self._require_workspace_admin(actor)
        record = next((r for r in self.state.tokens if r.id == token_id), None)
        if record is None:
            raise not_found("token", token_id)
        if actor is not None:
            self._require_same_workspace(actor, record.workspace_id)
        if record.revoked_at is None:
            record.revoked_at = utcnow()
            self._save()
        else:
            self._save()
        self.audit(
            "token.revoked", actor=actor, workspace_id=record.workspace_id,
            resource_type="token", resource_id=record.id,
        )
        return self._public_token(record)

    # ── users, workspaces and memberships ──────────────────────────────

    def list_users(self, *, workspace_id: str | None = None) -> list[User]:
        if not workspace_id:
            return list(self.state.users)
        ids = {m.user_id for m in self.state.memberships if m.workspace_id == workspace_id}
        return [u for u in self.state.users if u.id in ids]

    def create_user(self, payload: UserCreate, *, actor: Principal | None = None) -> User:
        self._require_workspace_admin(actor)
        name = (payload.name or "").strip()
        if not name:
            raise validation_error("A user name is required")
        user = User(name=name[:120], email=(payload.email or "").strip()[:200], role=payload.role)
        self.state.users.append(user)
        workspace_id = actor.workspace_id if actor is not None else DEFAULT_WORKSPACE_ID
        self.state.memberships.append(Membership(user_id=user.id, workspace_id=workspace_id, role=payload.role))
        self._save()
        self.audit(
            "user.created", actor=actor, workspace_id=workspace_id,
            resource_type="user", resource_id=user.id,
            detail={"name": user.name, "role": payload.role},
        )
        return user

    def update_user(self, user_id: str, payload: UserUpdate, *, actor: Principal | None = None) -> User:
        self._require_workspace_admin(actor)
        user = self._user(user_id)
        workspace_id = actor.workspace_id if actor is not None else None
        if actor is not None:
            if self._membership(user_id, workspace_id) is None:
                raise not_found("user", user_id)
        if payload.name is not None:
            name = payload.name.strip()
            if not name:
                raise validation_error("A user name is required")
            user.name = name[:120]
        if payload.email is not None:
            user.email = payload.email.strip()[:200]
        if payload.role is not None:
            user.role = payload.role
            if workspace_id:
                membership = self._membership(user_id, workspace_id)
                if membership is not None:
                    membership.role = payload.role
        if payload.disabled is not None:
            user.disabled = bool(payload.disabled)
        user.updated_at = utcnow()
        self._save()
        self.audit(
            "user.updated", actor=actor, workspace_id=workspace_id or (actor.workspace_id if actor else None),
            resource_type="user", resource_id=user.id,
            detail={"fields": [k for k, v in payload.model_dump().items() if v is not None]},
        )
        return user

    def list_workspaces(self, *, actor: Principal | None = None) -> list[Workspace]:
        if actor is None:
            return list(self.state.workspaces)
        ids = {m.workspace_id for m in self.state.memberships if m.user_id == actor.user_id}
        return [w for w in self.state.workspaces if w.id in ids]

    def create_workspace(self, payload: WorkspaceCreate, *, actor: Principal | None = None) -> Workspace:
        self._require_workspace_admin(actor)
        name = (payload.name or "").strip()
        if not name:
            raise validation_error("A workspace name is required")
        slug = slugify(payload.slug or name, "workspace")
        if any(w.slug == slug for w in self.state.workspaces):
            raise AppError("workspace_conflict", f"Workspace '{slug}' already exists", 409)
        owner_id = actor.user_id if actor is not None else DEFAULT_ADMIN_ID
        workspace = Workspace(
            name=name[:120], slug=slug, description=(payload.description or "")[:500],
            owner_id=owner_id,
        )
        self.state.workspaces.append(workspace)
        self.state.memberships.append(Membership(user_id=owner_id, workspace_id=workspace.id, role="admin"))
        self.state.apps.append(App(tenant_id=workspace.id, name="Default App", slug="default",
                                   description=f"Default app for {workspace.name}"))
        self._save()
        self.audit(
            "workspace.created", actor=actor, workspace_id=workspace.id,
            resource_type="workspace", resource_id=workspace.id, detail={"name": workspace.name, "slug": slug},
        )
        return workspace

    def update_workspace(self, workspace_id: str, payload: "WorkspaceUpdate",
                         *, actor: Principal | None = None) -> Workspace:
        self._require_workspace_admin(actor)
        workspace = self._workspace(workspace_id)
        if actor is not None and not self._has_workspace_admin_membership(actor, workspace_id):
            raise forbidden("You are not an admin of the target tenant")
        data = payload.model_dump(exclude_unset=True)
        if "name" in data:
            name = (data["name"] or "").strip()
            if not name:
                raise validation_error("A workspace name is required")
            workspace.name = name[:120]
        if "slug" in data and data["slug"] is not None:
            slug = slugify(data["slug"], "workspace")
            if any(w.id != workspace.id and w.slug == slug for w in self.state.workspaces):
                raise AppError("workspace_conflict", f"Workspace '{slug}' already exists", 409)
            workspace.slug = slug
        if "description" in data and data["description"] is not None:
            workspace.description = str(data["description"])[:500]
        workspace.updated_at = utcnow()
        self._save()
        self.audit("workspace.updated", actor=actor, workspace_id=workspace.id,
                   resource_type="workspace", resource_id=workspace.id,
                   detail={"name": workspace.name, "slug": workspace.slug})
        return workspace

    def delete_workspace(self, workspace_id: str, *, actor: Principal | None = None) -> Workspace:
        """Delete an empty tenant.

        The local bootstrap tenant is protected.  Apps must be explicitly
        removed first so nobody accidentally hides an entire data tree from
        the control plane.  Tokens and memberships tied to the tenant go too.
        """
        self._require_workspace_admin(actor)
        workspace = self._workspace(workspace_id)
        if workspace.id == DEFAULT_WORKSPACE_ID:
            raise AppError("workspace_protected", "The local default tenant cannot be deleted", 409)
        if actor is not None and not self._has_workspace_admin_membership(actor, workspace_id):
            raise forbidden("You are not an admin of the target tenant")
        apps = [app for app in self.state.apps if app.tenant_id == workspace_id]
        if apps:
            raise AppError(
                "tenant_has_apps",
                "Delete every App in this tenant before deleting the tenant",
                409,
                {"apps": [{"id": app.id, "name": app.name} for app in apps]},
            )
        self.state.workspaces = [item for item in self.state.workspaces if item.id != workspace_id]
        self.state.memberships = [item for item in self.state.memberships if item.workspace_id != workspace_id]
        self.state.tokens = [item for item in self.state.tokens if item.workspace_id != workspace_id]
        self._save()
        self.audit("workspace.deleted", actor=actor, workspace_id=workspace_id,
                   resource_type="workspace", resource_id=workspace_id,
                   detail={"name": workspace.name, "slug": workspace.slug})
        return workspace

    # ── apps (one tenant may own many independent apps) ─────────────────

    def _app(self, app_id: str) -> App:
        app = next((a for a in self.state.apps if a.id == app_id), None)
        if app is None:
            raise not_found("app", app_id)
        return app

    def list_apps(self, *, tenant_id: str | None = None,
                  actor: Principal | None = None) -> list[App]:
        allowed = {w.id for w in self.list_workspaces(actor=actor)} if actor is not None else None
        result = list(self.state.apps)
        if tenant_id is not None:
            if allowed is not None and tenant_id not in allowed:
                return []
            result = [a for a in result if a.tenant_id == tenant_id]
        elif allowed is not None:
            result = [a for a in result if a.tenant_id in allowed]
        return result

    def create_app(self, payload: AppCreate, *, actor: Principal | None = None) -> App:
        self._require_workspace_admin(actor)
        tenant_id = (payload.tenant_id or (actor.workspace_id if actor else DEFAULT_WORKSPACE_ID)).strip()
        self._workspace(tenant_id)
        if actor is not None and not self._has_workspace_admin_membership(actor, tenant_id):
            raise forbidden("You are not an admin of the target tenant")
        name = (payload.name or "").strip()
        if not name:
            raise validation_error("An app name is required")
        slug = slugify(payload.slug or name, "app")
        if any(a.tenant_id == tenant_id and a.slug == slug for a in self.state.apps):
            raise AppError("app_conflict", f"App slug '{slug}' already exists in this tenant", 409)
        app = App(tenant_id=tenant_id, name=name[:120], slug=slug,
                  description=(payload.description or "")[:500], icon=(payload.icon or "")[:40])
        self.state.apps.append(app)
        self._save()
        self.audit("app.created", actor=actor, workspace_id=tenant_id,
                   resource_type="app", resource_id=app.id,
                   detail={"name": app.name, "slug": app.slug, "tenant_id": tenant_id})
        return app

    def update_app(self, app_id: str, payload: AppUpdate, *, actor: Principal | None = None) -> App:
        self._require_workspace_admin(actor)
        app = self._app(app_id)
        if actor is not None and not self._has_workspace_admin_membership(actor, app.tenant_id):
            raise forbidden("You are not an admin of the target tenant")
        data = payload.model_dump(exclude_unset=True)
        if "name" in data:
            name = (data["name"] or "").strip()
            if not name:
                raise validation_error("An app name is required")
            app.name = name[:120]
        if "slug" in data and data["slug"] is not None:
            slug = slugify(data["slug"], "app")
            if any(a.id != app.id and a.tenant_id == app.tenant_id and a.slug == slug for a in self.state.apps):
                raise AppError("app_conflict", f"App slug '{slug}' already exists in this tenant", 409)
            app.slug = slug
        for key in ("description", "icon"):
            if key in data and data[key] is not None:
                setattr(app, key, str(data[key])[:500])
        if "enabled" in data and data["enabled"] is not None:
            app.enabled = bool(data["enabled"])
        app.updated_at = utcnow()
        self._save()
        self.audit("app.updated", actor=actor, workspace_id=app.tenant_id,
                   resource_type="app", resource_id=app.id, detail={"name": app.name, "enabled": app.enabled})
        return app

    def delete_app(self, app_id: str, *, actor: Principal | None = None) -> App:
        self._require_workspace_admin(actor)
        app = self._app(app_id)
        if actor is not None and not self._has_workspace_admin_membership(actor, app.tenant_id):
            raise forbidden("You are not an admin of the target tenant")
        self.state.apps = [a for a in self.state.apps if a.id != app.id]
        self._save()
        self.audit("app.deleted", actor=actor, workspace_id=app.tenant_id,
                   resource_type="app", resource_id=app.id, detail={"name": app.name, "slug": app.slug})
        return app

    def add_member(self, workspace_id: str, payload: MembershipCreate, *, actor: Principal | None = None) -> Membership:
        self._require_workspace_admin(actor)
        self._workspace(workspace_id)
        if actor is not None:
            self._require_same_workspace(actor, workspace_id)
        self._user(payload.user_id)
        existing = self._membership(payload.user_id, workspace_id)
        if existing is not None:
            existing.role = payload.role
            membership = existing
        else:
            membership = Membership(user_id=payload.user_id, workspace_id=workspace_id, role=payload.role)
            self.state.memberships.append(membership)
        self._save()
        self.audit(
            "workspace.member_set", actor=actor, workspace_id=workspace_id,
            resource_type="membership", resource_id=membership.id,
            detail={"user_id": payload.user_id, "role": payload.role},
        )
        return membership

    def remove_member(self, workspace_id: str, user_id: str, *, actor: Principal | None = None) -> None:
        self._require_workspace_admin(actor)
        self._workspace(workspace_id)
        if actor is not None:
            self._require_same_workspace(actor, workspace_id)
        membership = self._membership(user_id, workspace_id)
        if membership is None:
            raise not_found("membership", f"{workspace_id}:{user_id}")
        # Never leave a workspace with no admin membership by accident.
        if membership.role == "admin":
            admins = [m for m in self.state.memberships
                      if m.workspace_id == workspace_id and m.role == "admin" and m.user_id != user_id]
            if not admins:
                raise validation_error("A workspace must keep at least one admin")
        self.state.memberships.remove(membership)
        self._save()
        self.audit(
            "workspace.member_removed", actor=actor, workspace_id=workspace_id,
            resource_type="membership", resource_id=membership.id, detail={"user_id": user_id},
        )

    def memberships_for(self, workspace_id: str) -> list[Membership]:
        return [m for m in self.state.memberships if m.workspace_id == workspace_id]

    # ── audit trail ─────────────────────────────────────────────────────

    def audit(
        self,
        action: str,
        *,
        actor: Principal | None = None,
        workspace_id: str | None = None,
        resource_type: str = "",
        resource_id: str = "",
        outcome: str = "success",
        detail: dict[str, Any] | None = None,
        actor_id: str | None = None,
        actor_name: str | None = None,
        actor_type: str | None = None,
    ) -> AuditEntry:
        ws = workspace_id if workspace_id is not None else (actor.workspace_id if actor else None)
        if actor_type is None:
            actor_type = "system" if actor is None else ("token" if actor.via == "token" else "user")
        entry = AuditEntry(
            actor_id=actor_id if actor_id is not None else (actor.user_id if actor else ""),
            actor_name=actor_name if actor_name is not None else (actor.name if actor else ""),
            actor_type=actor_type,
            workspace_id=ws,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            detail=sanitize_audit_detail(detail or {}),
        )
        try:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_path.open("a", encoding="utf-8") as fh:
                fh.write(entry.model_dump_json() + "\n")
            try:
                os.chmod(self.audit_path, 0o600)
            except OSError:  # pragma: no cover
                pass
        except Exception:  # noqa: BLE001 - audit failure must never break a request
            logger.exception("Could not append audit entry %s", action)
        return entry

    def read_audit(self, *, limit: int = 200, workspace_id: str | None = None) -> list[AuditEntry]:
        if not self.audit_path.exists():
            return []
        entries: list[AuditEntry] = []
        try:
            lines = self.audit_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for line in lines[-5000:]:
            try:
                entry = AuditEntry.model_validate_json(line)
            except Exception:  # noqa: BLE001
                continue
            if workspace_id is not None and entry.workspace_id not in (workspace_id, None):
                continue
            entries.append(entry)
        return entries[-max(1, limit):]


__all__ = [
    "SecurityService", "SecurityState", "DEFAULT_WORKSPACE_ID", "DEFAULT_APP_ID", "DEFAULT_ADMIN_ID",
    "sanitize_audit_detail", "ROLE_ALLOWED_SCOPES",
]
