"""Reserved PostgreSQL repository adapter.

Phase 1 is local-first and never imports psycopg at startup. This module makes
the future shared deployment concrete: the migration SQL mirrors the platform
models and this adapter imports the local definitions/templates/schedules
without changing the domain services. Run/conversation history migration stays
intentionally local in Phase 1 (see docs/STORAGE.md).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from app.core.errors import AppError, conflict, not_found
from app.core.utils import slugify, utcnow
from app.domain.models import TemplatePack
from app.repositories.filesystem import ID_PREFIX, KINDS, VERSIONED

DEFINITION_KINDS = ("agents", "skills", "tools", "workflows", "hives")


def migration_paths() -> list[Path]:
    """All PostgreSQL migrations in lexical order (001, 002, ...)."""
    folder = Path(__file__).resolve().parents[3] / "migrations" / "postgres"
    return sorted(path for path in folder.glob("*.sql") if path.is_file())


def schema_path() -> Path:
    paths = migration_paths()
    if not paths:
        return Path(__file__).resolve().parents[3] / "migrations" / "postgres" / "001_initial_schema.sql"
    return paths[0]


class PostgresRepository:
    """Small, parameterised adapter for the reserved PostgreSQL schema.

    ``psycopg`` is an optional dependency and is imported lazily, only when a
    caller actually connects. The default application path never constructs
    this class.
    """

    def __init__(self, dsn: str | None = None) -> None:
        self.dsn = dsn or os.environ.get("DATABASE_URL") or ""

    # ── connection / schema ──────────────────────────────────────────────
    def _connect(self):  # type: ignore[no-untyped-def]
        if not self.dsn:
            raise AppError("postgres_unavailable", "DATABASE_URL is not configured", 503)
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise AppError(
                "postgres_unavailable",
                "PostgreSQL support requires the optional dependency: pip install 'nexus-virtual-team[postgres]'",
                503,
            ) from exc
        return psycopg.connect(self.dsn, row_factory=dict_row)

    def ensure_schema(self) -> None:
        """Apply only migrations not yet recorded as applied (safe on boot).

        Migration SQL is idempotent, but migrations are incremental: replaying
        002 after 003 would recreate the legacy unscoped unique index, which
        can legitimately fail once two Apps share an idempotency key.  Honor
        the ``schema_migrations`` ledger and execute each file once.
        """
        with self._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                       version TEXT PRIMARY KEY,
                       applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                   )"""
            )
            applied = {
                str(row["version"])
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
        for path in migration_paths():
            if path.stem in applied:
                continue
            sql = path.read_text(encoding="utf-8")
            with self._connect() as conn:
                conn.execute(sql)

    def health(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT current_database() AS database, version() AS version").fetchone()
        return {"ok": True, "database": row["database"], "version": row["version"]}

    # ── import plan ──────────────────────────────────────────────────────
    @staticmethod
    def build_plan(store: Any) -> dict[str, Any]:
        """Describe exactly what would be imported, without a connection."""
        plan: dict[str, Any] = {
            "schema": str(schema_path()),
            "schema_exists": schema_path().is_file(),
            "definitions": {},
            "templates": 0,
            "schedules": 0,
            "definition_ids": [],
        }
        for kind in DEFINITION_KINDS:
            models = store.list(kind)
            plan["definitions"][kind] = len(models)
            plan["definition_ids"].extend(f"{kind}:{getattr(m, 'id', '')}" for m in models)
        plan["templates"] = len(store.list("templates"))
        plan["schedules"] = len(store.list("schedules"))
        return plan

    # ── writes ───────────────────────────────────────────────────────────
    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, default=str)

    def _upsert_definition(self, conn: Any, kind: str, model: Any) -> None:
        payload = self._json(model.model_dump(mode="json"))
        version = str(getattr(model, "version", "1"))
        tenant_id = str(getattr(model, "tenant_id", "general") or "general")
        app_id = str(getattr(model, "app_id", "general") or "general")
        conn.execute(
            """
            INSERT INTO definitions (tenant_id, app_id, kind, id, slug, name, version, enabled, payload, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
            ON CONFLICT (kind, id) DO UPDATE SET
                tenant_id = EXCLUDED.tenant_id, app_id = EXCLUDED.app_id,
                slug = EXCLUDED.slug, name = EXCLUDED.name, version = EXCLUDED.version,
                enabled = EXCLUDED.enabled, payload = EXCLUDED.payload, updated_at = EXCLUDED.updated_at
            """,
            (
                tenant_id, app_id,
                kind,
                model.id,
                getattr(model, "slug", "") or model.id,
                model.name,
                version,
                bool(getattr(model, "enabled", True)),
                payload,
                getattr(model, "created_at", None),
                getattr(model, "updated_at", None),
            ),
        )
        conn.execute(
            """
            INSERT INTO definition_versions (tenant_id, app_id, kind, id, version, payload)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb)
            ON CONFLICT (kind, id, version) DO NOTHING
            """,
            (tenant_id, app_id, kind, model.id, version, payload),
        )

    def _upsert_template(self, conn: Any, template: Any) -> None:
        conn.execute(
            """
            INSERT INTO templates (tenant_id, app_id, id, slug, name, payload, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, NOW())
            ON CONFLICT (id) DO UPDATE SET tenant_id = EXCLUDED.tenant_id, app_id = EXCLUDED.app_id,
                slug = EXCLUDED.slug, name = EXCLUDED.name,
                payload = EXCLUDED.payload, updated_at = NOW()
            """,
            (
                str(getattr(template, "tenant_id", "general") or "general"),
                str(getattr(template, "app_id", "general") or "general"),
                template.id,
                getattr(template, "slug", "") or template.id,
                template.name,
                self._json(template.model_dump(mode="json")),
            ),
        )

    def _upsert_schedule(self, conn: Any, schedule: Any) -> None:
        conn.execute(
            """
            INSERT INTO schedules (tenant_id, app_id, id, slug, name, target_id, target_type, enabled, trigger_type,
                                   trigger_config, payload, created_at, updated_at, next_run_at,
                                   last_run_at, last_run_id, last_status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET tenant_id = EXCLUDED.tenant_id, app_id = EXCLUDED.app_id,
                slug = EXCLUDED.slug, name = EXCLUDED.name,
                target_id = EXCLUDED.target_id, target_type = EXCLUDED.target_type,
                enabled = EXCLUDED.enabled, trigger_type = EXCLUDED.trigger_type,
                trigger_config = EXCLUDED.trigger_config, payload = EXCLUDED.payload,
                updated_at = EXCLUDED.updated_at, next_run_at = EXCLUDED.next_run_at,
                last_run_at = EXCLUDED.last_run_at, last_run_id = EXCLUDED.last_run_id,
                last_status = EXCLUDED.last_status
            """,
            (
                str(getattr(schedule, "tenant_id", "general") or "general"),
                str(getattr(schedule, "app_id", "general") or "general"),
                schedule.id,
                getattr(schedule, "slug", "") or schedule.id,
                schedule.name,
                schedule.target_id,
                schedule.target_type,
                schedule.enabled,
                schedule.trigger_type,
                self._json(schedule.trigger_config),
                self._json(schedule.model_dump(mode="json")),
                getattr(schedule, "created_at", None),
                getattr(schedule, "updated_at", None),
                getattr(schedule, "next_run_at", None),
                getattr(schedule, "last_run_at", None),
                getattr(schedule, "last_run_id", None),
                getattr(schedule, "last_status", None),
            ),
        )

    def import_definition_store(self, store: Any, *, dry_run: bool = True) -> dict[str, Any]:
        """Import the local definition store. Dry-run never opens a database."""
        plan = self.build_plan(store)
        plan["dry_run"] = dry_run
        if dry_run:
            return plan
        if not plan["schema_exists"]:
            raise AppError("postgres_schema_missing", "Migration SQL file was not found", 500)
        self.ensure_schema()
        with self._connect() as conn:
            for kind in DEFINITION_KINDS:
                for model in store.list(kind):
                    self._upsert_definition(conn, kind, model)
            for template in store.list("templates"):
                self._upsert_template(conn, template)
            for schedule in store.list("schedules"):
                self._upsert_schedule(conn, schedule)
        plan["imported"] = True
        return plan

    def list_definitions(self, kind: str) -> list[dict[str, Any]]:
        if kind not in DEFINITION_KINDS:
            raise AppError("validation_error", f"Unsupported definition kind: {kind}", 400)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, slug, name, version, enabled, payload FROM definitions WHERE kind = %s ORDER BY updated_at DESC",
                (kind,),
            ).fetchall()
        return [dict(row) for row in rows]


class PostgresDefinitionStore:
    """DefinitionService-compatible repository backed by PostgreSQL JSONB.

    Implements the same public surface as ``FilesystemDefinitionStore`` for all
    CRUD kinds, schedules and template packs. Connections are opened per call;
    there is deliberately no cross-process cache, so a second API/worker
    process immediately sees edits made by the first.
    """

    def __init__(self, repository: PostgresRepository, scope: Any = None) -> None:
        self.repo = repository
        self.scope = scope  # None = unscoped general store; Scope = private App store

    # ── helpers ──────────────────────────────────────────────────────────
    @staticmethod
    def _check_kind(kind: str) -> None:
        if kind not in KINDS:
            raise AppError("unknown_kind", f"Unknown definition kind: {kind}", 400)

    def _rows(self, kind: str, *, slug: str | None = None) -> list[Any]:
        scope_sql, scope_args = "", ()
        if self.scope is not None:
            scope_sql = " WHERE tenant_id = %s AND app_id = %s"
            scope_args = (self.scope.tenant_id, self.scope.app_id)
        with self.repo._connect() as conn:
            if kind == "templates":
                rows = conn.execute("SELECT payload FROM templates" + scope_sql + " ORDER BY name", scope_args).fetchall()
            elif kind == "schedules":
                if slug is None:
                    rows = conn.execute("SELECT payload FROM schedules" + scope_sql + " ORDER BY name", scope_args).fetchall()
                else:
                    joiner = " AND" if scope_sql else " WHERE"
                    rows = conn.execute(
                        "SELECT payload FROM schedules" + scope_sql + joiner + " slug = %s", scope_args + (slug,)
                    ).fetchall()
            elif slug is None:
                joiner = " AND" if scope_sql else " WHERE"
                rows = conn.execute(
                    "SELECT payload FROM definitions" + scope_sql + joiner + " kind = %s ORDER BY created_at, id",
                    scope_args + (kind,),
                ).fetchall()
            else:
                joiner = " AND" if scope_sql else " WHERE"
                rows = conn.execute(
                    "SELECT payload FROM definitions" + scope_sql + joiner + " kind = %s AND slug = %s",
                    scope_args + (kind, slug),
                ).fetchall()
        return rows

    def _models(self, kind: str, *, slug: str | None = None) -> list[Any]:
        models = []
        for row in self._rows(kind, slug=slug):
            payload = row["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            models.append(KINDS[kind].model_validate(payload))
        if kind == "schedules":
            models.sort(key=lambda model: model.name.lower())
        if self.scope is not None:
            models = [
                model for model in models
                if getattr(model, "tenant_id", "general") == self.scope.tenant_id
                and getattr(model, "app_id", "general") == self.scope.app_id
            ]
        return models

    def list(self, kind: str) -> list[Any]:
        self._check_kind(kind)
        return self._models(kind)

    def get(self, kind: str, ident: str) -> Any | None:
        self._check_kind(kind)
        for model in self.list(kind):
            if model.id == ident:
                return model
        for model in self.list(kind):
            if getattr(model, "slug", None) == ident:
                return model
        return None

    def by_slug(self, kind: str, slug: str) -> Any | None:
        self._check_kind(kind)
        models = self._models(kind, slug=slug)
        return models[0] if models else None

    def find_by_name(self, kind: str, name: str) -> Any | None:
        for model in self.list(kind):
            if getattr(model, "name", "") == name or getattr(model, "slug", "") == name:
                return model
        return None

    def _ensure_unique(self, kind: str, data: dict[str, Any], exclude_id: str | None = None) -> None:
        slug = data.get("slug")
        for model in self.list(kind):
            if getattr(model, "slug", None) == slug and model.id != exclude_id:
                raise conflict(
                    "slug_conflict",
                    f"{kind[:-1].capitalize()} slug '{slug}' is already in use",
                    {"kind": kind, "slug": slug, "existing_id": model.id},
                )

    def _write(self, conn: Any, kind: str, model: Any) -> None:
        if kind == "templates":
            self.repo._upsert_template(conn, model)
        elif kind == "schedules":
            self.repo._upsert_schedule(conn, model)
        else:
            self.repo._upsert_definition(conn, kind, model)

    # ── CRUD ─────────────────────────────────────────────────────────────
    def create(self, kind: str, payload: Any) -> Any:
        self._check_kind(kind)
        raw = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
        if self.scope is not None:
            raw["tenant_id"] = self.scope.tenant_id
            raw["app_id"] = self.scope.app_id
        if kind == "templates":
            raw.setdefault("id", f"tpl_{os.urandom(4).hex()}")
            model = TemplatePack.model_validate(raw)
            with self.repo._connect() as conn:
                self._write(conn, kind, model)
            return model
        raw.setdefault("id", new_id_for(kind))
        name = raw.get("name") or kind[:-1].capitalize()
        raw["name"] = name
        raw["slug"] = slugify(raw.get("slug") or name, kind[:-1])
        now = utcnow()
        raw.setdefault("created_at", now)
        raw.setdefault("updated_at", now)
        if kind == "skills":
            raw.setdefault("version", "1.0.0")
        elif kind in VERSIONED:
            raw["version"] = 1
        model = KINDS[kind].model_validate(raw)
        self._ensure_unique(kind, model.model_dump())
        with self.repo._connect() as conn:
            self._write(conn, kind, model)
        return model

    def update(self, kind: str, ident: str, patch: Any) -> Any:
        self._check_kind(kind)
        if kind == "templates":
            raise AppError("method_not_allowed", "Templates are read-only", 405)
        existing = self.get(kind, ident)
        if existing is None:
            raise not_found(kind[:-1], ident)
        old_data = existing.model_dump()
        new_data = patch.model_dump() if hasattr(patch, "model_dump") else dict(patch)
        merged = {**old_data, **new_data}
        merged["id"] = existing.id
        merged["created_at"] = existing.created_at
        merged["updated_at"] = utcnow()
        merged["slug"] = slugify(merged.get("slug") or existing.name)
        if kind in VERSIONED:
            merged["version"] = int(getattr(existing, "version", 1)) + 1
        elif kind == "skills":
            merged["version"] = merged.get("version") or getattr(existing, "version", "1.0.0")
        model = KINDS[kind].model_validate(merged)
        self._ensure_unique(kind, model.model_dump(), exclude_id=existing.id)
        with self.repo._connect() as conn:
            self._write(conn, kind, model)
        return model

    def delete(self, kind: str, ident: str) -> Any:
        self._check_kind(kind)
        existing = self.get(kind, ident)
        if existing is None:
            raise not_found(kind[:-1] if kind != "templates" else "template", ident)
        with self.repo._connect() as conn:
            if kind == "templates":
                conn.execute("DELETE FROM templates WHERE id = %s", (existing.id,))
            elif kind == "schedules":
                conn.execute("DELETE FROM schedules WHERE id = %s", (existing.id,))
            else:
                conn.execute("DELETE FROM definitions WHERE kind = %s AND id = %s", (kind, existing.id))
        return existing

    def replace_templates(self, items: list[Any]) -> None:
        with self.repo._connect() as conn:
            if self.scope is None:
                conn.execute("DELETE FROM templates")
            else:
                rows = conn.execute("SELECT id, payload FROM templates").fetchall()
                for row in rows:
                    payload = row["payload"]
                    if isinstance(payload, str):
                        payload = json.loads(payload)
                    if (payload or {}).get("tenant_id", "general") == self.scope.tenant_id and \
                            (payload or {}).get("app_id", "general") == self.scope.app_id:
                        conn.execute("DELETE FROM templates WHERE id = %s", (row["id"],))
            for template in items:
                if self.scope is not None:
                    template = template.model_copy(update={
                        "tenant_id": self.scope.tenant_id, "app_id": self.scope.app_id,
                    })
                self.repo._upsert_template(conn, template)


def new_id_for(kind: str) -> str:
    """Use the same id shape as the filesystem store without importing its writer."""
    from app.core.utils import new_id

    return new_id(ID_PREFIX[kind])


class PostgresRunRepository:
    """PostgreSQL run/event repository with process-local object identity.

    The file repository returns the same ``Run`` instance for every ``get``;
    the runtime relies on that identity while it mutates the object through
    several helper calls and then saves it.  PostgreSQL reads create new
    instances, so we keep a process-local identity cache *and* check the
    database on every clean read.  An object that has unsaved in-process
    changes is authoritative for this process; a clean one is refreshed from
    the database so an API process sees writes made by a separate worker.

    The complete ``Run`` document lives in ``runs.payload`` (JSONB); envelope
    columns such as status/workspace are queries/index-friendly copies.
    """

    def __init__(self, repository: PostgresRepository) -> None:
        self.repo = repository
        self._cache: dict[str, Any] = {}
        # Canonical JSON dict of the last value loaded from or written to the
        # database.  Comparing the live model with this snapshot tells us
        # whether the in-memory object has unsaved runtime mutations.
        self._clean: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _data(run: Any) -> dict[str, Any]:
        return run.model_dump(mode="json")

    def _remember(self, run: Any) -> None:
        self._cache[run.id] = run
        self._clean[run.id] = self._data(run)

    def _is_dirty(self, run: Any) -> bool:
        return self._clean.get(run.id) != self._data(run)

    @staticmethod
    def _replace_in_place(cached: Any, fresh: Any) -> None:
        """Keep the runtime's references valid after a cross-process reload."""
        cached.__dict__.clear()
        cached.__dict__.update(fresh.__dict__)

    def save(self, run: Any) -> None:
        data = run.model_dump(mode="json")
        payload = self.repo._json(data)
        # Run.updated_at is optional on the domain model but NOT NULL in the
        # envelope table; fall back to the creation time (the JSON payload is
        # still authoritative for the domain value).
        updated_at = getattr(run, "updated_at", None) or getattr(run, "created_at", None)
        with self.repo._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    id, orchestration_type, target_id, target_slug, target_name, target_version,
                    status, title, task, input, definition_snapshot, result, error, payload,
                    source, workspace_id, created_by, idempotency_key, created_at, updated_at,
                    started_at, finished_at, tenant_id, app_id
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb,
                    %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (id) DO UPDATE SET
                    orchestration_type = EXCLUDED.orchestration_type,
                    target_id = EXCLUDED.target_id, target_slug = EXCLUDED.target_slug,
                    target_name = EXCLUDED.target_name, target_version = EXCLUDED.target_version,
                    status = EXCLUDED.status, title = EXCLUDED.title, task = EXCLUDED.task,
                    input = EXCLUDED.input, definition_snapshot = EXCLUDED.definition_snapshot,
                    result = EXCLUDED.result, error = EXCLUDED.error, payload = EXCLUDED.payload,
                    source = EXCLUDED.source, workspace_id = EXCLUDED.workspace_id,
                    created_by = EXCLUDED.created_by, idempotency_key = EXCLUDED.idempotency_key,
                    updated_at = EXCLUDED.updated_at, started_at = EXCLUDED.started_at,
                    finished_at = EXCLUDED.finished_at,
                    tenant_id = EXCLUDED.tenant_id, app_id = EXCLUDED.app_id
                """,
                (
                    run.id, str(run.orchestration_type), run.target_id, run.target_slug,
                    run.target_name, str(run.target_version), str(run.status), run.title, run.task,
                    self.repo._json(run.input), self.repo._json(run.definition_snapshot),
                    self.repo._json(run.result), self.repo._json(run.error), payload,
                    run.source, run.workspace_id, run.created_by, run.idempotency_key,
                    run.created_at, updated_at, run.started_at, run.finished_at,
                    getattr(run, "tenant_id", "general"), getattr(run, "app_id", "general"),
                ),
            )
        self._remember(run)

    def _row_to_run(self, row: Any) -> Any:
        from app.domain.models import Run

        payload = row["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        return Run.model_validate(payload)

    def get(self, run_id: str) -> Any | None:
        cached = self._cache.get(run_id)
        if cached is not None and self._is_dirty(cached):
            # A runtime helper is midway through mutating this instance.  Do
            # not clobber those in-memory edits with the last saved snapshot.
            return cached
        with self.repo._connect() as conn:
            row = conn.execute("SELECT payload FROM runs WHERE id = %s", (run_id,)).fetchone()
        if not row:
            self._cache.pop(run_id, None)
            self._clean.pop(run_id, None)
            return None
        fresh = self._row_to_run(row)
        if cached is None:
            self._remember(fresh)
            return fresh
        if self._data(cached) != self._data(fresh):
            self._replace_in_place(cached, fresh)
        self._clean[run_id] = self._data(fresh)
        return cached

    def require(self, run_id: str) -> Any:
        run = self.get(run_id)
        if run is None:
            raise not_found("run", run_id)
        return run

    def list(self) -> list[Any]:
        with self.repo._connect() as conn:
            rows = conn.execute("SELECT payload FROM runs ORDER BY created_at DESC, id").fetchall()
        result: list[Any] = []
        seen: set[str] = set()
        for row in rows:
            fresh = self._row_to_run(row)
            seen.add(fresh.id)
            cached = self._cache.get(fresh.id)
            if cached is not None and self._is_dirty(cached):
                result.append(cached)
                continue
            if cached is None:
                self._remember(fresh)
                result.append(fresh)
                continue
            if self._data(cached) != self._data(fresh):
                self._replace_in_place(cached, fresh)
            self._clean[fresh.id] = self._data(fresh)
            result.append(cached)
        # A missing row should not survive in the cache (runs are not deleted
        # today, but keep this correct if a cleanup API is added later).
        for run_id in list(self._cache):
            if run_id not in seen and not self._is_dirty(self._cache[run_id]):
                self._cache.pop(run_id, None)
                self._clean.pop(run_id, None)
        return result

    def append_event(self, event: Any) -> None:
        with self.repo._connect() as conn:
            # Two processes (e.g. API approval + worker event) may allocate the
            # same next sequence.  The unique (run_id, sequence) index lets us
            # retry instead of silently dropping one event.
            for _ in range(1000):
                inserted = conn.execute(
                    """
                    INSERT INTO run_events (
                        event_id, run_id, trace_id, span_id, parent_span_id, sequence, event_type,
                        actor, step, status, summary, payload, visibility, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (run_id, sequence) DO NOTHING
                    RETURNING sequence
                    """,
                    (
                        event.event_id, event.run_id, event.trace_id, event.span_id, event.parent_span_id,
                        event.sequence, event.event_type,
                        self.repo._json(event.actor.model_dump(mode="json")),
                        self.repo._json(event.step), event.status, event.summary,
                        self.repo._json(event.payload), event.visibility, event.timestamp,
                    ),
                ).fetchone()
                if inserted is not None:
                    return
                row = conn.execute(
                    "SELECT COALESCE(MAX(sequence), 0) AS last FROM run_events WHERE run_id = %s",
                    (event.run_id,),
                ).fetchone()
                event.sequence = max(int(row["last"]) + 1, int(event.sequence) + 1)
        raise AppError("event_sequence_conflict", "Could not allocate an event sequence", 503)

    def _row_to_event(self, row: Any) -> Any:
        from app.domain.models import RunEvent

        def as_json(value: Any, default: Any) -> Any:
            if value is None:
                return default
            if isinstance(value, str):
                try:
                    return json.loads(value)
                except Exception:  # noqa: BLE001
                    return default
            return value

        return RunEvent(
            event_id=row.get("event_id") or f"evt_db_{row.get('id', 0)}",
            run_id=row["run_id"],
            trace_id=row.get("trace_id") or "",
            span_id=row.get("span_id") or "",
            parent_span_id=row.get("parent_span_id"),
            sequence=int(row["sequence"]),
            event_type=row["event_type"],
            timestamp=row.get("created_at"),
            actor=as_json(row.get("actor"), {}),
            step=as_json(row.get("step"), {}),
            status=row.get("status"),
            summary=row.get("summary") or "",
            payload=as_json(row.get("payload"), {}),
            visibility=row.get("visibility") or "public",
        )

    def get_events(self, run_id: str, after_sequence: int = 0, limit: int | None = None) -> list[Any]:
        sql = (
            "SELECT id, event_id, run_id, trace_id, span_id, parent_span_id, sequence, event_type, "
            "actor, step, status, summary, payload, visibility, created_at FROM run_events "
            "WHERE run_id = %s AND sequence > %s ORDER BY sequence"
        )
        params: list[Any] = [run_id, after_sequence]
        if limit is not None:
            sql += " LIMIT %s"
            params.append(limit)
        with self.repo._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_event(row) for row in rows]

    def last_sequence(self, run_id: str) -> int:
        with self.repo._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(sequence), 0) AS last FROM run_events WHERE run_id = %s",
                (run_id,),
            ).fetchone()
        return int(row["last"] if row else 0)

    def find_artifact(self, artifact_id: str) -> Any | None:
        for run in self.list():
            for artifact in run.artifacts:
                if artifact.id == artifact_id:
                    return artifact
        return None

    def find_approval(self, approval_id: str) -> tuple[Any | None, Any | None]:
        for run in self.list():
            for approval in run.approvals:
                if approval.id == approval_id:
                    return approval, run
        return None, None
