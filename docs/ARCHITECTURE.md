# Crewvane — Architecture

> Local-first AI Virtual Team OS · Phase 2A–2E and Phase 3 tenant/App scope integrated · modular monolith

Crewvane turns reusable definitions (Agents, Skills, Tools, Workflows, HIVEs and
Schedules) into observable, steerable runs. Workflow and HIVE are two
orchestration paradigms on **one** runtime: one registry, one event stream, one
trace model, one artifact store and one Control Room.

## 1. System shape

```text
React SPA (Vite + TypeScript, @xyflow/react workflow canvas)
        │ REST /api/v1 + WebSocket /api/v1/ws/runs/{id}
        ▼
FastAPI application (modular monolith)
  ├─ API layer                thin HTTP / WS adapters, Pydantic contracts
  ├─ Application services     definition, run, conversation, consultant, schedule
  ├─ Orchestration engines    langgraph_engine · workflow_engine fallback · hive_engine · agent execution
  ├─ Runtime kernel           RunManager · EventBus · ToolRuntime · AgentExecutor
  ├─ Model router             studio_demo · openai_compatible adapter
  ├─ Scheduler adapter        APScheduler 3.x wrapped behind SchedulerAdapter
  └─ Repositories             filesystem definitions/runs/conversations · memory mirrors · PostgreSQL (optional)
        │
        ▼
  Runtime options             direct asyncio tasks · durable queue (SQLite/PostgreSQL/Redis) · nexus worker
        │
        ▼
configs/*.yaml · workspace/{agents,skills,tools,workflows,hives,templates,schedules,artifacts,tenants/<tenant>/apps/<app>/…}
```

By default the backend is a single process. Long-running work is handled by
asyncio tasks owned by `RunManager`, never inline in an HTTP handler. In
queue mode a `QueueWorker` (embedded or a separate `nexus worker` process)
claims durable jobs with an atomic lease. Runs, events, conversations,
definitions, schedules, artifacts and LangGraph checkpoints persist under the
local workspace; PostgreSQL can store definitions and Runs/events. With queue
disabled, startup resumes checkpoint-compatible Workflow runs; with queue
enabled only the worker that re-claims an expired lease performs recovery and
non-resumable unfinished runs fail closed.

## 2. Core guarantees

1. **Event-first.** State transitions, node starts/ends, agent activation, tool
   calls, HIVE task transitions and approvals all produce immutable events with
   a per-run strictly increasing `sequence`.
2. **One runtime.** Both orchestration engines use `RunManager` for status,
   steps, approvals, artifacts and events, plus `AgentExecutor` for model
   work and `ToolRuntime` for tool work.
3. **Snapshots are immutable.** A Run captures the full target definition and
   relevant dependency versions at start. Later edits do not change it.
4. **Business code knows no framework.** The platform owns `AgentExecutor`,
   `RunEvent`, tool policy and the model/provider contracts. `LangGraphWorkflowEngine`
   drives Workflow scheduling through a compiled LangGraph `StateGraph`;
   advanced HIVE topologies compile a bounded graph too, and `DeepAgentsHarness`
   is an opt-in Agent execution backend. No framework objects are serialised
   to the API or exposed to services.
5. **Safe by default.** Tool availability and permission checks run on the
   server. Path traversal is blocked. Write / external-side-effect tools pause
   for explicit human approval. Keys are referenced by environment variable
   name only.
6. **Honest UI.** Every animation is driven by a server event or snapshot,
   never fabricated. Disconnected sockets are visible. The offline model is
   labelled **Studio Demo Engine**, not presented as a real LLM.
7. **Scope-bound context.** A tenant (`Workspace`) can own multiple Apps.
   `X-Tenant-Id` + `X-App-Id` (or WebSocket query fields) select an App scope
   stored in a `ContextVar`; General needs no headers. Definitions, Runs,
   conversations, artifacts, schedules, memory, evaluation, MCP/webhook state,
   checkpoints and preferences resolve through that scope. Queue workers and
   the scheduler re-enter the persisted scope explicitly.

## 3. Backend modules

| Module | Responsibility |
|---|---|
| `app/core` | configuration, error envelope, logging helpers, tenant/App `Scope` + `app_root` helpers |
| `app/domain` | Pydantic models for all definitions, runs, steps, events, blueprints |
| `app/repositories` | filesystem + optional PostgreSQL definitions and Run/event stores, artifact store, conversations, test memory mirrors |
| `app/runtime` | `RunManager`, `AgentExecutor`, `ToolRuntime`, model router + Studio Demo Engine, `LangGraphWorkflowEngine` (+ legacy `WorkflowEngine` fallback), `DeepAgentsHarness`, HIVE engine + `hive_graph`, `QueueWorker`, SQLite/PostgreSQL/Redis job queues |
| `app/services` | use-cases: definitions, runs, consultant, conversations, schedules, system, memory, evaluation, security, webhooks, MCP |
| `app/platform.py` | composition root, in-process `EventBus`, startup recovery |
| `app/safety` | path guard and tool permission enforcement helpers |
| `app/api` | REST routes, WebSocket routes, error envelope handlers |
| `app/seed_data.py` | deterministic demo definitions, templates and history; seeding is orchestrated by `bootstrap_services` |

## 4. Run lifecycle

```text
CREATED → QUEUED → RUNNING ⇄ PAUSED
                     │  ↘ WAITING_APPROVAL → RUNNING
                     │  ↘ WAITING_INPUT    → RUNNING
                     ├→ COMPLETED
                     ├→ FAILED
                     └→ CANCELLED
```

Pause, cancel and approvals are cooperative runtime gates. Pause is honoured at
node/task boundaries and inside paced work. Cancel frees pending approvals and
finishes cleanup, marking unfinished steps `CANCELLED`. Retry creates a new Run
linked with `retried_from`; it never rewrites history. A Run can have many
Steps, immutable Events, Approvals and Artifacts. Workflow runs using the
LangGraph runtime and persistent checkpoints resume after restart. A node that
was running at the crash boundary may be executed again (at-least-once); nodes
whose completion was checkpointed are not repeated.

## 5. Workflow runtime

`WorkflowEngine` validates the graph and owns node execution. With the default
`runtime.workflow_runtime: langgraph`, `LangGraphWorkflowEngine` replaces the
hand-written scheduling loop with a compiled LangGraph `StateGraph`:

- a `route` node computes ready nodes and skip propagation from serializable
  graph state (`node_state`, `edge_state`, `outputs`);
- every workflow node is a LangGraph node; conditions and normal edges are
  converted to edge states so skip propagation and AND-joins stay equivalent
  to the legacy engine;
- independent branches run under `max_parallel_nodes`; public node contracts,
  Steps, Events, approvals, retries, tool/agent execution and artifacts stay
  owned by the platform runtime;
- `AsyncSqliteSaver` stores a checkpoint per super-step keyed by the Run ID as
  `thread_id`. On restart the graph is compiled again against the same
  checkpointer and resumed with `ainvoke(None, config)`;
- a graph object never crosses the API/service boundary. The legacy
  `WorkflowEngine` remains available with `runtime.workflow_runtime=legacy`
  and for non-resumable environments.

Node kinds: `start`, `end`, `agent`, `tool`, `condition`, `parallel`, `join`,
`human_approval`, `subflow`, `transform`, `delay`. A `subflow` node runs a
snapshot of the referenced child workflow with nested steps/events, depth and
size guards and cancellation propagation; its final result is attached as an
artifact.

### Agent runtime: native and Deep Agents

The default Agent harness is the platform's native loop (`harness: native`).
It owns context assembly, skills playbook injection, tool selection, retry,
budget and step/event accounting. `harness: deep_agents` is an opt-in backend
that:

- calls real `deepagents.create_deep_agent` with the profile's system prompt,
  including skills/context assembled by `AgentExecutor`;
- registers a Crewvane-specific harness profile so Deep Agents' built-in
  filesystem/task/exec tools are excluded, and bridges only the Agent's
  allowlisted Crewvane tools into `ToolRuntime` (permissions, approvals, retries
  and audit unchanged);
- wraps the configured model profile in a LangChain `BaseChatModel`: the
  offline Studio Demo Engine uses a deterministic adapter and
  `openai_compatible` profiles use a real `ChatOpenAI`;
- records each model call as a platform model Step, enforces `max_steps`,
  `max_tool_calls`, timeout, run/global budgets and output-schema validation,
  and emits the same step/event stream as native agents.

The optional `.[deepagents]` extra is required; a missing dependency produces
an actionable `deep_agents_unavailable` error instead of silently changing
harnesses.

### Process-wide agent engine: native or Copilot CLI

`runtime.agent_engine` (startup flag `--agent-engine`, env `AVT_AGENT_ENGINE`)
selects exactly one engine per process: the built-in `native` runtime or the
locally installed GitHub Copilot CLI. With `copilot`, `AgentExecutor` bypasses
its model loop and the `harness` field for every direct Agent, workflow `agent`
node and HIVE member; it still owns Run lifecycle, the Agent/Model Step pair,
quality gates, memory and budget accounting (token and premium-request usage).

`CopilotCliEngine` runs `copilot -p … --model … --output-format json
--no-color --no-auto-update` from the active App root and parses the CLI's JSONL
event stream (`assistant.message`, `session.usage_checkpoint`, `result`).
Options resolve in order node override → Agent → `runtime.copilot.default_*`;
validation rejects missing/invalid models, reasoning efforts or context tiers
before dispatch. The CLI executes its own tools outside Crewvane ToolRuntime; CLI
permissions are controlled by `runtime.copilot.allow_all_*`, `no_ask_user` and
`extra_args`, so the default autonomous mode is an explicit trust decision.

`GET /system/status` reports `agent_engine` (id, label, availability, detected
CLI version, selectable options/defaults) plus `storage.definitions_backend`
and `storage.runtime_events_backend`. The sidebar Runtime Deck renders those
fields live; it is not a hard-coded label.

### Skill runtime — from playbooks to executable capabilities

Skills follow the Agent Skills package shape (front matter + `SKILL.md`,
optional `scripts/`, `references/`, `assets/`), but Crewvane adds an explicit
execution boundary. `SkillRuntime` owns validation, draft/saved test calls,
inline sandbox execution and the trusted handler registry. `execution.mode`
is `instructions` (prompt-only), `inline` (Python in a limited subprocess) or
`handler` (a reviewed server function from `GET /skills/handlers`). The full
design, security model and market comparison are in
[SKILLS.md](SKILLS.md).
Skill Studio previews bundle files in the browser (syntax-highlighted code,
Markdown, JSON, CSV, XLSX, images and a binary hex view) before saving; a
`SkillFile` carries `encoding: "utf-8" | "base64"` for that round-trip.

`AgentExecutor` keeps the prompt-only path and also exposes enabled executable
skills to the model as synthetic `skill__<slug>` tools with the skill's
`input_schema`. The native loop and the Deep Agents bridge send those calls
through the same runtime. `SkillRuntime.run_for_agent` runs the gate, records
a `tool` Step beneath the agent Step (input `{skill, arguments}`, output
`{result}`), and returns a JSON result that the model can consume. Skill
`allowed_tools` is compatibility metadata only — the platform's agent/tool
allowlist and `ToolRuntime` approval policy remain authoritative.

Before a native Agent Run finishes, `AgentExecutor` can recall namespaced
cross-Run memory (`MemoryService`, within a character budget), validate the
output against an optional `quality_gate` and retry with feedback up to its
configured limit, and fall back through an ordered `fallback_profiles` list
when a model call raises `AppError`/times out. Fallback transitions are
recorded as `model.fallback` events; profile pricing contributes an estimated
cost to `budget_usage` and the Run record. Evaluation runs reuse this exact
Agent path, so budgets, tool policy, memory and quality gate stay consistent.

## 6. HIVE runtime

Six controlled topologies share one engine:

- **Coordinator** — the coordinator analyses, decomposes and assigns work;
- **Parallel Specialist** — specialists run simultaneously, then synthesis;
- **Review / Debate** — an initial round is reviewed; evidence-backed revision
  runs for at most `max_rounds`, then the coordinator synthesises.
- **Tournament** — candidates are scored and a field is narrowed per round by
  a bounded LangGraph state graph; the final ranked winner is synthesised.
- **Consensus** — proposals are reviewed and can be sent back for revision
  for at most `max_rounds`; a confirmed result is synthesised.
- **Market** — bids/scores decide which candidates proceed; losers are marked
  outbid and the final ranked candidate is synthesised.

The structured `hive_state` includes goal, task board, assignment, review
rounds, unresolved issues and budget usage. Delegation is limited by
`max_members`, `max_tasks`, `max_parallel_tasks`, `max_rounds` and budget
limits. Members receive only the goal, their task and the coordinator brief —
not every other member's full transcript. The final report is written as a
Markdown Artifact with summary, evidence, risks and open questions.

### Memory, quality and evaluation

`MemoryService` stores successful Agent outputs only when an Agent has a
non-empty `memory_policy.namespace`; entries are namespace-isolated, trimmed
by retention and clipped to a character limit, and recall is newest-first
within a budget. `EvaluationService` owns the golden corpus and runs each task
as a normal Agent Run, then scores it locally against a JSON rubric. Results
include per-task checks, latency, tokens, estimated cost, memory recalls and a
baseline regression summary; reports are local JSON and exportable JSONL.
Quality gates and model fallbacks are enforced in `AgentExecutor`, not in an
orchestration framework, so all Agent execution paths share the same policy.

## 7. Event delivery

`EventBus` keeps bounded per-run subscriber queues. The WebSocket handler:

1. subscribes first;
2. sends `{type:"snapshot", data: RunSnapshot}`;
3. replays persisted events after `last_sequence` from the query string;
4. drains live events, deduplicating by `sequence`;
5. answers `ping` / `sync` frames so a client can backfill after reconnection.

If the socket drops, the SPA reconnects with exponential backoff and the last
seen sequence; the UI shows “实时 / 重连中 / 离线”. The REST snapshot remains
the source of truth, so an event delivery failure cannot corrupt run state.

## 8. Storage boundaries

See [STORAGE.md](./STORAGE.md). Definition files are human-readable YAML
(skills also own a real `SKILL.md`). Runs persist as `runs/<id>/run.json` plus
an `events.jsonl` journal, and conversations persist as JSON + JSONL. Artifacts
are real files with metadata in the Run. LangGraph checkpoints live in
`workspace/checkpoints/langgraph.sqlite` (configurable via
`storage.checkpoints.backend/path`). PostgreSQL definitions and Run/events are
optional behind `storage.*.backend`/`postgres.enabled` (default disabled).
`runtime.queue.enabled` selects SQLite, PostgreSQL or Redis durable jobs with
claim/lease/retry; see [SCALE_OUT.md](./SCALE_OUT.md). Definitions, Runs,
events and the queue are shared through PostgreSQL, while conversations,
artifacts, checkpoints, security and integration state remain filesystem
files (workers need a shared workspace or volume).

Phase 3 scopes the same stores by tenant/App: General keeps the paths above,
while an App's private tree is `workspace/tenants/<tenant>/apps/<app>/`.
`ScopedDefinitionStore` overlays App-private definitions on the shared
General catalog (private wins by slug; shared records are read-only from an
App). Run, conversation, artifact, memory, evaluation, webhook, MCP,
preference, checkpoint and trace-journal access follows the active scope.
PostgreSQL migration `003_tenants_apps.sql` adds `tenant_id`/`app_id`
columns and per-scope uniqueness. See [TENANCY.md](./TENANCY.md).

Control-plane state follows the same filesystem adapter boundary:
`SecurityService` stores users/workspaces (tenants)/Apps/memberships/token
hashes and the audit log; `WebhookService` keeps per-App trigger/subscription
metadata in a separate file from mode-`0600` signing secrets and delivery
history; `McpService` keeps server transport/config references only. HTTP and MCP Tool definitions live in
the ordinary definition store and execute through the shared `ToolRuntime`, so
approval, allowlist, schema, timeout, budget and event accounting do not fork.
Inbound webhooks and the public health route are the two unauthenticated API
surfaces; an optional dependency-free middleware validates Bearer tokens and
scopes for the rest when `security.auth_enabled` is on.

## 9. Frontend architecture

React 18 + TypeScript + Vite. A custom CSS token layer expresses the full
dark/light theme; Fira Sans / Fira Code, Lucide icons and restrained CSS
transitions are bundled locally (no CDN dependency).

```text
src/
  api/            typed fetch client, websocket client, API DTO contracts
  layout/         application shell and navigation
  pages/          Dashboard, Agents, Library, Workflows, HIVE/Workflow editors,
                  RunCenter, RunControlRoom, Chat, Schedules, Settings
  components/     UI primitives, agent avatars, charts, flow canvas nodes
  state/          theme + lightweight global UI state
  styles/         semantic tokens, theme and responsive layout
```

The SPA is built to `frontend/dist`; FastAPI serves it from `/` with history
fallback when present. In development Vite proxies `/api` and `/ws`.

## 10. Current boundaries and later gates

Phase 2D adds opt-in token auth, users/RBAC/workspaces, signed webhooks,
MCP client/server and HTTP connector recipes; Phase 2E adds optional PostgreSQL
stores, durable SQLite/PostgreSQL/Redis queues, lease renewal and a separate
`nexus worker` process; Phase 2F adds advanced HIVE topologies, cross-run
memory, deterministic evaluation, quality gates and model fallback/cost
metadata; Phase 2G adds the multi-stage `Dockerfile`, Compose base stack and
PostgreSQL/Redis overlays, backup/restore runbook and deployment topology
diagram. Phase 3 adds tenants with multiple Apps, the shared General catalog
with App-private overrides, scope-aware stores/background work, Tenant/App
management UI and a PostgreSQL scope migration. Authentication and queueing
are opt-in; local first-run still uses filesystem storage and direct tasks.
Memory and evaluation files remain local
filesystem state in 2F (no PostgreSQL adapter). Still pending: cloud sync, an
unconstrained shell and a leader-elected scheduler.
Queue mode keeps in-process pause/cancel/approval coordination coherent through
the durable Run record, but non-Workflow Runs cannot resume after lease expiry
and only LangGraph Workflow Runs recover from a checkpoint. Deep Agents is
opt-in and still uses the platform's model router and tool permissions. The
architecture keeps adapters at every seam so later gates can arrive without
changing API contracts.
