# Crewvane — Durable workers and scale-out (Phase 2E)

Phase 3 adds a tenant/App scope on top of this execution layer: a Run and its
queue job persist `tenant_id`/`app_id`, and a worker restores that scope
before executing. See [TENANCY.md](./TENANCY.md). The durable execution
semantics below are otherwise unchanged.

Phase 2E adds an optional durable execution layer without changing the
default local-first experience. With the shipped config the platform still
runs filesystem storage and executes Runs as in-process asyncio tasks. Three
new opt-ins compose on top of the same `RunManager`:

1. PostgreSQL-backed definition and Run/event stores.
2. A durable job queue (`sqlite`, `postgres` or `redis`) with atomic
   claim/lease, retry and idempotency.
3. An embedded or standalone `nexus worker` process that claims queued Runs
   and renews its leases.

All modes share the same Run lifecycle, event contract, approval/input
protocol and workflow checkpoints. The queue is at-least-once: a worker crash
can re-claim a job; resumable LangGraph workflows continue from their last
checkpoint, while non-resumable Runs fail closed.

## Run execution modes

| Mode | Config | Executor |
|---|---|---|
| Default local | `runtime.queue.enabled: false` | in-process task created by `RunManager.start` (unchanged) |
| Embedded queue | `enabled: true`, `embedded_worker: true` | API process starts a `QueueWorker` in its lifespan |
| Dedicated workers | `enabled: true`, `embedded_worker: false` | `nexus worker` processes; API only validates/enqueues |

The default queue backend is `sqlite` (`workspace/queue/jobs.sqlite3`).
`postgres` reuses the PostgreSQL connection and the `queue_jobs` table;
`redis` uses an atomic Lua claim over sorted sets/hashes.

```bash
# API process (does not execute jobs itself)
.venv/bin/nexus serve

# One or more worker processes in another terminal
.venv/bin/nexus worker --workspace ./workspace
```

Set `embedded_worker: false` in `configs/runtime.yaml` when using dedicated
workers so the API does not also claim jobs. Workers and the API must share
the same config and workspace (checkpoints and artifacts are still files under
that workspace — including the `workspace/tenants/<tenant>/apps/<app>/` trees).
Workers re-enter each Run/job's persisted scope; `nexus worker` does not serve
HTTP or start the schedule scheduler.

### Queue settings (`configs/runtime.yaml`)

| Key | Purpose |
|---|---|
| `queue.enabled` | Master switch; default `false` |
| `queue.backend` | `sqlite` (default), `postgres`, `redis` |
| `queue.path` | SQLite file, relative to the workspace |
| `queue.redis_url`, `queue.redis_prefix` | Redis endpoint and key prefix |
| `queue.max_attempts` | Attempts per job (a claim consumes an attempt); default 3 |
| `queue.lease_seconds` | How long a claim is valid without a heartbeat; default 30 |
| `queue.heartbeat_seconds` | Lease-renewal period; defaults to 10 and is clamped below the lease |
| `queue.poll_interval_ms` | Idle poll interval; default 50 |
| `queue.retry_delay_seconds` | Delay before a failed/expired job becomes claimable |
| `queue.worker_concurrency` | Per-worker in-flight limit; default 3 |
| `queue.max_concurrent_jobs` | Cross-worker claim limit; `0` means unlimited (per-worker limit still applies) |
| `queue.embedded_worker` | Start a worker inside the API process; default `true` |
| `queue.drain_timeout_seconds` | Graceful shutdown wait before active work is cancelled |

`max_concurrent_jobs` is enforced inside the atomic claim: PostgreSQL takes an
advisory transaction lock and counts active leases; Redis counts its leased
set inside the Lua script; SQLite uses an immediate write transaction. SQLite
is for one host only. Redis needs the optional extra:

```bash
uv pip install --python .venv/bin/python -e ".[redis]"
```

## PostgreSQL storage

Install the optional driver and provide a database:

```bash
uv pip install --python .venv/bin/python -e ".[postgres]"
docker run --name nexus-pg -e POSTGRES_USER=nexus \
  -e POSTGRES_PASSWORD=nexus -e POSTGRES_DB=nexus \
  -p 5432:5432 -d postgres:18
export DATABASE_URL='postgresql://nexus:nexus@127.0.0.1:5432/nexus'
```

Migrations live in `migrations/postgres/`. `001_initial_schema.sql` is kept
immutable; `002_phase2e_queue.sql` adds workspace/created_by/idempotency
columns to Runs, event parent/ID columns and `queue_jobs`;
`003_tenants_apps.sql` adds `tenant_id`/`app_id` to scoped tables and makes
slug/idempotency uniqueness scope-based. Migration SQL is idempotent, but
`ensure_schema()` honors the `schema_migrations` ledger and executes only
unrecorded files in filename order on startup. This matters after 003 has
replaced the legacy unscoped indexes from 002.

Import local definitions/templates/schedules first (before switching away
from the filesystem):

```bash
.venv/bin/nexus migrate-postgres --dsn "$DATABASE_URL"
```

The command never opens a database for `--dry-run`. Without `--dry-run` it
applies migrations and upserts local definitions/templates/schedules into
PostgreSQL. The source is always the local workspace YAML/JSON. Existing
filesystem Runs, conversations, artifacts and checkpoints are **not** copied
by this command.

Then enable storage in `configs/storage.yaml` and supply the DSN in the
environment:

```yaml
storage:
  definitions: { backend: postgres }
  runtime_events: { backend: postgres }
postgres:
  enabled: true
  connection_env: DATABASE_URL
```

`postgres.enabled: true` is a shortcut that switches both definitions and
runtime events to PostgreSQL. An individual `storage.*.backend: postgres`
also requests PostgreSQL and activates `ensure_schema()`. Definitions are
stored as JSONB payloads with indexed kind/id/slug/version columns; Runs and
events use `runs` and `run_events`; `run.json` payloads remain authoritative.
Switching `runtime_events.backend` hides Runs that only exist in the old
filesystem workspace.

Within either store, Phase 3's current `Scope` filters and stamps
`tenant_id`/`app_id`. General definitions are visible to an App through
`ScopedDefinitionStore`; App-private definitions shadow them by slug. Slug
uniqueness and Run/queue idempotency keys are per scope. Legacy rows default
to `general`.

Artifacts, conversations, checkpoints, security/RBAC state and MCP/webhook
state remain filesystem-backed in Phase 2E. Phase 2F adds two more local
filesystem stores: `workspace/memory/` (cross-run memory) and
`workspace/evaluations/` (golden corpus and reports); evaluations run as normal
Agent Runs, so their Run records use the configured Run store. PostgreSQL is
the shared store for definitions and run state/events, and for the queue when
its backend is `postgres`. Multi-worker deployments therefore need shared
workspace files for checkpoints/artifacts and these 2F files unless handled
separately. With tenant/App scope, each App's copies live under
`workspace/tenants/<tenant>/apps/<app>/`; the same shared volume is required.

## Claim, retry and recovery

- An enqueue writes one job with an idempotency key. A duplicate enqueue
  returns the existing job. `POST /runs` also accepts an optional
  `idempotency_key` on Run creation: within the same tenant/App scope, the
  same key returns the existing Run instead of starting another one (the
  database enforces a scope-scoped unique index). General and each App are
  independent key namespaces.
- A worker claims with an atomic operation, increments attempts, records the
  lease owner/expiry and heartbeats it while the handler runs. If a heartbeat
  is lost, the worker cancels its local execution. When a lease expires, a
  later claim can pick up the job again.
- If the handler raises, the job is failed with its error and becomes
  claimable after `retry_delay_seconds` while attempts remain. Once attempts
  are exhausted it is marked `failed`. A worker that receives a stop signal
  lets active jobs drain; an abrupt stop releases its claims back to the
  queue.
- In queue mode the API does not bulk-mark "active" Runs as interrupted on
  startup. The worker that re-claims an expired job repairs that Run:
  LangGraph Workflow Runs resume from their checkpoint (`run.recovered`),
  and other orchestration types/legacy runs are failed with
  `worker_lease_expired` rather than pretending to resume.
- Pause, cancel, retry, approvals and input are propagated through the
  durable Run record. A worker's gate polls the Run store for cross-process
  pause/cancel and waits for approval/input decisions written by the API
  process. `GET /runs/{id}` remains the source of truth.

`runtime.queue.enabled: false` keeps the original direct in-process behavior
and restart-recovery semantics. In queue mode, startup of API and worker
processes both validate/enable migrations but only a worker executes Runs.

## Limits and operational notes

- The scheduler still runs in the API process and is not leader-elected.
  Run one scheduler-enabled API process; extra API replicas should disable
  the scheduler.
- Conversations, artifacts, checkpoints, RBAC/webhook/MCP state are not yet
  PostgreSQL tables. Workers need the same workspace filesystem (or a shared
  volume), including all `workspace/tenants/<tenant>/apps/<app>/` trees.
- HIVE, native Agent and legacy workflow Runs cannot resume after a worker
  lease expires; they fail closed with an explicit reason. Only LangGraph
  workflow Runs with a matching checkpoint resume.
- Do not reuse a cancelled `WorkflowEngine`/AsyncSqliteSaver instance in a
  new event loop after a lease interruption. Recovery is supported in a
  fresh Platform/worker process, which is the real crash-recovery path.
- The queue is at-least-once. Side-effecting tools should be idempotent or
  require approval, as in all other execution modes.
- Queue status is exposed in the worker process log and internal worker
  snapshot; the SPA does not yet have a dedicated operator queue page.

## Phase 2E verification

- `backend/tests/test_queue.py` covers SQLite queue execution only after a
  worker starts, atomic lease expiry → retry → dead-letter, global concurrency
  limits across queue instances, Redis atomic claim/lease via fake Redis, a
  live PostgreSQL definition/Run/event/queue smoke, a real `nexus worker`
  child process against PostgreSQL-backed Runs (including approval submitted
  from the API test process), checkpoint recovery in a fresh Platform after a
  worker is lost, and workspace-scoped Run idempotency keys. Phase 3 scope is
  covered by `backend/tests/test_tenancy.py`: queue-worker scoping, scheduler
  partitioning, checkpoints and trace journals.
- A live PostgreSQL smoke (container `nexus-pg-2e-test` during development)
  covers the definition store, run/event repositories, PostgreSQL queue and
  migration/import. Without `NEXUS_TEST_DATABASE_URL` these tests skip rather
  than silently falling back to filesystem.
- Run with a live database:
  `NEXUS_TEST_DATABASE_URL='postgresql://nexus:nexus@127.0.0.1:55432/nexus_smoke' .venv/bin/python -m pytest backend/tests/test_queue.py -q`
