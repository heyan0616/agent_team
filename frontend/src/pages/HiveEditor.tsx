import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  ChevronDown,
  Coins,
  FileText,
  FlaskConical,
  Gauge,
  GitBranch,
  LayoutGrid,
  List,
  Plus,
  Save,
  ShieldCheck,
  Trash2,
  Users,
} from 'lucide-react';
import type { Agent, Collection, Hive, HiveInput, ValidationResult } from '../api/types';
import { definitions, errorMessage } from '../api/client';
import { useApi, useDocumentTitle } from '../lib/hooks';
import { useToast } from '../state/AppState';
import {
  Avatar,
  Button,
  Callout,
  ErrorBlock,
  Field,
  Input,
  PageHeader,
  PageLoader,
  SectionHead,
  Select,
  TagInput,
  Textarea,
  Toggle,
} from '../components/ui';
import HiveComb from '../components/HiveComb';
import HiveCanvas from '../components/HiveCanvas';
import ValidationPanel from '../components/ValidationPanel';
import TestRunDialog, { type TestTarget } from '../components/TestRunDialog';
import { isPlainObject, parseJsonText, prettyJson, slugify, cx } from '../lib/format';
import { topologyLabel } from './Hives';

const TOPOLOGIES: Array<{ value: string; title: string; description: string }> = [
  {
    value: 'coordinator',
    title: 'Coordinator-led',
    description: 'A lead agent breaks the goal into tasks, assigns specialists and synthesises the delivered result.',
  },
  {
    value: 'parallel_specialist',
    title: 'Parallel specialists',
    description: 'Specialists work side by side on their own slice of the goal, with no separate planner.',
  },
  {
    value: 'review_debate',
    title: 'Review & debate',
    description: 'Members draft, review and challenge one another until the work holds up.',
  },
  {
    value: 'tournament',
    title: 'Tournament',
    description: 'A bounded knockout: the top-scoring contributions advance and refine until one winner remains.',
  },
  {
    value: 'consensus',
    title: 'Consensus',
    description: 'The team drafts, a reviewer looks for gaps and the team revises until the review passes or the round budget ends.',
  },
  {
    value: 'market',
    title: 'Market',
    description: 'Specialists bid with proposals; the strongest bids are funded for a final round and the best offer wins.',
  },
];

interface CollaborationFields {
  max_rounds: number;
  max_parallel_tasks: number;
  max_tasks: number;
  max_parallel_members: number;
  require_task_acceptance_criteria: boolean;
  review_required: boolean;
  reviewer: string;
  final_aggregator: string;
}

interface BudgetFields {
  max_total_steps: number;
  max_runtime_seconds: number;
  max_model_calls: number;
}

interface HiveFields {
  name: string;
  slug: string;
  description: string;
  category: string;
  status: string;
  tags: string[];
  topology: string;
  coordinator: string;
  members: Array<{ agent: string; responsibility: string }>;
  collaboration: CollaborationFields;
  budget: BudgetFields;
  outputFormat: string;
  requiredSections: string[];
  defaultInputText: string;
}

function defaultHiveFields(): HiveFields {
  return {
    name: '',
    slug: '',
    description: '',
    category: 'general',
    status: 'draft',
    tags: [],
    topology: 'coordinator',
    coordinator: '',
    members: [],
    collaboration: {
      max_rounds: 2,
      max_parallel_tasks: 2,
      max_tasks: 6,
      max_parallel_members: 3,
      require_task_acceptance_criteria: true,
      review_required: true,
      reviewer: '',
      final_aggregator: '',
    },
    budget: { max_total_steps: 24, max_runtime_seconds: 300, max_model_calls: 16 },
    outputFormat: 'markdown',
    requiredSections: ['Executive summary', 'Findings', 'Risks & open questions'],
    defaultInputText: '{}',
  };
}

function fieldsFromHive(hive: Hive): HiveFields {
  const collab = (hive.collaboration ?? {}) as Record<string, unknown>;
  const budget = (hive.budget ?? {}) as Record<string, unknown>;
  const output = (hive.output ?? {}) as Record<string, unknown>;
  const num = (value: unknown, fallback: number) => (typeof value === 'number' && Number.isFinite(value) ? value : fallback);
  return {
    name: hive.name ?? '',
    slug: hive.slug ?? '',
    description: hive.description ?? '',
    category: hive.category ?? 'general',
    status: hive.status ?? 'draft',
    tags: Array.isArray(hive.tags) ? [...hive.tags] : [],
    topology: hive.topology ?? 'coordinator',
    coordinator: hive.coordinator ?? '',
    members: Array.isArray(hive.members)
      ? hive.members.map((member) => ({ agent: member.agent ?? '', responsibility: member.responsibility ?? '' }))
      : [],
    collaboration: {
      max_rounds: num(collab.max_rounds, 2),
      max_parallel_tasks: num(collab.max_parallel_tasks, 2),
      max_tasks: num(collab.max_tasks, 6),
      max_parallel_members: num(collab.max_parallel_members, 3),
      require_task_acceptance_criteria:
        typeof collab.require_task_acceptance_criteria === 'boolean' ? collab.require_task_acceptance_criteria : true,
      review_required: typeof collab.review_required === 'boolean' ? collab.review_required : true,
      reviewer: typeof collab.reviewer === 'string' ? collab.reviewer : '',
      final_aggregator: typeof collab.final_aggregator === 'string' ? collab.final_aggregator : '',
    },
    budget: {
      max_total_steps: num(budget.max_total_steps, 24),
      max_runtime_seconds: num(budget.max_runtime_seconds, 300),
      max_model_calls: num(budget.max_model_calls, 16),
    },
    outputFormat: typeof output.format === 'string' ? output.format : 'markdown',
    requiredSections: Array.isArray(output.required_sections)
      ? output.required_sections.map((section) => String(section))
      : [],
    defaultInputText: prettyJson(hive.default_input ?? {}),
  };
}

export default function HiveEditor() {
  const { id } = useParams<{ id: string }>();
  const isNew = !id || id === 'new';
  const navigate = useNavigate();
  const toast = useToast();

  const [fields, setFields] = useState<HiveFields>(() => defaultHiveFields());
  const [savedSnapshot, setSavedSnapshot] = useState<string>(() => JSON.stringify(defaultHiveFields()));
  const [hydratedId, setHydratedId] = useState<string | null>(null);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [validating, setValidating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [testTarget, setTestTarget] = useState<TestTarget | null>(null);
  const [view, setView] = useState<'canvas' | 'form'>(isNew ? 'form' : 'canvas');
  const [selectedMemberIndex, setSelectedMemberIndex] = useState<number | null>(null);

  useDocumentTitle(isNew ? 'New hive' : fields.name || 'Hive editor');

  const hive = useApi<Hive>(isNew ? null : `/hives/${id}`);
  const agents = useApi<Collection<Agent>>('/agents?limit=500');

  const snapshot = JSON.stringify(fields);
  const dirty = snapshot !== savedSnapshot;
  const hydrated = !isNew && hydratedId === id;

  const agentList = agents.data?.items ?? [];
  const agentBySlug = useMemo(() => {
    const map = new Map<string, Agent>();
    agentList.forEach((agent) => {
      if (agent.slug) map.set(agent.slug, agent);
    });
    return map;
  }, [agentList]);

  useEffect(() => {
    const data = hive.data;
    if (isNew || !data || data.id !== id || hydratedId === data.id) return;
    const next = fieldsFromHive(data);
    setFields(next);
    setSavedSnapshot(JSON.stringify(next));
    setHydratedId(data.id);
    setValidation(null);
    setSaveError(null);
    setView('canvas');
    setSelectedMemberIndex(null);
  }, [hive.data, hydratedId, id, isNew]);

  useEffect(() => {
    setValidation(null);
  }, [snapshot]);

  function patch(value: Partial<HiveFields>) {
    setFields((prev) => ({ ...prev, ...value }));
  }

  function patchCollaboration(value: Partial<CollaborationFields>) {
    setFields((prev) => ({ ...prev, collaboration: { ...prev.collaboration, ...value } }));
  }

  function patchBudget(value: Partial<BudgetFields>) {
    setFields((prev) => ({ ...prev, budget: { ...prev.budget, ...value } }));
  }

  function patchMember(index: number, value: Partial<{ agent: string; responsibility: string }>) {
    setFields((prev) => ({
      ...prev,
      members: prev.members.map((member, i) => (i === index ? { ...member, ...value } : member)),
    }));
  }

  function addMember() {
    setSelectedMemberIndex(fields.members.length);
    setFields((prev) => ({ ...prev, members: [...prev.members, { agent: '', responsibility: '' }] }));
  }

  function removeMember(index: number) {
    setFields((prev) => ({ ...prev, members: prev.members.filter((_, i) => i !== index) }));
    setSelectedMemberIndex((current) => {
      if (current === null || current === index) return null;
      return current > index ? current - 1 : current;
    });
  }

  function switchView(next: 'canvas' | 'form') {
    if (next === view) return;
    setView(next);
    setSelectedMemberIndex(null);
  }

  function numericValue(raw: string): number {
    if (raw === '') return 0;
    const value = Number(raw);
    return Number.isFinite(value) ? value : 0;
  }

  function buildInput(): { ok: true; input: HiveInput } | { ok: false; error: string } {
    if (!fields.name.trim()) return { ok: false, error: 'Give this hive a name.' };
    const parsedDefault = parseJsonText(fields.defaultInputText, 'Default input', false);
    if (!parsedDefault.ok) return { ok: false, error: parsedDefault.error };
    if (!isPlainObject(parsedDefault.value)) return { ok: false, error: 'Default input must be a JSON object.' };

    const c = fields.collaboration;
    if (c.max_rounds < 1) return { ok: false, error: 'Max review rounds must be at least 1.' };
    if (c.max_tasks < 1) return { ok: false, error: 'Max tasks must be at least 1.' };
    if (c.max_parallel_tasks < 1) return { ok: false, error: 'Max parallel tasks must be at least 1.' };
    if (c.max_parallel_members < 1) return { ok: false, error: 'Max parallel members must be at least 1.' };
    const b = fields.budget;
    if (b.max_total_steps < 1) return { ok: false, error: 'Budget max total steps must be at least 1.' };
    if (b.max_runtime_seconds < 1) return { ok: false, error: 'Budget max runtime must be at least 1 second.' };
    if (b.max_model_calls < 1) return { ok: false, error: 'Budget max model calls must be at least 1.' };

    const members: Array<{ agent: string; responsibility: string }> = [];
    for (let i = 0; i < fields.members.length; i += 1) {
      const agent = fields.members[i].agent.trim();
      const responsibility = fields.members[i].responsibility.trim();
      if (!agent) {
        if (responsibility) {
          return { ok: false, error: `Member ${i + 1} has a responsibility but no agent slug.` };
        }
        continue;
      }
      members.push({ agent, responsibility });
    }
    if (fields.topology === 'coordinator' && !fields.coordinator.trim()) {
      return { ok: false, error: 'Coordinator-led hives need a coordinator agent slug. Choose another topology or add one.' };
    }

    return {
      ok: true,
      input: {
        name: fields.name.trim(),
        slug: fields.slug.trim() || slugify(fields.name),
        description: fields.description.trim(),
        category: fields.category.trim() || 'general',
        mode: 'hive',
        status: fields.status,
        tags: fields.tags,
        topology: fields.topology,
        coordinator: fields.coordinator.trim() || null,
        members,
        collaboration: {
          max_rounds: c.max_rounds,
          max_parallel_tasks: c.max_parallel_tasks,
          max_tasks: c.max_tasks,
          max_parallel_members: c.max_parallel_members,
          require_task_acceptance_criteria: c.require_task_acceptance_criteria,
          review_required: c.review_required,
          reviewer: c.reviewer.trim() || null,
          final_aggregator: c.final_aggregator.trim() || null,
        },
        budget: {
          max_total_steps: b.max_total_steps,
          max_runtime_seconds: b.max_runtime_seconds,
          max_model_calls: b.max_model_calls,
        },
        output: {
          format: fields.outputFormat,
          required_sections: fields.requiredSections.map((section) => section.trim()).filter(Boolean),
        },
        default_input: parsedDefault.value,
      },
    };
  }

  async function handleSave() {
    const built = buildInput();
    if (!built.ok) {
      setSaveError(built.error);
      toast.error(built.error);
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      if (isNew) {
        const created = await definitions.createHive(built.input);
        toast.success(`Hive “${created.name || built.input.name}” created.`);
        setSavedSnapshot(snapshot);
        navigate(`/hives/${created.id}`, { replace: true });
      } else {
        const updated = await definitions.updateHive(id as string, built.input);
        setSavedSnapshot(snapshot);
        toast.success(`Hive saved${updated.version ? ` · v${updated.version}` : ''}.`);
        hive.reload();
      }
    } catch (err) {
      const message = errorMessage(err);
      setSaveError(message);
      toast.error(message);
    } finally {
      setSaving(false);
    }
  }

  async function handleValidate() {
    if (isNew) {
      toast.info('Save the hive first, then validate it.');
      return;
    }
    if (dirty) {
      toast.info('Save your changes first — validation checks the saved version.');
      return;
    }
    setValidating(true);
    try {
      const result = await definitions.validateHive(id as string);
      setValidation(result);
      if (result.valid) toast.success('Validation passed.');
      else toast.error('Validation found issues. See the panel above.');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setValidating(false);
    }
  }

  function openTestRun() {
    if (isNew || !id) {
      toast.info('Save the hive first, then test-run it.');
      return;
    }
    const parsedDefault = parseJsonText(fields.defaultInputText, 'Default input', false);
    if (!parsedDefault.ok || !isPlainObject(parsedDefault.value)) {
      toast.error(parsedDefault.ok ? 'Default input must be a JSON object.' : parsedDefault.error);
      return;
    }
    const task = typeof parsedDefault.value.task === 'string' ? parsedDefault.value.task : undefined;
    setTestTarget({ id, name: fields.name.trim() || 'Hive', task, input: parsedDefault.value });
  }

  if (!isNew && !hydrated) {
    if (hive.error && !hive.loading) {
      return (
        <div className="editor-page">
          <Link to="/hives" className="back-link">
            <ArrowLeft size={15} aria-hidden="true" /> Back to hives
          </Link>
          <ErrorBlock message={hive.error} onRetry={hive.reload} title="Could not load this hive" />
        </div>
      );
    }
    return <PageLoader label="Loading hive…" />;
  }

  const title = isNew ? 'New hive' : fields.name.trim() || 'Hive editor';
  const namedMembers = fields.members.filter((member) => member.agent.trim());

  return (
    <div className="editor-page hive-editor-page">
      <Link to="/hives" className="back-link">
        <ArrowLeft size={15} aria-hidden="true" /> Back to hives
      </Link>

      <PageHeader
        eyebrow={isNew ? 'Hive builder' : 'Hive editor'}
        title={title}
        description="Assemble an AI team: the members, who coordinates them, how they review each other, and the budget they must stay within."
        actions={
          <>
            <Button
              variant="secondary"
              icon={ShieldCheck}
              loading={validating}
              onClick={() => void handleValidate()}
              title={isNew ? 'Save the hive before validating' : dirty ? 'Save your changes before validating' : 'Validate the saved hive'}
            >
              Validate
            </Button>
            <Button
              variant="secondary"
              icon={FlaskConical}
              onClick={openTestRun}
              disabled={isNew}
              title={isNew ? 'Save the hive before test-running' : 'Start a test run with the saved hive'}
            >
              Test run
            </Button>
            <Button variant="primary" icon={Save} loading={saving} onClick={() => void handleSave()}>
              {isNew ? 'Create hive' : 'Save changes'}
            </Button>
          </>
        }
      />

      {(dirty || isNew) && (
        <div className="editor-status-row">
          <span className="editor-dirty-badge">● Unsaved changes</span>
          {!isNew && dirty ? (
            <span className="muted small">Validate and Test run use the last saved version — save first to check your edits.</span>
          ) : (
            <span className="muted small">Configure the team below, then create the hive.</span>
          )}
        </div>
      )}

      {hive.error && hydrated ? (
        <Callout tone="warning" title="Could not refresh hive">
          {hive.error}{' '}
          <button type="button" className="link-button" onClick={hive.reload}>
            Try again
          </button>
        </Callout>
      ) : null}

      {!isNew && !dirty ? (
        <div className="editor-meta-row">
          <span className="mono chip">{id}</span>
          <span className="muted small">
            v{hive.data?.version ?? 1}
            {hive.data?.updated_at ? ` · Updated ${hive.data.updated_at ? new Date(hive.data.updated_at).toLocaleString() : ''}` : ''}
          </span>
        </div>
      ) : null}

      {saveError ? (
        <Callout tone="danger" title="Could not save hive">
          {saveError}
        </Callout>
      ) : null}

      {validation ? <ValidationPanel result={validation} /> : null}

      <div className="view-tabs" role="tablist" aria-label="Hive editor view">
        <button
          type="button"
          role="tab"
          aria-selected={view === 'canvas'}
          className={cx('view-tab', view === 'canvas' && 'is-active')}
          onClick={() => switchView('canvas')}
        >
          <LayoutGrid size={15} aria-hidden="true" /> Canvas
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={view === 'form'}
          className={cx('view-tab', view === 'form' && 'is-active')}
          onClick={() => switchView('form')}
        >
          <List size={15} aria-hidden="true" /> Form editor
        </button>
      </div>

      {view === 'form' ? (
      <div className="hive-editor-layout">
        <div className="hive-editor-main">
          <section className="panel editor-panel">
            <SectionHead icon={Users} title="Details" hint="How this team is named and organised in the hive library." />
            <div className="form-grid two">
              <Field label="Name" htmlFor="hive-name" required>
                <Input
                  id="hive-name"
                  value={fields.name}
                  placeholder="e.g. Product launch crew"
                  onChange={(e) => patch({ name: e.target.value })}
                />
              </Field>
              <Field label="Slug" htmlFor="hive-slug" hint="Leave empty to generate it from the name.">
                <Input
                  id="hive-slug"
                  value={fields.slug}
                  placeholder="product-launch-crew"
                  onChange={(e) => patch({ slug: e.target.value })}
                />
              </Field>
            </div>
            <div className="form-grid three">
              <Field label="Category" htmlFor="hive-category">
                <Input
                  id="hive-category"
                  value={fields.category}
                  placeholder="general"
                  onChange={(e) => patch({ category: e.target.value })}
                />
              </Field>
              <Field label="Status" htmlFor="hive-status" hint="Published hives are ready to run.">
                <Select id="hive-status" value={fields.status} onChange={(e) => patch({ status: e.target.value })}>
                  <option value="draft">Draft</option>
                  <option value="published">Published</option>
                  <option value="archived">Archived</option>
                </Select>
              </Field>
              <Field label="Version" hint="Managed by the server.">
                <Input value={isNew ? '—' : `v${hive.data?.version ?? 1}`} readOnly disabled />
              </Field>
            </div>
            <Field label="Description" htmlFor="hive-description" hint="What is this team for? Who is it going to help?">
              <Textarea
                id="hive-description"
                rows={3}
                value={fields.description}
                placeholder="A five-agent crew that plans, researches, writes and reviews a launch page end to end…"
                onChange={(e) => patch({ description: e.target.value })}
              />
            </Field>
            <Field label="Tags" hint="Used for filtering and discovery.">
              <TagInput value={fields.tags} onChange={(tags) => patch({ tags })} placeholder="e.g. launch, marketing" />
            </Field>
          </section>

          <section className="panel editor-panel">
            <SectionHead
              icon={GitBranch}
              title="Topology & coordinator"
              hint="Topology decides how work flows between agents. It is a promise about collaboration, not a layout."
            />
            <div className="topology-picker" role="radiogroup" aria-label="Hive topology">
              {TOPOLOGIES.map((option) => {
                const selected = fields.topology === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    className={cx('topology-option', selected && 'is-selected')}
                    onClick={() => patch({ topology: option.value })}
                  >
                    <span className="topology-radio" aria-hidden="true">
                      {selected ? <span className="topology-radio-dot" /> : null}
                    </span>
                    <span className="topology-option-body">
                      <strong>{option.title}</strong>
                      <span>{option.description}</span>
                    </span>
                  </button>
                );
              })}
            </div>
            <Field
              label="Coordinator agent"
              htmlFor="hive-coordinator"
              required={fields.topology === 'coordinator'}
              hint={
                fields.topology === 'coordinator'
                  ? 'Required for coordinator-led hives — the coordinator plans tasks, assigns them and synthesises the final output.'
                  : 'Optional for this topology. Use an agent slug from the registry.'
              }
            >
              <Input
                id="hive-coordinator"
                list="hive-agent-options"
                value={fields.coordinator}
                placeholder="e.g. lead-researcher"
                onChange={(e) => patch({ coordinator: e.target.value })}
              />
            </Field>
            {fields.coordinator.trim() && agents.data && !agentBySlug.has(fields.coordinator.trim()) ? (
              <p className="member-warning">No agent in the registry uses the slug “{fields.coordinator.trim()}”. Validation will flag it.</p>
            ) : null}
            <p className="variant-hint">
              <ChevronDown size={13} aria-hidden="true" /> Tip: the coordinator can also be one of the specialists below.
            </p>
          </section>

          <section className="panel editor-panel">
            <SectionHead
              icon={Users}
              title="Members"
              hint="Each member references an agent by slug plus the responsibility they own. Add at least one specialist."
              actions={
                <Button variant="secondary" size="sm" icon={Plus} onClick={addMember}>
                  Add member
                </Button>
              }
            />
            {fields.members.length === 0 ? (
              <div className="member-empty">
                <Users size={22} aria-hidden="true" />
                <div>
                  <strong>No members yet</strong>
                  <p className="muted small">
                    Add the specialists who will do the work. A hive with no members is still saved as a draft, but validation will
                    flag it.
                  </p>
                </div>
                <Button variant="secondary" icon={Plus} onClick={addMember}>
                  Add member
                </Button>
              </div>
            ) : (
              <div className="member-list">
                {fields.members.map((member, index) => {
                  const slug = member.agent.trim();
                  const known = Boolean(slug) && agentBySlug.has(slug);
                  const unknown = Boolean(slug) && Boolean(agents.data) && !known;
                  const agent = known ? agentBySlug.get(slug) : undefined;
                  return (
                    <div className="member-row" key={index}>
                      <div className="member-row-avatar">
                        <Avatar name={slug || `Member ${index + 1}`} color={agent?.avatar?.color} size="sm" />
                      </div>
                      <Field
                        label="Agent slug"
                        htmlFor={`hive-member-${index}-agent`}
                        hint={unknown ? 'No agent found with this slug' : undefined}
                      >
                        <Input
                          id={`hive-member-${index}-agent`}
                          list="hive-agent-options"
                          value={member.agent}
                          placeholder="researcher"
                          onChange={(e) => patchMember(index, { agent: e.target.value })}
                        />
                      </Field>
                      <Field label="Responsibility" htmlFor={`hive-member-${index}-responsibility`}>
                        <Input
                          id={`hive-member-${index}-responsibility`}
                          value={member.responsibility}
                          placeholder="e.g. Research competitors and summarise the top five"
                          onChange={(e) => patchMember(index, { responsibility: e.target.value })}
                        />
                      </Field>
                      <button
                        type="button"
                        className={cx('icon-btn', 'danger', 'member-remove')}
                        onClick={() => removeMember(index)}
                        title="Remove member"
                        aria-label={`Remove member ${member.agent || index + 1}`}
                      >
                        <Trash2 size={15} aria-hidden="true" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
            <datalist id="hive-agent-options">
              {agentList.map((agent) => (
                <option key={agent.id} value={agent.slug ?? ''}>
                  {agent.name}
                </option>
              ))}
            </datalist>
            {agentList.length > 0 ? (
              <p className="variant-hint">
                <Users size={13} aria-hidden="true" /> {agentList.length} agents available in the registry.
                {agentList.filter((agent) => agent.enabled !== false).length < agentList.length
                  ? ' Disabled agents will be flagged by validation.'
                  : ''}
              </p>
            ) : null}
          </section>

          <section className="panel editor-panel">
            <SectionHead
              icon={ShieldCheck}
              title="Collaboration & review"
              hint="Limits for the team's working session: how many rounds, tasks and parallel members it may use."
            />
            <div className="form-grid four">
              <Field label="Max review rounds" htmlFor="hive-max-rounds" hint="At least 1.">
                <Input
                  id="hive-max-rounds"
                  type="number"
                  min={1}
                  value={fields.collaboration.max_rounds}
                  onChange={(e) => patchCollaboration({ max_rounds: numericValue(e.target.value) })}
                />
              </Field>
              <Field label="Max tasks" htmlFor="hive-max-tasks" hint="Total tasks per run.">
                <Input
                  id="hive-max-tasks"
                  type="number"
                  min={1}
                  value={fields.collaboration.max_tasks}
                  onChange={(e) => patchCollaboration({ max_tasks: numericValue(e.target.value) })}
                />
              </Field>
              <Field label="Parallel tasks" htmlFor="hive-max-parallel-tasks" hint="At least 1.">
                <Input
                  id="hive-max-parallel-tasks"
                  type="number"
                  min={1}
                  value={fields.collaboration.max_parallel_tasks}
                  onChange={(e) => patchCollaboration({ max_parallel_tasks: numericValue(e.target.value) })}
                />
              </Field>
              <Field label="Parallel members" htmlFor="hive-max-parallel-members" hint="At least 1.">
                <Input
                  id="hive-max-parallel-members"
                  type="number"
                  min={1}
                  value={fields.collaboration.max_parallel_members}
                  onChange={(e) => patchCollaboration({ max_parallel_members: numericValue(e.target.value) })}
                />
              </Field>
            </div>

            <div className="toggle-list">
              <div className="toggle-row">
                <Toggle
                  id="hive-review-required"
                  checked={fields.collaboration.review_required}
                  onChange={(next) => patchCollaboration({ review_required: next })}
                  label="Require a review pass before delivery"
                />
                <p className="field-hint">
                  When on, tasks go through review and get a verdict before they count as done. Turn it off only for teams that
                  never need a second pair of eyes.
                </p>
              </div>
              <div className="toggle-row">
                <Toggle
                  id="hive-acceptance"
                  checked={fields.collaboration.require_task_acceptance_criteria}
                  onChange={(next) => patchCollaboration({ require_task_acceptance_criteria: next })}
                  label="Require acceptance criteria on tasks"
                />
                <p className="field-hint">Every delegated task must say how it will be judged as done.</p>
              </div>
            </div>

            <div className="form-grid two">
              <Field label="Reviewer agent" htmlFor="hive-reviewer" hint="Optional. Falls back to the coordinator or a team member.">
                <Input
                  id="hive-reviewer"
                  list="hive-agent-options"
                  value={fields.collaboration.reviewer}
                  placeholder="e.g. quality-reviewer"
                  onChange={(e) => patchCollaboration({ reviewer: e.target.value })}
                />
              </Field>
              <Field label="Final aggregator" htmlFor="hive-final-aggregator" hint="Optional. Who assembles the final answer from all task results?">
                <Input
                  id="hive-final-aggregator"
                  list="hive-agent-options"
                  value={fields.collaboration.final_aggregator}
                  placeholder="e.g. lead-researcher"
                  onChange={(e) => patchCollaboration({ final_aggregator: e.target.value })}
                />
              </Field>
            </div>
            {fields.collaboration.review_required ? (
              <p className="variant-hint">
                <ShieldCheck size={13} aria-hidden="true" /> The review loop can run up to {fields.collaboration.max_rounds}{' '}
                {fields.collaboration.max_rounds === 1 ? 'round' : 'rounds'} before the run stops for a human decision.
              </p>
            ) : null}
          </section>

          <section className="panel editor-panel">
            <SectionHead icon={Coins} title="Budget" hint="Hard ceilings for a single run. The run stops if it would exceed any of these." />
            <div className="form-grid three">
              <Field label="Max total steps" htmlFor="hive-max-total-steps" hint="Every planner, task, review and synthesis step counts.">
                <Input
                  id="hive-max-total-steps"
                  type="number"
                  min={1}
                  value={fields.budget.max_total_steps}
                  onChange={(e) => patchBudget({ max_total_steps: numericValue(e.target.value) })}
                />
              </Field>
              <Field label="Max runtime (seconds)" htmlFor="hive-max-runtime" hint="Wall-clock ceiling for the whole run.">
                <Input
                  id="hive-max-runtime"
                  type="number"
                  min={1}
                  value={fields.budget.max_runtime_seconds}
                  onChange={(e) => patchBudget({ max_runtime_seconds: numericValue(e.target.value) })}
                />
              </Field>
              <Field label="Max model calls" htmlFor="hive-max-model-calls" hint="Needs at least 2 to delegate and synthesise.">
                <Input
                  id="hive-max-model-calls"
                  type="number"
                  min={1}
                  value={fields.budget.max_model_calls}
                  onChange={(e) => patchBudget({ max_model_calls: numericValue(e.target.value) })}
                />
              </Field>
            </div>
            <p className="variant-hint">
              <Gauge size={13} aria-hidden="true" /> Usage is tracked in the run's HIVE Mission room, alongside task progress and
              review rounds.
            </p>
          </section>

          <section className="panel editor-panel">
            <SectionHead icon={FileText} title="Output" hint="The shape the synthesised deliverable should take." />
            <div className="form-grid two">
              <Field label="Format" htmlFor="hive-output-format" hint="Markdown is best for narrative deliverables.">
                <Select
                  id="hive-output-format"
                  value={fields.outputFormat}
                  onChange={(e) => patch({ outputFormat: e.target.value })}
                >
                  <option value="markdown">Markdown</option>
                  <option value="text">Plain text</option>
                  <option value="json">JSON</option>
                </Select>
              </Field>
              <Field label="Required sections" htmlFor="hive-required-sections" hint="Press Enter or comma to add a section.">
                <TagInput
                  id="hive-required-sections"
                  value={fields.requiredSections}
                  onChange={(requiredSections) => patch({ requiredSections })}
                  placeholder="e.g. Executive summary"
                />
              </Field>
            </div>
            <p className="variant-hint">
              <FileText size={13} aria-hidden="true" /> Leave empty to let the synthesis use its own structure. Validation warns when no
              required sections are configured.
            </p>
          </section>

          <section className="panel editor-panel">
            <SectionHead icon={FileText} title="Default input" hint="JSON sent to the team when a run starts without a custom input." />
            <Field
              label="default_input"
              htmlFor="hive-default-input"
              hint='Use a "task" string so the launcher and templates can prefill the task field.'
            >
              <Textarea
                id="hive-default-input"
                className="code-textarea"
                rows={6}
                spellCheck={false}
                value={fields.defaultInputText}
                onChange={(e) => patch({ defaultInputText: e.target.value })}
              />
            </Field>
          </section>
        </div>

        <aside className="hive-editor-side">
          <section className="panel hive-snapshot">
            <SectionHead icon={Users} title="Team snapshot" />
            <HiveComb members={namedMembers} className="hive-comb-snapshot" />
            <div className="snapshot-rows">
              <div className="snapshot-row">
                <span>Topology</span>
                <strong>{topologyLabel(fields.topology)}</strong>
              </div>
              <div className="snapshot-row">
                <span>Coordinator</span>
                <strong>{fields.coordinator.trim() || '—'}</strong>
              </div>
              <div className="snapshot-row">
                <span>Review loop</span>
                <strong>
                  {fields.collaboration.review_required ? `Yes · ${fields.collaboration.max_rounds} rounds` : 'Off'}
                </strong>
              </div>
              <div className="snapshot-row">
                <span>Task budget</span>
                <strong>{fields.collaboration.max_tasks} tasks</strong>
              </div>
              <div className="snapshot-row">
                <span>Runtime budget</span>
                <strong>{fields.budget.max_runtime_seconds}s</strong>
              </div>
            </div>
            <p className="variant-hint">
              The snapshot is a preview of what you have typed. Save, then validate to have the backend check the team against the
              agent registry.
            </p>
          </section>

          <Callout tone="info" title="Test runs don't publish changes">
            A test run starts a normal HIVE run with the saved definition. You can watch the mission room, review rounds and budget
            usage live — nothing about the hive definition changes.
          </Callout>

          <section className="panel hive-help">
            <h3>How a hive reaches an answer</h3>
            <ol className="hive-help-steps">
              <li>
                <strong>Plan.</strong> The coordinator reads the goal and breaks it into tasks.
              </li>
              <li>
                <strong>Assign.</strong> Each task references an agent and a responsibility; parallel work runs side by side.
              </li>
              <li>
                <strong>Review.</strong> Results go through review rounds until they pass or limits are hit.
              </li>
              <li>
                <strong>Synthesise.</strong> The final answer follows the required sections, with open issues called out.
              </li>
            </ol>
          </section>
        </aside>
      </div>
      ) : (
        <HiveCanvas
          members={fields.members}
          coordinator={fields.coordinator}
          reviewer={fields.collaboration.review_required ? fields.collaboration.reviewer : ''}
          topologyName={topologyLabel(fields.topology)}
          agents={agentList}
          selectedIndex={selectedMemberIndex}
          onSelect={setSelectedMemberIndex}
          onAddMember={addMember}
          onPatchMember={patchMember}
          onRemoveMember={removeMember}
          onOpenForm={() => switchView('form')}
        />
      )}

      <div className="editor-footer">
        <Link to="/hives" className="btn btn-ghost">
          Cancel
        </Link>
        <div className="editor-footer-actions">
          <Button variant="primary" icon={Save} loading={saving} onClick={() => void handleSave()}>
            {isNew ? 'Create hive' : 'Save changes'}
          </Button>
        </div>
      </div>

      <TestRunDialog open={Boolean(testTarget)} kind="hive" target={testTarget} onClose={() => setTestTarget(null)} />
    </div>
  );
}
