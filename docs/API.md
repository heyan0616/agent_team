# Crewvane — HTTP & WebSocket API

Base: `/api/v1`. All JSON. Collections use `{ "items": [...], "total": n }`.
Errors use:
```json
{"error":{"code":"not_found","message":"Agent not found","details":{}}}
```
FastAPI also publishes OpenAPI at `/docs` and `/openapi.json`.

## Tenant and App scope

A login Workspace is a tenant (`ws_…`); each tenant can own multiple Apps
(`app_…`). Every ordinary route runs in the selected App scope or in the
shared General scope. Select an App on REST with both headers:

```http
X-Tenant-Id: ws_…
X-App-Id: app_…
```

| Selection | Result |
|---|---|
| Neither header | General shared catalog / legacy workspace |
| Only one header | `400 scope_required` |
| Tenant not visible to principal | `403 scope_forbidden` |
| App missing or belongs to another tenant | `404 app_not_found` |
| App disabled | `403 app_disabled` |

The headers only select a scope; Bearer-token membership checks still apply.
`/security/*` management routes operate on the tenant/App registry itself
and ignore the App scope. WebSockets take `tenant_id` and `app_id` as query
parameters instead of headers. See [TENANCY.md](./TENANCY.md) for storage
boundaries, shared General definitions and App-private overrides.

## System

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness (also at host root) |
| GET | `/system/status` | Runtime, storage, scheduler, providers, counts |
| GET | `/system/config` | Effective merged config with per-key sources (secrets redacted) |
| GET | `/system/config/effective` | Alias of `/system/config` |
| PUT | `/system/config` | Update safe runtime/appearance fields only |

`/system/status` includes `agent_engine` (process-wide engine contract: `id`,
`label`, `short_label`, `kind`, `available`, `version`, `executable`,
`requires_model`, option/default lists), `storage.definitions_backend` and
`storage.runtime_events_backend`; the UI Runtime Deck is derived from these
fields. `storage.type` remains the backwards-compatible definitions backend.

## Definitions

Definition path parameters (`{id}`) accept either the stable server id or the unique slug.

| Method | Path | Description |
|---|---|---|
| GET/POST | `/agents` | List (search, tag, enabled) / create |
| GET/PUT/DELETE | `/agents/{id}` | Read / update (version++) / impact-checked delete |
| POST | `/agents/{id}/duplicate` | Clone as draft definition |
| POST | `/agents/{id}/test` | Start an agent test Run (`{task}`) |
| GET/POST | `/skills`, `/skills/{id}` | Skill CRUD (PUT/DELETE) |
| GET/POST | `/tools`, `/tools/{id}` | Tool CRUD (PUT/DELETE) |
| POST | `/tools/{id}/test` | Schema/policy-checked execution; 202 with approval notice for unsafe tools |
| GET/POST | `/workflows`, `/workflows/{id}` | Workflow CRUD |
| POST | `/workflows/{id}/validate` | Static validation `{valid, errors[], warnings[]}` |
| POST | `/workflows/{id}/test-run` | Start workflow Run |
| POST | `/workflows/{id}/duplicate` | Clone workflow |
| GET/POST | `/hives`, `/hives/{id}` | HIVE CRUD |
| POST | `/hives/{id}/validate` | Team/budget/reference validation |
| POST | `/hives/{id}/test-run` | Start HIVE Run |
| POST | `/hives/{id}/duplicate` | Clone HIVE |
| GET | `/templates` | Built-in template packs (filter `kind`, `category`) |
| GET | `/templates/{id}` | One template |

Create/update bodies accept the domain models in `DOMAIN_MODEL.md`. Updates
increment `version`. Deletion of a referenced Agent/Skill/Tool/Workflow is
blocked with `409 resource_in_use`; pass `?force=true` to override after
confirmation.

### Skills 2.0 helpers

| Method | Path | Description |
|---|---|---|
| GET | `/skills/handlers` | Trusted backend handler registry: `{items:[{id,label,description,input_schema,example}]}` |
| POST | `/skills/validate` | Validate an unsaved Skill Studio draft: `{skill}` → `{valid, errors[], warnings[]}` |
| POST | `/skills/test` | Execute an unsaved draft: `{skill, arguments?}` → SkillRunResult |
| POST | `/skills/{id}/validate` | Validate the saved skill |
| POST | `/skills/{id}/test` | Execute the saved skill with `{arguments?}` |

`SkillRunResult` is `{ok, mode, duration_ms, result, logs}`; failures add
`error` and a machine-readable `code` such as `invalid_arguments`,
`invalid_source`, `unknown_handler` or `timeout`. It is JSON-serialisable and
reports user-code failures without throwing. `mode=instructions` returns
`not_executable` because prompt-only skills are not executed.
An executable skill attached to an Agent appears as the synthetic tool
`skill__<slug>`; calls are gated and recorded as `tool` Steps. The full field
  list and package layout are in [SKILLS.md](./SKILLS.md).

Agent bodies accept `harness: "native" | "deep_agents"` (default `native`);
`deep_agents` requires the optional `.[deepagents]` extra and otherwise fails
with `deep_agents_unavailable`. Workflow runs with the default LangGraph +
SQLite checkpoint backend resume on restart; `run.recovered` is emitted and an
in-flight node can run again (at-least-once). HIVE and legacy runs fail closed.
Agent bodies also accept `memory_policy`, `fallback_profiles` and `quality_gate`
(see [DOMAIN_MODEL.md](./DOMAIN_MODEL.md)). A quality-gate failure exhausts its
`max_attempts` and fails the Run with error code `quality_gate_failed`;
fallback attempts emit `model.fallback` events and are listed in
`budget_usage.fallbacks`. HIVE bodies accept `tournament`, `consensus` and
`market` topology values in addition to the coordinator/parallel/review forms.

Agent bodies also accept `copilot_model`, `copilot_reasoning_effort` and
`copilot_context_tier` when the process starts with `--agent-engine copilot`.
Workflow agent nodes may override them under `config.copilot_model`,
`config.copilot_reasoning_effort` and `config.copilot_context_tier`. A Copilot
run requires a model on the Agent or node (or `runtime.copilot.default_model`);
`POST /workflows/{id}/validate` and `nexus validate` enforce that rule for the
selected engine. These fields are ignored under `native`, and `harness` is
ignored under `copilot`.

## Runs

| Method | Path | Description |
|---|---|---|
| GET | `/runs` | Summaries; filters `status`, `mode`, `search`, `limit`, `offset` |
| POST | `/runs` | Start Run: `{orchestration_type, target_id\|target_slug, task, input?, title?, auto_approve?, idempotency_key?}` |
| GET | `/runs/{id}` | Full Run Snapshot (steps, approvals, artifacts, hive_state, snapshot) |
| GET | `/runs/{id}/events` | `after_sequence`, `limit` → `{items, total, last_sequence}` |
| POST | `/runs/{id}/control` | `{action:"pause"\|"resume"\|"cancel"\|"retry", note?}` |
| POST | `/runs/{id}/input` | `{data:{...}}` for a run waiting for input |
| POST | `/runs/{id}/approvals/{approval_id}` | `{decision:"approve"\|"reject", note?}` |
| GET | `/artifacts/{id}` | Artifact metadata |
| GET | `/artifacts/{id}/content` | Raw artifact bytes with media type |

Unsafe fields in a request (e.g. an agent trying a disabled tool) are rejected
by the runtime, not silently accepted. A Run’s control endpoints are
idempotent where semantically safe.

`POST /runs` accepts an optional `idempotency_key` (free-form caller key,
scoped to the current tenant/App). Repeating the same key returns the existing
Run instead of creating or enqueueing another one; this also protects retried
HTTP requests. It is persisted on the Run and additionally enforced by a
scope-scoped unique index in PostgreSQL. General and each App have independent
key namespaces.

With the default config a Run becomes a `QUEUED` in-process asyncio task. With
`runtime.queue.enabled` it is a durable job; a `QueueWorker` (embedded or
`nexus worker`) claims it with a lease. Run IDs, control endpoints, approvals,
input, event replay and WebSocket frames are unchanged in queue mode.
Cross-process pause/cancel/approval/input decisions are read from the durable
Run record; `GET /runs/{id}` remains the source of truth. Queue backend and
worker operation are described in [SCALE_OUT.md](./SCALE_OUT.md).

Run snapshots include `latency_ms` and estimated `cost_usd`; `budget_usage` may
also contain `estimated_cost_usd`, `last_profile` and `fallbacks[]`. Cost is an
estimate from profile pricing, not a provider bill.

### Run WebSocket

`WS /api/v1/ws/runs/{run_id}?last_sequence=0&tenant_id=ws_…&app_id=app_…`

Scope query parameters are optional (both or neither); when supplied they
must match the Run's stored tenant/App or the socket returns `not_found`.

Server frames:
```json
{"type":"snapshot","data":{"...RunSnapshot": "..."}}
{"type":"event","data":{"event_id":"evt_...","sequence":42,"event_type":"step.completed","...":"..."}}
{"type":"heartbeat","ts":"..."}
{"type":"error","error":{"code":"not_found","message":"Run not found"}}
```
Client frames: `{"type":"ping"}`, `{"type":"sync","last_sequence":40}`.
Events replay after `last_sequence`, then stream live. Clients deduplicate by
`sequence` and reconnect with exponential backoff; REST snapshot remains the
fallback after every reconnect.

## Conversations & Consultant

| Method | Path | Description |
|---|---|---|
| GET/POST | `/conversations` | List / create ({title, conversation_type, target_type?, target_id?}) |
| GET/DELETE | `/conversations/{id}` | Detail / remove |
| GET | `/conversations/{id}/messages` | Message history (`order=asc`) |
| POST | `/conversations/{id}/messages` | `{content}` — Consultant replies with structured blueprint; agent/team starts a Run |
| WS | `/api/v1/ws/conversations/{id}` | Realtime message frames |
| POST | `/consultant/blueprints` | `{prompt, conversation_id?}` → Team Blueprint |
| POST | `/consultant/blueprints/apply` | Persist blueprint as HIVE or Workflow |

Chat message response: `{user_message, assistant_message, blueprint?, run?}`.
Blueprint application returns `{kind:"hive"|"workflow", id, slug, name}`.

## Schedules

| Method | Path | Description |
|---|---|---|
| GET/POST | `/schedules` | List with computed `next_run_at` / create |
| GET/PUT/DELETE | `/schedules/{id}` | Read / update / remove |
| POST | `/schedules/{id}/run-now` | Create a Run immediately |

Scheduler state is reported in `/system/status`; jobs exist only while the
backend process runs (explicitly shown in the UI). Trigger types: `date`,
`interval` (`{seconds|minutes|hours|days|weeks}`), `cron` (`{cron:"0 9 * * 1-5"}`
or APScheduler cron fields). Policies: `misfire_policy`
(`skip|run_once|run_all`), `concurrency_policy` (`allow|skip|queue`),
`failure_policy` (`notify|retry|none`).

Schedules follow the selected tenant/App: list/create/update/delete and
`run-now` operate in the current scope. The scheduler partitions its jobs per
scope and re-enters General or a specific App when a job fires. An App's
scoped `run-now` creates a Run carrying that App's `tenant_id`/`app_id`.

## Identity, workspaces and audit

Authentication is opt-in through `security.auth_enabled` in
`configs/security.yaml`. When it is `false` (the local default), callers are
the seeded local admin in `ws_default`. When it is `true`, send
`Authorization: Bearer <token>` on every route except `/health` and signed
inbound webhooks. A missing/expired/revoked token returns `401`; a valid token
without the route's scope returns `403 forbidden` with
`details.required_scope`.

Scopes are `read`, `write`, `run`, `security:manage`. Route enforcement maps
`GET/HEAD/OPTIONS` to `read`, `/runs*` mutations to `run`, `/security*` to
`security:manage`, and other mutations to `write`. Roles default to
`admin = all scopes`, `operator = read/write/run`, `viewer = read`.

| Method | Path | Description |
|---|---|---|
| GET | `/auth/me` | Current principal, active workspace, whether auth is enabled |
| GET | `/security/overview` | Principal, workspace, scopes, token expiry default |
| GET/POST | `/security/users` | Workspace-visible users / create (`{name,email,role}`) |
| PATCH | `/security/users/{id}` | Update name/email/role/disabled |
| GET/POST | `/security/workspaces` | List accessible tenants (Workspace) / create (`{name,slug,description}`) |
| PATCH/DELETE | `/security/workspaces/{id}` | Update tenant / delete an empty tenant (protected defaults: `workspace_protected`, `tenant_has_apps`) |
| GET | `/security/apps?tenant_id=…` | List Apps, optionally for one tenant |
| POST | `/security/apps` | Create App (`{tenant_id,name,slug?,description?,icon?}`) — starts with `Default App` per tenant |
| PATCH/DELETE | `/security/apps/{id}` | Update App (`enabled` toggles availability) / delete its registration |
| GET/POST | `/security/workspaces/{id}/members` | List memberships / add `{user_id, role}` |
| DELETE | `/security/workspaces/{id}/members/{user_id}` | Remove a membership |
| GET/POST | `/security/tokens` | List token metadata / create (`{name,user_id?,workspace_id?,scopes[],expires_in_days?,expires_in_seconds?}`) |
| DELETE | `/security/tokens/{id}` | Revoke a token |
| GET | `/security/audit` | Newest-first audit trail (`workspace_id` must be the caller's, `limit` 1–500) |

Creating a token returns `{token, record}` **once**; the raw token is never
stored or returned again. State is stored as SHA-256 hashes with only a
`token_prefix` shown in listings. Use the CLI for first-run bootstrap:

```bash
.venv/bin/nexus create-token --name "ops" --scopes read,write,run
.venv/bin/nexus list-tokens
.venv/bin/nexus revoke-token <token_id>
```

Workspace-scoped resources are invisible outside the caller's active
workspace: cross-workspace reads return `404 not_found`. Audit entries cover
token create/revoke, workspace/member/user changes, rejected authentication,
definition mutations, run control/approval and webhook operations; the API
redacts credential-shaped detail before persisting.

Tenant/App scope is a second boundary below that workspace: ordinary
definitions, Runs, conversations, schedules, artifacts, memory, evaluations,
MCP/webhook state and preferences are visible only in the selected App.
App slug uniqueness is per tenant; tenant slug uniqueness is global. Tenant
or App deletion removes the control-plane registration only — data
directories are not recursively deleted. The seeded local tenant
`ws_default` cannot be deleted.

## Webhooks

| Method | Path | Description |
|---|---|---|
| GET | `/webhooks/triggers` | List inbound triggers for the active workspace |
| POST | `/webhooks/triggers` | Create `{name, target_type, target_id, description?, secret_env?, enabled?}` → `{trigger, signing_secret?}` |
| DELETE | `/webhooks/triggers/{id}` | Remove a trigger and its secret |
| GET | `/webhooks/subscriptions` | List outbound subscriptions |
| POST | `/webhooks/subscriptions` | Create `{url, events[], description?, secret_env?, enabled?}` → `{subscription, signing_secret?}` |
| DELETE | `/webhooks/subscriptions/{id}` | Remove a subscription and its secret |
| GET | `/webhooks/deliveries` | Recent delivery attempts (`limit`) |
| POST | `/webhooks/inbound/{trigger_id}` | **Public** signed trigger; accepts `agent`, `workflow` or `hive` targets |

Outbound `events` are a subset of `run.completed`, `run.failed`,
`run.cancelled` (deduplicated). The target URL must be `http(s)` and its exact
hostname must be in `safety.allowed_http_domains`; private/loopback targets are
also rejected unless `security.allow_private_webhook_hosts: true` is set for
development. Redirects are not followed. Outbound delivery is asynchronous;
successful deliveries record `status:"success"`, `response_status` and
`delivered_at`. A delivery is recorded even when no event loop is available.
Subscriptions and triggers created before a restart remain in
`workspace/webhooks/state.json`.

Inbound callers send:

```text
POST /api/v1/webhooks/inbound/{trigger_id}
X-Nexus-Timestamp: <unix seconds>
X-Nexus-Signature: sha256=<hex(HMAC-SHA256(secret, "<timestamp>." + raw_body))>
```

The signature covers the exact raw bytes; the timestamp must be within
`security.webhook_tolerance_seconds` (default 300) and a missing or stale
signature returns `401` (`webhook_signature_required`,
`invalid_webhook_signature`, `webhook_timestamp_out_of_window`). Accepted
bodies are JSON objects; `task`, `title` and `input` are extracted when
present (otherwise the full object becomes input). A `202` response returns
`{accepted:true, run_id, status}`. Trigger secrets are generated once and
returned only at creation (or read from `secret_env`); values live in
`workspace/webhooks/secrets.json` with mode `0600` and are absent from list,
audit and run snapshots. Every delivery carries `X-Nexus-Event`,
`X-Nexus-Delivery`, `X-Nexus-Timestamp` and `X-Nexus-Signature` headers over
the same `<timestamp>.<raw body>` scheme.

## MCP client and read-only server

| Method | Path | Description |
|---|---|---|
| GET | `/mcp/servers` | Registered MCP servers for the active workspace (secret values redacted) |
| POST | `/mcp/servers` | Register a `stdio` or `streamable_http` server (see below) |
| DELETE | `/mcp/servers/{id}` | Remove a server |
| POST | `/mcp/servers/{id}/discover` | Connect and return `{server_id, count, tools:[{name,description,input_schema}]}` |
| POST | `/mcp/servers/{id}/import-tools` | Import selected tools as Crewvane Tool definitions |

**stdio** registration needs `{name, transport:"stdio", command, args?, env_refs?}`.
`env_refs` maps child environment names to existing process/config env names
(for example `{"GITHUB_TOKEN":"MCP_GITHUB_TOKEN"}`); only the mapping is
stored, never the value. No shell is involved.

**Streamable HTTP** registration needs `{name, transport:"streamable_http",
url, auth_token_env?}`; the optional bearer token is read from the named env
variable at connection time. The URL must be `http(s)` without embedded
credentials. Discovery has a bounded timeout.

`POST /mcp/servers/{id}/import-tools` accepts
`{selected?: string[], options?: {permission?, requires_approval?, enabled?}}`.
Defaults are conservative: `permission:"external_side_effect"`,
`requires_approval:true`. Imported Tools keep the normal Crewvane contract
(slug, input schema, registry validation, approval, run/step/event
accounting). A missing optional `mcp` package or failed connection is
surfaced as an actionable error.

The CLI can also expose Crewvane itself as a read-only MCP server:

```bash
.venv/bin/nexus mcp-server --workspace ./workspace --workspace-id ws_default
.venv/bin/nexus mcp-server --transport streamable-http --host 127.0.0.1 --port 8020
```

It exposes six read-only tools: `list_definitions`, `get_definition`,
`list_runs`, `get_run`, `list_run_events`, `list_run_artifacts`. Each is
annotated `readOnlyHint`; returned views omit definition config/snapshots,
storage URIs and event payloads. HTTP transport refuses non-loopback hosts.

## Cross-run memory

Memory is written only for successful Agent outputs whose Agent has a
non-empty `memory_policy.namespace` and does not set `enabled: false`.
Namespaces are isolated; recall returns newest entries first within `max_chars`
and optional substring `query`.

| Method | Path | Description |
|---|---|---|
| GET | `/memory/namespaces` | List `MemoryNamespace` (`namespace`, `count`, `retention`, `max_chars`, `updated_at`) |
| GET | `/memory/items?namespace=…&limit=100` | Recent entries (limit 1–500; response includes `items`, `count`, `total`, `retention`, `max_chars`) |
| POST | `/memory/recall` | `{namespace, limit?, max_chars?, query?}`; limit 1–50, chars 100–20000; returns `{namespace, items, count, chars}` |
| DELETE | `/memory/namespaces/{namespace}` | Clear one namespace; returns `{deleted, namespace}` |
| GET | `/memory/stats` | `{namespaces, entries, names}` aggregate counts |

An Agent run records the memories it used in `result.memory_recalls`.
Memory files are per-workspace and are not written when no namespace is
configured.

## Evaluations

| Method | Path | Description |
|---|---|---|
| GET | `/evaluations/corpus` | `{version, task_count, tasks:[EvaluationTask]}` (five deterministic goldens by default) |
| POST | `/evaluations/run` | Run selected tasks for one Agent; body `{agent_id? \| agent_slug?, task_ids?, pass_threshold?}`; returns `EvaluationResult` |
| GET | `/evaluations?limit=50` | `{items:[EvaluationResult], total}` newest first (limit 1–200) |
| GET | `/evaluations/{id}` | One `EvaluationResult` |
| GET | `/evaluations/{id}/export` | JSONL attachment (`application/x-ndjson`) |

Each task is a normal Agent Run (`source:"evaluation"`); the service waits for
it, scores the final text against that task's JSON rubric and aggregates
score/pass rate, latency, token counts, estimated cost, memory recalls and
baseline regression (`baseline_score`, `delta`, `regressed`). A missing Agent
or task returns the normal structured error. Default `pass_threshold` is 0.67;
`runtime.evaluation_timeout_seconds` (default 120) bounds each task.
