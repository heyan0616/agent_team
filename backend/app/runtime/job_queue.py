"""Durable, lease-based job queue for queued run execution.

SQLite is the zero-dependency local driver (WAL + BEGIN IMMEDIATE for atomic
claims), PostgreSQL uses the same ``queue_jobs`` table and advisory locks for
multi-worker claims, and Redis (optional) uses Lua scripts for the same
claim/lease semantics.  The run repository remains the source of truth for run
state; jobs are just delivery tokens.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.core.errors import AppError
from app.core.tenancy import GENERAL_SCOPE, current_scope
from app.core.utils import new_id

logger = logging.getLogger("nexus.queue")

UTC = timezone.utc
STATUSES = ("queued", "leased", "completed", "failed", "cancelled")


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat() if dt is not None else None


def _parse(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return None


def resolve_queue_scope(
    tenant_id: str | None = None, app_id: str | None = None,
) -> tuple[str, str]:
    """Resolve the tenant/app pair stored on a queue job.

    Callers that act for a Run should pass the Run's scope explicitly.  Direct
    enqueue calls inherit the active request scope, or General when there is
    no scope context.
    """
    if tenant_id is None and app_id is None:
        scope = current_scope()
        if scope is None:
            return GENERAL_SCOPE, GENERAL_SCOPE
        return scope.tenant_id, scope.app_id
    if not tenant_id or not app_id:
        raise AppError("scope_required", "Send both tenant_id and app_id to enqueue a job.", 400)
    return tenant_id, app_id


@dataclass(slots=True)
class QueueJob:
    id: str
    kind: str
    run_id: str
    payload: dict[str, Any]
    status: str
    attempts: int
    max_attempts: int
    idempotency_key: str | None
    available_at: str | None
    lease_owner: str | None
    lease_expires_at: str | None
    error: str | None
    created_at: str | None
    updated_at: str | None
    finished_at: str | None
    tenant_id: str = GENERAL_SCOPE
    app_id: str = GENERAL_SCOPE

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class JobQueue:
    """Queue interface used by QueueWorker and API enqueue paths."""

    backend = "base"

    async def enqueue(
        self, kind: str, run_id: str = "", *, payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None, max_attempts: int | None = None,
        available_at: datetime | None = None,
        tenant_id: str | None = None, app_id: str | None = None,
    ) -> tuple[QueueJob, bool]:
        raise NotImplementedError

    async def claim(
        self, worker_id: str, *, limit: int = 1, lease_seconds: float = 30.0,
        concurrency_limit: int | None = None,
    ) -> list[QueueJob]:
        raise NotImplementedError

    async def heartbeat(self, job_id: str, worker_id: str, lease_seconds: float = 30.0) -> bool:
        raise NotImplementedError

    async def complete(self, job_id: str, worker_id: str) -> bool:
        raise NotImplementedError

    async def fail(
        self, job_id: str, worker_id: str, error: str, *, retry_delay: float = 0.0,
    ) -> str:
        """Fail a leased job: returns ``queued`` (retry) or ``failed`` (dead)."""
        raise NotImplementedError

    async def release(self, job_id: str, worker_id: str, error: str | None = None) -> bool:
        """Return a leased job to the queue without consuming an attempt."""
        raise NotImplementedError

    async def cancel_for_run(self, run_id: str) -> int:
        raise NotImplementedError

    async def get(self, job_id: str) -> QueueJob | None:
        raise NotImplementedError

    async def get_by_run(self, run_id: str) -> QueueJob | None:
        raise NotImplementedError

    async def list_jobs(self, status: str | None = None, limit: int = 100) -> list[QueueJob]:
        raise NotImplementedError

    async def stats(self) -> dict[str, Any]:
        raise NotImplementedError

    async def close(self) -> None:
        return None


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS queue_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    run_id TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    idempotency_key TEXT,
    available_at TEXT NOT NULL,
    lease_owner TEXT,
    lease_expires_at TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT,
    tenant_id TEXT NOT NULL DEFAULT 'general',
    app_id TEXT NOT NULL DEFAULT 'general'
);
CREATE INDEX IF NOT EXISTS idx_queue_jobs_claim ON queue_jobs(status, available_at, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_queue_jobs_run ON queue_jobs(run_id);
"""

# Run after ALTERing databases created before scope-aware queue jobs.  The old
# global unique index is replaced with a scope-qualified one, so two Apps can
# use the same client-supplied idempotency key without colliding.
SQLITE_SCOPE_INDEXES = """
DROP INDEX IF EXISTS idx_queue_jobs_idempotency;
CREATE UNIQUE INDEX IF NOT EXISTS uq_queue_jobs_scope_idempotency
    ON queue_jobs(tenant_id, app_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
"""


def _job_from_sqlite(row: sqlite3.Row) -> QueueJob:
    data = dict(row)
    payload = data.get("payload")
    if isinstance(payload, str):
        try:
            data["payload"] = json.loads(payload)
        except Exception:  # noqa: BLE001
            data["payload"] = {}
    return QueueJob(**data)


class SQLiteJobQueue(JobQueue):
    backend = "sqlite"

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SQLITE_SCHEMA)
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(queue_jobs)").fetchall()
            }
            if "tenant_id" not in columns:
                conn.execute(
                    "ALTER TABLE queue_jobs ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'general'"
                )
            if "app_id" not in columns:
                conn.execute(
                    "ALTER TABLE queue_jobs ADD COLUMN app_id TEXT NOT NULL DEFAULT 'general'"
                )
            conn.executescript(SQLITE_SCOPE_INDEXES)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    async def enqueue(
        self, kind: str, run_id: str = "", *, payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None, max_attempts: int | None = None,
        available_at: datetime | None = None,
        tenant_id: str | None = None, app_id: str | None = None,
    ) -> tuple[QueueJob, bool]:
        now = _now()
        avail = available_at or now
        tenant_id, app_id = resolve_queue_scope(tenant_id, app_id)
        with self._connect() as conn:
            if idempotency_key:
                row = conn.execute(
                    """SELECT * FROM queue_jobs
                       WHERE tenant_id = ? AND app_id = ? AND idempotency_key = ?""",
                    (tenant_id, app_id, idempotency_key),
                ).fetchone()
                if row is not None:
                    return _job_from_sqlite(row), False
            job_id = new_id("job")
            try:
                conn.execute(
                    """INSERT INTO queue_jobs (id, kind, run_id, payload, status, attempts,
                           max_attempts, idempotency_key, available_at, created_at, updated_at,
                           tenant_id, app_id)
                       VALUES (?, ?, ?, ?, 'queued', 0, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        job_id, kind, run_id, json.dumps(payload or {}, ensure_ascii=False),
                        int(max_attempts if max_attempts is not None else 3), idempotency_key,
                        _iso(avail), _iso(now), _iso(now), tenant_id, app_id,
                    ),
                )
            except sqlite3.IntegrityError:
                if idempotency_key:
                    row = conn.execute(
                        """SELECT * FROM queue_jobs
                           WHERE tenant_id = ? AND app_id = ? AND idempotency_key = ?""",
                        (tenant_id, app_id, idempotency_key),
                    ).fetchone()
                    if row is not None:
                        return _job_from_sqlite(row), False
                raise
            row = conn.execute("SELECT * FROM queue_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_from_sqlite(row), True

    async def claim(
        self, worker_id: str, *, limit: int = 1, lease_seconds: float = 30.0,
        concurrency_limit: int | None = None,
    ) -> list[QueueJob]:
        now = _now()
        now_iso = _iso(now)
        expired = _iso(now)
        claimed: list[QueueJob] = []
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            # Leases that exhausted retries become dead jobs rather than being
            # reclaimed forever.
            conn.execute(
                """UPDATE queue_jobs
                   SET status = 'failed', lease_owner = NULL, lease_expires_at = NULL,
                       updated_at = ?, finished_at = ?,
                       error = COALESCE(error, 'Lease expired after max attempts')
                   WHERE status = 'leased' AND lease_expires_at IS NOT NULL
                     AND lease_expires_at <= ? AND attempts >= max_attempts""",
                (now_iso, now_iso, expired),
            )
            if concurrency_limit is not None:
                active = conn.execute(
                    "SELECT COUNT(*) FROM queue_jobs WHERE status = 'leased'", ()
                ).fetchone()[0]
                remaining = int(concurrency_limit) - int(active)
                if remaining <= 0:
                    conn.execute("COMMIT")
                    return []
                limit = min(max(1, int(limit)), remaining)
            rows = conn.execute(
                """SELECT id FROM queue_jobs
                   WHERE attempts < max_attempts
                     AND ((status = 'queued' AND available_at <= ?)
                       OR (status = 'leased' AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?))
                   ORDER BY available_at, created_at LIMIT ?""",
                (now_iso, expired, max(1, int(limit))),
            ).fetchall()
            for row in rows:
                expires = _iso(now + timedelta(seconds=lease_seconds))
                updated = conn.execute(
                    """UPDATE queue_jobs
                       SET status = 'leased', lease_owner = ?, lease_expires_at = ?,
                           attempts = attempts + 1, updated_at = ?
                       WHERE id = ? RETURNING *""",
                    (worker_id, expires, now_iso, row["id"]),
                ).fetchone()
                if updated is not None:
                    claimed.append(_job_from_sqlite(updated))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return claimed

    async def heartbeat(self, job_id: str, worker_id: str, lease_seconds: float = 30.0) -> bool:
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE queue_jobs SET lease_expires_at = ?, updated_at = ?
                   WHERE id = ? AND status = 'leased' AND lease_owner = ?""",
                (_iso(now + timedelta(seconds=lease_seconds)), _iso(now), job_id, worker_id),
            )
        return cur.rowcount > 0

    async def complete(self, job_id: str, worker_id: str) -> bool:
        now = _iso(_now())
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE queue_jobs SET status = 'completed', finished_at = ?, updated_at = ?,
                       lease_expires_at = NULL
                   WHERE id = ? AND status = 'leased' AND lease_owner = ?""",
                (now, now, job_id, worker_id),
            )
        return cur.rowcount > 0

    async def fail(
        self, job_id: str, worker_id: str, error: str, *, retry_delay: float = 0.0,
    ) -> str:
        now = _now()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM queue_jobs WHERE id = ? AND status = 'leased' AND lease_owner = ?",
                (job_id, worker_id),
            ).fetchone()
            if row is None:
                return ""
            if int(row["attempts"]) >= int(row["max_attempts"]):
                conn.execute(
                    """UPDATE queue_jobs SET status = 'failed', error = ?, finished_at = ?,
                           updated_at = ?, lease_expires_at = NULL
                       WHERE id = ?""",
                    (error[:2000], _iso(now), _iso(now), job_id),
                )
                return "failed"
            conn.execute(
                """UPDATE queue_jobs SET status = 'queued', error = ?, available_at = ?,
                       updated_at = ?, lease_owner = NULL, lease_expires_at = NULL
                   WHERE id = ?""",
                (
                    error[:2000], _iso(now + timedelta(seconds=max(0.0, retry_delay))),
                    _iso(now), job_id,
                ),
            )
            return "queued"

    async def release(self, job_id: str, worker_id: str, error: str | None = None) -> bool:
        now = _iso(_now())
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE queue_jobs SET status = 'queued', lease_owner = NULL,
                       lease_expires_at = NULL, updated_at = ?, available_at = ?,
                       error = COALESCE(?, error)
                   WHERE id = ? AND status = 'leased' AND lease_owner = ?""",
                (now, now, error, job_id, worker_id),
            )
        return cur.rowcount > 0

    async def cancel_for_run(self, run_id: str) -> int:
        now = _iso(_now())
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE queue_jobs SET status = 'cancelled', updated_at = ?,
                       lease_expires_at = NULL, error = COALESCE(error, 'Run cancelled')
                   WHERE run_id = ? AND status IN ('queued', 'leased')""",
                (now, run_id),
            )
        return cur.rowcount

    async def get(self, job_id: str) -> QueueJob | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM queue_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_from_sqlite(row) if row else None

    async def get_by_run(self, run_id: str) -> QueueJob | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM queue_jobs WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        return _job_from_sqlite(row) if row else None

    async def list_jobs(self, status: str | None = None, limit: int = 100) -> list[QueueJob]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM queue_jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM queue_jobs ORDER BY created_at DESC LIMIT ?", (int(limit),),
                ).fetchall()
        return [_job_from_sqlite(row) for row in rows]

    async def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            counts = {row["status"]: int(row["n"]) for row in conn.execute(
                "SELECT status, COUNT(*) AS n FROM queue_jobs GROUP BY status"
            ).fetchall()}
            oldest = conn.execute(
                "SELECT MIN(created_at) AS oldest FROM queue_jobs WHERE status = 'queued'"
            ).fetchone()["oldest"]
            expired = conn.execute(
                "SELECT COUNT(*) AS n FROM queue_jobs WHERE status='leased' AND lease_expires_at <= ?",
                (_iso(_now()),),
            ).fetchone()["n"]
        return {
            "backend": self.backend,
            "counts": {status: counts.get(status, 0) for status in STATUSES},
            "pending": counts.get("queued", 0),
            "leased": counts.get("leased", 0),
            "expired_leases": int(expired),
            "oldest_queued_at": oldest,
        }


def _pg_job(row: Any) -> QueueJob:
    data = dict(row)
    payload = data.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:  # noqa: BLE001
            payload = {}
    data["payload"] = payload or {}
    for field in ("available_at", "lease_expires_at", "created_at", "updated_at", "finished_at"):
        value = data.get(field)
        if isinstance(value, datetime):
            data[field] = value.astimezone(UTC).isoformat()
    return QueueJob(**data)


class PostgresJobQueue(JobQueue):
    backend = "postgres"

    def __init__(self, repository: Any) -> None:
        self.repo = repository

    async def enqueue(
        self, kind: str, run_id: str = "", *, payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None, max_attempts: int | None = None,
        available_at: datetime | None = None,
        tenant_id: str | None = None, app_id: str | None = None,
    ) -> tuple[QueueJob, bool]:
        now = _now()
        avail = available_at or now
        job_id = new_id("job")
        tenant_id, app_id = resolve_queue_scope(tenant_id, app_id)
        with self.repo._connect() as conn:
            row = conn.execute(
                """INSERT INTO queue_jobs (id, kind, run_id, payload, status, attempts,
                       max_attempts, idempotency_key, available_at, created_at, updated_at,
                       tenant_id, app_id)
                   VALUES (%s, %s, %s, %s::jsonb, 'queued', 0, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (tenant_id, app_id, idempotency_key)
                       WHERE idempotency_key IS NOT NULL DO NOTHING
                   RETURNING *""",
                (
                    job_id, kind, run_id, self.repo._json(payload or {}),
                    int(max_attempts if max_attempts is not None else 3), idempotency_key,
                    avail, now, now, tenant_id, app_id,
                ),
            ).fetchone()
            if row is not None:
                return _pg_job(row), True
            if idempotency_key:
                existing = conn.execute(
                    """SELECT * FROM queue_jobs
                       WHERE tenant_id = %s AND app_id = %s AND idempotency_key = %s""",
                    (tenant_id, app_id, idempotency_key),
                ).fetchone()
                if existing is not None:
                    return _pg_job(existing), False
        raise AppError("queue_enqueue_failed", "Could not enqueue the job", 500)

    async def claim(
        self, worker_id: str, *, limit: int = 1, lease_seconds: float = 30.0,
        concurrency_limit: int | None = None,
    ) -> list[QueueJob]:
        now = _now()
        claimed: list[QueueJob] = []
        with self.repo._connect() as conn:
            # One transaction-level advisory lock serializes the count + claim
            # across all API/worker processes sharing this database.
            conn.execute("SELECT pg_advisory_xact_lock(7426001)")
            conn.execute(
                """UPDATE queue_jobs
                   SET status = 'failed', lease_owner = NULL, lease_expires_at = NULL,
                       updated_at = %s, finished_at = %s,
                       error = COALESCE(error, 'Lease expired after max attempts')
                   WHERE status = 'leased' AND lease_expires_at IS NOT NULL
                     AND lease_expires_at <= %s AND attempts >= max_attempts""",
                (now, now, now),
            )
            if concurrency_limit is not None:
                active = conn.execute(
                    "SELECT COUNT(*) AS n FROM queue_jobs WHERE status = 'leased'"
                ).fetchone()["n"]
                remaining = int(concurrency_limit) - int(active)
                if remaining <= 0:
                    return []
                limit = min(limit, remaining)
            rows = conn.execute(
                """SELECT id FROM queue_jobs
                   WHERE attempts < max_attempts
                     AND ((status = 'queued' AND available_at <= %s)
                       OR (status = 'leased' AND lease_expires_at IS NOT NULL AND lease_expires_at <= %s))
                   ORDER BY available_at, created_at LIMIT %s FOR UPDATE SKIP LOCKED""",
                (now, now, max(1, int(limit))),
            ).fetchall()
            for row in rows:
                updated = conn.execute(
                    """UPDATE queue_jobs
                       SET status = 'leased', lease_owner = %s, lease_expires_at = %s,
                           attempts = attempts + 1, updated_at = %s
                       WHERE id = %s RETURNING *""",
                    (worker_id, now + timedelta(seconds=lease_seconds), now, row["id"]),
                ).fetchone()
                if updated is not None:
                    claimed.append(_pg_job(updated))
        return claimed

    async def heartbeat(self, job_id: str, worker_id: str, lease_seconds: float = 30.0) -> bool:
        now = _now()
        with self.repo._connect() as conn:
            cur = conn.execute(
                """UPDATE queue_jobs SET lease_expires_at = %s, updated_at = %s
                   WHERE id = %s AND status = 'leased' AND lease_owner = %s""",
                (now + timedelta(seconds=lease_seconds), now, job_id, worker_id),
            )
        return cur.rowcount > 0

    async def complete(self, job_id: str, worker_id: str) -> bool:
        now = _now()
        with self.repo._connect() as conn:
            cur = conn.execute(
                """UPDATE queue_jobs SET status = 'completed', finished_at = %s, updated_at = %s,
                       lease_expires_at = NULL
                   WHERE id = %s AND status = 'leased' AND lease_owner = %s""",
                (now, now, job_id, worker_id),
            )
        return cur.rowcount > 0

    async def fail(
        self, job_id: str, worker_id: str, error: str, *, retry_delay: float = 0.0,
    ) -> str:
        now = _now()
        with self.repo._connect() as conn:
            row = conn.execute(
                "SELECT * FROM queue_jobs WHERE id = %s AND status = 'leased' AND lease_owner = %s FOR UPDATE",
                (job_id, worker_id),
            ).fetchone()
            if row is None:
                return ""
            if int(row["attempts"]) >= int(row["max_attempts"]):
                conn.execute(
                    """UPDATE queue_jobs SET status = 'failed', error = %s, finished_at = %s,
                           updated_at = %s, lease_expires_at = NULL WHERE id = %s""",
                    (error[:2000], now, now, job_id),
                )
                return "failed"
            conn.execute(
                """UPDATE queue_jobs SET status = 'queued', error = %s, available_at = %s,
                       updated_at = %s, lease_owner = NULL, lease_expires_at = NULL
                   WHERE id = %s""",
                (error[:2000], now + timedelta(seconds=max(0.0, retry_delay)), now, job_id),
            )
            return "queued"

    async def release(self, job_id: str, worker_id: str, error: str | None = None) -> bool:
        now = _now()
        with self.repo._connect() as conn:
            cur = conn.execute(
                """UPDATE queue_jobs SET status = 'queued', lease_owner = NULL,
                       lease_expires_at = NULL, updated_at = %s, available_at = %s,
                       error = COALESCE(%s, error)
                   WHERE id = %s AND status = 'leased' AND lease_owner = %s""",
                (now, now, error, job_id, worker_id),
            )
        return cur.rowcount > 0

    async def cancel_for_run(self, run_id: str) -> int:
        now = _now()
        with self.repo._connect() as conn:
            cur = conn.execute(
                """UPDATE queue_jobs SET status = 'cancelled', updated_at = %s,
                       lease_expires_at = NULL, error = COALESCE(error, 'Run cancelled')
                   WHERE run_id = %s AND status IN ('queued', 'leased')""",
                (now, run_id),
            )
        return cur.rowcount

    async def get(self, job_id: str) -> QueueJob | None:
        with self.repo._connect() as conn:
            row = conn.execute("SELECT * FROM queue_jobs WHERE id = %s", (job_id,)).fetchone()
        return _pg_job(row) if row else None

    async def get_by_run(self, run_id: str) -> QueueJob | None:
        with self.repo._connect() as conn:
            row = conn.execute(
                "SELECT * FROM queue_jobs WHERE run_id = %s ORDER BY created_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        return _pg_job(row) if row else None

    async def list_jobs(self, status: str | None = None, limit: int = 100) -> list[QueueJob]:
        with self.repo._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM queue_jobs WHERE status = %s ORDER BY created_at DESC LIMIT %s",
                    (status, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM queue_jobs ORDER BY created_at DESC LIMIT %s", (int(limit),),
                ).fetchall()
        return [_pg_job(row) for row in rows]

    async def stats(self) -> dict[str, Any]:
        with self.repo._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM queue_jobs GROUP BY status"
            ).fetchall()
            counts = {row["status"]: int(row["n"]) for row in rows}
            oldest_row = conn.execute(
                "SELECT MIN(created_at) AS oldest FROM queue_jobs WHERE status = 'queued'"
            ).fetchone()
            expired = conn.execute(
                "SELECT COUNT(*) AS n FROM queue_jobs WHERE status='leased' AND lease_expires_at <= %s",
                (_now(),),
            ).fetchone()["n"]
        oldest = oldest_row["oldest"] if oldest_row else None
        if isinstance(oldest, datetime):
            oldest = oldest.astimezone(UTC).isoformat()
        return {
            "backend": self.backend,
            "counts": {status: counts.get(status, 0) for status in STATUSES},
            "pending": counts.get("queued", 0),
            "leased": counts.get("leased", 0),
            "expired_leases": int(expired),
            "oldest_queued_at": oldest,
        }


def create_job_queue(platform: Any) -> JobQueue | None:
    """Build the configured durable queue (``None`` when queue mode is off)."""
    cfg = platform.config
    if not bool(cfg.get("runtime.queue.enabled", False)):
        return None
    backend = str(cfg.get("runtime.queue.backend", "sqlite") or "sqlite").strip().lower()
    if backend == "sqlite":
        raw = str(cfg.get("runtime.queue.path", "./queue/jobs.sqlite3") or "./queue/jobs.sqlite3")
        path = Path(raw)
        if not path.is_absolute():
            path = platform.workspace / raw.removeprefix("./")
        return SQLiteJobQueue(path)
    if backend == "postgres":
        repo = getattr(platform, "postgres", None)
        if repo is None:
            raise AppError("queue_unavailable", "PostgreSQL queue selected but no PostgreSQL DSN is configured", 503)
        repo.ensure_schema()
        return PostgresJobQueue(repo)
    if backend == "redis":
        from app.runtime.redis_queue import RedisJobQueue

        url = str(cfg.get("runtime.queue.redis_url", "") or "")
        prefix = str(cfg.get("runtime.queue.redis_prefix", "nexus:queue") or "nexus:queue")
        return RedisJobQueue(url, prefix=prefix)
    raise AppError("queue_unavailable", f"Unknown queue backend: {backend}", 500)
