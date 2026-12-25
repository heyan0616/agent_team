# Crewvane — Tenants, Apps and execution scope

Phase 3 adds a second, product-level boundary on top of the existing
login workspace (tenant). A **tenant** is an existing `Workspace`
(`ws_…`); an **App** is one product inside that tenant. Definitions, Runs,
conversations, files, memory, schedules and integration state can belong to
one App while every App can still read the shared **General** catalog.

The default configuration remains local-first and backwards compatible:
requests without scope headers use the General scope and the same filesystem
paths as before.

## Concepts

| Concept | Meaning | Scope fields |
|---|---|---|
| Tenant | Existing `Workspace` in `SecurityService` (`ws_…`) | `tenant_id = ws.id` |
| App | One product inside a tenant (`app_…`) | `app_id = app.id` |
| General | Shared, read-only template catalog plus legacy data | `tenant_id = app_id = "general"` |

`backend/app/core/tenancy.py` defines `Scope(tenant_id, app_id)`,
`current_scope()`, `use_scope(scope | None)` and
`app_root(workspace, scope)`.

- Every new tenant starts with one `Default App` (`slug: default`).
- The local bootstrap tenant `ws_default` and its `app_default` are seeded on
  first run.
- `App` owns `id`, `app_id`, `tenant_id`, `name`, `slug`, `description`,
  `icon`, `enabled`, timestamps. `App.app_id` defaults to `App.id`.
- App slugs are unique within a tenant; tenant slugs are globally unique.

## Selecting a scope

### HTTP

Send both headers on REST calls:

```http
X-Tenant-Id: ws_…
X-App-Id: app_…
```

| Situation | Result |
|---|---|
| Neither header | General scope (legacy behaviour) |
| Only one header | `400 scope_required` |
| Caller is not a member of the tenant | `403 scope_forbidden` |
| App does not exist in the tenant | `404 app_not_found` |
| App is disabled | `403 app_disabled` |

The client does not need any special route: all definition, run,
conversation, schedule, evaluation, memory, MCP, webhook, artifact and
system routes run in the selected scope. `SecurityService` endpoints manage
tenants and Apps at the control-plane level and are not scoped by these
headers. The local default (auth disabled) is the seeded admin in
`ws_default`. Bearer authentication still applies as usual; the headers only
select a scope and are never a trust boundary.

### WebSocket

Scope-bearing Run/conversation sockets accept the same selection as query
parameters:

```text
/api/v1/ws/runs/{run_id}?tenant_id=ws_…&app_id=app_…
```

Both or neither are accepted; invalid combinations are rejected before the
socket is accepted. Clients reconnect with the same parameters.

### Frontend

- **Tenants & Apps** (`/tenants`) lists tenants and their Apps; create,
  edit, enable/disable, delete and **Open App** actions are available.
- The topbar **ScopeSwitcher** lists `General catalog` and the Apps of all
  visible tenants. Selecting an App stores
  `{tenant_id, app_id}` in `localStorage["nexus.app.scope"]` and reloads `/`.
  `frontend/src/api/scope.ts` adds the two headers to every API request;
  clearing the selection returns to General.
- A new tenant always has `Default App`; additional Apps can be created from
  its card.

## Storage boundaries

Private data lives below the App root; General keeps the existing paths
directly under `workspace/`:

```text
workspace/                                  # General (legacy/shared)
workspace/tenants/<tenant_id>/apps/<app_id>/# one App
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

The queue database (`workspace/queue/jobs.sqlite3`) stays shared; jobs carry
their origin scope. Control-plane state (`workspace/security/…`: users,
memberships, tokens, audit, workspaces and Apps) is shared on purpose.

### Shared General catalog + App-private overrides

`ScopedDefinitionStore` is installed as `platform.defs` and is the only
definition lookup used by services and the runtime. In an App scope:

- Listing merges App-private definitions with the General catalog; a
  private record with the same `(kind, slug)` shadows the General one.
- Reads resolve private first, then shared General definitions.
- Writes and deletes always target the App root and stamp
  `tenant_id`/`app_id`.
- Mutating a General record from inside an App is rejected with
  `409 shared_definition_read_only`. Edit shared definitions from General
  (anonymous scope). General data is a template library, not an App's
  working copy.
- `id` stays globally unique; `slug` is unique inside `(tenant_id, app_id,
  kind)`.

`ScopedRunRepository` and `ScopedConversationRepository` route reads/writes
to the current App store. `ArtifactStore`, `MemoryService`,
`EvaluationService`, `McpService`, `WebhookService`, `ConfigManager`, the
LangGraph checkpointer and the trace journal use the same
`app_root(workspace, current_scope())` boundary. `system/status` reports the
scoped storage root, preferences path and artifact counts.

### Background work

- A `Run` stores `tenant_id`/`app_id`. Queue jobs also persist the origin
  scope. `QueueWorker` restores it with `use_scope(...)` before executing,
  so an App Run never writes to the General workspace even in a separate
  `nexus worker` process.
- `SchedulerRuntime.sync()` enumerates General plus every enabled App,
  creates jobs per scope and `_fire` re-enters that scope. Job ids include
  tenant/App (`schedule:<tenant>:<app>:<schedule_id>`); disabling or deleting
  an App removes its jobs on the next sync.
- LangGraph checkpoints are per App (`…/checkpoints/langgraph.sqlite`); the
  General path remains `workspace/checkpoints/langgraph.sqlite`.
- Run event journals are per App under `…/traces/<run_id>.jsonl`.
- Idempotency keys are scoped to `(tenant_id, app_id)`.

## PostgreSQL

`migrations/postgres/003_tenants_apps.sql` makes the boundary explicit:

- `definitions`, `definition_versions`, `templates`, `schedules`,
  `conversations`, `messages`, `runs`, `run_events`, `artifacts` and
  `queue_jobs` gain `tenant_id` + `app_id` (default `general`).
- Definition/schedule slug uniqueness and Run/job idempotency uniqueness are
  per scope. Legacy rows are treated as General.
- `PostgresDefinitionStore` and `PostgresRunRepository` accept the current
  scope and filter/write the scope columns. `QueueWorker` resumes with the
  persisted job scope.
- Run `workspace_id` remains the legacy owner id for auth compatibility;
  `tenant_id`/`app_id` are the runtime isolation keys.
- `ensure_schema()` follows `schema_migrations` and applies only unrecorded
  files, so the legacy unscoped indexes from 002 are not recreated after 003.
  Queue jobs persist their tenant/App pair; SQLite and Redis enqueues use the
  same scoped idempotency namespace, and old local SQLite queue databases are
  upgraded automatically with `tenant_id`/`app_id`.
- PostgreSQL covers definitions, Runs/events and optionally the queue;
  conversations, artifacts, checkpoints, memory/evaluation files,
  security/RBAC, webhooks and MCP state are still filesystem state (see
  [STORAGE.md](./STORAGE.md)). Multi-worker deployments need the same shared
  workspace/volume.

Apply migrations with:

```bash
.venv/bin/nexus migrate-postgres --dsn "$DATABASE_URL"
```

## Management API

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/security/workspaces` | List tenants visible to the caller |
| POST | `/api/v1/security/workspaces` | Create tenant (`name`, `slug?`, `description?`); creates `Default App` |
| PATCH | `/api/v1/security/workspaces/{id}` | Update tenant name/slug/description |
| DELETE | `/api/v1/security/workspaces/{id}` | Delete an empty tenant; `ws_default` and tenants with Apps are protected |
| GET | `/api/v1/security/apps?tenant_id=…` | List Apps (optionally for one tenant) |
| POST | `/api/v1/security/apps` | Create App (`tenant_id`, `name`, `slug?`, `description?`, `icon?`) |
| PATCH | `/api/v1/security/apps/{id}` | Update App; `enabled` toggles scope availability |
| DELETE | `/api/v1/security/apps/{id}` | Delete App registration |

All require `security:manage` when auth is enabled. Tenant deletion
(`workspace_protected`, `tenant_has_apps`) and App deletion only remove
control-plane registrations; they never recursively delete data files. Back
up and clean App data directories separately when that is intended.

## Boundaries

- Tenant/App RBAC is not per-App: any member of a tenant may select its
  Apps; tenant admin checks apply to management actions.
- Security users, memberships, tokens, audit and the App registry remain a
  global control-plane store, not per-App data.
- General definitions are read-only from an App. Writes from General are
  allowed and keep the legacy single-workspace behaviour.
- There is no background migration of old data into Apps. Existing data is
  General; create an App and copy/import definitions explicitly when needed.
- The deletion APIs do not purge App data; `workspace/tenants/…` remains
  until removed or backed up by the operator.
- The scheduler remains a single API-process component without leader
  election; extra API replicas should disable it.

## Verification

```bash
.venv/bin/python -m pytest -q backend/tests/test_tenancy.py
# 8 passed — covers scope CRUD/overlay, data separation, run/conversation
# isolation, scheduler/checkpoint/trace, queue-worker scope restoration,
# MCP/webhook/evaluation isolation.

.venv/bin/python -m pytest -q backend/tests   # 113 passed, 3 skipped (no DB)

cd frontend && npm run build                   # built production bundle

# Browser E2E: .tmp/tenancy_e2e.py (creates tenant + App, opens App scope,
# deletes through the UI, verifies storage cleanup, no console/page errors).
```
