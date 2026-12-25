// Shared API types for the Crewvane Phase 1 frontend.
// Shapes mirror backend/app/domain/models.py + the documented HTTP contract.
// Server-owned entities carry optional fields so the UI degrades gracefully
// while the backend is still evolving.

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
export type JsonObject = Record<string, unknown>;

export interface Collection<T> {
  items: T[];
  total: number;
}

export interface ApiErrorEnvelope {
  error?: { code?: string; message?: string; details?: unknown };
}

/* ------------------------------------------------------------------ agents */

export interface Persona {
  style?: string;
  principles?: string[];
}

export interface ContextPolicy {
  include_goal?: boolean;
  include_shared_artifacts?: boolean;
  include_user_constraints?: boolean;
  max_input_chars?: number;
}

export interface ExecutionPolicy {
  max_steps?: number;
  max_tool_calls?: number;
  timeout_seconds?: number;
}

export interface ToolPolicy {
  default_permission?: string;
  require_approval_for?: string[];
  denied_permissions?: string[];
}

export interface MemoryPolicy {
  context_window?: string;
  include_run_summary?: boolean;
  max_chars?: number;
  /** Namespace used for cross-run recall. Omit for a stateless agent. */
  namespace?: string;
  /** How many past outputs remain stored for this namespace (1–200). */
  retention?: number;
  /** How many memories are recalled into a later run. */
  recall_limit?: number;
  enabled?: boolean;
  [key: string]: unknown;
}

export interface QualityGate {
  enabled?: boolean;
  max_attempts?: number;
  min_chars?: number;
  min_words?: number;
  required_terms?: string[];
  required_keywords?: string[];
  required_any?: string[];
  must_not_contain?: string[];
  [key: string]: unknown;
}

export interface AvatarSpec {
  color?: string;
  icon?: string;
}

export interface AgentInput {
  slug?: string;
  name: string;
  role?: string;
  description?: string;
  category?: string;
  harness?: 'native' | 'deep_agents';
  /** GitHub Copilot CLI options. Used when the platform engine is `copilot`. */
  copilot_model?: string;
  copilot_reasoning_effort?: string;
  copilot_context_tier?: string;
  persona?: Persona;
  system_prompt?: string;
  model_profile?: string;
  skills?: string[];
  tools?: string[];
  context_policy?: ContextPolicy;
  execution_policy?: ExecutionPolicy;
  tool_policy?: ToolPolicy;
  output_schema?: JsonObject | null;
  memory_policy?: MemoryPolicy;
  fallback_profiles?: string[];
  quality_gate?: QualityGate;
  avatar?: AvatarSpec;
  tags?: string[];
  enabled?: boolean;
}

export interface Agent extends AgentInput {
  id: string;
  version?: number;
  created_at?: string;
  updated_at?: string;
}

/* ------------------------------------------------------------------- skills */

export type SkillExecutionMode = 'instructions' | 'inline' | 'handler';

export interface SkillFile {
  path: string;
  content: string;
  encoding?: 'utf-8' | 'base64';
}

export interface SkillExecution {
  mode: SkillExecutionMode;
  entrypoint?: string;
  handler?: string;
  input_schema?: JsonObject;
  timeout_seconds?: number;
}

export interface SkillInput {
  slug?: string;
  name: string;
  description?: string;
  category?: string;
  version?: string;
  tags?: string[];
  instructions?: string;
  /** Reference documents: the backend models these as structured dicts. */
  references?: Array<Record<string, unknown>>;
  scripts?: string[];
  compatible_agent_types?: string[];
  /** Agent Skills package files, relative to the skill folder. */
  files?: SkillFile[];
  license?: string;
  compatibility?: string;
  metadata?: Record<string, string>;
  allowed_tools?: string[];
  execution?: SkillExecution;
  enabled?: boolean;
}

export interface Skill extends SkillInput {
  id: string;
  created_at?: string;
  updated_at?: string;
}

export interface SkillHandler {
  id: string;
  label: string;
  description?: string;
  input_schema?: JsonObject;
  example?: JsonObject;
}

export interface SkillRunResult {
  ok: boolean;
  mode?: SkillExecutionMode | string;
  duration_ms?: number;
  result?: unknown;
  logs?: string;
  error?: string;
  code?: string;
}

/* -------------------------------------------------------------------- tools */

export interface ToolInput {
  slug?: string;
  name: string;
  description?: string;
  category?: string;
  version?: string;
  implementation_type?: string;
  handler?: string;
  input_schema?: JsonObject | null;
  output_schema?: JsonObject | null;
  config?: JsonObject;
  timeout_seconds?: number;
  max_retries?: number;
  permission?: string;
  requires_approval?: boolean;
  enabled?: boolean;
  tags?: string[];
}

export interface Tool extends ToolInput {
  id: string;
  created_at?: string;
  updated_at?: string;
}

export interface ToolTestResponse {
  ok?: boolean;
  result?: unknown;
  status?: string;
  message?: string;
  permission?: string;
  tool?: { id?: string; name?: string; slug?: string };
}

/** A trusted handler shipped with the backend tool runtime. */
export interface ToolHandler {
  name: string;
  label: string;
  group: string;
  description: string;
  arguments: string[];
}

/** A discovered remote tool from an MCP server. */
export interface McpDiscoveredTool {
  name: string;
  title?: string;
  description?: string;
  input_schema?: JsonObject | null;
  output_schema?: JsonObject | null;
}

export interface McpDiscoveryResponse {
  server_id: string;
  server_name: string;
  tools: McpDiscoveredTool[];
  count: number;
}

/** The public shape of a registered MCP server. */
export interface McpServer {
  id: string;
  name: string;
  description?: string;
  transport?: string;
  command?: string;
  args?: string[];
  env_refs?: Record<string, string>;
  url?: string;
  auth_token_env?: string | null;
  enabled?: boolean;
  created_at?: string;
  updated_at?: string;
}

/* ---------------------------------------------------------------- workflows */

export interface Position {
  x: number;
  y: number;
}

export interface RetryPolicy {
  max_retries?: number;
  backoff_seconds?: number;
}

export interface WorkflowNode {
  id: string;
  type: string;
  name?: string;
  config?: JsonObject;
  agent?: string | null;
  tool?: string | null;
  input_mapping?: JsonObject;
  output_mapping?: JsonObject;
  retry_policy?: RetryPolicy;
  timeout_seconds?: number | null;
  position?: Position | null;
  [key: string]: unknown;
}

export interface WorkflowEdge {
  id: string;
  source: string;
  target: string;
  condition?: string | null;
  label?: string | null;
  [key: string]: unknown;
}

export interface WorkflowInput {
  slug?: string;
  name: string;
  description?: string;
  category?: string;
  mode?: string;
  status?: string;
  tags?: string[];
  nodes?: WorkflowNode[];
  edges?: WorkflowEdge[];
  input_schema?: JsonObject;
  default_input?: JsonObject;
  viewport?: JsonObject;
}

export interface Workflow extends WorkflowInput {
  id: string;
  version?: number;
  created_at?: string;
  updated_at?: string;
}

/* -------------------------------------------------------------------- hives */

export interface HiveMember {
  agent: string;
  responsibility?: string;
}

export interface HiveCollaboration {
  max_rounds?: number;
  max_parallel_tasks?: number;
  max_tasks?: number;
  max_parallel_members?: number;
  require_task_acceptance_criteria?: boolean;
  review_required?: boolean;
  reviewer?: string | null;
  final_aggregator?: string | null;
}

export interface HiveBudget {
  max_total_steps?: number;
  max_runtime_seconds?: number;
  max_model_calls?: number;
}

export interface HiveOutput {
  format?: string;
  required_sections?: string[];
}

export interface HiveInput {
  slug?: string;
  name: string;
  description?: string;
  category?: string;
  mode?: string;
  status?: string;
  topology?: string;
  coordinator?: string | null;
  members?: HiveMember[];
  collaboration?: HiveCollaboration;
  budget?: HiveBudget;
  output?: HiveOutput;
  default_input?: JsonObject;
  tags?: string[];
}

export interface Hive extends HiveInput {
  id: string;
  version?: number;
  created_at?: string;
  updated_at?: string;
}

/* -------------------------------------------------------------------- runs */

export interface StepActor {
  type?: string;
  id?: string | null;
  name?: string | null;
}

export interface RunStep {
  id: string;
  run_id?: string;
  node_id?: string | null;
  name?: string;
  step_type?: string;
  status?: string;
  actor?: StepActor | null;
  input?: unknown;
  output?: unknown;
  error?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_ms?: number | null;
  retries?: { count?: number; max_retries?: number; reason?: string | null } | null;
  model_profile?: string | null;
  tool_id?: string | null;
  parent_step_id?: string | null;
  round_index?: number | null;
  task_id?: string | null;
  [key: string]: unknown;
}

export interface RunApproval {
  id: string;
  run_id?: string;
  step_id?: string | null;
  prompt?: string;
  details?: unknown;
  status?: string;
  created_at?: string;
  decided_at?: string | null;
  decision_note?: string | null;
  decided_by?: string | null;
  [key: string]: unknown;
}

export interface Artifact {
  id: string;
  run_id?: string;
  step_id?: string | null;
  name?: string;
  media_type?: string;
  size_bytes?: number | null;
  storage_uri?: string | null;
  created_at?: string;
  description?: string | null;
  [key: string]: unknown;
}

export interface WaitingFor {
  type?: string;
  approval_id?: string;
  step_id?: string;
  prompt?: string;
  schema?: JsonObject | Record<string, unknown> | null;
  [key: string]: unknown;
}

export interface HiveTask {
  id: string;
  title?: string;
  description?: string;
  responsibility?: string;
  assignee?: string;
  assignee_name?: string;
  assignee_role?: string;
  status?: string;
  round?: number;
  acceptance_criteria?: string[];
  result?: string | null;
  artifact_ids?: string[];
  created_at?: string;
  updated_at?: string;
  block_reason?: string | null;
  review_verdict?: string | null;
  [key: string]: unknown;
}

export interface HiveAssignment {
  task_id?: string;
  agent?: string;
  assignee_name?: string;
  round?: number;
  status?: string;
  title?: string;
  [key: string]: unknown;
}

export interface HiveMessage {
  id: string;
  sender?: string;
  sender_name?: string;
  sender_type?: string;
  recipient?: string;
  recipient_name?: string;
  type?: string;
  content?: string;
  summary?: string;
  task_id?: string | null;
  round_index?: number;
  artifact_id?: string | null;
  created_at?: string;
  [key: string]: unknown;
}

export interface HiveReview {
  id: string;
  round?: number;
  reviewer?: string;
  reviewer_name?: string;
  verdict?: string;
  raw_verdict?: string;
  summary?: string;
  issues?: unknown[];
  review_text?: string;
  artifact_id?: string | null;
  created_at?: string;
  [key: string]: unknown;
}

export interface HiveState {
  goal?: string;
  constraints?: string[];
  topology?: string;
  coordinator?: string;
  coordinator_name?: string;
  members?: Array<{ agent?: string; name?: string; role?: string; responsibility?: string }>;
  phase?: string;
  round_index?: number;
  rounds_completed?: number;
  max_rounds?: number;
  review_required?: boolean;
  reviewer?: string;
  reviewer_name?: string;
  aggregator?: string;
  aggregator_name?: string;
  tasks?: HiveTask[];
  assignments?: HiveAssignment[];
  messages?: HiveMessage[];
  artifacts?: Artifact[];
  reviews?: HiveReview[];
  unresolved_issues?: unknown[];
  limitations?: string[];
  required_sections?: string[];
  output_format?: string;
  coordinator_analysis?: string;
  final_result?: string | null;
  budget?: HiveBudget;
  budget_usage?: Record<string, number | null | undefined>;
  completed_at?: string | null;
  [key: string]: unknown;
}

export interface Run {
  id: string;
  title?: string;
  orchestration_type?: string;
  target_id?: string | null;
  target_slug?: string | null;
  target_name?: string | null;
  target_version?: number | null;
  status?: string;
  progress?: number | null;
  task?: string;
  input?: unknown;
  definition_snapshot?: unknown;
  result?: unknown;
  error?: string | null;
  current_step_id?: string | null;
  current_step_name?: string | null;
  steps?: RunStep[];
  approvals?: RunApproval[];
  artifacts?: Artifact[];
  hive_state?: HiveState | null;
  budget_usage?: Record<string, unknown>;
  retried_from?: string | null;
  source?: string | null;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  updated_at?: string;
  waiting_for?: WaitingFor | null;
  model_provider?: string | Record<string, unknown> | null;
  latency_ms?: number;
  cost_usd?: number;
  last_sequence?: number;
  is_terminal?: boolean;
  elapsed_seconds?: number | null;
  [key: string]: unknown;
}

export interface RunSummary {
  id: string;
  title?: string;
  orchestration_type?: string;
  target_id?: string | null;
  target_slug?: string | null;
  target_name?: string | null;
  status?: string;
  progress?: number | null;
  task?: string;
  current_step_name?: string | null;
  artifact_count?: number;
  step_count?: number;
  retried_from?: string | null;
  error?: string | null;
  source?: string | null;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  updated_at?: string;
  topology?: string | null;
  is_terminal?: boolean;
  elapsed_seconds?: number | null;
  latency_ms?: number;
  cost_usd?: number;
  [key: string]: unknown;
}

export interface RunEvent {
  event_id?: string;
  run_id?: string;
  trace_id?: string | null;
  span_id?: string | null;
  parent_span_id?: string | null;
  sequence: number;
  event_type?: string;
  timestamp?: string;
  actor?: StepActor | null;
  step?: { id?: string; node_id?: string; name?: string } | null;
  status?: string | null;
  summary?: string | null;
  payload?: unknown;
  visibility?: string;
  [key: string]: unknown;
}

export interface EventsPage extends Collection<RunEvent> {
  last_sequence?: number;
}

export interface RunInputPayload {
  orchestration_type?: string;
  target_id?: string;
  target_slug?: string;
  task?: string;
  title?: string;
  input?: JsonObject;
  source?: string;
}

/* ----------------------------------------------------------- conversations */

export interface Conversation {
  id: string;
  title?: string;
  conversation_type?: string;
  target_type?: string | null;
  target_id?: string | null;
  target_name?: string | null;
  metadata?: JsonObject;
  created_at?: string;
  updated_at?: string;
  last_message_preview?: string | null;
  message_count?: number;
  [key: string]: unknown;
}

export interface ConversationInput {
  title: string;
  conversation_type: string;
  target_type?: string | null;
  target_id?: string | null;
  metadata?: JsonObject;
}

export interface Message {
  id: string;
  conversation_id?: string;
  role?: string;
  author_name?: string | null;
  content?: string;
  content_type?: string;
  metadata?: Record<string, unknown>;
  run_id?: string | null;
  created_at?: string;
  [key: string]: unknown;
}

export interface MessageResponse {
  user_message?: Message;
  assistant_message?: Message;
  blueprint?: TeamBlueprint | null;
  run?: Run | RunSummary | null;
  [key: string]: unknown;
}

/* -------------------------------------------------------------- consultant */

export interface BlueprintAgent {
  name?: string;
  role?: string;
  responsibility?: string;
  agent_slug?: string;
  skills?: string[];
  tools?: string[];
  avatar?: AvatarSpec;
  [key: string]: unknown;
}

export interface TeamBlueprint {
  id?: string;
  title?: string;
  summary?: string;
  prompt?: string;
  domain?: string;
  mode?: string;
  topology?: string;
  success_criteria?: string[];
  agents?: BlueprintAgent[];
  skills?: string[];
  tools?: string[];
  workflow_draft?: unknown;
  assumptions?: string[];
  open_questions?: string[];
  risks?: string[];
  approval_points?: string[];
  test_task?: string;
  [key: string]: unknown;
}

export interface BlueprintApplyResult {
  kind: string;
  id: string;
  slug?: string;
  name?: string;
}

/* --------------------------------------------------------------- templates */

export interface TemplatePack {
  id: string;
  name: string;
  description?: string;
  category?: string;
  template_type?: string;
  tags?: string[];
  icon?: string;
  accent?: string;
  definition?: Record<string, unknown>;
  steps_preview?: string[];
  [key: string]: unknown;
}

/* --------------------------------------------------------------- schedules */

export interface ScheduleInput {
  name: string;
  description?: string;
  target_type?: string;
  target_id?: string;
  trigger_type?: string;
  trigger_config?: Record<string, unknown>;
  timezone?: string;
  input_template?: JsonObject;
  enabled?: boolean;
  misfire_policy?: string;
  concurrency_policy?: string;
  failure_policy?: string;
}

export interface Schedule extends ScheduleInput {
  id: string;
  slug?: string;
  created_at?: string;
  updated_at?: string;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_run_id?: string | null;
  last_status?: string | null;
  [key: string]: unknown;
}

/* ------------------------------------------------------------------ system */

export interface SystemProvider {
  id: string;
  label?: string;
  type?: string;
  available?: boolean;
  reason?: string | null;
  is_demo?: boolean;
  configured?: boolean;
  model?: string | null;
  base_url?: string | null;
  [key: string]: unknown;
}

export interface SystemProfile {
  id: string;
  label?: string;
  provider?: string;
  provider_label?: string;
  model?: string | null;
  is_demo?: boolean;
  available?: boolean;
  use_case?: string | null;
  [key: string]: unknown;
}

export interface SystemStatus {
  status?: string;
  app?: { name?: string; version?: string; checkpoint?: string } & Record<string, unknown>;
  runtime?: {
    active_runs?: number;
    max_concurrent_runs?: number;
    demo?: boolean;
    demo_pacing_ms?: number;
  } & Record<string, unknown>;
  storage?: {
    type?: string;
    definitions_backend?: string;
    runtime_events_backend?: string;
    workspace?: string;
    artifact_count?: number;
    writeable?: boolean;
  } & Record<string, unknown>;
  scheduler?: { running?: boolean; job_count?: number; note?: string } & Record<string, unknown>;
  agent_engine?: AgentEngineStatus;
  providers?: SystemProvider[];
  profiles?: SystemProfile[];
  counts?: Record<string, number>;
  limits?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface AgentEngineStatus {
  id: string;
  label: string;
  short_label?: string;
  kind?: string;
  available?: boolean;
  version?: string | null;
  executable?: string | null;
  description?: string;
  model_options?: string[];
  reasoning_efforts?: string[];
  context_tiers?: string[];
  requires_model?: boolean;
  default_model?: string;
  default_reasoning_effort?: string;
  default_context_tier?: string;
}

export interface SystemConfig {
  app?: Record<string, unknown>;
  runtime?: Record<string, unknown>;
  models?: Record<string, unknown>;
  safety?: Record<string, unknown>;
  storage?: Record<string, unknown>;
  scheduler?: Record<string, unknown>;
  ui?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface SystemConfigResponse {
  config: SystemConfig;
  sources?: Record<string, unknown>;
  editable?: { runtime?: string[]; ui?: string[]; [key: string]: string[] | undefined };
  config_dir?: string;
  workspace_dir?: string;
  [key: string]: unknown;
}

export interface SystemConfigUpdate {
  runtime?: Record<string, unknown>;
  ui?: Record<string, unknown>;
  app?: Record<string, unknown>;
}

/* ------------------------------------------------------------------ shared */

export interface ValidationIssue {
  severity?: string;
  message?: string;
  node_id?: string | null;
  target?: string | null;
  path?: string | null;
  [key: string]: unknown;
}

export interface ValidationResult {
  valid?: boolean;
  errors?: Array<string | ValidationIssue>;
  warnings?: Array<string | ValidationIssue>;
  [key: string]: unknown;
}

export interface RunControlAction {
  action: string;
  note?: string;
}

/* --------------------------------------------------------------- memory */

export interface MemoryEntry {
  id: string;
  namespace: string;
  run_id: string;
  agent_id?: string;
  agent_name?: string;
  task?: string;
  text?: string;
  created_at?: string;
}

export interface MemoryNamespace {
  namespace: string;
  count: number;
  retention: number;
  max_chars: number;
  updated_at?: string | null;
}

export interface MemoryStats {
  namespaces: number;
  entries: number;
  names: string[];
}

/* ------------------------------------------------------------ evaluations */

export interface EvaluationTask {
  id: string;
  name: string;
  prompt: string;
  rubric: Record<string, unknown>;
}

export interface EvaluationCorpus {
  version: string;
  task_count: number;
  tasks: EvaluationTask[];
}

export interface EvaluationCheck {
  criterion?: string;
  name?: string;
  passed?: boolean;
  detail?: string;
  [key: string]: unknown;
}

export interface EvaluationTaskResult {
  task_id: string;
  name?: string;
  run_id?: string;
  status?: string;
  score?: number;
  passed?: boolean;
  checks?: EvaluationCheck[];
  missing?: string[];
  latency_ms?: number;
  cost_usd?: number;
  tokens?: Record<string, number>;
  memory_recalls?: number;
  output_preview?: string;
  error?: string | null;
  artifact_id?: string | null;
}

export interface EvaluationResult {
  id: string;
  agent_id: string;
  agent_slug?: string;
  agent_name?: string;
  status?: string;
  created_at?: string;
  completed_at?: string | null;
  pass_threshold?: number;
  score?: number;
  passed?: boolean;
  passed_count?: number;
  task_count?: number;
  avg_latency_ms?: number;
  total_cost_usd?: number;
  total_tokens?: number;
  total_memory_recalls?: number;
  regression_score?: number;
  baseline_score?: number | null;
  delta?: number;
  regressed?: boolean;
  corpus_version?: string;
  results?: EvaluationTaskResult[];
  artifact_id?: string | null;
}

/* ───────────────────────────── tenants & apps (scope) ───────────────────── */

/** A tenant is persisted by the security service as a Workspace. */
export interface Workspace {
  id: string;
  name: string;
  slug: string;
  description: string;
  owner_id: string;
  created_at?: string;
  updated_at?: string;
}

export interface WorkspaceCreate {
  name: string;
  slug?: string;
  description?: string;
}

/** One independent product App inside a tenant. */
export interface App {
  id: string;
  app_id: string;
  tenant_id: string;
  name: string;
  slug: string;
  description: string;
  icon: string;
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface AppCreate {
  tenant_id: string;
  name: string;
  slug?: string;
  description?: string;
  icon?: string;
}

export interface AppUpdate {
  name?: string;
  slug?: string;
  description?: string;
  icon?: string;
  enabled?: boolean;
}
