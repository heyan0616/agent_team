import { useMemo, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  BookOpen,
  Bot,
  Copy,
  FlaskConical,
  Pencil,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wrench,
} from 'lucide-react';
import type { Agent, AgentInput, Collection, Skill, Tool } from '../api/types';
import { definitions, errorMessage } from '../api/client';
import { useApi, useDocumentTitle } from '../lib/hooks';
import { cx, formatDateTime, timeAgo } from '../lib/format';
import {
  Avatar,
  Badge,
  Button,
  Callout,
  CopyButton,
  ErrorBlock,
  LinkButton,
  MetaItem,
  Modal,
  PageHeader,
  PageLoader,
  StatusBadge,
  Tag,
} from '../components/ui';
import AgentForm from '../components/AgentForm';
import DeleteDialog from '../components/DeleteDialog';
import TestRunDialog from '../components/TestRunDialog';
import { useToast } from '../state/AppState';

interface NameLite {
  id?: string;
  slug?: string;
  name?: string;
}

export default function AgentDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const toast = useToast();
  const path = id; // route is /agents/:id (and /agents/new is handled by Agents)
  const { data: agent, error, loading, reload } = useApi<Agent>(path ? `/agents/${path}` : null);
  const [editOpen, setEditOpen] = useState(false);
  const [testOpen, setTestOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [dupBusy, setDupBusy] = useState(false);
  useDocumentTitle(agent?.name ? `${agent.name} · Agent` : 'Agent');

  const skills = useApi<Collection<Skill>>('/skills?limit=200');
  const tools = useApi<Collection<Tool>>('/tools?limit=200');

  const nameFor = (kind: 'skill' | 'tool', value: string) => {
    const items: NameLite[] = (kind === 'skill' ? skills.data?.items : tools.data?.items) ?? [];
    const found = items.find((item) => item.id === value || item.slug === value || item.name === value);
    return found?.name || value;
  };

  const duplicate = async () => {
    if (!agent) return;
    setDupBusy(true);
    try {
      const copy = await definitions.duplicateAgent(agent.id);
      toast.success(`Duplicated “${agent.name}” as “${copy.name || 'a new agent'}”.`);
      navigate(`/agents/${copy.id}`);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setDupBusy(false);
    }
  };

  const handleUpdate = async (input: AgentInput) => {
    if (!agent) return;
    await definitions.updateAgent(agent.id, input);
    toast.success('Agent updated');
    setEditOpen(false);
    reload();
  };

  const prompt = agent?.system_prompt?.trim() ?? '';
  const persona = agent?.persona;
  const execution = agent?.execution_policy ?? {};
  const context = agent?.context_policy ?? {};
  const toolPolicy = agent?.tool_policy ?? {};
  const memory = agent?.memory_policy ?? {};
  const quality = agent?.quality_gate ?? {};
  const qualityEnabled = Object.keys(quality).length > 0 && quality.enabled !== false;
  const constraints = useMemo(
    () =>
      [
        execution.max_steps !== undefined ? `Up to ${execution.max_steps} steps` : null,
        execution.max_tool_calls !== undefined ? `${execution.max_tool_calls} tool calls max` : null,
        execution.timeout_seconds !== undefined ? `${execution.timeout_seconds}s timeout` : null,
        toolPolicy.default_permission ? `Tools: ${toolPolicy.default_permission}` : null,
      ].filter((value): value is string => Boolean(value)),
    [execution.max_steps, execution.max_tool_calls, execution.timeout_seconds, toolPolicy.default_permission],
  );

  if (loading && !agent) {
    return (
      <div className="page agent-detail-page">
        <PageLoader label="Loading agent…" />
      </div>
    );
  }

  if (error && !agent) {
    return (
      <div className="page agent-detail-page">
        <Link to="/agents" className="text-link back-link">
          <ArrowLeft size={14} aria-hidden="true" /> All agents
        </Link>
        <ErrorBlock message={error} onRetry={reload} title="Could not load this agent" />
      </div>
    );
  }

  if (!agent) {
    return (
      <div className="page agent-detail-page">
        <Link to="/agents" className="text-link back-link">
          <ArrowLeft size={14} aria-hidden="true" /> All agents
        </Link>
        <ErrorBlock message="This agent may have been deleted or its id is no longer valid." title="Agent not found" />
      </div>
    );
  }

  const skillList = agent.skills ?? [];
  const toolList = agent.tools ?? [];
  const tags = agent.tags ?? [];
  const policyRows: Array<{ label: string; value: ReactNode }> = [
    { label: 'Default tool permission', value: toolPolicy.default_permission || 'inherit' },
    { label: 'Approval required for', value: toolPolicy.require_approval_for?.length ? toolPolicy.require_approval_for.join(', ') : '—' },
    { label: 'Denied permissions', value: toolPolicy.denied_permissions?.length ? toolPolicy.denied_permissions.join(', ') : '—' },
    { label: 'Max steps', value: execution.max_steps ?? '—' },
    { label: 'Max tool calls', value: execution.max_tool_calls ?? '—' },
    { label: 'Timeout (seconds)', value: execution.timeout_seconds ?? '—' },
    { label: 'Include goal', value: context.include_goal === false ? 'No' : 'Yes' },
    { label: 'Include shared artifacts', value: context.include_shared_artifacts === false ? 'No' : 'Yes' },
    { label: 'Include user constraints', value: context.include_user_constraints === false ? 'No' : 'Yes' },
    { label: 'Max input chars', value: context.max_input_chars ?? '—' },
    {
      label: 'Fallback profiles',
      value: agent.fallback_profiles?.length ? agent.fallback_profiles.join(', ') : '—',
    },
    {
      label: 'Memory namespace',
      value: memory.namespace ? `${memory.namespace}${memory.enabled === false ? ' (disabled)' : ''}` : 'Stateless',
    },
    { label: 'Memory recall limit', value: memory.recall_limit ?? 'Default (5)' },
    { label: 'Memory retention', value: memory.retention ?? 'Default (20)' },
    { label: 'Memory chars', value: memory.max_chars ?? '—' },
    {
      label: 'Quality gate',
      value: qualityEnabled
        ? `On · up to ${quality.max_attempts ?? 2} attempts`
        : 'Off',
    },
    {
      label: 'Quality terms',
      value: qualityEnabled
        ? [
            quality.required_terms?.length ? `all: ${quality.required_terms.join(', ')}` : null,
            quality.required_any?.length ? `any: ${quality.required_any.join(', ')}` : null,
            quality.must_not_contain?.length ? `avoid: ${quality.must_not_contain.join(', ')}` : null,
            quality.min_words ? `min ${quality.min_words} words` : null,
            quality.min_chars ? `min ${quality.min_chars} chars` : null,
          ].filter(Boolean).join(' · ') || '—'
        : '—',
    },
  ];

  return (
    <div className="page agent-detail-page">
      <Link to="/agents" className="text-link back-link">
        <ArrowLeft size={14} aria-hidden="true" /> All agents
      </Link>

      <PageHeader
        eyebrow={`Agent · ${agent.category || 'Team roster'}`}
        title={
          <span className="agent-detail-title">
            <Avatar name={agent.name} color={agent.avatar?.color} size="lg" />
            <span>
              {agent.name}
              <span className="agent-detail-title-sub">{agent.role || 'Specialist'}</span>
            </span>
          </span>
        }
        description={agent.description || 'No description yet.'}
        actions={
          <>
            <Button variant="secondary" icon={FlaskConical} onClick={() => setTestOpen(true)}>
              Test agent
            </Button>
            <Button variant="primary" icon={Pencil} onClick={() => setEditOpen(true)}>
              Edit
            </Button>
          </>
        }
      />

      {error ? (
        <Callout tone="warning" title="Could not refresh this agent" icon={ShieldCheck}>
          {error}
        </Callout>
      ) : null}

      <div className="agent-detail-grid">
        <div className="agent-detail-main">
          <section className="panel detail-section">
            <div className="detail-section-head">
              <h2>
                <Sparkles size={16} aria-hidden="true" /> Profile
              </h2>
              <div className="detail-badges">
                <Badge tone={agent.enabled === false ? 'neutral' : 'success'}>{agent.enabled === false ? 'Disabled' : 'Enabled'}</Badge>
                <Badge tone="primary">Version {agent.version ?? 1}</Badge>
              </div>
            </div>
            <p className="detail-description">{agent.description || 'This agent has no description yet. Edit it to add one.'}</p>
            {tags.length > 0 ? (
              <div className="tag-row">
                {tags.map((tag) => (
                  <Tag key={tag} tone="primary">
                    {tag}
                  </Tag>
                ))}
              </div>
            ) : null}
            <div className="meta-grid">
              <MetaItem label="Slug">
                <span className="mono-sm">{agent.slug || '—'}</span>
                {agent.slug ? <CopyButton text={agent.slug} label="Copy slug" /> : null}
              </MetaItem>
              <MetaItem label="Model profile">{agent.model_profile || 'Default profile'}</MetaItem>
              <MetaItem label="Harness">
                {agent.harness === 'deep_agents' ? 'Deep Agents' : 'Native loop'}
              </MetaItem>
              <MetaItem label="Category">{agent.category || 'General'}</MetaItem>
              <MetaItem label="Created">{formatDateTime(agent.created_at)}</MetaItem>
              <MetaItem label="Last updated">
                {formatDateTime(agent.updated_at)} <span className="muted">· {timeAgo(agent.updated_at)}</span>
              </MetaItem>
            </div>
            {persona && (persona.style || (persona.principles && persona.principles.length > 0)) ? (
              <div className="persona-card">
                <h3>Persona</h3>
                {persona.style ? <p className="persona-style">{persona.style}</p> : null}
                {persona.principles && persona.principles.length > 0 ? (
                  <ul className="persona-principles">
                    {persona.principles.map((principle, index) => (
                      <li key={`${principle}-${index}`}>{principle}</li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}
          </section>

          <section className="panel detail-section">
            <div className="detail-section-head">
              <h2>
                <BookOpen size={16} aria-hidden="true" /> System prompt
              </h2>
              {prompt ? <CopyButton text={prompt} label="Copy prompt" /> : null}
            </div>
            {prompt ? (
              <pre className="prompt-block">{prompt}</pre>
            ) : (
              <p className="muted">No system prompt has been set for this agent yet.</p>
            )}
          </section>

          <section className="panel detail-section">
            <div className="detail-section-head">
              <h2>
                <Wrench size={16} aria-hidden="true" /> Skills &amp; tools
              </h2>
            </div>
            <div className="detail-capability-grid">
              <div>
                <h3 className="detail-subhead">
                  Skills <span className="count-pill">{skillList.length}</span>
                </h3>
                {skillList.length > 0 ? (
                  <div className="tag-row">
                    {skillList.map((skill) => (
                      <span className="capability-chip" key={skill}>
                        <Sparkles size={12} aria-hidden="true" /> {nameFor('skill', skill)}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="muted small">No skills attached. Add skills so the agent knows how to approach its specialty.</p>
                )}
              </div>
              <div>
                <h3 className="detail-subhead">
                  Tools <span className="count-pill">{toolList.length}</span>
                </h3>
                {toolList.length > 0 ? (
                  <div className="tag-row">
                    {toolList.map((tool) => (
                      <span className="capability-chip" key={tool}>
                        <Wrench size={12} aria-hidden="true" /> {nameFor('tool', tool)}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="muted small">No tools attached. The agent will rely on its model and instructions only.</p>
                )}
              </div>
            </div>
          </section>

          <section className="panel detail-section">
            <div className="detail-section-head">
              <h2>
                <ShieldCheck size={16} aria-hidden="true" /> Execution &amp; guardrails
              </h2>
            </div>
            {constraints.length > 0 ? (
              <div className="tag-row">
                {constraints.map((constraint) => (
                  <Tag key={constraint} tone="info">
                    {constraint}
                  </Tag>
                ))}
              </div>
            ) : null}
            <div className="meta-grid">
              {policyRows.map((row) => (
                <MetaItem key={row.label} label={row.label}>
                  <span className="mono-sm">{row.value}</span>
                </MetaItem>
              ))}
            </div>
          </section>
        </div>

        <aside className="agent-detail-side">
          <section className="panel detail-section agent-identity-card">
            <div className="agent-identity-avatar">
              <Avatar name={agent.name} color={agent.avatar?.color} size="xl" />
            </div>
            <h2>{agent.name}</h2>
            <p>{agent.role || 'Specialist'}</p>
            <div className="agent-identity-badges">
              <Badge tone={agent.enabled === false ? 'neutral' : 'success'}>{agent.enabled === false ? 'Disabled' : 'Enabled'}</Badge>
              <Badge tone="primary">{agent.category || 'General'}</Badge>
            </div>
            <div className="agent-identity-actions">
              <Button variant="secondary" icon={FlaskConical} onClick={() => setTestOpen(true)}>
                Test agent
              </Button>
              <Button variant="primary" icon={Pencil} onClick={() => setEditOpen(true)}>
                Edit agent
              </Button>
              <Button variant="ghost" icon={Copy} loading={dupBusy} onClick={() => void duplicate()}>
                Duplicate
              </Button>
              <Button variant="ghost" icon={Trash2} className="is-danger" onClick={() => setDeleteOpen(true)}>
                Delete
              </Button>
            </div>
            <p className="agent-identity-hint">
              <Sparkles size={13} aria-hidden="true" /> A test run uses this agent&apos;s exact configuration — it appears in
              Runs like any other run.
            </p>
          </section>
          <section className="panel detail-section">
            <div className="detail-section-head">
              <h2>
                <Bot size={16} aria-hidden="true" /> At a glance
              </h2>
            </div>
            <div className="meta-list">
              <MetaItem label="Model profile">{agent.model_profile || 'Default'}</MetaItem>
              <MetaItem label="Harness">
                {agent.harness === 'deep_agents' ? 'Deep Agents' : 'Native loop'}
              </MetaItem>
              <MetaItem label="Skills">{skillList.length}</MetaItem>
              <MetaItem label="Tools">{toolList.length}</MetaItem>
              <MetaItem label="Version">v{agent.version ?? 1}</MetaItem>
              <MetaItem label="Updated">{timeAgo(agent.updated_at)}</MetaItem>
            </div>
            <LinkButton to="/runs" variant="ghost" size="sm">
              View runs
            </LinkButton>
          </section>
        </aside>
      </div>

      <Modal open={editOpen} onClose={() => setEditOpen(false)} size="xl" eyebrow="Edit agent" title={agent.name} dismissible>
        <AgentForm initial={agent} submitLabel="Save changes" onCancel={() => setEditOpen(false)} onSubmit={handleUpdate} />
      </Modal>

      <TestRunDialog open={testOpen} kind="agent" target={{ id: agent.id, name: agent.name }} onClose={() => setTestOpen(false)} />

      <DeleteDialog
        open={deleteOpen}
        endpoint={`/agents/${agent.id}`}
        name={agent.name}
        entityLabel="agent"
        onClose={() => setDeleteOpen(false)}
        onDeleted={() => {
          setDeleteOpen(false);
          toast.success(`Deleted “${agent.name}”`);
          navigate('/agents');
        }}
      />
    </div>
  );
}
