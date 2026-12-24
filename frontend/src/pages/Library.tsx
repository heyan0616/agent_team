import { useMemo, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  BookOpen,
  FlaskConical,
  Play,
  Pencil,
  Plus,
  Search,
  SearchX,
  ShieldAlert,
  Sparkles,
  Trash2,
  Wrench,
} from 'lucide-react';
import type { Collection, Skill, SkillInput, Tool, ToolInput, ToolTestResponse } from '../api/types';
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
      [skill.name, skill.slug, skill.description, skill.category, skill.instructions, ...(skill.tags ?? [])]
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
                  {(skill.tags ?? []).slice(0, 3).map((tag) => (
                    <Tag key={tag}>{tag}</Tag>
                  ))}
                </div>
                {skill.instructions ? (
                  <p className="cap-excerpt">{skill.instructions.slice(0, 160)}{skill.instructions.length > 160 ? '…' : ''}</p>
                ) : null}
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
        <SkillEditorModal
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

/* ------------------------------------------------------------------ skills */

function SkillEditorModal({
  skill,
  onClose,
  onSaved,
}: {
  skill: Skill | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const editing = Boolean(skill);
  const [name, setName] = useState(skill?.name ?? '');
  const [slug, setSlug] = useState(skill?.slug ?? '');
  const [description, setDescription] = useState(skill?.description ?? '');
  const [category, setCategory] = useState(skill?.category ?? 'general');
  const [version, setVersion] = useState(skill?.version ?? '1.0.0');
  const [instructions, setInstructions] = useState(skill?.instructions ?? '');
  const [tags, setTags] = useState<string[]>(skill?.tags ?? []);
  const [enabled, setEnabled] = useState(skill?.enabled !== false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (!name.trim()) {
      setError('A skill name is required.');
      return;
    }
    const input: SkillInput = {
      slug: slug.trim() || slugify(name),
      name: name.trim(),
      description: description.trim(),
      category: category.trim() || 'general',
      version: version.trim() || '1.0.0',
      tags,
      instructions,
      references: skill?.references ?? [],
      scripts: skill?.scripts ?? [],
      compatible_agent_types: skill?.compatible_agent_types ?? [],
      enabled,
    };
    setBusy(true);
    try {
      if (editing && skill) await definitions.updateSkill(skill.id, input);
      else await definitions.createSkill(input);
      toast.success(editing ? 'Skill updated.' : `Skill “${input.name}” created.`);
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
      size="lg"
      eyebrow={editing ? 'Edit capability' : 'New capability'}
      title={editing ? `Edit skill` : 'Create a skill'}
      footer={
        <div className="modal-actions">
          <Button variant="ghost" type="button" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" type="submit" form="skill-form" loading={busy}>
            {editing ? 'Save skill' : 'Create skill'}
          </Button>
        </div>
      }
    >
      <form id="skill-form" className="form-stack" onSubmit={(event) => void submit(event)}>
        {error ? (
          <Callout tone="danger" title="Could not save skill">
            {error}
          </Callout>
        ) : null}
        <div className="form-grid cols-2">
          <Field label="Name" htmlFor="skill-name" required>
            <Input
              id="skill-name"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                if (!editing && !slug) {
                  /* slug is derived on submit when left blank */
                }
              }}
              placeholder="e.g. Competitor Research"
              autoFocus
            />
          </Field>
          <Field label="Slug" htmlFor="skill-slug" hint="Leave blank to derive it from the name.">
            <Input id="skill-slug" value={slug} onChange={(event) => setSlug(event.target.value)} placeholder="competitor-research" className="mono" />
          </Field>
          <Field label="Category" htmlFor="skill-category">
            <Input id="skill-category" value={category} onChange={(event) => setCategory(event.target.value)} placeholder="research" />
          </Field>
          <Field label="Version" htmlFor="skill-version">
            <Input id="skill-version" value={version} onChange={(event) => setVersion(event.target.value)} placeholder="1.0.0" />
          </Field>
        </div>
        <Field label="Description" htmlFor="skill-description" hint="One or two lines shown in the capability library.">
          <Textarea
            id="skill-description"
            rows={2}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="What this skill helps an agent do."
          />
        </Field>
        <Field label="Instructions" htmlFor="skill-instructions" hint="The playbook an agent follows when this skill is attached.">
          <Textarea
            id="skill-instructions"
            rows={7}
            value={instructions}
            onChange={(event) => setInstructions(event.target.value)}
            placeholder={'1. Clarify the goal…\n2. Gather evidence…\n3. Return a structured answer…'}
            className="mono textarea-code"
          />
        </Field>
        <Field label="Tags" hint="Press Enter or comma to add.">
          <TagInput value={tags} onChange={setTags} placeholder="research, analysis…" ariaLabel="Skill tags" />
        </Field>
        <div className="toggle-row">
          <Toggle checked={enabled} onChange={setEnabled} label="Enabled" />
          <span className="muted-note muted-note-sm">
            {editing ? 'Changes apply to future runs that use this skill.' : 'Disabled skills stay in the library but are not offered to agents.'}
          </span>
        </div>
      </form>
    </Modal>
  );
}

/* ------------------------------------------------------------------- tools */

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
  const [config, setConfig] = useState(prettyJson(tool?.config ?? {}));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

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
    const parsedConfig = parseJsonText(config, 'Config');
    if (!parsedConfig.ok) {
      setError(parsedConfig.error);
      return;
    }
    if (parsedConfig.value !== null && !(typeof parsedConfig.value === 'object' && !Array.isArray(parsedConfig.value))) {
      setError('Config must be a JSON object.');
      return;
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
    const input: ToolInput = {
      slug: slug.trim() || slugify(name),
      name: name.trim(),
      description: description.trim(),
      category: category.trim() || 'general',
      version: version.trim() || '1.0.0',
      implementation_type: implType,
      handler: handler.trim(),
      input_schema: (parsedSchema.value ?? {}) as Record<string, unknown>,
      output_schema: tool?.output_schema ?? null,
      config: (parsedConfig.value ?? {}) as Record<string, unknown>,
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
        <div className="form-grid cols-2">
          <Field label="Implementation" htmlFor="tool-impl">
            <Select id="tool-impl" value={implType} onChange={(event) => setImplType(event.target.value)}>
              {IMPLEMENTATIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Handler" htmlFor="tool-handler" hint="Builtin handler name understood by the backend tool runtime.">
            <Input id="tool-handler" value={handler} onChange={(event) => setHandler(event.target.value)} placeholder="web_search" className="mono" />
          </Field>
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
        <Field label="Config" htmlFor="tool-config" hint="JSON object of static tool configuration. Keep secrets in the backend config files.">
          <Textarea
            id="tool-config"
            rows={4}
            value={config}
            onChange={(event) => setConfig(event.target.value)}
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
