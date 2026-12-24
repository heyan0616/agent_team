-- Nexus Phase 2E — shared runtime metadata and the durable job queue.
--
-- 001 was intentionally minimal and predated workspaces/created_by on runs and
-- the queue.  Keep it immutable; this migration upgrades an existing schema
-- in place.  Every statement is idempotent so `ensure_schema()` can run at
-- startup without a migration daemon.

BEGIN;

ALTER TABLE runs ADD COLUMN IF NOT EXISTS workspace_id TEXT NOT NULL DEFAULT 'ws_default';
ALTER TABLE runs ADD COLUMN IF NOT EXISTS created_by TEXT NOT NULL DEFAULT '';
ALTER TABLE runs ADD COLUMN IF NOT EXISTS idempotency_key TEXT;
CREATE INDEX IF NOT EXISTS idx_runs_workspace_created ON runs (workspace_id, created_at DESC);
-- Idempotency is scoped to a workspace: the same key may be retried by an
-- operator in another workspace without cross-tenant collisions.
DROP INDEX IF EXISTS idx_runs_idempotency_key;
CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_workspace_idempotency
    ON runs (workspace_id, idempotency_key) WHERE idempotency_key IS NOT NULL;

ALTER TABLE run_events ADD COLUMN IF NOT EXISTS event_id TEXT;
ALTER TABLE run_events ADD COLUMN IF NOT EXISTS parent_span_id TEXT;
CREATE INDEX IF NOT EXISTS idx_run_events_run_created ON run_events (run_id, created_at, id);

CREATE TABLE IF NOT EXISTS queue_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    run_id TEXT NOT NULL DEFAULT '',
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'leased', 'completed', 'failed', 'cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    idempotency_key TEXT,
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    lease_owner TEXT,
    lease_expires_at TIMESTAMPTZ,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_queue_jobs_idempotency
    ON queue_jobs (idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_queue_jobs_claim ON queue_jobs (status, available_at, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_queue_jobs_run ON queue_jobs (run_id);

INSERT INTO schema_migrations (version)
VALUES ('002_phase2e_queue')
ON CONFLICT (version) DO NOTHING;

COMMIT;
