# Crewvane — Domain Model

All identifiers are stable strings. Slugs are human-friendly and unique per
entity type. Definitions are versioned; Run snapshots are immutable.

## Agent

`id · slug · name · role · description · persona · system_prompt ·
model_profile · skills[] · tools[] · context_policy · execution_policy ·
tool_policy · output_schema · memory_policy · fallback_profiles[] ·
quality_gate · avatar · tags[] · version · enabled · harness · copilot_model ·
copilot_reasoning_effort · copilot_context_tier · timestamps`

- `persona`: `style` + `principles[]`, so an agent is more than a label.
- `skills` / `tools`: slugs resolved by the registries at runtime.
- `tool_policy`: `default_permission`, `require_approval_for[]`, optional
  `denied_permissions[]`. This is advisory input to server-side policy, never
  the policy itself.
- `avatar`: `{color, icon}` tokens interpreted by the UI’s consistent Lucide
  avatar system.
- `harness`: `native` (default, platform agent loop) or `deep_agents` (opt-in
  real Deep Agents runtime with the Crewvane tool bridge and the optional
  `.[deepagents]` dependency).
- `copilot_model`, `copilot_reasoning_effort`, `copilot_context_tier`: GitHub
  Copilot CLI choices when the process-level `runtime.agent_engine` is
  `copilot`. `copilot_model` is required unless a workflow agent node overrides
  it or `runtime.copilot.default_model` is set. Reasoning effort is one of
  `none|minimal|low|medium|high|xhigh|max`; context tier is `default|long_context`.
  `auto` cannot be paired with a reasoning effort. Under the `native` engine
  these fields are ignored; `harness` is ignored under `copilot`.
- `memory_policy`: `{enabled?, namespace, retention? (default 20, max 200),
  max_chars? (default 4000), recall_limit? (default 5, max 50)}`. A non-empty
  namespace is required for cross-run memory; `enabled: false` disables it.
  Remembered output is namespaced and clipped; recall never leaves the
  namespace and respects the recall character budget.
- `fallback_profiles`: ordered model-profile IDs tried after the primary
  profile fails with an `AppError` or timeout. Each attempt consumes model
  budget and emits `model.fallback`; quality-gate failures do not trigger a
  profile fallback.
- `quality_gate`: `{required_terms[], required_any[], must_not_contain[],
  min_words, min_chars, max_attempts}`. Missing conditions are fed back into
  the next model attempt; exhausting attempts fails the Run with
  `quality_gate_failed`.
- Merge order for effective config: platform defaults → template → agent →
  controlled run override (only context/tools allowances, never secrets).

## Skill

`id · slug · name · description · version · category · tags[] · instructions ·
files[{path, content, encoding?}] · license · compatibility · metadata{} ·
allowed_tools[] · execution{mode, entrypoint, handler, input_schema,
timeout_seconds} · references[] · scripts[] · compatible_agent_types[] ·
enabled · timestamps`

A skill is a portable **Agent Skills** package on disk:
`SKILL.md` (YAML frontmatter + instructions body), `skill.yaml` (machine
mirror with execution settings), and optional `scripts/`, `references/` and
`assets/` files. `files[{path, content, encoding?}]` is the editor-facing
bundle. `encoding` defaults to `utf-8`; `base64` marks binary assets such as
XLSX or images (decoded size is still capped at 256 KiB). Paths are relative,
must stay under those three roots and may not escape the skill directory.

- Discovery fields — `name`, `description`, `license`, `compatibility`,
  `metadata`, `allowed_tools` — are the cheap first layer. The playbook
  (`instructions`) is the second layer. Reference files and scripts are only
  reached when the author/runtime needs them. The model never receives the
  whole bundle up front: prompt-only skills contribute a capped playbook,
  while executable skills expose an `input_schema`.
- `execution.mode`: `instructions` (prompt-only, default) · `inline`
  (Python entrypoint under `scripts/`, allowlisted imports/builtins, JSON-only
  stdin/stdout, memory/CPU limits and 1–30 s timeout) · `handler` (a trusted
  server handler id from `GET /skills/handlers`). Inline execution is a
  bounded transformation sandbox, not arbitrary Python or a general shell;
  complex logic belongs in a developer-registered handler. See
  [Skills 2.0](SKILLS.md).
- Assigned, enabled executable skills (`inline` / `handler`) are presented to
  both native and Deep Agents harnesses as synthetic tools
  `skill__<slug>`. Calls honour the Run gate and are recorded as a `tool`
  Step with `input={skill, arguments}` and `output={result}`.
- `allowed_tools` is Agent Skills compatibility metadata; it does not widen
  the platform's existing agent/tool allowlist or approval policy, which
  remain enforced by `ToolRuntime`.

## Tool

`id · slug · name · description · version · category · implementation_type ·
handler · input_schema · output_schema · config · timeout_seconds ·
max_retries · permission · requires_approval · enabled · tags[] · timestamps`

- `implementation_type`: `builtin` · `http` · `python` · `mcp`. HTTP tools are
  declarative (`config.url/method/headers/body`, optional `${ENV_VAR}`
  credentials) and MCP tools are imported from a registered server; neither
  executes inside the API process as arbitrary user Python.
- `permission`: `read` · `write` · `external_side_effect`.
- The policy is enforced in `ToolRuntime`: allowlisted by the agent, enabled,
  JSON-Schema validated, permission-checked, path/domain guarded, then — if
  write / side-effecting — paused for an approval recorded in the Run.

## Workflow

`schema_version · id · slug · name · description · version · mode:"workflow" ·
status · nodes[] · edges[] · input_schema · default_input · tags[] · category`

Node: `id · type · name? · config{} · agent? · tool? · input_mapping{} ·
output_mapping{} · retry_policy · timeout_seconds · position{x,y}`.
Types: `start`, `end`, `agent`, `tool`, `condition`, `parallel`, `join`,
`human_approval`, `subflow`, `transform`, `delay`.

For an `agent` node under the Copilot engine, `config.copilot_model`,
`config.copilot_reasoning_effort` and `config.copilot_context_tier` override the
referenced Agent's settings for that node only. They are validated by workflow
validation and passed to the CLI at dispatch.

Edge: `id · source · target · condition? · label?`.

Condition config is data-only:
```json
{"expression":"audience","cases":[{"value":"executive","target":"exec_brief"}],"default_target":"team_brief"}
```
No arbitrary code. Validation checks unique ids, exactly one start, at least
one end, valid edges, unknown/unreachable nodes, cycles, agent/tool/subflow
references and enabled state.

## HIVE

`schema_version · id · slug · name · description · version · mode:"hive" ·
status · topology · coordinator · members[] · collaboration · budget · output ·
tags[] · category`

- Topology: `coordinator` · `parallel_specialist` · `review_debate` ·
  `tournament` · `consensus` · `market`.
- Member: `agent`, `responsibility`, optional `max_concurrent`.
- Collaboration: `max_rounds`, `max_parallel_tasks`, `max_tasks`,
  `require_task_acceptance_criteria`, `review_required`, `reviewer?`,
  `final_aggregator?`.
- Budget: `max_total_steps`, `max_runtime_seconds`, `max_model_calls`.
- Output: `format`, `required_sections[]`.

Runtime state (`HiveState`) tracks goal, constraints, task board, assignments,
messages, artifacts, reviews, unresolved issues, `round_index`, budget usage
and final result.

`tournament`, `consensus` and `market` are compiled as LangGraph state graphs
that reuse the same task board and emit `hive.replan` when a bounded round
advances. Tournament/market eliminate or re-bid non-finalists and select a
deterministic ranked winner; consensus can send a draft back to proposal for
at most `collaboration.max_rounds` before review/finalisation. No unbounded
self-looping is allowed.

## Run / Step / Event / Artifact

- **Run**: `id · tenant_id · app_id · title · orchestration_type(agent|workflow|hive) · target_id ·
  target_slug · target_name · target_version · status · progress · task ·
  input · definition_snapshot · result · error · current_step_id · steps[] ·
  approvals[] · artifacts[] · hive_state? · budget_usage · retried_from? ·
  latency_ms · cost_usd · source · timestamps`. `budget_usage` includes token
  counts, the last profile/provider and, when applicable, `fallbacks[]` and
  `estimated_cost_usd` derived from the profile's pricing metadata.
- **RunStatus**: `CREATED`, `VALIDATING`, `QUEUED`, `RUNNING`, `WAITING_INPUT`,
  `WAITING_APPROVAL`, `PAUSED`, `RETRYING`, `COMPLETED`, `FAILED`,
  `CANCELLED`.
- **Step**: `id · run_id · node_id · name · step_type · status · actor ·
  input · output · error · started_at · finished_at · duration_ms · retries ·
  model_profile · tool_id?`.
  StepStatus: `PENDING`, `RUNNING`, `WAITING`, `COMPLETED`, `FAILED`,
  `SKIPPED`, `CANCELLED`.
- **Approval**: `id · run_id · step_id · prompt · details · status(pending,
  approved, rejected) · created_at · decided_at · decision_note · decided_by`.
- **Artifact**: `id · run_id · step_id? · name · media_type · size_bytes ·
  storage_uri · created_at`; bytes live under `workspace/artifacts/<run>/`.
- **RunEvent**: `event_id · run_id · trace_id · span_id · parent_span_id ·
  sequence · event_type · timestamp · actor{type,id,name} · step{id,node_id,
  name} · status · summary · payload · visibility`.

Event namespaces: `run.*`, `step.*`, `agent.*`, `tool.call.*`,
`hive.task.*`, `hive.review.*`, `hive.round.*`, `approval.*`,
`conversation.*`, `artifact.*`, `system.*`, `budget.*`, `model.fallback`,
`hive.replan`.

## Memory

`MemoryEntry`: `id · namespace · text · run_id · agent_id? · agent_name? ·
task? · created_at`. `MemoryNamespace`: `namespace · count · retention ·
max_chars · updated_at?`.
Entries live in `workspace/memory/<namespace>.json`; each namespace is
isolated and only explicitly non-empty namespaces are written. `recall`
returns hits within a character budget, newest first, optionally filtered by
query. `MemoryRecallRequest`: `{namespace, limit?, max_chars?, query?}`.
Successful Agent outputs are remembered only when the Agent's
`memory_policy.namespace` is set and `enabled` is not false.

## Evaluation

`EvaluationTask`: `id · name · prompt · rubric{}`. The rubric is a JSON object
(for example `required_terms`, `required_any`, `must_not_contain`, `min_words`,
`min_chars`). `EvaluationTaskResult` records `task_id · name · run_id ·
status · passed · score · checks[] · missing[] · output_preview? ·
latency_ms · cost_usd · tokens{} · memory_recalls · error? · artifact_id?`.
`EvaluationRunRequest`: `{agent_id?, agent_slug?, task_ids?, pass_threshold?}`.
`EvaluationResult`: `id · agent_id · agent_slug · agent_name · status ·
created_at · completed_at · pass_threshold · score · passed · passed_count ·
task_count · avg_latency_ms · total_cost_usd · total_tokens ·
total_memory_recalls · baseline_score? · regression_score · delta ·
regressed · corpus_version · results[] · artifact_id?`.
Each task is executed as a normal Agent Run; the evaluation report is stored
as JSON under `workspace/evaluations/runs/` and can be exported as JSONL.

## Conversation / Message

`Conversation`: `id · title · conversation_type(consultant|agent|team|run) ·
target_type · target_id · target_name · metadata · created_at · updated_at ·
last_message_preview · message_count`.

`Message`: `id · conversation_id · role(user|assistant|system) · author_name ·
content · content_type(text|markdown|card|blueprint|run_ref) · metadata ·
run_id? · created_at`.

## Team Blueprint

Produced by the Consultant: `title · summary · prompt · domain · mode ·
topology · success_criteria[] · agents[{name, role, responsibility,
agent_slug, skills[], tools[], avatar}] · skills[] · tools[] · workflow_draft? ·
assumptions[] · open_questions[] · risks[] · approval_points[] · test_task`.
Blueprint is editable in the UI before `apply`, which creates a normal HIVE or
Workflow definition (same file format as manual creation).

## Schedule

`id · name · description · target_type(workflow|hive|agent) · target_id ·
target_version? · trigger_type(date|interval|cron) · trigger_config{} ·
timezone · input_template{} · enabled · misfire_policy · concurrency_policy ·
failure_policy · next_run_at? · last_run_at? · last_run_id? · last_status?`.

## Security / workspace

`Principal` is the authenticated caller for one request or operation:
`user_id · name · role(admin|operator|viewer) · workspace_id · scopes[] ·
token_id? · via(token|local|webhook)`. `Workspace` owns `id · name · slug ·
description · owner_id · timestamps`. A Workspace is a tenant and can own
multiple `App`s: `id · app_id · tenant_id · name · slug · description · icon ·
enabled · timestamps` (`App.app_id` defaults to its `id`). `Membership` joins
a user and workspace with a role. `User` has `id · name · email · role ·
disabled · timestamps`.

`ScopedRecord` is the base for definitions and Run/Schedule models and adds
`tenant_id` + `app_id` (default `general`, the shared read-only template
catalog). A request selects an App with `X-Tenant-Id` + `X-App-Id` (or the
WebSocket query fields); its `Scope` lives in a `ContextVar`. App-private
definitions shadow General definitions by slug; mutating a General record from
an App is forbidden. Slugs are unique within a scope; ids remain global.

`TokenRecord` persists only `token_hash` (SHA-256), `token_prefix`,
`user_id`, `workspace_id`, `scopes[]`, `expires_at`, `revoked_at` and
timestamps; `TokenCreated` returns the raw `token` once beside its
`TokenPublic` view. `AuditEntry` stores `id · timestamp · actor_id ·
actor_name · actor_type · workspace_id · action · resource_type ·
resource_id · outcome · detail{}` with credential-shaped detail redacted.

Run and RunSummary carry `workspace_id` (legacy owner), `created_by`,
`tenant_id` and `app_id`. Project data (definitions, conversations, schedules,
runs, artifacts and integration state) is filtered to the caller's tenant and
the selected App; cross-workspace or cross-App access returns not-found. The
local unauthenticated principal is the seeded admin in `ws_default`.

## Webhooks

`WebhookTrigger`: `id · name · description · target_type(agent|workflow|hive) ·
target_id · secret_source(generated|env) · enabled · created_by ·
workspace_id · timestamps`. Inbound delivery additionally verifies
`X-Nexus-Timestamp` and `X-Nexus-Signature: sha256=HMAC_SHA256(secret,
"<timestamp>." + raw_body)`.

`WebhookSubscription`: `id · url · events[run.completed|run.failed|
run.cancelled] · description · secret_source · enabled · created_by ·
workspace_id · timestamps`. `WebhookDelivery`: `id · subscription_id ·
workspace_id · event · status(pending|success|failed) · response_status? ·
error · attempts · created_at · delivered_at?`.

Secret values are never fields on these public models. They live in the
separate mode-`0600` secret store; creation returns a generated secret only
once. Outbound URLs must pass the exact-domain allowlist and private-host
policy.

## MCP server registry

`McpServer`: `id · name · description · transport(stdio|streamable_http) ·
command · args[] · env_refs{} · url · auth_token_env? · enabled · created_by ·
workspace_id · timestamps`. `env_refs` maps child environment variables to
names in the process/config environment; values are resolved at connection
time and never stored. Discovery/import normalize an MCP tool into a normal
Tool definition (`implementation_type:"mcp"`, `handler` = remote name,
conservative permission/approval defaults) so approval, allowlists, cost and
event accounting stay in the shared ToolRuntime.
