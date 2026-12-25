"""Scope-aware facades around the existing definition/run repositories.

The shared catalog is the primary store (``platform.defs`` / ``platform.runs``
before wrapping).  An explicit App request gets a private overlay store rooted
at ``workspace/tenants/<tenant>/apps/<app>``.  General definitions stay
readable in every App and App-private definitions shadow a shared definition
with the same slug.  General records are never modified from an App request.
"""
from __future__ import annotations

from typing import Any

from app.core.errors import conflict
from app.core.tenancy import GENERAL_SCOPE, Scope, app_root, current_scope
from app.repositories.filesystem import FilesystemConversationRepository, FilesystemDefinitionStore
from app.repositories.postgres import PostgresDefinitionStore


def _scope_of(value: Any) -> tuple[str, str]:
    return (str(getattr(value, "tenant_id", GENERAL_SCOPE) or GENERAL_SCOPE),
            str(getattr(value, "app_id", GENERAL_SCOPE) or GENERAL_SCOPE))


def _matches(value: Any, scope: Scope) -> bool:
    return _scope_of(value) == (scope.tenant_id, scope.app_id)


def _stamp(value: Any, scope: Scope | None) -> dict[str, Any]:
    """Return a payload dict carrying the ownership of the write context."""
    data = value.model_dump() if hasattr(value, "model_dump") else dict(value)
    if scope is None:
        data["tenant_id"] = GENERAL_SCOPE
        data["app_id"] = GENERAL_SCOPE
    else:
        data["tenant_id"] = scope.tenant_id
        data["app_id"] = scope.app_id
    return data


class ScopedDefinitionStore:
    """DefinitionService-compatible store with shared + private overlay."""

    def __init__(self, platform: Any, base: Any) -> None:
        self.platform = platform
        self.base = base
        self._private: dict[tuple[str, str], Any] = {}

    def _scope(self) -> Scope | None:
        scope = current_scope()
        return None if scope is None else scope

    def _store(self, scope: Scope) -> Any:
        key = (scope.tenant_id, scope.app_id)
        if key not in self._private:
            if isinstance(self.base, PostgresDefinitionStore):
                self._private[key] = PostgresDefinitionStore(self.base.repo, scope=scope)
            else:
                self._private[key] = FilesystemDefinitionStore(app_root(self.platform.workspace, scope))
        return self._private[key]

    def _general(self) -> Any:
        return self.base

    # ── read side (overlay) ────────────────────────────────────────────

    def list(self, kind: str) -> list[Any]:
        scope = self._scope()
        if scope is None:
            return self.base.list(kind)
        private = self._store(scope).list(kind)
        shadowed = {getattr(item, "slug", None) for item in private if getattr(item, "slug", None)}
        return private + [item for item in self.base.list(kind)
                          if getattr(item, "slug", None) not in shadowed
                          and not any(item.id == p.id for p in private)]

    def get(self, kind: str, ident: str) -> Any | None:
        scope = self._scope()
        if scope is None:
            return self.base.get(kind, ident)
        found = self._store(scope).get(kind, ident)
        if found is not None:
            return found
        # A private record with the same slug shadows the general record even
        # when the caller looked the shared row up by id.  Fall back only when
        # the general row is not shadowed.
        general = self.base.get(kind, ident)
        if general is not None and getattr(general, "slug", None) in {
            getattr(p, "slug", None) for p in self._store(scope).list(kind)
        }:
            return self._store(scope).by_slug(kind, general.slug)
        return general

    def by_slug(self, kind: str, slug: str) -> Any | None:
        scope = self._scope()
        if scope is None:
            return self.base.by_slug(kind, slug)
        return self._store(scope).by_slug(kind, slug) or self.base.by_slug(kind, slug)

    def find_by_name(self, kind: str, name: str) -> Any | None:
        for item in self.list(kind):
            if getattr(item, "name", "") == name or getattr(item, "slug", "") == name:
                return item
        return None

    # ── write side ──────────────────────────────────────────────────────

    def create(self, kind: str, payload: Any) -> Any:
        scope = self._scope()
        if scope is None:
            return self.base.create(kind, payload)
        return self._store(scope).create(kind, _stamp(payload, scope))

    def update(self, kind: str, ident: str, patch: Any) -> Any:
        scope = self._scope()
        if scope is None:
            return self.base.update(kind, ident, patch)
        private = self._store(scope)
        if private.get(kind, ident) is not None:
            data = patch.model_dump(exclude_unset=True) if hasattr(patch, "model_dump") else dict(patch)
            # Never let a body move a private record back into the shared scope.
            data.pop("tenant_id", None)
            data.pop("app_id", None)
            return private.update(kind, ident, data or {})
        if self.base.get(kind, ident) is not None:
            raise conflict(
                "shared_definition_read_only",
                "This is a shared general template. Duplicate it into this App before editing.",
                {"kind": kind, "id": ident},
            )
        return private.update(kind, ident, patch)

    def delete(self, kind: str, ident: str) -> Any:
        scope = self._scope()
        if scope is None:
            return self.base.delete(kind, ident)
        private = self._store(scope)
        if private.get(kind, ident) is not None:
            return private.delete(kind, ident)
        if self.base.get(kind, ident) is not None:
            raise conflict("shared_definition_read_only",
                           "Shared general templates cannot be deleted from an App. Edit it in general scope.",
                           {"kind": kind, "id": ident})
        return private.delete(kind, ident)

    def replace_templates(self, items: list[Any]) -> None:
        scope = self._scope()
        if scope is None:
            self.base.replace_templates(items)
            return
        self._store(scope).replace_templates([item.model_copy(update={"tenant_id": scope.tenant_id, "app_id": scope.app_id})
                                              if hasattr(item, "model_copy") else item for item in items])

    def __getattr__(self, name: str) -> Any:
        return getattr(self.base, name)


class ScopedConversationRepository:
    """Conversation history lives only inside the active App's private root.

    General conversations stay in the legacy workspace root; an App never sees
    them.  The HTTP layer already validates the tenant/App scope before this
    wrapper runs.
    """

    def __init__(self, platform: Any, base: FilesystemConversationRepository) -> None:
        self.platform = platform
        self.base = base
        self._private: dict[tuple[str, str], FilesystemConversationRepository] = {}

    def _scope(self) -> Scope | None:
        return current_scope()

    def _repo(self) -> FilesystemConversationRepository:
        scope = self._scope()
        if scope is None:
            return self.base
        key = (scope.tenant_id, scope.app_id)
        if key not in self._private:
            self._private[key] = FilesystemConversationRepository(app_root(self.platform.workspace, scope))
        return self._private[key]

    def create(self, payload: Any, target_name: str | None = None) -> Any:
        scope = self._scope()
        if scope is not None:
            payload = payload.model_copy(update={"tenant_id": scope.tenant_id, "app_id": scope.app_id})
        return self._repo().create(payload, target_name=target_name)

    def list(self) -> list[Any]:
        return self._repo().list()

    def get(self, conversation_id: str) -> Any | None:
        return self._repo().get(conversation_id)

    def require(self, conversation_id: str) -> Any:
        return self._repo().require(conversation_id)

    def delete(self, conversation_id: str) -> None:
        self._repo().delete(conversation_id)

    def add_message(self, message: Any) -> Any:
        return self._repo().add_message(message)

    def get_messages(self, conversation_id: str) -> list[Any]:
        return self._repo().get_messages(conversation_id)


class ScopedRunRepository:
    """Filter run listings by the active App; mutations delegate by id.

    Runs are stored in the shared runtime journal, but every run carries its
    tenant/app owner.  Reads are exact-scope: the legacy no-header root only
    sees general runs, and an App only sees its own runs.  Internal runtime
    lookups still use ``get``/``require`` so the scheduler can re-enter a run's
    owner scope from a worker task.
    """

    def __init__(self, platform: Any, base: Any) -> None:
        self.platform = platform
        self.base = base

    def list(self) -> list[Any]:
        scope = current_scope() or Scope(GENERAL_SCOPE, GENERAL_SCOPE)
        return [run for run in self.base.list() if _matches(run, scope)]

    def __getattr__(self, name: str) -> Any:
        return getattr(self.base, name)
