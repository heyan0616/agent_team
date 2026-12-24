# Nexus Phase 1 Delivery Backlog

Status values: `[x]` done · `[ ]` pending/deferred. Each item links to the
evidence produced in this delivery. Final verification is dated 2026-12-23.

## P1 — Foundations

- [x] **B1 Plan review** — implementation plan read; scope, risks and delivery
  order captured in docs. Evidence: `docs/ARCHITECTURE.md`.
- [x] **B2 Docs-first** — architecture, domain model, API, storage and
  configuration docs written before application code. Evidence:
  `docs/ARCHITECTURE.md` … `docs/CONFIGURATION.md`.
- [x] **B3 Project skeleton** — backend/frontend directories, dependency
  manifests, env template, gitignore. Evidence: `backend/app/`, `frontend/`,
  `pyproject.toml`, `frontend/package.json`, `.env.example`, `.gitignore`.
- [x] **B4 Pydantic domain contracts** — Agent, Skill, Tool, Workflow, HIVE,
  Run, Step, RunEvent, Approval, Artifact, Conversation, Blueprint, Schedule.
  Evidence: `backend/app/domain/models.py`.
- [x] **B5 Run state machine** — terminal states never regress; pause, resume,
  cancel, approval, retry and waiting-input handled in `RunManager`. Evidence:
  `backend/tests/test_workflow.py`, `test_control.py`.

## P2 — Persistence and configuration

- [x] **P1 Filesystem definitions** — YAML workspace stores with atomic writes
  and unique slugs for agents, tools, workflows, hives, skills, schedules.
  Evidence: `backend/app/repositories/filesystem.py`, API CRUD tests in
  `test_workflow.py`/`test_tools.py`.
- [x] **P2 Template repository** — 12 built-in packs covering engineering,
  research, product, content, game, video, investment, learning and general
  themes. Evidence: `seed_data.py`, `GET /api/v1/templates`.
- [x] **P3 Storage contract matrix** — separate responsibilities, local-first
  defaults, optional runtime JSONL journal, artifact files.
  Evidence: `docs/STORAGE.md`, `configs/storage.yaml`.
- [x] **P4 PostgreSQL contract (reserved)** — DDL in
  `migrations/postgres/001_initial_schema.sql`, `PostgresRepository` adapter
  and disabled config flag. Default startup never requires Postgres.
  Evidence: `backend/app/repositories/postgres.py`,
  `tests/test_postgres_reserved.py` (live adapter test skips when `psycopg`
  is not installed; the dry-run import plan still runs).
- [x] **P5 Config sources and precedence** — YAML + env overrides + safe
  preferences with per-key source attribution and secret redaction.
  Evidence: `configs/*.yaml`, `backend/app/core/config.py`,
  `backend/app/services/system_service.py`.

## P3 — Runtime

- [x] **R1 Event model + sequence** — immutable, monotonically sequenced run
  events; event bus with bounded subscriber queues.
  Evidence: `runtime/event_bus.py`, `tests/test_websocket.py`.
- [x] **R2 Workflow engine** — start/end/agent/tool/condition/parallel/join/
  approval/transform/delay/subflow nodes, AND-join frontier, branch blocking,
  node retry/timeout, budgets, validation.
  Evidence: `runtime/workflow_engine.py`, `tests/test_workflow.py`,
  `tests/test_known_bugs.py`. `subflow` validates but is intentionally not
  executable in Phase 1 (see README).
- [x] **R3 HIVE engine** — three topologies, task board, bounded parallel
  specialists, review/revise rounds, coordinator synthesis, report artifact.
  Evidence: `runtime/hive_engine.py`, `tests/test_hive.py` (all three
  topologies exercised).
- [x] **R4 Agent executor** — skill resolver, prompt assembly, model router,
  tool-call loop with bounded steps, structured output fallback.
  Evidence: `runtime/agent_executor.py`, `tests/test_workflow.py`.
- [x] **R5 Tool runtime + safety** — allowlist, schema validation, permission
  policy, approval for write/side-effect tools, path guard, HTTP allowlist,
  safe builtins only (no shell, no eval).
  Evidence: `runtime/tool_runtime.py`, `runtime/builtin_tools.py`,
  `safety/guard.py`, `tests/test_tools.py`.
- [x] **R6 Models** — clearly labelled deterministic `studio_demo` provider;
  optional OpenAI-compatible provider using env vars only.
  Evidence: `runtime/models.py`, `docs/CONFIGURATION.md`.
- [x] **R7 Optional LangGraph seam** — Phase 1 kept the platform-owned
  in-process graph engines behind the seam; completed in Phase 2A with
  `LangGraphWorkflowEngine` as the default compiled `StateGraph` runtime,
  SQLite checkpoints and restart resume. Evidence: `test_langgraph_runtime.py`
  and `docs/PHASE2_ROADMAP.md`.
- [x] **R8 Control plane APIs** — start, snapshot, events, pause/resume/
  cancel/retry, input, approval decision, artifact download.
  Evidence: `api/routers/runs.py`, `tests/test_control.py`.
- [x] **R9 WebSocket** — subscribe-before-snapshot, replay by sequence,
  ping/sync, reconnect-friendly snapshot; connection status in UI.
  Evidence: `api/routers/ws.py`, `tests/test_websocket.py`.

## P4 — Product surfaces

- [x] **A1 Agent studio** — list with derived run stats, create/edit form,
  duplicate, test run, delete with dependency confirmation. Enable/disable is
  edited via the Agent form's `enabled` toggle. Evidence: `frontend/src/pages/Agents.tsx`,
  `AgentDetail.tsx`, `components/AgentForm.tsx`.
- [x] **A2 Skills & Tools** — SKILL.md instructions + references, tool schema
  editor, safe test panel, seed content. Evidence: `pages/Library.tsx`,
  `WorkflowEditor.tsx`, `backend/app/seed_data.py`.
- [x] **A3 Workflow builder** — visual nodes/edges, drag connect, node
  inspector, palette, validation, test input and start run.
  Evidence: `frontend/src/pages/WorkflowEditor.tsx`.
- [x] **A4 HIVE builder** — topology picker, coordinator/members, budget and
  rounds, visual team layout, validation and launch.
  Evidence: `frontend/src/pages/HiveEditor.tsx`, `components/HiveMissionRoom.tsx`.
- [x] **A5 Run Center** — live list, status/mode/search filters, progress,
  retry/cancel, empty state. Evidence: `frontend/src/pages/Runs.tsx`.
- [x] **A6 Run Control Room** — live snapshot, timeline/events, step
  inspector, trace graph, decisions/approval inline controls, artifacts.
  Evidence: `frontend/src/pages/RunDetail.tsx`.
- [x] **A7 Chat & Consultant** — real message history, structured editable
  blueprint, one-click apply to create HIVE/workflow, run links.
  Evidence: `pages/Consultant.tsx`, `Conversations.tsx`,
  `services/conversation_service.py`, `services/consultant_service.py`.
- [x] **A8 Templates library** — browse and launch template packs.
  Evidence: `frontend/src/pages/Templates.tsx`.
- [x] **A9 Schedules** — CRUD, human-readable cadence, enable/disable,
  run-now, next/last run, visible process-lifetime caveat.
  Evidence: `pages/Schedules.tsx`, `services/schedule_service.py`,
  `tests/test_schedules.py`.
- [x] **A10 Settings** — effective config + sources, safe runtime/UI update,
  providers, storage matrix, safety status. Evidence: `pages/Settings.tsx`.
- [x] **A11 Command Center** — live team overview, active runs, KPI strip,
  activity feed, quick actions, recent deliverables. Evidence: `pages/Dashboard.tsx`.
- [x] **A12 App shell** — sidebar navigation, command palette (⌘K), run
  switcher, connection badge, theme toggle, responsive layout.
  Evidence: `layout/AppShell.tsx`, `components/CommandPalette.tsx`.
- [x] **A13 Design system** — intentional dark/light tokens, bundled fonts,
  consistent Lucide avatars, motion with reduced-motion support.
  Evidence: `frontend/src/styles/`, `docs/UI_DESIGN_SYSTEM.md`,
  `docs/screenshots/blueprint-console-*.png`;
  Mission Control / Hive Honeycomb (2026-12-24): `docs/screenshots/mission-control-*.png`,
  `docs/mockups/dashboard-proposed.html`, `frontend/src/components/HiveComb.tsx`.

## P5 — Verification and delivery

- [x] **V1 Automated backend tests** — events, workflow branches, HIVE,
  safety/approval, persistence, control actions, WebSocket replay, schedules.
  Evidence (2026-12-23 22:06 HKT): `cd backend && ../.venv/bin/python -m pytest -q`
  → **42 passed, 1 skipped**. Static check: `../.venv/bin/ruff check .`
  passed.
- [x] **V2 Frontend build + browser smoke** — `npm run build`, route sweep,
  seeded data, console errors, live run progress and terminal state.
  Evidence (2026-12-23 22:08 HKT): `cd frontend && npm run build` passed;
  Headless Chrome CDP smoke against `nexus serve --port 8010` covered the
  dashboard, workflow editor, workflow run, HIVE run, mobile dashboard and
  mobile run: **0 console/network warnings or errors**. A 390×844 px sweep of
  all 13 primary routes showed no page-level horizontal overflow (the workflow
  editor canvas scrolls inside its own container by design). Seeded workspace:
  8 agents, 12 skills, 6 tools, 4 workflows, 3 hives, 12 templates.
- [x] **V3 End-to-end demo evidence** — start workflow + HIVE from the UI,
  see progress and outputs, screenshots at desktop and mobile widths.
  Evidence (2026-12-23 22:08 HKT): workflow `run_40417fbb21` reached
  `COMPLETED` (8 steps, 30 events, 4 artifacts) and HIVE `run_3ecaf814d5`
  reached `COMPLETED` (32 steps, 117 events, 10 artifacts); both results
  rendered as Markdown after refresh (raw JSON remains available under a
  collapsed “Structured result”). Run survives `GET /runs/{id}` and reload.
  Screenshots: `docs/screenshots/dashboard-desktop.png`,
  `run-workflow-desktop.png`, `run-hive-desktop.png`,
  `workflow-editor-desktop.png`, `dashboard-mobile.png`,
  `run-workflow-mobile.png`.
- [x] **V4 Documentation finish** — root README, setup/run/test commands,
  limitations, env example; link docs. Evidence: `README.md` + `docs/`.
- [x] **V5 Known limitations** — in-memory runtime state, process-lifetime
  scheduler, demo model engine, reserved optional Postgres path; explicitly
  disclosed in README.

## Phase 2 — from local MVP to integrated platform

Detailed gates and acceptance criteria live in
[`docs/PHASE2_ROADMAP.md`](docs/PHASE2_ROADMAP.md). Items are checked only after
the gate's automated verification passes.

- [x] **2A LangGraph-first runtime** — `StateGraph` workflow execution,
  SQLite checkpointer, restart resume, executable subflows.
- [x] **2B Deep Agents harness** — opt-in `deep_agents` agent harness with
  tool/skill bridge and offline Studio model adapter.
- [x] **2C React Flow canvas** — `@xyflow/react` canvas with palette, drag
  connect, inspector, validation and run launch; positions persist in the
  existing workflow contract.
- [x] **2D Control plane & interop** — API tokens/scopes, users/RBAC/workspaces,
  signed webhooks, MCP client/server, connector recipes.
- [x] **2E Durability & scale** — PostgreSQL-backed repositories, durable job
  queue with separate worker process, optional Redis, crash-lease recovery.
- [x] **2F Intelligence & quality** — `tournament` / `consensus` / `market`
  HIVE topologies through LangGraph with bounded replanning, namespaced
  cross-run memory, evaluation benchmark with regression, quality gates and
  profile fallback with cost/latency reporting.
- [x] **2G Delivery** — Docker/Compose, worker topology, final regression and
  updated README/evidence.

### Phase 2 working notes

- 2026-12-23: Phase 2 started after Phase 1 acceptance. Installed and probed
  `langgraph 1.3.6`, `deepagents 0.7.56`, `langgraph-checkpoint-sqlite 3.2.0`
  and `@xyflow/react 13.1.0`; implementation order is 2A → 2B → 2C → 2D → 2E
  → 2F → 2G without per-phase user confirmation.
- Self-trigger: persisted DSH goal `goal-4e5744ed-5273-4c8d-9fc6-c897ccefe7d3`
  auto-continues across goal rounds; a one-time scheduled message is the
  fallback if a round is not delivered automatically.
- 2026-12-23 2A accepted: default `runtime.workflow_runtime=langgraph`;
  `test_langgraph_runtime.py` checks a compiled `StateGraph` and per-run
  `thread_id` checkpoints; workflow/persistence suites cover branch/join,
  approval, restart recovery and subflow. `52 passed, 1 skipped`, ruff clean.
- 2026-12-23 2B accepted: `AgentInput.harness=deep_agents` uses real
  `create_deep_agent`; `test_deep_agents.py` covers skill/tool bridge, budget,
  output schema and native regression. Offline Studio adapter works; optional
  extra is `.[deepagents]`. Backend `52 passed, 1 skipped`, ruff clean,
  frontend build clean.
- 2026-12-24 2C accepted: React Flow canvas replaced the custom SVG editor;
  `npm run build` clean. Browser smoke covered add/edit/select/drag-connect/
  save(v2)/validate/test-run; the workflow and hive editor test-run URLs were
  fixed to `/test-run` after a 405. Workflow run `run_09a2674939` and hive
  run `run_6ac219fc98` completed with zero console errors; 13-route 390px audit
  shows no horizontal overflow.
- 2026-12-24 2D accepted: optional Bearer auth (`security.auth_enabled`),
  users/roles/workspaces/memberships/tokens/audit, workspace scoping of
  definitions/runs/conversations/schedules/artifacts, HMAC inbound triggers and
  signed outbound subscriptions with persisted deliveries, MCP stdio +
  Streamable HTTP discovery/import through ToolRuntime approval, read-only
  Nexus MCP server, and HTTP-tool `${ENV}` credentials with allowlist plus
  GitHub/Jira recipes. `test_security.py` + `test_integrations.py` (8) pass;
  full backend suite `66 passed, 1 skipped`; ruff clean; `nexus validate` valid.
  Secret values were asserted absent from API views, run snapshots and audit.
- 2026-12-24 2E accepted: optional PostgreSQL definition/Run/event stores with
  migrations 001+002; SQLite/PostgreSQL/Redis job queues with atomic
  claim/lease/heartbeat/retry/dead-letter and global concurrency limits;
  embedded or separate `nexus worker`; queue-mode Run idempotency, pause/cancel
  via the durable Run, and cross-process approvals/input. `test_queue.py` (8)
  passes against Docker PostgreSQL 18, including a real worker child process
  and checkpoint recovery in a fresh Platform after a lost worker lease; full
  default suite `72 passed, 3 skipped`; ruff clean; fresh-DB migration import
  produced 34 definitions / 12 templates / 0 schedules. Defaults remain
  filesystem + direct tasks. Operator and configuration docs: `docs/SCALE_OUT.md`,
  `CONFIGURATION.md`, `STORAGE.md`, `ARCHITECTURE.md`, `API.md`, `README.md`.
- 2026-12-24 2F accepted: `MemoryService` (`workspace/memory/`) with explicit
  namespace, retention and recall budget; `EvaluationService` with five
  deterministic golden tasks, rubric scoring, latency/cost/token/memory
  metrics, baseline regression and JSONL export; `/evaluations` UI;
  `fallback_profiles` + `model.fallback`; `quality_gate` feedback retries;
  `/hives/new` offers six topologies, with `tournament`/`consensus`/`market`
  driven by `hive_graph.py` (LangGraph `StateGraph`, bounded replanning,
  deterministic ranking/review). `test_phase2f.py` (6) + `test_phase2f_hive.py`
  (4) pass; full suite `82 passed, 3 skipped`, ruff clean, frontend build clean;
  browser evaluation 5/5 tasks, 100%, avg 457 ms, $0.001608, 0 console errors.
  Screenshots: `evaluations-page.png`, `evaluations-result.png`,
  `evaluations-history.png`, `agent-reliability-detail.png`,
  `agent-reliability-edit.png`, `hive-topology-options.png`.
- 2026-12-24 2G accepted: multi-stage `Dockerfile` (`node:22-alpine` build →
  `python:3.13-slim` runtime), `docker/entrypoint.sh`, base Compose
  (API + worker, filesystem + SQLite queue) and PostgreSQL/Redis overlays;
  deployment env overrides; `docs/DEPLOYMENT.md` runbook; Archify-validated
  deployment topology `docs/diagrams/nexus-deployment.svg`. Live Compose smoke
  covered base and combined PostgreSQL+Redis stacks (healthy services), queued
  Runs completed by the separate worker, and persistence across API/worker
  restart. `test_deployment.py` (3) passes; final gates `86 passed, 3 skipped`,
  live `test_queue.py` `8 passed`, ruff/validate/frontend build clean. Browser
  regression: 17 desktop + 17 mobile routes, 0 problems; final screenshots
  `phase2g-final-dashboard.png`, `phase2g-final-evaluations.png`.

## Known deviations / follow-ups

| Item | Status | Note |
|---|---|---|
| LangGraph unified runtime | Done (2A), extended (2F) | Workflow runs are driven by a compiled LangGraph `StateGraph` by default. Advanced HIVE topologies (tournament/consensus/market) also compile a bounded state graph; coordinator/parallel/review-debate HIVE keep the platform loop. Graph objects remain internal. |
| React Flow visual builder | Done (2C) | `@xyflow/react` 13 canvas; palette, drag-connect, inspector, validation and test-run smoke verified. |
| Subflow execution | Done (2A) | Subflow nodes execute the child snapshot with nested steps/events and cancellation propagation. |
| Control plane / integrations | Done (2D) | Auth is opt-in and defaults off for local runs; security/webhook/MCP management is available through the API/CLI, not dedicated UI pages yet. HTTP connectors use `${ENV}` references; MCP needs `.[integrations]`. |
| PostgreSQL live adapter | Done (2E) | Definitions, Runs and events can use PostgreSQL behind config; migrations 001+002 and live smoke pass. Default remains filesystem; optional `.[postgres]`. |
| Durable workers / Redis | Done (2E) | SQLite/PostgreSQL/Redis job queues, atomic lease claims, heartbeat, retry/dead-letter, global concurrency limit, graceful drain and `nexus worker`. Default `runtime.queue.enabled: false`; queue is at-least-once. |
| Cross-run memory / evaluation | Done (2F) | Namespaced memory with retention/recall budgets on local filesystem; deterministic rubric evaluation with regression, cost/latency, JSONL export and UI. These stores do not yet have PostgreSQL adapters (planned follow-up). |
| Container delivery | Done (2G) | Multi-stage image, base Compose plus PostgreSQL/Redis overlays, separate worker and deployment runbook. Single-host Docker deployment; the API scheduler stays single-instance without leader election, and queued runs require a shared workspace/data volume. |
| Restart resume | Workflow only (2A) | SQLite checkpoints resume interrupted Workflow runs (in-flight node may run at-least-once); legacy/HIVE runs fail closed with a clear reason. |

## Risks / decisions

| Risk | Mitigation |
|---|---|
| Long GUI/agent loop leaves little time for polish | Backend first with tests; API-driven UI; seeded, real runs |
| In-memory runtime weak vs “production” phrasing | Scope labelled Phase 1; adapters and Postgres DDL reserved; optional event journal |
| Fake-looking AI demos | Studio Demo Engine is explicitly named/labelled; no claim of real inference |
| Unsafe tools/eval | Data-only conditions, allowlisted builtins and HTTP hosts, approvals, PathGuard |
| npm cache permission issue in sandbox | Use workspace-local npm cache/log dirs |
