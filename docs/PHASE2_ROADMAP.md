# Nexus Phase 2 Roadmap

Status values: `[ ]` pending · `[~]` in progress · `[x]` done with evidence.
Order is deliberate: each phase hardens a lower layer before the next one uses it.
The delivery agent runs phases sequentially, self-tests each gate, updates this
file and `BACKLOG.md`, and only then moves on. No per-phase user confirmation is
required.

## Phase 2A — LangGraph-first runtime and recovery (done 2026-12-23)

- [x] Real LangGraph `StateGraph` execution for Workflow DAGs (conditions,
  parallel fan-out, join, retry, approvals, tool/agent nodes remain platform
  contracts; graph objects never leak into the API).
- [x] `AsyncSqliteSaver` checkpointer in the workspace; a `thread_id` per run;
  checkpoint inspection and retention are internal.
- [x] Restart recovery: a Workflow run interrupted by a process restart resumes
  from the last LangGraph checkpoint without re-running committed nodes.
  At-least-once boundary for an in-flight node is documented. Non-resumable
  legacy/HIVE runs still fail closed with the existing explicit reason.
- [x] Subflow node execution (child workflow snapshot, nested result/event
  accounting, depth/size guard, cancellation propagation).
- Acceptance: backend tests cover a real LangGraph compile (not a stub),
  checkpoint persistence across a fresh `Platform`, interruption/resume,
  conditional branches and subflow; old workflow suites remain green.

## Phase 2B — Deep Agents harness (done 2026-12-23)

- [x] Agent definition gains an explicit `harness: native | deep_agents`
  (default `native`, backward compatible).
- [x] Real `deepagents.create_deep_agent` execution path with tool bridge
  (existing allowlisted Nexus tools), skill/context injection, output schema
  and platform budget/step/event accounting.
- [x] Demo/Studio profile works offline through a LangChain chat-model adapter;
  OpenAI-compatible profiles work through a real chat model. Missing optional
  dependency produces an actionable error, never a silent fallback.
- Acceptance: an API-launched Deep Agents run completes offline, tools/skills
  are visible in events/artifacts, and regression tests keep native agents
  unchanged.

## Phase 2C — React Flow workflow canvas (done 2026-12-24)

- [x] Replace the custom SVG/HTML WorkflowEditor canvas with
  `@xyflow/react` while preserving palette, drag-connect, node inspector,
  validation, test input, start-run, JSON view and existing API contracts.
- [x] Persist node positions in `viewport`/node data without breaking existing
  workflow definitions.
- Acceptance: production build + typecheck; browser smoke of add/select/
  connect/save/validate/run; no console errors; responsive audit holds.

## Phase 2D — Control plane, identity and integration (done 2026-12-24)

- [x] API tokens with hashed-at-rest storage, scoped permissions and expiry;
  opt-in authentication so local first-run stays frictionless.
- [x] Users/roles/workspaces/team sharing model with admin/operator/viewer
  separation; object ownership and audit trail.
- [x] HMAC-verified webhook triggers and signed outbound webhooks.
- [x] MCP tool client (stdio + Streamable HTTP) bridging discovered tools into
  ToolRuntime policy/approval/audit; read-only MCP server exposing Nexus tools
  and safe run/query operations.
- [x] GitHub/Jira-style connector recipes built on the same HTTP tool +
  secret-reference mechanism.
- Acceptance: auth/RBAC, webhook signature, MCP client/server and policy tests
  pass; no secret appears in logs/API snapshots.

## Phase 2E — Durable workers, PostgreSQL and scale-out (done 2026-12-24)

- [x] Wire the existing PostgreSQL repository seam for definitions, runs and
  events behind config; migrations and a live smoke test (skipped only when no
  PostgreSQL is reachable).
- [x] Durable job queue abstraction with an in-process worker and a separate
  `nexus worker` process; atomic claim/lease, retry, idempotency key.
- [x] Optional Redis queue driver; distributed concurrency limit, run lease
  renewal, graceful worker drain.
- Acceptance: multi-process run pickup test, crash-lease recovery test, and
  Postgres smoke test on a local database when Docker is available.

## Phase 2F — Intelligence and quality (done 2026-12-24)

- [x] Additional HIVE topologies (tournament/consensus/market) compiled
  through a LangGraph state graph, with bounded replanning.
- [x] Cross-run memory namespace with explicit retention and context budget.
- [x] Evaluation harness: golden tasks, rubric/JSONL export, regression score,
  latency and per-run cost; simple benchmark page/API.
- [x] Quality gates and model fallback policies on top of existing budgets.
- Acceptance: deterministic eval corpus runs offline; cost/latency records and
  memory recall are visible in API/UI.

## Phase 2G — Delivery (done 2026-12-24)

- [x] Docker/Compose for API + worker + optional Postgres/Redis; deployment and
  backup/restore runbook; single-node → multi-worker topology diagram.
- [x] Final backend/frontend/browser regression, screenshots and BACKLOG
  evidence; README updated from “Phase 1” to current maturity.
- Acceptance: every phase has a green automated check and a written evidence
  line; remaining limitations are explicit.

## Self-driving the phases

The session uses a persisted DSH goal (`goal-4e5744ed-5273-4c8d-9fc6-c897ccefe7d3`)
to continue across automatic goal rounds. If an automatic continuation does not
arrive, the fallback is a one-time scheduled message to this session that
re-states the next unchecked roadmap item. Work is never advanced by editing
the goal or this file alone: a phase is checked only after its gate passes.

## Evidence log

| Gate | Date (Asia/Hong_Kong) | Evidence |
|---|---|---|
| Phase 2A | 2026-12-23 | `backend/tests/test_langgraph_runtime.py` (3) proves the default runtime is a compiled LangGraph `StateGraph`, writes a per-`thread_id` SQLite checkpoint, and enforces `max_parallel_nodes`; existing `test_workflow.py` branch/parallel/join/retry/subflow and `test_persistence.py` restart-resume tests pass through the engine. Full backend suite `52 passed, 1 skipped`; `ruff check backend pyproject.toml` clean. |
| Phase 2B | 2026-12-23 | `backend/tests/test_deep_agents.py` (5) covers the real Deep Agents API path with Studio adapter, skill/tool bridge, model-step budget and output-schema failure; native agent serialization regression included. Full backend suite `52 passed, 1 skipped`; `ruff check backend pyproject.toml` clean; frontend `npm run build` clean. |
| Phase 2C | 2026-12-24 | `@xyflow/react` 13 canvas replaces the custom WorkflowEditor graph; nodes/edges persist through the existing workflow contract. `npm run build` (typecheck + Vite) passes. Headless-Chrome smoke on duplicate workflow `wf_fd00be68eb` added a node, inspected/edited it, dragged it, connected two edges, saved as v2, passed validation and launched a workflow test run (`run_3ca88b9854`, `run_09a2674939`, COMPLETED). A stale `/test` URL in `TestRunDialog` caused the initial 405 and was corrected to `/test-run`; clean workflow (`run_09a2674939`) and hive (`run_6ac219fc98`) UI test runs completed with zero console errors. 390px audit across all 13 routes showed no horizontal overflow. Screenshots: `workflow-canvas-desktop-fit.png`, `workflow-canvas-validated.png`, `workflow-editor-test-run-result.png`, `hive-editor-test-run-result.png`; `.tmp/mobile-audit-2c.log`. |
| Phase 2D | 2026-12-24 | `backend/tests/test_security.py` and `backend/tests/test_integrations.py` (8) cover opt-in auth/scope/role/expiry/revocation, workspace isolation, audit redaction, signed inbound/outbound webhooks (completion/failure/cancel), delivery persistence, MCP stdio + streamable HTTP discovery/import, read-only MCP server, and HTTP connector secret placeholders + write approval. Full backend suite `66 passed, 1 skipped`; `ruff check backend pyproject.toml` clean; `nexus validate` valid. Design and recipe docs: `docs/API.md`, `docs/DOMAIN_MODEL.md`, `docs/STORAGE.md`, `docs/CONFIGURATION.md`, `docs/CONNECTORS.md`. Secrets stayed out of API/run snapshots and audit. |
| Phase 2E | 2026-12-24 | PostgreSQL definition/Run/event stores with idempotent migrations 001+002 and live Docker PostgreSQL 18 smoke (fresh DB import: 34 definitions, 12 templates, 0 schedules); SQLite/PostgreSQL/Redis atomic job queues with claim/lease/heartbeat/retry/dead-letter and global concurrency limits; embedded `QueueWorker` + `nexus worker`; cross-process approval, checkpoint recovery after lease loss, workspace-scoped Run idempotency. `backend/tests/test_queue.py` (8) passes against live PostgreSQL, including a real worker child process and fresh-Platform checkpoint recovery; default full suite `72 passed, 3 skipped`; `ruff check backend pyproject.toml` clean. Operator/configuration docs: `docs/SCALE_OUT.md`, CONFIGURATION, STORAGE, ARCHITECTURE, API, README. Default remains filesystem + direct tasks (`runtime.queue.enabled: false`). |
| Phase 2F | 2026-12-24 | `backend/tests/test_phase2f.py` (6) covers cross-run memory namespaces/retention/recall, quality gates, model fallback, cost accounting and deterministic evaluation/regression/JSONL export. `backend/tests/test_phase2f_hive.py` (4) covers `tournament`/`consensus`/`market` state graphs, bounded replanning and validation. Full backend suite `82 passed, 3 skipped`; `ruff check backend pyproject.toml` clean; frontend `npm run build` clean. Headless-Chrome smoke on `/evaluations`: 5/5 golden tasks, score 100%, avg latency 457 ms, estimated cost $0.001608; second evaluation appears in history; 0 console/network errors. `/hives/new` shows all six topology options; Agent detail/edit expose fallback, memory and quality gate fields. Screenshots: `evaluations-page.png`, `evaluations-result.png`, `evaluations-history.png`, `agent-reliability-detail.png`, `agent-reliability-edit.png`, `hive-topology-options.png`. |
| Phase 2G | 2026-12-24 | `backend/tests/test_deployment.py` (3) covers `/system/status` storage/queue reporting, deployment env → config overrides and Compose service/overlay/health-check declarations. Final automated gates: `86 passed, 3 skipped`; live `backend/tests/test_queue.py` `8 passed`; `ruff check backend pyproject.toml` clean; `nexus validate` valid; frontend `npm run build` clean. Multi-stage Dockerfile (`node:22-alpine` build → `python:3.13-slim` runtime) builds; base Compose and PostgreSQL+Redis overlay up with API/worker/postgres/redis healthy; queued runs `run_d273a8ac83` and `run_1d3bc81dd0` are `COMPLETED`; API/worker restart preserved both runs; `/system/status` reports PostgreSQL storage and Redis queue. Browser regression: `.tmp/phase2g-browser-report.json` (17 desktop + 17 mobile route checks, 0 problems), screenshots `phase2g-final-dashboard.png` and `phase2g-final-evaluations.png`; deployment diagram `docs/diagrams/nexus-deployment.svg` passed Archify validate/deliver/check/browser-check/visual-check. |
