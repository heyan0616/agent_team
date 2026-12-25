# Crewvane — Storage Architecture

Storage concerns are separated; the default remains the local filesystem.
Every service goes through a repository or store object and never reads
workspace files directly. Phase 2E adds an optional PostgreSQL store for
definitions and Runs/events plus an optional durable job queue; the remaining
responsibilities stay on disk. Phase 3 adds a tenant/App scope: General keeps
the legacy paths below, while each App's private data is rooted at
`workspace/tenants/<tenant_id>/apps/<app_id>/` with the same layout.

| Responsibility | Default | Adapter |
|---|---|---|
| Definitions (agents/skills/tools/workflows/hives) | `workspace/` YAML files, atomic writes | `FilesystemDefinitionStore` |
| Skills | `workspace/skills/<category>/<slug>/` | `skill.yaml` + `SKILL.md` + optional `scripts/`, `references/`, `assets/` files |
| Templates | `workspace/templates/templates.json` | `FilesystemDefinitionStore` (JSON sidecar) |
| Schedules | `workspace/schedules/<category>/<slug>.yaml` | `FilesystemDefinitionStore` |
| Conversations | `workspace/conversations/<id>/` | `FilesystemConversationRepository` (JSON + JSONL) |
| Runs / steps | `workspace/runs/<id>/run.json` | `FilesystemRunRepository` |
| Events | `workspace/runs/<id>/events.jsonl` | `FilesystemRunRepository.append_event` |
| Artifacts | `workspace/artifacts/<run>/` | `ArtifactStore` (real files + metadata on the Run) |
| Checkpoints | `workspace/checkpoints/langgraph.sqlite` | `AsyncSqliteSaver` for resumable Workflow runs (optional `memory` backend for tests) |
| Cross-run memory | `workspace/memory/<namespace>.json` | `MemoryService` (namespaced, retention/clip limits) |
| Evaluation corpus/reports | `workspace/evaluations/corpus.json`, `workspace/evaluations/runs/eval_*.json` | `EvaluationService` |
| Security / workspaces / audit | `workspace/security/{state.json,audit.jsonl}` | `SecurityService` (mode `0600`) |
| Webhooks | `workspace/webhooks/{state.json,secrets.json,deliveries.json}` | `WebhookService` (secrets separate, mode `0600`) |
| MCP registry | `workspace/mcp/state.json` | `McpService` |
| Definitions / Runs / events in PostgreSQL | **Optional, default disabled** | `PostgresDefinitionStore`, `PostgresRunRepository` |
| Durable job queue | **Optional, default disabled** | `SQLiteJobQueue`, `PostgresJobQueue`, `RedisJobQueue` + `QueueWorker` |
| In-memory mirrors | test / future use | `MemoryRunRepository`, `MemoryConversationRepository` |

## Directory layout

```text
workspace/
  agents/<category>/<slug>.yaml
  skills/<category>/<slug>/{skill.yaml,SKILL.md,scripts/,references/,assets/}
  tools/<category>/<slug>.yaml
  workflows/<category>/<slug>.yaml
  hives/<category>/<slug>.yaml
  templates/templates.json
  schedules/<category>/<slug>.yaml
  runs/<run_id>/{run.json,events.jsonl}
  conversations/<conversation_id>/{conversation.json,messages.jsonl}
  artifacts/<run_id>/<file>
  checkpoints/langgraph.sqlite   # resumable Workflow checkpoints
  queue/jobs.sqlite3             # optional durable queue (SQLite backend)
  memory/<namespace>.json        # 2F cross-run memory, namespace-isolated
  evaluations/corpus.json        # 2F golden-task corpus (seeded when absent)
  evaluations/runs/eval_*.json   # 2F evaluation reports
  security/{state.json,audit.jsonl}
  webhooks/{state.json,secrets.json,deliveries.json}
  mcp/state.json
  preferences.json          # optional online-safe overrides

  tenants/<tenant_id>/apps/<app_id>/   # Phase 3 App-private root
    agents/<category>/<slug>.yaml
    skills/<category>/<slug>/{skill.yaml,SKILL.md,scripts/,references/,assets/}
    tools/<category>/<slug>.yaml
    workflows/<category>/<slug>.yaml
    hives/<category>/<slug>.yaml
    templates/templates.json
    schedules/<category>/<slug>.yaml
    runs/<run_id>/{run.json,events.jsonl}
    conversations/<conversation_id>/{conversation.json,messages.jsonl}
    artifacts/<run_id>/<file>
    checkpoints/langgraph.sqlite
    memory/<namespace>.json
    evaluations/{corpus.json,runs/eval_*.json}
    webhooks/{state.json,secrets.json,deliveries.json}
    mcp/state.json
    traces/<run_id>.jsonl
    preferences.json
```

Files are written atomically: write a sibling temp file then `os.replace`.
Writes are serialised by an asyncio lock per store. Definitions keep a
`schema_version`; each successful update increments `version`. Run snapshots
embed the target definition and resolved dependency slugs/versions at start, so
editing a definition never mutates a historical run.

For a Skill, `SKILL.md` is the portable Agent Skills entrypoint: YAML
frontmatter holds the discovery fields (`name`, `description`, `license`,
`compatibility`, `metadata`, `allowed-tools`) and the body holds
`instructions`. `skill.yaml` is the complete machine mirror, including the
`execution` settings. Bundle files live beside them under `scripts/`,
`references/` or `assets/`; paths are normalized and validated inside the
skill directory. On update, files removed from the draft are removed from the
directory, and changing category/slug retires the old skill folder. The
PostgreSQL definition store keeps the same bundle and execution payload in its
JSONB definition body; no schema migration is required.
Each bundle file carries an `encoding`: `utf-8` (default) or `base64`. Base64
payloads are decoded to raw bytes when written and re-encoded when loaded;
UTF-8 files stay verbatim. This lets binary `assets/` such as XLSX or images
survive save/reload without passing through the text editor.

## Tenant and App scope

`Scope(tenant_id, app_id)` is carried by a `ContextVar` for the duration of a
request and explicitly re-entered in background work. A request selects an App
with `X-Tenant-Id` + `X-App-Id`; no headers means General. WebSocket uses the
`tenant_id` and `app_id` query parameters. See [TENANCY.md](./TENANCY.md) and
[API.md](./API.md) for validation and error semantics.

- General is the shared template catalog. An App reads General definitions but
  its writes/deletes always target its own root; mutating a General
  definition from an App returns `409 shared_definition_read_only`.
  `ScopedDefinitionStore` lists private + General definitions (private shadows
  same slug), and stamps `tenant_id`/`app_id` on writes.
- Runs, Run steps/events, conversations/messages, artifacts, memory,
  evaluation corpus/reports, MCP/webhook state, schedules, checkpoints, trace
  journals and preferences use the App root when a scope is active. The
  queue database and security/RBAC registry remain shared control-plane data.
- Run and queue-job records persist `tenant_id`/`app_id`; a `QueueWorker`
  re-enters that scope before execution. Schedules are synchronised per
  General/App scope and the scheduler re-enters the scope when firing.
- Deleting a tenant or App removes only its control-plane registration; its
  `workspace/tenants/…` data directory is left in place for explicit backup or
  cleanup. There is no automatic migration of legacy General data into Apps.

## Path safety

All tool-facing workspace paths pass through `PathGuard`: allowlisted roots
only, resolved paths must stay under their root, symlinks are resolved before
checking, and blocked segments (`.ssh`, `.aws`, `.env`, `secrets`) are rejected
for tool reads/writes. Path traversal attempts raise a policy error and are not
retried.

## Runtime persistence

- `FilesystemRunRepository` writes `run.json` after every state change and
  appends each event as one JSON line (with its run-monotonic `sequence`).
  `PostgresRunRepository` provides the same contract in `runs`/`run_events`,
  including event IDs, sequence retry under contention and a per-instance
  identity cache that prevents stale writes inside one process.
- With the queue disabled, startup calls `RunManager.recover_after_restart()`:
  a Workflow run with a checkpoint from the current runtime resumes from its
  last committed graph node (in-flight step/node at-least-once); runs without a
  compatible checkpoint — including legacy graph runs and HIVE runs — are
  marked `FAILED` with the error `Interrupted by a server restart before this
  run completed.` History is never silently resumed for those.
- With `runtime.queue.enabled`, the API does **not** bulk-mark active Runs on
  startup. A worker claims an expired job lease and repairs that Run:
  checkpoints resume resumable Workflow runs with `run.recovered`; other runs
  fail closed with `worker_lease_expired`. See [SCALE_OUT.md](./SCALE_OUT.md)
  for claims, leases, heartbeat, retry, idempotency and drain semantics.
- `FilesystemConversationRepository` stores the conversation and its messages
  as JSONL. Chat messages created by a run remain readable after restart.
- Events are the durable source for replay over the WebSocket. The REST
  snapshot (`GET /api/v1/runs/{id}`) remains the source of truth for current
  state.
- Default runtime state is single-process/local. In queue mode, multiple
  workers coordinate through the durable job store's atomic lease/claim
  (editing `runtime.queue`); pause/cancel/approvals/input propagate through the
  Run record. The scheduler still runs in one API process and has no leader
  election.
- `SecurityService` persists users, workspaces, memberships, token hashes and
  an append-only audit log. Raw API tokens are never written to disk.
  `WebhookService` persists trigger/subscription metadata separately from its
  mode-`0600` signing-secret file and keeps outbound delivery records; inbound
  and outbound secrets never appear in `Run` snapshots, API views or audit
  detail. `McpService` stores transport/command/url/env *names* only; env
  values are resolved at connection time and imported Tools use the normal
  definition store.

## Artifacts

`ArtifactStore` writes bytes under `workspace/artifacts/<run_id>/` with a
sanitised filename. Metadata is stored on the Run:
`{id, run_id, step_id, name, media_type, size_bytes, storage_uri, created_at}`.
The UI never inlines unlimited tool output: event payloads over
`runtime.max_inline_payload_chars` are truncated with an artifact reference.
Artifacts can be previewed with `GET /api/v1/artifacts/{id}` and fetched from
`GET /api/v1/artifacts/{id}/content`.

## PostgreSQL (optional, default disabled)

Install the optional driver with `pip install -e ".[postgres]"` (psycopg is
imported lazily), set `DATABASE_URL`, and apply migrations via
`.venv/bin/nexus migrate-postgres --dsn ...`. Migrations are recorded in
`schema_migrations` and applied once in filename order (re-running the app
skips recorded files); `001_initial_schema.sql` remains immutable and
`002_phase2e_queue.sql` adds workspace, creator, idempotency and event-parent
columns plus `queue_jobs`. `003_tenants_apps.sql` adds `tenant_id`/`app_id` to
definitions, versions, templates, schedules, conversations, messages, runs,
events, artifacts and `queue_jobs`; slug and idempotency uniqueness become
scope-scoped. Existing rows default to `general`.

- `PostgresDefinitionStore` implements the definition service contract for
  agents/skills/tools/workflows/hives, templates and schedules. Definitions
  are JSONB payloads with indexed kind/id/slug/version/enabled columns; every
  version is kept append-only in `definition_versions`. Templates/schedules
  use their own tables. `PostgresRepository.import_definition_store` imports
  the local filesystem definitions/templates/schedules (dry-run plan is
  connection-free); it does not import Runs, conversations, artifacts or
  checkpoints. The store accepts the current `Scope` and filters/writes
  `tenant_id`/`app_id`; legacy General definitions stay visible to Apps through
  the scoped overlay, with App-private rows shadowing by slug.
- `PostgresRunRepository` persists the full Run payload, steps, approvals,
  artifacts metadata and JSONB result in `runs`, and events in `run_events`
  (unique `(run_id, sequence)`, event ID, parent-span ID added by 002).
  Runs/events/artifacts also carry `tenant_id`/`app_id`; listing and
  idempotency keys are filtered per scope.
  `last_sequence`, `append_event`, `get_events`, `list`, `save`, `get`,
  `require` and artifact helpers match the filesystem contract used by
  `RunManager` and services.
- Enable with `postgres.enabled: true` (both definitions and runtime events) or
  individually with `storage.definitions.backend: postgres` /
  `storage.runtime_events.backend: postgres`. `Platform` calls `ensure_schema()`
  on startup when PostgreSQL is selected. Switching the Run store hides Runs
  that exist only in the old filesystem workspace; switching back does the
  converse.
- The queue can use the same PostgreSQL connection with
  `runtime.queue.backend: postgres` (`queue_jobs`), or SQLite/Redis instead.
  Conversations, messages, artifacts, checkpoints, security/RBAC, webhooks and
  MCP state remain filesystem-backed in Phase 2E, so multi-worker deployments
  need a shared workspace filesystem for them. With Phase 3 scope, each App's
  copies live under its own `workspace/tenants/<tenant>/apps/<app>/` tree; the
  same shared volume is required. See [SCALE_OUT.md](./SCALE_OUT.md).
- Phase 2F memory and evaluation files are also filesystem-only and need the
  same shared workspace in multi-worker deployments. Memory is replaced by
  namespace/retention rules, not by Run state; evaluation reports are
  independent JSON files (`corpus.json` is seeded when missing). Evaluation
  tasks themselves are ordinary Agent Runs and therefore follow the configured
  definition/Run store (filesystem or PostgreSQL). There is no PostgreSQL
  adapter for memory/evaluation files yet.

The default test suite runs without PostgreSQL and proves offline behavior.
Live PostgreSQL tests and the cross-process worker smoke are in
`backend/tests/test_queue.py`; they run when `NEXUS_TEST_DATABASE_URL` points
at a reachable database and otherwise skip with a reason rather than falling
back to filesystem.
