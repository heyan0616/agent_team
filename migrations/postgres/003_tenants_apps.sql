-- Nexus Phase 3 — Tenant / App scope and scoped uniqueness.
--
-- Every durable domain row carries its tenant and App.  `general` is the
-- shared template catalog (visible to all Apps but not writable from an App
-- scope).  A random entity id is globally unique, while human-facing slugs and
-- idempotency keys are unique *within* one App.
--
-- Idempotent: safe to re-run from PostgresRepository.ensure_schema().

BEGIN;

-- Shared catalog + private App definitions/versions/templates/schedules.
ALTER TABLE definitions ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE definitions ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE definition_versions ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE definition_versions ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE templates ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE templates ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE schedules ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE schedules ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';

-- Slug uniqueness must be per App, not global: two Apps may both own a
-- "researcher" Agent or a "daily" Schedule.  The 001 constraints were global.
ALTER TABLE definitions DROP CONSTRAINT IF EXISTS definitions_kind_slug_key;
ALTER TABLE schedules DROP CONSTRAINT IF EXISTS schedules_slug_key;
DROP INDEX IF EXISTS uq_definitions_scope_slug;
DROP INDEX IF EXISTS uq_schedules_scope_slug;
CREATE UNIQUE INDEX uq_definitions_scope_slug
    ON definitions (tenant_id, app_id, kind, slug);
CREATE UNIQUE INDEX uq_schedules_scope_slug
    ON schedules (tenant_id, app_id, slug);
CREATE INDEX IF NOT EXISTS idx_definitions_scope_kind
    ON definitions (tenant_id, app_id, kind, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_schedules_scope_enabled
    ON schedules (tenant_id, app_id, enabled, next_run_at);

-- Conversations/messages: private per App (templates stay in definitions).
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE messages ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE messages ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
CREATE INDEX IF NOT EXISTS idx_conversations_scope_updated
    ON conversations (tenant_id, app_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_messages_scope_created
    ON messages (tenant_id, app_id, created_at DESC);

-- Runs are independent execution records.  workspace_id remains the legacy
-- owner_id for auth compatibility; tenant/app are the runtime scope boundary.
ALTER TABLE runs ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE runs ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
CREATE INDEX IF NOT EXISTS idx_runs_scope_created
    ON runs (tenant_id, app_id, created_at DESC);
DROP INDEX IF EXISTS idx_runs_workspace_idempotency;
CREATE UNIQUE INDEX IF NOT EXISTS uq_runs_scope_idempotency
    ON runs (tenant_id, app_id, idempotency_key) WHERE idempotency_key IS NOT NULL;

-- Child rows carry the same scope for direct query isolation.
ALTER TABLE run_events ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE run_events ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE artifacts ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE artifacts ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
CREATE INDEX IF NOT EXISTS idx_run_events_scope_run_sequence
    ON run_events (tenant_id, app_id, run_id, sequence);
CREATE INDEX IF NOT EXISTS idx_artifacts_scope_run
    ON artifacts (tenant_id, app_id, run_id, created_at);

-- Durable queue jobs retain their origin so a worker can restore
-- contextvars and execute with the same scope as the enqueueing request.
ALTER TABLE queue_jobs ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'general';
ALTER TABLE queue_jobs ADD COLUMN IF NOT EXISTS app_id TEXT NOT NULL DEFAULT 'general';
CREATE INDEX IF NOT EXISTS idx_queue_jobs_scope
    ON queue_jobs (tenant_id, app_id, status, available_at);
DROP INDEX IF EXISTS idx_queue_jobs_idempotency;
CREATE UNIQUE INDEX IF NOT EXISTS uq_queue_jobs_scope_idempotency
    ON queue_jobs (tenant_id, app_id, idempotency_key) WHERE idempotency_key IS NOT NULL;

INSERT INTO schema_migrations (version)
VALUES ('003_tenants_apps')
ON CONFLICT (version) DO NOTHING;

COMMIT;
