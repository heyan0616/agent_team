# Crewvane — Configuration

## Source precedence

1. `configs/<section>.yaml` (shipped defaults are safe)
2. `.env` / environment variables (secrets, deployment endpoints, startup
   overrides)
3. `workspace/preferences.json` (safe online overrides from Settings)
4. Startup arguments for the current process only

`GET /api/v1/system/config` returns the merged, redacted result plus a
`sources` map so the Settings page can show where every value came from.
Values containing API keys, tokens, passwords or authorisation headers are
replaced by `"***"`/`"configured"`.

## Files

| File | Key settings |
|---|---|
| `configs/app.yaml` | name, host, port, timezone, API prefix, CORS, demo seeding |
| `configs/models.yaml` | providers + model profiles + capability flags |
| `configs/storage.yaml` | per-responsibility adapters, optional PostgreSQL switch |
| `configs/runtime.yaml` | concurrency, timeouts, retries, budgets, demo pacing, durable queue |
| `configs/scheduler.yaml` | enabled, timezone, default policies, grace |
| `configs/safety.yaml` | workspace allowlist, HTTP domains, approval permissions, file caps |
| `configs/security.yaml` | opt-in auth, token expiry default, webhook timestamp tolerance/private-host policy |
| `configs/ui.yaml` | default theme, motion preference, brand |

`${VAR}` and `${VAR:-default}` placeholders in YAML are expanded from the
environment. Missing secrets do not crash startup: the model profile remains
configured but unavailable, and the UI surfaces that state.

## LangGraph runtime and checkpoints

- `runtime.workflow_runtime: langgraph` (default) executes Workflow runs with
  the compiled LangGraph `StateGraph`. Set `legacy` to use the hand-written
  DAG loop; legacy runs fail closed on restart.
- `storage.checkpoints.backend: sqlite` and
  `storage.checkpoints.path: ./checkpoints/langgraph.sqlite` (relative to the
  workspace) store one checkpoint stream per Run ID. `memory` is useful for
  ephemeral tests but recovery is unavailable. Interrupted Workflow runs resume
  from the last checkpoint; an in-flight node uses at-least-once execution.
- `runtime.max_parallel_nodes` caps simultaneously dispatched graph nodes.
- `runtime.evaluation_timeout_seconds` (default 120) is the per-task Run
  timeout used by `/evaluations`; raise it for slower real-model providers.
- Deep Agents is selected per Agent definition with
  `harness: deep_agents` (default `native`). It needs the optional extra:
  `uv pip install --python .venv/bin/python -e ".[deepagents]"`.
  Without it, the run fails with `deep_agents_unavailable` and does not fail over
  silently. Studio Demo Engine works offline; `openai_compatible` profiles use
  `ChatOpenAI` with the same environment-based credentials as native agents.

## Agent engine selection (process-wide)

- `runtime.agent_engine` is `native` (default) or `copilot`. Override it for one
  process with `nexus serve --agent-engine copilot` (also `nexus worker --agent-engine
  copilot`, `nexus validate --agent-engine copilot`) or `AVT_AGENT_ENGINE=copilot`.
  `.env`/`${ENV}` substitution applies as with other config values. The choice is
  read at startup and is not hot-swapped; every Agent, workflow `agent` node and
  HIVE member in that process uses the same engine.
- `runtime.copilot.executable` defaults to `copilot` (resolved through `PATH`); a
  path may point at a specific installation. The CLI must be installed and logged
  in (`copilot login`); Crewvane never reads or stores the GitHub credential.
- `runtime.copilot.default_model` defaults to `""`, so Copilot runs must set a
  model on the Agent (`copilot_model`) or workflow agent node
  (`config.copilot_model`). Optional defaults are
  `default_reasoning_effort` and `default_context_tier`; an Agent value overrides
  a default and a node value overrides the Agent. `model_options` feeds the UI
  suggestion list; actual availability is the signed-in account's Copilot plan.
- Allowed reasoning efforts: `none|minimal|low|medium|high|xhigh|max`. Context
  tiers: `default|long_context`. `auto` lets Copilot choose and is sent without
  `--reasoning-effort`.
- The CLI is invoked non-interactively with `--output-format json --no-color
  --no-auto-update`. `allow_all_tools`, `allow_all_paths`, `allow_all_urls` and
  `no_ask_user` default to `true` for autonomous runs; set them to `false` or use
  `extra_args` for stricter CLI policy. `use_custom_instructions: false` keeps the
  Crewvane-built system prompt instead of loading CLI custom instructions.

## PostgreSQL and durable queue (Phase 2E)

Both are optional and disabled by default.

- `storage.definitions.backend: filesystem|postgres` and
  `storage.runtime_events.backend: filesystem|postgres` select the adapter per
  responsibility. `postgres.enabled: true` switches both to PostgreSQL.
  `postgres.connection_env` names the environment variable holding the DSN
  (default `DATABASE_URL`); `postgres.schema_path` is retained for the initial
  SQL file. On startup `ensure_schema()` applies all `migrations/postgres/*.sql`
  in filename order (including `002_phase2e_queue.sql`); the 001 file is kept
  immutable. Install the optional driver with
  `uv pip install --python .venv/bin/python -e ".[postgres]"`.
- Before enabling PostgreSQL, import the local definitions with
  `.venv/bin/nexus migrate-postgres --dsn "$DATABASE_URL"` (without
  `--dry-run`). It always reads local workspace YAML/JSON, calls
  `ensure_schema()` and upserts definitions/templates/schedules. `--dry-run`
  never opens a database. Runs, conversations, artifacts and checkpoints are
  not imported and remain filesystem-backed.
- `runtime.queue.enabled: false` (default) keeps direct in-process execution.
  When `true`, `runtime.queue.backend` is `sqlite` (default; `path` is relative
  to the workspace), `postgres` (reuses `DATABASE_URL` and `queue_jobs`), or
  `redis` (needs `.[redis]`, `redis_url` and `redis_prefix`). Claim/lease,
  retry, heartbeat, concurrency, poll and drain fields are listed with defaults
  in [SCALE_OUT.md](./SCALE_OUT.md). An embedded `QueueWorker` starts with the
  API when `embedded_worker: true`; set it to `false` and run
  `.venv/bin/nexus worker --workspace ./workspace` for dedicated workers.
  `queue.max_attempts` counts claims, including a claim whose lease later
  expires. `queue.max_concurrent_jobs` is enforced across workers inside the
  claim operation (PostgreSQL advisory lock, Redis Lua script; SQLite is
  single-host). SQLite is not suitable for coordination across hosts; Redis
  requires a reachable `redis_url`.
- With PostgreSQL enabled and `queue.backend: postgres`, both the API and the
  worker must have `DATABASE_URL` set. `nexus worker` does not serve HTTP and
  does not start the schedule scheduler. Do not enable `embedded_worker` and
  also run dedicated workers if you want only one executor class; multiple
  workers may run together because claims are atomic. The scheduler remains
  in-process and has no leader election.

## Real models (optional)

1. Put `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL` in `.env`.
2. In `configs/models.yaml` set `models.<profile>.provider: openai` and
   `models.<profile>.model: "${LLM_MODEL}"`.
3. Restart. The provider adapter calls
   `<base_url>/chat/completions` with OpenAI-compatible chat + tool messages.
   API keys are read from the named environment variable at call time and
   never returned by the API or written into definitions.

Without a key the default `studio` provider — **Studio Demo Engine** — produces
deterministic, role-aware deliverables and tool traces. The UI always labels
these runs as demo/output from that engine.

### Pricing, fallback and quality gates (Phase 2F)

- Each real model profile may define
  `pricing.input_per_1k_usd` and `pricing.output_per_1k_usd`. These are used by
  `AgentExecutor` to write `budget_usage.estimated_cost_usd` / `cost_usd` on a
  Run and in evaluation reports. They are an operating estimate, not a
  supplier bill; missing pricing leaves cost at 0.
- `fallback_profiles` is an ordered list on an Agent definition. A primary
  model `AppError` or timeout is followed by the next profile; each fallback
  call counts toward `runtime.max_model_calls_per_run`, and the transition is
  emitted as `model.fallback`. Quality-gate failures retry with feedback on
  the same profile and never trigger fallback.
- `memory_policy`, `quality_gate` and `fallback_profiles` live in Agent YAML /
  the Agent editor; their fields and limits are in
  [DOMAIN_MODEL.md](./DOMAIN_MODEL.md). Memory writes are best-effort and local
  to the workspace (`workspace/memory/`). Evaluation goldens and reports live
  under `workspace/evaluations/`; no extra environment variable is required
  for the offline deterministic benchmark.

## Identity, webhooks and MCP

- `security.auth_enabled` defaults to `false` so a local first run needs no
  login. Set it to `true` in `configs/security.yaml` and restart; then every
  `/api/v1` route except `/health` and signed inbound webhooks needs
  `Authorization: Bearer <token>`. Bootstrap the first token with
  `.venv/bin/nexus create-token --name ops --scopes read,write,run`.
  `token_default_expiry_days` (default 30) backs `POST /security/tokens` when
  no explicit expiry is supplied.
- `security.webhook_tolerance_seconds` (default 300) bounds the timestamp on
  inbound/outbound `X-Nexus-Timestamp` signatures. `security.allow_private_webhook_hosts`
  defaults to `false`: loopback/private outbound callback URLs are rejected
  unless an operator explicitly opts in for development. Outbound webhooks
  also require the exact host in `safety.allowed_http_domains`.
- HTTP Tools live in `workspace/tools/` and use `safety.allowed_http_domains`
  (exact host, no credentials in URL, no redirects) plus
  `safety.http_timeout_seconds`/`max_http_response_bytes`. Credentials use
  `${ENV_VAR}` placeholders in `config.headers`/`body`, or MCP `env_refs` /
  `auth_token_env`; values resolve at execution time and are not persisted in
  definitions. Write / external-side-effect tools stay behind the normal
  approval gate (`require_approval_permissions`).
- MCP is an optional extra: `uv pip install --python .venv/bin/python -e ".[integrations]"`
  (installs the `mcp` client). A missing package or unreachable server is an
  actionable error; Crewvane's own read-only MCP server is `nexus mcp-server`
  (stdio by default, loopback-only Streamable HTTP with `--transport
  streamable-http`).
- GitHub/Jira-style connectors are plain HTTP Tool recipes, not vendor-specific
  backend code. See [CONNECTORS.md](CONNECTORS.md).

## Environment variables

`AVT_CONFIG_DIR`, `AVT_WORKSPACE_DIR`, `AVT_HOST`, `AVT_PORT`,
`AVT_LOG_LEVEL`, `AVT_SEED_DEMO`, `AVT_SEED_DEMO_RUNS`,
`AVT_SCHEDULER_ENABLED`, `AVT_DEMO_PACING_MS`, `DATABASE_URL`.

## Safe online updates

`PUT /api/v1/system/config` accepts only these fields (other keys are
rejected, never silently accepted):

```json
{"runtime":{"max_concurrent_runs":3,"max_inline_payload_chars":8000,"demo_pacing_ms":120},
 "ui":{"theme":"dark","reduce_motion":false}}
```

`max_concurrent_runs` is 1–32, `max_inline_payload_chars` is 500–200000,
`demo_pacing_ms` is 0–5000, and `theme` is `dark`, `light` or `system`. A new
concurrency limit wakes capacity waiters immediately. Updates are validated and
written to `workspace/preferences.json`; they survive a restart. Changing
model credentials or storage backends requires editing files and restarting.

## Startup validation

On boot, YAML parsing failures, unsupported provider types, provider profiles
that reference an unknown provider, a missing `openai_compatible.base_url`,
non-object config sections, a non-positive concurrency limit and an
allowlist target that is not a directory are fatal and reported with a
readable error. Workspace allowlist directories are created if missing.
Missing optional model credentials do not crash startup: the profile is
reported as unavailable while the labelled Studio Demo Engine remains
available.
