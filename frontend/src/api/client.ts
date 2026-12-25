import type {
  Agent,
  AgentInput,
  Artifact,
  BlueprintApplyResult,
  Collection,
  Conversation,
  ConversationInput,
  EvaluationCorpus,
  EvaluationResult,
  EventsPage,
  Hive,
  HiveInput,
  Message,
  MessageResponse,
  McpDiscoveryResponse,
  McpServer,
  Run,
  RunControlAction,
  RunEvent,
  RunInputPayload,
  Schedule,
  ScheduleInput,
  Skill,
  SkillHandler,
  SkillInput,
  SkillRunResult,
  SystemConfigResponse,
  SystemConfigUpdate,
  SystemStatus,
  TeamBlueprint,
  TemplatePack,
  Tool,
  ToolHandler,
  ToolInput,
  ToolTestResponse,
  ValidationResult,
  Workflow,
  WorkflowInput,
  Workspace,
  WorkspaceCreate,
  App,
  AppCreate,
  AppUpdate,
} from './types';
import { scopeHeaders, scopeQuery, getActiveScope } from './scope';

/** Base path served by the Vite dev proxy and the FastAPI app. */
export const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) || '/api/v1';

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;

  constructor(message: string, status = 0, code = 'ERROR', details: unknown = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

type QueryValue = string | number | boolean | null | undefined;

export function apiPath(path: string, query?: Record<string, QueryValue>): string {
  const base = path.startsWith('/api/') || /^https?:\/\//.test(path) ? path : `${API_BASE}${path.startsWith('/') ? '' : '/'}${path}`;
  if (!query) return base;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${base}${base.includes('?') ? '&' : '?'}${qs}` : base;
}

async function parseError(response: Response): Promise<ApiError> {
  let code = `HTTP_${response.status}`;
  let message = `${response.status} ${response.statusText || 'Request failed'}`;
  let details: unknown = null;
  try {
    const data = (await response.json()) as { error?: { code?: string; message?: string; details?: unknown }; detail?: unknown };
    if (data && data.error) {
      if (data.error.code) code = String(data.error.code);
      if (data.error.message) message = String(data.error.message);
      details = data.error.details ?? null;
    } else if (data && data.detail !== undefined) {
      message = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
    }
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(message, response.status, code, details);
}

async function toApiError(err: unknown): Promise<ApiError> {
  if (err instanceof ApiError) return err;
  const e = err as { name?: string; message?: string };
  if (e && e.name === 'AbortError') throw err;
  return new ApiError(
    'Cannot reach the Crewvane backend. Make sure it is running, then try again.',
    0,
    'NETWORK_ERROR',
    e?.message ?? null,
  );
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  query?: Record<string, QueryValue>;
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, query, signal, headers } = opts;
  let response: Response;
  try {
    response = await fetch(apiPath(path, query), {
      method,
      signal,
      headers: {
        Accept: 'application/json',
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...scopeHeaders(),
        ...headers,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (err) {
    throw await toApiError(err);
  }
  if (!response.ok) throw await parseError(response);
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new ApiError('The backend returned a response that was not valid JSON.', response.status, 'BAD_RESPONSE');
  }
}

export const api = {
  get<T>(path: string, signal?: AbortSignal, query?: Record<string, QueryValue>): Promise<T> {
    return request<T>(path, { method: 'GET', signal, query });
  },
  post<T>(path: string, body: unknown = {}, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { method: 'POST', body, signal });
  },
  put<T>(path: string, body: unknown = {}, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { method: 'PUT', body, signal });
  },
  patch<T>(path: string, body: unknown = {}, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { method: 'PATCH', body, signal });
  },
  delete<T = unknown>(path: string, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { method: 'DELETE', signal });
  },
};

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return 'Something went wrong.';
}

export function errorDetails(err: unknown): unknown {
  return err instanceof ApiError ? err.details : null;
}

export function isConflict(err: unknown): boolean {
  return err instanceof ApiError && err.status === 409;
}

/* ------------------------------------------------------------- artifact IO */

export function artifactContentUrl(id: string): string {
  return `${API_BASE}/artifacts/${encodeURIComponent(id)}/content`;
}

export async function downloadArtifact(artifact: Pick<Artifact, 'id' | 'name'>): Promise<void> {
  let response: Response;
  try {
    response = await fetch(artifactContentUrl(artifact.id), { headers: scopeHeaders() });
  } catch (err) {
    throw await toApiError(err);
  }
  if (!response.ok) throw await parseError(response);
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = artifact.name || `${artifact.id}.bin`;
  anchor.rel = 'noopener';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export async function fetchArtifactText(id: string): Promise<string> {
  const response = await fetch(artifactContentUrl(id), { headers: scopeHeaders() });
  if (!response.ok) throw await parseError(response);
  return response.text();
}

/* --------------------------------------------------------------- websockets */

export function runSocketUrl(runId: string, lastSequence = 0): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const params = new URLSearchParams({ last_sequence: String(lastSequence), ...scopeQuery() });
  return `${protocol}//${window.location.host}${API_BASE}/ws/runs/${encodeURIComponent(runId)}?${params.toString()}`;
}

export function activeScopeOrGeneral(): ReturnType<typeof getActiveScope> {
  return getActiveScope();
}

/* -------------------------------------------------------------- collections */

export interface ListQuery {
  search?: string;
  tag?: string;
  enabled?: boolean;
  status?: string;
  limit?: number;
  offset?: number;
  [key: string]: QueryValue;
}

export const collections = {
  agents: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<Agent>>('/agents', signal, q),
  skills: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<Skill>>('/skills', signal, q),
  tools: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<Tool>>('/tools', signal, q),
  workflows: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<Workflow>>('/workflows', signal, q),
  hives: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<Hive>>('/hives', signal, q),
  runs: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<Run>>('/runs', signal, q),
  templates: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<TemplatePack>>('/templates', signal, q),
  schedules: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<Schedule>>('/schedules', signal, q),
  conversations: (q?: ListQuery, signal?: AbortSignal) => api.get<Collection<Conversation>>('/conversations', signal, q),
};

export const evaluations = {
  corpus: () => api.get<EvaluationCorpus>('/evaluations/corpus'),
  run: (body: { agent_id?: string; agent_slug?: string; task_ids?: string[]; pass_threshold?: number }) =>
    api.post<EvaluationResult>('/evaluations/run', body),
  list: (limit = 50) => api.get<Collection<EvaluationResult>>('/evaluations', undefined, { limit }),
  get: (id: string) => api.get<EvaluationResult>(`/evaluations/${encodeURIComponent(id)}`),
  exportUrl: (id: string) => apiPath(`/evaluations/${encodeURIComponent(id)}/export`),
};

/* ------------------------------------------------------------- definitions */

export const definitions = {
  createAgent: (body: AgentInput) => api.post<Agent>('/agents', body),
  updateAgent: (id: string, body: AgentInput) => api.put<Agent>(`/agents/${id}`, body),
  duplicateAgent: (id: string) => api.post<Agent>(`/agents/${id}/duplicate`, {}),
  testAgent: (id: string, body: { task: string; input?: Record<string, unknown> }) =>
    api.post<Run>(`/agents/${id}/test`, body),

  createSkill: (body: SkillInput) => api.post<Skill>('/skills', body),
  updateSkill: (id: string, body: SkillInput) => api.put<Skill>(`/skills/${id}`, body),
  skillHandlers: () => api.get<{ items: SkillHandler[] }>('/skills/handlers'),
  validateSkillDraft: (skill: SkillInput) => api.post<ValidationResult>('/skills/validate', { skill }),
  validateSkill: (id: string) => api.post<ValidationResult>(`/skills/${id}/validate`, {}),
  testSkillDraft: (skill: SkillInput, args: Record<string, unknown>) =>
    api.post<SkillRunResult>('/skills/test', { skill, arguments: args }),
  testSkill: (id: string, args: Record<string, unknown>) =>
    api.post<SkillRunResult>(`/skills/${id}/test`, { arguments: args }),

  createTool: (body: ToolInput) => api.post<Tool>('/tools', body),
  updateTool: (id: string, body: ToolInput) => api.put<Tool>(`/tools/${id}`, body),
  toolHandlers: () => api.get<{ items: ToolHandler[] }>('/tools/handlers'),
  validateTool: (id: string) => api.post<ValidationResult>(`/tools/${id}/validate`, {}),
  testTool: (id: string, args: Record<string, unknown>) =>
    api.post<ToolTestResponse>(`/tools/${id}/test`, { arguments: args }),
  mcpServers: () => api.get<McpServer[]>('/mcp/servers'),
  discoverMcpTools: (serverId: string) =>
    api.post<McpDiscoveryResponse>(`/mcp/servers/${encodeURIComponent(serverId)}/discover`, {}),

  createWorkflow: (body: WorkflowInput) => api.post<Workflow>('/workflows', body),
  updateWorkflow: (id: string, body: WorkflowInput) => api.put<Workflow>(`/workflows/${id}`, body),
  duplicateWorkflow: (id: string) => api.post<Workflow>(`/workflows/${id}/duplicate`, {}),
  validateWorkflow: (id: string) => api.post<ValidationResult>(`/workflows/${id}/validate`, {}),
  testWorkflow: (id: string, body: { task?: string; input?: Record<string, unknown>; title?: string }) =>
    api.post<Run>(`/workflows/${id}/test-run`, body),

  createHive: (body: HiveInput) => api.post<Hive>('/hives', body),
  updateHive: (id: string, body: HiveInput) => api.put<Hive>(`/hives/${id}`, body),
  duplicateHive: (id: string) => api.post<Hive>(`/hives/${id}/duplicate`, {}),
  validateHive: (id: string) => api.post<ValidationResult>(`/hives/${id}/validate`, {}),
  testHive: (id: string, body: { task?: string; input?: Record<string, unknown>; title?: string }) =>
    api.post<Run>(`/hives/${id}/test-run`, body),

  createRun: (body: RunInputPayload) => api.post<Run>('/runs', body),
  controlRun: (id: string, body: RunControlAction) => api.post<Run>(`/runs/${id}/control`, body),
  submitRunInput: (id: string, data: Record<string, unknown>) => api.post<Run>(`/runs/${id}/input`, { data }),
  decideApproval: (runId: string, approvalId: string, decision: 'approve' | 'reject', note?: string) =>
    api.post<Run>(`/runs/${runId}/approvals/${approvalId}`, { decision, note: note || undefined }),
  runEvents: (id: string, query?: Record<string, QueryValue>, signal?: AbortSignal) =>
    api.get<EventsPage>(`/runs/${id}/events`, signal, query),
  runSnapshot: (id: string, signal?: AbortSignal) => api.get<Run>(`/runs/${id}`, signal),
  newRunEvents: (id: string, afterSequence: number, limit = 200, signal?: AbortSignal) =>
    api.get<EventsPage>(`/runs/${id}/events`, signal, { after_sequence: afterSequence, limit } as Record<string, QueryValue>),
  runEvent: (event: RunEvent) => event,

  getArtifact: (id: string) => api.get<Artifact>(`/artifacts/${id}`),

  createConversation: (body: ConversationInput) => api.post<Conversation>('/conversations', body),
  conversation: (id: string) => api.get<Conversation>(`/conversations/${id}`),
  updateConversation: (id: string, body: { title?: string }) => api.put<Conversation>(`/conversations/${id}`, body),
  sendMessage: (id: string, content: string) => api.post<MessageResponse>(`/conversations/${id}/messages`, { content }),
  conversationMessages: (id: string) => api.get<Collection<Message>>(`/conversations/${id}/messages`, undefined, { order: 'asc', limit: 500 }),
  deleteConversation: (id: string) => api.delete(`/conversations/${id}`),

  generateBlueprint: (prompt: string, conversationId?: string) =>
    api.post<TeamBlueprint>('/consultant/blueprints', { prompt, conversation_id: conversationId }),
  applyBlueprint: (blueprint: TeamBlueprint, mode: 'hive' | 'workflow') =>
    api.post<BlueprintApplyResult>('/consultant/blueprints/apply', { blueprint, mode }),

  template: (id: string) => api.get<TemplatePack>(`/templates/${id}`),

  createSchedule: (body: ScheduleInput) => api.post<Schedule>('/schedules', body),
  updateSchedule: (id: string, body: ScheduleInput) => api.put<Schedule>(`/schedules/${id}`, body),
  runScheduleNow: (id: string) => api.post<Run>(`/schedules/${id}/run-now`, {}),

  systemConfig: () => api.get<SystemConfigResponse>('/system/config'),
  updateSystemConfig: (body: SystemConfigUpdate) => api.put<SystemConfigResponse>('/system/config', body),
  systemStatus: (signal?: AbortSignal) => api.get<SystemStatus>('/system/status', signal),
};


/* ------------------------------------------------------------- tenancy */

export const tenancy = {
  /** Tenants are stored as Workspaces by the security service. */
  tenants: (signal?: AbortSignal) => api.get<Workspace[]>('/security/workspaces', signal),
  createTenant: (body: WorkspaceCreate) => api.post<Workspace>('/security/workspaces', body),
  updateTenant: (id: string, body: Partial<WorkspaceCreate>) => api.patch<Workspace>(`/security/workspaces/${encodeURIComponent(id)}`, body),
  deleteTenant: (id: string) => api.delete<Workspace>(`/security/workspaces/${encodeURIComponent(id)}`),
  apps: (tenantId?: string, signal?: AbortSignal) =>
    api.get<App[]>('/security/apps', signal, tenantId ? { tenant_id: tenantId } : undefined),
  createApp: (body: AppCreate) => api.post<App>('/security/apps', body),
  updateApp: (id: string, body: AppUpdate) => api.patch<App>(`/security/apps/${encodeURIComponent(id)}`, body),
  deleteApp: (id: string) => api.delete<App>(`/security/apps/${encodeURIComponent(id)}`),
};
