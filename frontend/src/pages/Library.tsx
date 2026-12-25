import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  BookOpen,
  Check,
  ChevronDown,
  Code2,
  FlaskConical,
  Globe,
  Play,
  Pencil,
  Plug,
  Plus,
  Search,
  SearchX,
  ShieldAlert,
  Sparkles,
  Trash2,
  Wrench,
} from 'lucide-react';
import type {
  Collection,
  McpDiscoveryResponse,
  McpServer,
  Skill,
  Tool,
  ToolHandler,
  ToolInput,
  ToolTestResponse,
} from '../api/types';
import { definitions, errorMessage } from '../api/client';
import { useApi, useDebounced, useDocumentTitle } from '../lib/hooks';
import { cx, formatDate, parseJsonText, prettyJson, slugify, timeAgo } from '../lib/format';
import {
  Badge,
  Button,
  Callout,
  EmptyState,
  ErrorBlock,
  Field,
  Input,
  JsonBlock,
  JsonView,
  Modal,
  PageHeader,
  SectionHead,
  Select,
  SkeletonCards,
  Tag,
  TagInput,
  Textarea,
  Toggle,
} from '../components/ui';
import DeleteDialog from '../components/DeleteDialog';
import SkillStudioModal from '../components/SkillStudio';
import { useToast } from '../state/AppState';

type Tab = 'skills' | 'tools';

const PERMISSIONS = [
  { value: 'read', label: 'Read — safe inspection' },
  { value: 'write', label: 'Write — can change state' },
  { value: 'external_side_effect', label: 'External side effect — can reach outside' },
];

const IMPLEMENTATIONS = [
  { value: 'builtin', label: 'Builtin handler' },
  { value: 'http', label: 'HTTP request' },
  { value: 'python', label: 'Python' },
  { value: 'mcp', label: 'MCP' },
];

const IMPLEMENTATION_HINTS: Record<string, string> = {
  builtin: 'Run a trusted handler that ships with the Crewvane runtime.',
  http: 'Call an HTTP endpoint with a configured request template.',
  python: 'Run a small Python function in the guarded inline sandbox.',
  mcp: 'Call a tool exposed by a registered MCP server.',
};

const IMPLEMENTATION_ICONS: Record<string, typeof Wrench> = {
  builtin: Wrench,
  http: Globe,
  python: Code2,
  mcp: Plug,
};

export function permissionTone(permission?: string | null): 'info' | 'warning' | 'danger' | 'neutral' {
  if (permission === 'read') return 'info';
  if (permission === 'write') return 'warning';
  if (permission === 'external_side_effect') return 'danger';
  return 'neutral';
}

export function permissionLabel(permission?: string | null): string {
  if (permission === 'read') return 'Read';
  if (permission === 'write') return 'Write';
  if (permission === 'external_side_effect') return 'External side effect';
  return permission || 'Unspecified';
}

export default function Library() {
  useDocumentTitle('Tools & Skills');
  const [params, setParams] = useSearchParams();
  const tab: Tab = params.get('tab') === 'tools' ? 'tools' : 'skills';
  const toast = useToast();

  const skills = useApi<Collection<Skill>>('/skills?limit=500');
  const tools = useApi<Collection<Tool>>('/tools?limit=500');
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebounced(search, 160);
  const needle = debouncedSearch.trim().toLowerCase();

  const [skillEditor, setSkillEditor] = useState<{ skill: Skill | null } | null>(null);
  const [toolEditor, setToolEditor] = useState<{ tool: Tool | null } | null>(null);
  const [testTool, setTestTool] = useState<Tool | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<{ kind: Tab; item: Skill | Tool } | null>(null);

  const skillItems = skills.data?.items ?? [];
  const toolItems = tools.data?.items ?? [];

  const filteredSkills = useMemo(() => {
    if (!needle) return skillItems;
    return skillItems.filter((skill) =>
      [
        skill.name,
        skill.slug,
        skill.description,
        skill.category,
        skill.instructions,
        skill.execution?.mode,
        ...(skill.tags ?? []),
        ...(skill.files ?? []).map((file) => file.path),
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  }, [skillItems, needle]);

  const filteredTools = useMemo(() => {
    if (!needle) return toolItems;
    return toolItems.filter((tool) =>
      [tool.name, tool.slug, tool.description, tool.category, tool.handler, tool.permission, ...(tool.tags ?? [])]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  }, [toolItems, needle]);

  const switchTab = (next: Tab) => {
    const p = new URLSearchParams(params);
    if (next === 'tools') p.set('tab', 'tools');
    else p.delete('tab');
    setParams(p, { replace: true });
    setSearch('');
  };

  const createLabel = tab === 'skills' ? 'New skill' : 'New tool';
  const onCreate = () => {
    if (tab === 'skills') setSkillEditor({ skill: null });
    else setToolEditor({ tool: null });
  };

  const currentLoading = tab === 'skills' ? skills.loading : tools.loading;
  const currentError = tab === 'skills' ? skills.error : tools.error;
  const currentReload = tab === 'skills' ? skills.reload : tools.reload;
  const currentData = tab === 'skills' ? skills.data : tools.data;

  return (
    <div className="page library-page">
      <PageHeader
        eyebrow="Capability library"
        title="Tools & Skills"
        description="Reusable know-how and governed actions that your agents can bring to a task."
        actions={
          <Button variant="primary" icon={Plus} onClick={onCreate}>
            {createLabel}
          </Button>
        }
      />

      <div className="library-tabs" role="tablist" aria-label="Capability type">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'skills'}
          className={cx('library-tab', tab === 'skills' && 'is-active')}
          onClick={() => switchTab('skills')}
        >
          <Sparkles size={16} aria-hidden="true" />
          <span>Skills</span>
          <span className="library-tab-count">{skills.data ? skills.data.total ?? skillItems.length : '—'}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'tools'}
          className={cx('library-tab', tab === 'tools' && 'is-active')}
          onClick={() => switchTab('tools')}
        >
          <Wrench size={16} aria-hidden="true" />
          <span>Tools</span>
          <span className="library-tab-count">{tools.data ? tools.data.total ?? toolItems.length : '—'}</span>
        </button>
      </div>

      <div className="toolbar">
        <div className="toolbar-search">
          <Search size={15} aria-hidden="true" />
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder={tab === 'skills' ? 'Search skills…' : 'Search tools…'}
            aria-label={tab === 'skills' ? 'Search skills' : 'Search tools'}
            type="search"
          />
        </div>
        <div className="toolbar-spacer" />
        {currentData ? (
          <div className="toolbar-count" aria-live="polite">
            {needle
              ? `${tab === 'skills' ? filteredSkills.length : filteredTools.length} of ${tab === 'skills' ? skillItems.length : toolItems.length}`
              : `${tab === 'skills' ? skillItems.length : toolItems.length} ${tab === 'skills' ? (skillItems.length === 1 ? 'skill' : 'skills') : toolItems.length === 1 ? 'tool' : 'tools'}`}
          </div>
        ) : null}
      </div>

      {currentError && !currentData ? (
        <ErrorBlock
          title={`Could not load ${tab}`}
          message={currentError}
          onRetry={currentReload}
        />
      ) : currentLoading && !currentData ? (
        <SkeletonCards count={6} />
      ) : tab === 'skills' ? (
        skillItems.length === 0 ? (
          <EmptyState
            icon={Sparkles}
            title="No skills yet"
            message="Skills are reusable playbooks — a writing checklist, a research method, a compliance routine. Create one and attach it to agents."
            action={
              <Button variant="primary" icon={Plus} onClick={() => setSkillEditor({ skill: null })}>
                Create your first skill
              </Button>
            }
          />
        ) : filteredSkills.length === 0 ? (
          <EmptyState
            icon={SearchX}
            title="No skills match your search"
            message="Try a different term, or clear the search."
            action={
              <Button variant="secondary" onClick={() => setSearch('')}>
                Clear search
              </Button>
            }
          />
        ) : (
          <div className="card-grid library-grid">
            {filteredSkills.map((skill) => (
              <article key={skill.id} className={cx('skill-card', skill.enabled === false && 'is-disabled')}>
                <div className="cap-card-head">
                  <span className="cap-icon is-skill">
                    <BookOpen size={18} aria-hidden="true" />
                  </span>
                  <div className="cap-card-title">
                    <h3>{skill.name}</h3>
                    <span className="mono slug">{skill.slug || skill.id}</span>
                  </div>
                  <Badge tone={skill.enabled === false ? 'neutral' : 'success'}>
                    {skill.enabled === false ? 'Disabled' : 'Enabled'}
                  </Badge>
                </div>
                <p className="agent-card-desc">{skill.description || <span className="is-muted">No description yet.</span>}</p>
                <div className="agent-card-tags">
                  {skill.category ? <Badge tone="primary">{skill.category}</Badge> : null}
                  {skill.version ? <span className="stat-pill mono">v{skill.version}</span> : null}
                  <span
                    className="stat-pill"
                    title={
                      skill.execution?.mode === 'inline'
                        ? `Inline Python: ${skill.execution.entrypoint ?? 'no entrypoint'}`
                        : skill.execution?.mode === 'handler'
                          ? `Backend handler: ${skill.execution.handler ?? 'not selected'}`
                          : 'Prompt-only skill'
                    }
                  >
                    {skill.execution?.mode === 'inline'
                      ? 'Inline Python'
                      : skill.execution?.mode === 'handler'
                        ? 'Handler'
                        : 'Prompt only'}
                  </span>
                  {(skill.files?.length ?? 0) > 0 ? (
                    <span className="stat-pill" title={(skill.files ?? []).map((file) => file.path).join(', ')}>
                      {skill.files?.length} file{skill.files?.length === 1 ? '' : 's'}
                    </span>
                  ) : null}
                  {(skill.tags ?? []).slice(0, 3).map((tag) => (
                    <Tag key={tag}>{tag}</Tag>
                  ))}
                </div>
                <p className={cx('cap-excerpt', !skill.instructions && 'is-empty')}>
                  {skill.instructions
                    ? `${skill.instructions.slice(0, 160)}${skill.instructions.length > 160 ? '…' : ''}`
                    : 'No playbook yet — open this skill to add instructions.'}
                </p>
                <div className="agent-card-foot">
                  <div className="agent-card-meta">
                    <span title={skill.updated_at ? formatDate(skill.updated_at) : undefined}>
                      {skill.updated_at ? `Updated ${timeAgo(skill.updated_at)}` : `Created ${timeAgo(skill.created_at)}`}
                    </span>
                  </div>
                  <div className="agent-card-actions">
                    <Button variant="soft" size="sm" icon={Pencil} onClick={() => setSkillEditor({ skill })}>
                      Edit
                    </Button>
                    <button
                      type="button"
                      className="icon-action is-danger"
                      title="Delete skill"
                      aria-label={`Delete ${skill.name || 'skill'}`}
                      onClick={() => setDeleteTarget({ kind: 'skills', item: skill })}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )
      ) : (
        <>
          <Callout tone="info" icon={ShieldAlert} title="How tool testing works">
            Read-only tools can be tested directly. Tools marked <strong>Write</strong>, <strong>External side effect</strong> or <strong>Approval required</strong> are never executed from the tester — the backend returns an approval notice instead. Approvals happen in context during a run.
          </Callout>
          {toolItems.length === 0 ? (
            <EmptyState
              icon={Wrench}
              title="No tools yet"
              message="Tools give agents governed ways to act — fetch a URL, query data, call a service. Each one declares its permission level and approval rules."
              action={
                <Button variant="primary" icon={Plus} onClick={() => setToolEditor({ tool: null })}>
                  Create your first tool
                </Button>
              }
            />
          ) : filteredTools.length === 0 ? (
            <EmptyState
              icon={SearchX}
              title="No tools match your search"
              message="Try a different term, or clear the search."
              action={
                <Button variant="secondary" onClick={() => setSearch('')}>
                  Clear search
                </Button>
              }
            />
          ) : (
            <div className="card-grid library-grid">
              {filteredTools.map((tool) => (
                <article key={tool.id} className={cx('tool-card', tool.enabled === false && 'is-disabled')}>
                  <div className="cap-card-head">
                    <span className={cx('cap-icon', `is-${permissionTone(tool.permission)}`)}>
                      <Wrench size={18} aria-hidden="true" />
                    </span>
                    <div className="cap-card-title">
                      <h3>{tool.name}</h3>
                      <span className="mono slug">{tool.slug || tool.id}</span>
                    </div>
                    <Badge tone={permissionTone(tool.permission)}>{permissionLabel(tool.permission)}</Badge>
                  </div>
                  <p className="agent-card-desc">{tool.description || <span className="is-muted">No description yet.</span>}</p>
                  <div className="agent-card-tags">
                    {tool.category ? <Badge tone="primary">{tool.category}</Badge> : null}
                    {tool.implementation_type ? <Badge tone="neutral">{tool.implementation_type}</Badge> : null}
                    {tool.requires_approval ? <Badge tone="warning">Approval required</Badge> : null}
                    {tool.enabled === false ? <Badge tone="neutral">Disabled</Badge> : null}
                  </div>
                  {tool.handler ? (
                    <div className="tool-handler">
                      <span className="muted-note muted-note-sm">Handler</span>
                      <code className="mono">{tool.handler}</code>
                    </div>
                  ) : null}
                  <div className="agent-card-foot">
                    <div className="agent-card-meta">
                      <Badge tone="neutral">v{tool.version || '1.0.0'}</Badge>
                      <span title={tool.updated_at ? formatDate(tool.updated_at) : undefined}>
                        {tool.updated_at ? `Updated ${timeAgo(tool.updated_at)}` : '—'}
                      </span>
                    </div>
                    <div className="agent-card-actions">
                      <Button
                        variant="soft"
                        size="sm"
                        icon={FlaskConical}
                        onClick={() => setTestTool(tool)}
                        disabled={tool.enabled === false}
                        title={tool.enabled === false ? 'Enable this tool before testing it' : 'Test this tool'}
                      >
                        Test
                      </Button>
                      <button
                        type="button"
                        className="icon-action"
                        title="Edit tool"
                        aria-label={`Edit ${tool.name || 'tool'}`}
                        onClick={() => setToolEditor({ tool })}
                      >
                        <Pencil size={15} />
                      </button>
                      <button
                        type="button"
                        className="icon-action is-danger"
                        title="Delete tool"
                        aria-label={`Delete ${tool.name || 'tool'}`}
                        onClick={() => setDeleteTarget({ kind: 'tools', item: tool })}
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}
        </>
      )}

      {skillEditor ? (
        <SkillStudioModal
          skill={skillEditor.skill}
          onClose={() => setSkillEditor(null)}
          onSaved={() => {
            setSkillEditor(null);
            skills.reload();
          }}
        />
      ) : null}

      {toolEditor ? (
        <ToolEditorModal
          tool={toolEditor.tool}
          onClose={() => setToolEditor(null)}
          onSaved={() => {
            setToolEditor(null);
            tools.reload();
          }}
        />
      ) : null}

      {testTool ? <ToolTestModal tool={testTool} onClose={() => setTestTool(null)} /> : null}

      <DeleteDialog
        open={Boolean(deleteTarget)}
        endpoint={
          deleteTarget
            ? `/${deleteTarget.kind}/${deleteTarget.item.id}`
            : ''
        }
        name={deleteTarget?.item.name || (deleteTarget?.kind === 'skills' ? 'this skill' : 'this tool')}
        entityLabel={deleteTarget?.kind === 'skills' ? 'skill' : 'tool'}
        onClose={() => setDeleteTarget(null)}
        onDeleted={() => {
          if (deleteTarget?.kind === 'skills') skills.reload();
          else tools.reload();
          void toast;
        }}
      />
    </div>
  );
}

/* ------------------------------------------------------------------- tools */

function HandlerPicker({
  handlers,
  value,
  onChange,
  loading,
  error,
}: {
  handlers: ToolHandler[];
  value: string;
  onChange: (handler: string) => void;
  loading: boolean;
  error: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const selected = handlers.find((handler) => handler.name === value) ?? null;
  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return handlers;
    return handlers.filter((handler) =>
      [handler.name, handler.label, handler.group, handler.description, ...handler.arguments]
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  }, [handlers, query]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [open]);

  useEffect(() => {
    setQuery('');
    setActiveIndex(0);
  }, [open]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  const choose = (name: string) => {
    onChange(name);
    setOpen(false);
  };

  const listId = 'tool-handler-options';

  return (
    <div className={cx('handler-picker', open && 'is-open')} ref={rootRef}>
      <button
        type="button"
        id="tool-handler-trigger"
        className="handler-picker-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        onClick={() => setOpen((current) => !current)}
      >
        <span className="handler-picker-value">
          {selected ? (
            <>
              <span className="handler-picker-selected">{selected.label}</span>
              <code className="handler-picker-code">{selected.name}</code>
            </>
          ) : value ? (
            <span className="handler-picker-code">{value}</span>
          ) : (
            <span className="handler-picker-placeholder">Choose a handler…</span>
          )}
        </span>
        <ChevronDown size={16} aria-hidden="true" className="handler-picker-chevron" />
      </button>

      {open ? (
        <div className="handler-picker-pop">
          <div className="handler-picker-search">
            <Search size={14} aria-hidden="true" />
            <Input
              aria-label="Search handlers"
              role="combobox"
              aria-expanded="true"
              aria-controls={listId}
              aria-autocomplete="list"
              aria-activedescendant={
                filtered.length > 0 ? `tool-handler-option-${Math.min(activeIndex, filtered.length - 1)}` : undefined
              }
              autoFocus
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'ArrowDown') {
                  event.preventDefault();
                  setActiveIndex((current) => Math.min(filtered.length - 1, current + 1));
                } else if (event.key === 'ArrowUp') {
                  event.preventDefault();
                  setActiveIndex((current) => Math.max(0, current - 1));
                } else if (event.key === 'Enter') {
                  event.preventDefault();
                  const option = filtered[Math.min(activeIndex, filtered.length - 1)];
                  if (option) choose(option.name);
                } else if (event.key === 'Escape') {
                  event.stopPropagation();
                  setOpen(false);
                }
              }}
              placeholder="Search by name, group or description…"
            />
          </div>
          <div
            id={listId}
            className="handler-picker-list"
            role="listbox"
            aria-label="Available builtin handlers"
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                event.stopPropagation();
                setOpen(false);
              }
            }}
          >
            {loading ? <p className="handler-picker-note">Loading handlers…</p> : null}
            {error ? <p className="handler-picker-note is-error">{error}</p> : null}
            {!loading && !error && filtered.length === 0 ? (
              <p className="handler-picker-note">No handlers match “{query.trim()}”.</p>
            ) : null}
            {filtered.map((handler, index) => (
              <button
                key={handler.name}
                id={`tool-handler-option-${index}`}
                type="button"
                role="option"
                aria-selected={value === handler.name}
                className={cx(
                  'handler-option',
                  index === activeIndex && 'is-active',
                  value === handler.name && 'is-selected',
                )}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => choose(handler.name)}
              >
                <span className="handler-option-icon" aria-hidden="true">
                  <Wrench size={14} />
                </span>
                <span className="handler-option-body">
                  <span className="handler-option-title">
                    <span>{handler.label}</span>
                    <code>{handler.name}</code>
                  </span>
                  <span className="handler-option-desc">{handler.description}</span>
                  <span className="handler-option-args">
                    {handler.group} · {handler.arguments.length ? handler.arguments.join(', ') : 'no arguments'}
                  </span>
                </span>
                {value === handler.name ? (
                  <Check size={14} aria-hidden="true" className="handler-option-check" />
                ) : null}
              </button>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ToolEditorModal({
  tool,
  onClose,
  onSaved,
}: {
  tool: Tool | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const editing = Boolean(tool);
  const [name, setName] = useState(tool?.name ?? '');
  const [slug, setSlug] = useState(tool?.slug ?? '');
  const [description, setDescription] = useState(tool?.description ?? '');
  const [category, setCategory] = useState(tool?.category ?? 'general');
  const [version, setVersion] = useState(tool?.version ?? '1.0.0');
  const [implType, setImplType] = useState(tool?.implementation_type ?? 'builtin');
  const [handler, setHandler] = useState(tool?.handler ?? '');
  const [permission, setPermission] = useState(tool?.permission ?? 'read');
  const [requiresApproval, setRequiresApproval] = useState(Boolean(tool?.requires_approval));
  const [enabled, setEnabled] = useState(tool?.enabled !== false);
  const [timeoutSeconds, setTimeoutSeconds] = useState(String(tool?.timeout_seconds ?? 30));
  const [maxRetries, setMaxRetries] = useState(String(tool?.max_retries ?? 1));
  const [tags, setTags] = useState<string[]>(tool?.tags ?? []);
  const [inputSchema, setInputSchema] = useState(
    prettyJson(tool?.input_schema ?? { type: 'object', properties: {}, additionalProperties: true }),
  );
  const initialConfig = (tool?.config ?? {}) as Record<string, unknown>;
  const [httpUrl, setHttpUrl] = useState(typeof initialConfig.url === 'string' ? initialConfig.url : '');
  const [httpMethod, setHttpMethod] = useState(
    typeof initialConfig.method === 'string' ? initialConfig.method.toUpperCase() : 'GET',
  );
  const [httpHeaders, setHttpHeaders] = useState(
    initialConfig.headers === undefined ? '' : prettyJson(initialConfig.headers),
  );
  const [httpParams, setHttpParams] = useState(
    initialConfig.params === undefined ? '' : prettyJson(initialConfig.params),
  );
  const [httpBody, setHttpBody] = useState(
    initialConfig.body === undefined ? '' : prettyJson(initialConfig.body),
  );
  const [pythonCode, setPythonCode] = useState(typeof initialConfig.code === 'string' ? initialConfig.code : '');
  const [mcpServerId, setMcpServerId] = useState(
    typeof initialConfig.server_id === 'string' ? initialConfig.server_id : '',
  );
  const [mcpToolName, setMcpToolName] = useState(
    typeof initialConfig.tool_name === 'string' ? initialConfig.tool_name : '',
  );
  const [mcpDiscovery, setMcpDiscovery] = useState<McpDiscoveryResponse | null>(null);
  const [mcpDiscoveryError, setMcpDiscoveryError] = useState<string | null>(null);
  const [mcpDiscovering, setMcpDiscovering] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();
  const handlersState = useApi<{ items: ToolHandler[] }>('/tools/handlers');
  const mcpServersState = useApi<McpServer[]>('/mcp/servers');
  const handlerItems = handlersState.data?.items ?? [];
  const mcpServerItems = mcpServersState.data ?? [];
  const handlerIssue =
    implType === 'builtin' &&
    handler.trim() &&
    !handlersState.loading &&
    !handlersState.error &&
    !handlerItems.some((item) => item.name === handler)
      ? `The handler “${handler}” is not in the server catalog. Choose one below.`
      : null;

  const discoverMcp = async () => {
    const serverId = mcpServerId;
    if (!serverId) return;
    setMcpDiscovering(true);
    setMcpDiscoveryError(null);
    setMcpDiscovery(null);
    try {
      const discovered = await definitions.discoverMcpTools(serverId);
      if (serverId === mcpServerId) setMcpDiscovery(discovered);
    } catch (err) {
      if (serverId === mcpServerId) setMcpDiscoveryError(errorMessage(err));
    } finally {
      setMcpDiscovering(false);
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (!name.trim()) {
      setError('A tool name is required.');
      return;
    }
    const parsedSchema = parseJsonText(inputSchema, 'Input schema');
    if (!parsedSchema.ok) {
      setError(parsedSchema.error);
      return;
    }
    if (parsedSchema.value !== null && !(typeof parsedSchema.value === 'object' && !Array.isArray(parsedSchema.value))) {
      setError('Input schema must be a JSON object.');
      return;
    }
    if (implType === 'builtin' && !handler.trim()) {
      setError('Choose a builtin handler from the server catalog.');
      return;
    }
    const nextConfig: Record<string, unknown> = { ...(tool?.config ?? {}) };
    if (implType === 'http') {
      if (!httpUrl.trim()) {
        setError('An HTTP tool needs a request URL.');
        return;
      }
      const parsedHeaders = parseJsonText(httpHeaders, 'HTTP headers');
      if (!parsedHeaders.ok) {
        setError(parsedHeaders.error);
        return;
      }
      if (
        parsedHeaders.value !== undefined &&
        (parsedHeaders.value === null ||
          typeof parsedHeaders.value !== 'object' ||
          Array.isArray(parsedHeaders.value))
      ) {
        setError('HTTP headers must be a JSON object.');
        return;
      }
      const parsedParams = parseJsonText(httpParams, 'HTTP query parameters');
      if (!parsedParams.ok) {
        setError(parsedParams.error);
        return;
      }
      if (
        parsedParams.value !== undefined &&
        (parsedParams.value === null ||
          typeof parsedParams.value !== 'object' ||
          Array.isArray(parsedParams.value))
      ) {
        setError('HTTP query parameters must be a JSON object.');
        return;
      }
      const parsedBody = parseJsonText(httpBody, 'HTTP body');
      if (!parsedBody.ok) {
        setError(parsedBody.error);
        return;
      }
      nextConfig.url = httpUrl.trim();
      nextConfig.method = httpMethod;
      if (parsedHeaders.value === undefined) delete nextConfig.headers;
      else nextConfig.headers = parsedHeaders.value;
      if (parsedParams.value === undefined) delete nextConfig.params;
      else nextConfig.params = parsedParams.value;
      if (parsedBody.value === undefined) delete nextConfig.body;
      else nextConfig.body = parsedBody.value;
    }
    if (implType === 'python') {
      if (!pythonCode.trim()) {
        setError('Python tool source is required. Define a run(args) function.');
        return;
      }
      nextConfig.code = pythonCode;
    }
    if (implType === 'mcp') {
      if (!mcpServerId.trim() || !mcpToolName.trim()) {
        setError('Choose an MCP server and enter or discover a remote tool name.');
        return;
      }
      nextConfig.server_id = mcpServerId.trim();
      nextConfig.tool_name = mcpToolName.trim();
      const server = mcpServerItems.find((item) => item.id === mcpServerId);
      if (server) nextConfig.server_name = server.name;
    }
    const timeout = Number(timeoutSeconds);
    const retries = Number(maxRetries);
    if (!Number.isFinite(timeout) || timeout < 0) {
      setError('Timeout must be a non-negative number of seconds.');
      return;
    }
    if (!Number.isFinite(retries) || retries < 0 || !Number.isInteger(retries)) {
      setError('Max retries must be a non-negative whole number.');
      return;
    }
    const httpHandler = tool?.handler === 'web.fetch' ? 'web.fetch' : 'http.fetch';
    const input: ToolInput = {
      slug: slug.trim() || slugify(name),
      name: name.trim(),
      description: description.trim(),
      category: category.trim() || 'general',
      version: version.trim() || '1.0.0',
      implementation_type: implType,
      handler: implType === 'builtin' ? handler.trim() : implType === 'http' ? httpHandler : '',
      input_schema: (parsedSchema.value ?? {}) as Record<string, unknown>,
      output_schema: tool?.output_schema ?? null,
      config: nextConfig,
      timeout_seconds: timeout,
      max_retries: retries,
      permission,
      requires_approval: requiresApproval,
      enabled,
      tags,
    };
    setBusy(true);
    try {
      if (editing && tool) await definitions.updateTool(tool.id, input);
      else await definitions.createTool(input);
      toast.success(editing ? 'Tool updated.' : `Tool “${input.name}” created.`);
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      size="xl"
      className="tool-editor-modal"
      eyebrow={editing ? 'Edit capability' : 'New capability'}
      title={editing ? 'Edit tool' : 'Create a tool'}
      footer={
        <div className="modal-actions">
          <Button variant="ghost" type="button" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" type="submit" form="tool-form" loading={busy}>
            {editing ? 'Save tool' : 'Create tool'}
          </Button>
        </div>
      }
    >
      <form id="tool-form" className="form-stack" onSubmit={(event) => void submit(event)}>
        {error ? (
          <Callout tone="danger" title="Could not save tool">
            {error}
          </Callout>
        ) : null}
        <div className="form-grid cols-2">
          <Field label="Name" htmlFor="tool-name" required>
            <Input id="tool-name" value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. web.search" autoFocus />
          </Field>
          <Field label="Slug" htmlFor="tool-slug" hint="Leave blank to derive it from the name.">
            <Input id="tool-slug" value={slug} onChange={(event) => setSlug(event.target.value)} placeholder="web-search" className="mono" />
          </Field>
          <Field label="Category" htmlFor="tool-category">
            <Input id="tool-category" value={category} onChange={(event) => setCategory(event.target.value)} placeholder="research" />
          </Field>
          <Field label="Version" htmlFor="tool-version">
            <Input id="tool-version" value={version} onChange={(event) => setVersion(event.target.value)} placeholder="1.0.0" />
          </Field>
        </div>
        <Field label="Description" htmlFor="tool-description" hint="What the tool does and when an agent should reach for it.">
          <Textarea id="tool-description" rows={2} value={description} onChange={(event) => setDescription(event.target.value)} />
        </Field>
        <div className="tool-impl-section">
          <div className="tool-impl-head">
            <span className="field-label">Implementation</span>
            <span className="tool-impl-caption">Pick the runtime contract first — the fields below adapt to it.</span>
          </div>
          <div className="tool-impl-grid" role="radiogroup" aria-label="Tool implementation">
            {IMPLEMENTATIONS.map((option) => {
              const Icon = IMPLEMENTATION_ICONS[option.value] ?? Wrench;
              const active = implType === option.value;
              return (
                <label key={option.value} className={cx('tool-impl-card', active && 'is-active')}>
                  <input
                    type="radio"
                    name="tool-implementation"
                    value={option.value}
                    checked={active}
                    onChange={() => setImplType(option.value)}
                  />
                  <span className="tool-impl-icon">
                    <Icon size={16} aria-hidden="true" />
                  </span>
                  <span className="tool-impl-copy">
                    <strong>{option.label}</strong>
                    <span>{IMPLEMENTATION_HINTS[option.value]}</span>
                  </span>
                  <Check size={14} className="tool-impl-check" aria-hidden="true" />
                </label>
              );
            })}
          </div>
        </div>

        <div className="form-grid cols-2">
          <Field label="Permission" htmlFor="tool-permission" hint="Higher permissions require an approval flow in context.">
            <Select id="tool-permission" value={permission} onChange={(event) => setPermission(event.target.value)}>
              {PERMISSIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Limits" hint="Seconds for a single call, and how many retries are allowed.">
            <div className="inline-fields">
              <Input
                aria-label="Timeout seconds"
                type="number"
                min={0}
                value={timeoutSeconds}
                onChange={(event) => setTimeoutSeconds(event.target.value)}
              />
              <Input
                aria-label="Max retries"
                type="number"
                min={0}
                value={maxRetries}
                onChange={(event) => setMaxRetries(event.target.value)}
              />
            </div>
          </Field>
        </div>

        {implType === 'builtin' && (
          <section className="tool-impl-config" aria-label="Builtin handler configuration">
            <div className="tool-impl-config-head">
              <span className="eyebrow">Builtin handler</span>
              <p>Choose from handlers registered in the backend runtime. You never need to type a handler id from memory.</p>
            </div>
            <Field
              label="Handler"
              htmlFor="tool-handler-trigger"
              required
              error={handlerIssue}
              hint="Search by handler id, label, group, or description."
            >
              <HandlerPicker
                handlers={handlerItems}
                value={handler}
                onChange={setHandler}
                loading={handlersState.loading}
                error={handlersState.error}
              />
            </Field>
          </section>
        )}

        {implType === 'http' && (
          <section className="tool-impl-config" aria-label="HTTP request configuration">
            <div className="tool-impl-config-head">
              <span className="eyebrow">HTTP request</span>
              <p>Build the request template. Values in headers may reference backend environment variables as <code>{'${ENV_VAR}'}</code>.</p>
            </div>
            <div className="form-grid cols-2">
              <Field label="Request URL" htmlFor="tool-http-url" required>
                <Input
                  id="tool-http-url"
                  value={httpUrl}
                  onChange={(event) => setHttpUrl(event.target.value)}
                  placeholder="https://api.example.com/search"
                  className="mono"
                />
              </Field>
              <Field label="Method" htmlFor="tool-http-method">
                <Select id="tool-http-method" value={httpMethod} onChange={(event) => setHttpMethod(event.target.value)}>
                  {['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD'].map((method) => (
                    <option key={method} value={method}>
                      {method}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <Field label="Headers" htmlFor="tool-http-headers" hint="JSON object of request headers. Use sparse templates if the endpoint allows it.">
              <Textarea
                id="tool-http-headers"
                rows={4}
                value={httpHeaders}
                onChange={(event) => setHttpHeaders(event.target.value)}
                className="mono textarea-code"
                spellCheck={false}
                placeholder='{"Accept": "application/json"}'
              />
            </Field>
            <div className="form-grid cols-2">
              <Field label="Query parameters" htmlFor="tool-http-params" hint="JSON object. These are merged into the request query string.">
                <Textarea
                  id="tool-http-params"
                  rows={4}
                  value={httpParams}
                  onChange={(event) => setHttpParams(event.target.value)}
                  className="mono textarea-code"
                  spellCheck={false}
                  placeholder='{"q": "crewvane"}'
                />
              </Field>
              <Field label="Request body" htmlFor="tool-http-body" hint="Optional JSON body. Leave empty for GET-style requests.">
                <Textarea
                  id="tool-http-body"
                  rows={4}
                  value={httpBody}
                  onChange={(event) => setHttpBody(event.target.value)}
                  className="mono textarea-code"
                  spellCheck={false}
                  placeholder='{"limit": 10}'
                />
              </Field>
            </div>
          </section>
        )}

        {implType === 'python' && (
          <section className="tool-impl-config" aria-label="Python configuration">
            <Callout tone="info" icon={ShieldAlert} title="Python runs in the guarded inline sandbox">
              Define <code>def run(args)</code> and return JSON-serialisable data. Network and workspace
              file access are blocked, imports are allow-listed, and timeouts are capped at 30 seconds.
            </Callout>
            <Field
              label="Python source"
              htmlFor="tool-python-code"
              required
              hint="The function receives the validated arguments as one dictionary."
            >
              <Textarea
                id="tool-python-code"
                rows={10}
                value={pythonCode}
                onChange={(event) => setPythonCode(event.target.value)}
                className="mono textarea-code"
                spellCheck={false}
                placeholder={'def run(args):\n    text = str(args.get("text", ""))\n    return {"length": len(text)}'}
              />
            </Field>
          </section>
        )}

        {implType === 'mcp' && (
          <section className="tool-impl-config" aria-label="MCP configuration">
            <div className="tool-impl-config-head">
              <span className="eyebrow">MCP server tool</span>
              <p>Bind this definition to a tool advertised by a registered Model Context Protocol server.</p>
            </div>
            {mcpServersState.loading ? <p className="tool-impl-footnote">Loading MCP servers…</p> : null}
            {mcpServersState.error ? (
              <Callout tone="warning" title="Could not load MCP servers">
                {mcpServersState.error}
              </Callout>
            ) : null}
            {!mcpServersState.loading && !mcpServersState.error && mcpServerItems.length === 0 ? (
              <Callout tone="info" title="No MCP servers are registered">
                Register an MCP server in the backend before configuring an MCP tool.
              </Callout>
            ) : null}
            <div className="form-grid cols-2">
              <Field label="MCP server" htmlFor="tool-mcp-server" required>
                <Select
                  id="tool-mcp-server"
                  value={mcpServerId}
                  onChange={(event) => {
                    setMcpServerId(event.target.value);
                    setMcpDiscovery(null);
                    setMcpDiscoveryError(null);
                  }}
                >
                  <option value="">Choose a server…</option>
                  {mcpServerItems.map((server) => (
                    <option key={server.id} value={server.id}>
                      {server.name} {server.enabled === false ? '(disabled)' : ''}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Remote tool name" htmlFor="tool-mcp-tool" required hint="Select a discovered tool or type the remote name.">
                <div className="tool-mcp-tool-row">
                  <Input
                    id="tool-mcp-tool"
                    value={mcpToolName}
                    onChange={(event) => setMcpToolName(event.target.value)}
                    placeholder="search_documents"
                    className="mono"
                  />
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={() => void discoverMcp()}
                    loading={mcpDiscovering}
                    disabled={!mcpServerId || mcpDiscovering}
                  >
                    Discover
                  </Button>
                </div>
              </Field>
            </div>
            {mcpDiscoveryError ? (
              <Callout tone="warning" title="Could not discover MCP tools">
                {mcpDiscoveryError}
              </Callout>
            ) : null}
            {mcpDiscovery ? (
              <div className="tool-mcp-discovery">
                <div className="tool-mcp-discovery-head">
                  <span className="eyebrow">Discovered from {mcpDiscovery.server_name}</span>
                  <Badge tone="neutral">{mcpDiscovery.count} tools</Badge>
                </div>
                {mcpDiscovery.tools.length === 0 ? (
                  <p className="tool-impl-footnote">This server did not advertise any tools.</p>
                ) : (
                  <div className="tool-mcp-discovery-list">
                    {mcpDiscovery.tools.map((item) => (
                      <button
                        key={item.name}
                        type="button"
                        className={cx('tool-mcp-discovery-item', mcpToolName === item.name && 'is-selected')}
                        onClick={() => setMcpToolName(item.name)}
                      >
                        <span className="mono">{item.name}</span>
                        <span>{item.description || item.title || 'No description provided.'}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ) : null}
          </section>
        )}

        <div className="toggle-row toggle-row-wrap">
          <Toggle checked={requiresApproval} onChange={setRequiresApproval} label="Requires approval" />
          <Toggle checked={enabled} onChange={setEnabled} label="Enabled" />
          {permission !== 'read' || requiresApproval ? (
            <Badge tone={permissionTone(permission)}>Approval-gated: testing shows a notice instead of executing</Badge>
          ) : null}
        </div>
        <Field label="Tags" hint="Press Enter or comma to add.">
          <TagInput value={tags} onChange={setTags} placeholder="search, web…" ariaLabel="Tool tags" />
        </Field>
        <Field label="Input schema" htmlFor="tool-schema" hint="JSON Schema used to validate the arguments passed to this tool.">
          <Textarea
            id="tool-schema"
            rows={6}
            value={inputSchema}
            onChange={(event) => setInputSchema(event.target.value)}
            className="mono textarea-code"
            spellCheck={false}
          />
        </Field>
      </form>
    </Modal>
  );
}

function ToolTestModal({ tool, onClose }: { tool: Tool; onClose: () => void }) {
  const [argsText, setArgsText] = useState('{}');
  const [result, setResult] = useState<ToolTestResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setResult(null);
    const parsed = parseJsonText(argsText, 'Arguments');
    if (!parsed.ok) {
      setError(parsed.error);
      return;
    }
    const value = parsed.value ?? {};
    if (typeof value !== 'object' || Array.isArray(value)) {
      setError('Arguments must be a JSON object.');
      return;
    }
    setBusy(true);
    try {
      const response = await definitions.testTool(tool.id, value as Record<string, unknown>);
      setResult(response);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const approvalRequired = Boolean(
    result &&
      (result.status === 'approval_required' ||
        result.status === 'pending' ||
        result.status === 'pending_approval' ||
        (result.ok === false && result.status && /approval/i.test(String(result.status)))),
  );

  return (
    <Modal
      open
      onClose={onClose}
      size="lg"
      eyebrow="Tool tester"
      title={tool.name || 'Test tool'}
      footer={
        <div className="modal-actions">
          <Button variant="ghost" type="button" onClick={onClose} disabled={busy}>
            Close
          </Button>
          <Button variant="primary" type="submit" form="tool-test-form" icon={Play} loading={busy}>
            Run test
          </Button>
        </div>
      }
    >
      <div className="tool-test-intro">
        <div className="tool-test-badges">
          <Badge tone={permissionTone(tool.permission)}>{permissionLabel(tool.permission)}</Badge>
          {tool.implementation_type ? <Badge tone="neutral">{tool.implementation_type}</Badge> : null}
          {tool.requires_approval ? <Badge tone="warning">Approval required</Badge> : null}
        </div>
        <p className="muted-note">
          {tool.description || 'No description for this tool.'}
        </p>
        {tool.input_schema ? <JsonBlock label="Input schema" value={tool.input_schema} /> : null}
      </div>

      <form id="tool-test-form" className="form-stack" onSubmit={(event) => void run(event)}>
        <Field
          label="Arguments (JSON object)"
          htmlFor="tool-test-args"
          hint="The tester sends these arguments straight to the tool runtime after validating them against the input schema."
        >
          <Textarea
            id="tool-test-args"
            rows={6}
            value={argsText}
            onChange={(event) => setArgsText(event.target.value)}
            className="mono textarea-code"
            spellCheck={false}
            autoFocus
          />
        </Field>
      </form>

      {error ? (
        <Callout tone="danger" title="Test failed">
          {error}
        </Callout>
      ) : null}

      {approvalRequired ? (
        <Callout tone="warning" icon={ShieldAlert} title="Approval required — the tool was not executed">
          {result?.message ||
            'This tool is gated by approval. Start a run to approve its use in context.'}
          {result?.permission ? <div className="callout-meta">Permission: <strong>{permissionLabel(result.permission)}</strong></div> : null}
        </Callout>
      ) : null}

      {result && !approvalRequired ? (
        <div className="tool-test-result">
          <SectionHead
            icon={FlaskConical}
            title="Test result"
            actions={<Badge tone={result.ok === false ? 'danger' : 'success'}>{result.ok === false ? 'Not ok' : result.ok === true ? 'OK' : result.status || 'Response'}</Badge>}
          />
          {result.message ? <p className="muted-note">{result.message}</p> : null}
          <div className="result-panel">
            {result.result !== undefined ? (
              <JsonView value={result.result} />
            ) : (
              <JsonView value={result} />
            )}
          </div>
        </div>
      ) : null}
    </Modal>
  );
}
