import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Bot, Copy, FlaskConical, Plus, Search, SearchX, Trash2, X } from 'lucide-react';
import type { Agent, AgentInput, Collection } from '../api/types';
import { definitions, errorMessage } from '../api/client';
import { useApi, useDebounced, useDocumentTitle } from '../lib/hooks';
import { cx, formatDate, timeAgo } from '../lib/format';
import {
  Avatar,
  Badge,
  Button,
  Callout,
  EmptyState,
  ErrorBlock,
  Field,
  Input,
  PageHeader,
  Select,
  SkeletonCards,
  Tag,
} from '../components/ui';
import AgentForm from '../components/AgentForm';
import DeleteDialog from '../components/DeleteDialog';
import TestRunDialog from '../components/TestRunDialog';
import { useToast } from '../state/AppState';
import { Modal } from '../components/ui';

type EnabledFilter = 'all' | 'enabled' | 'disabled';

export default function Agents() {
  useDocumentTitle('Agents');
  const navigate = useNavigate();
  const toast = useToast();

  const agents = useApi<Collection<Agent>>('/agents?limit=500');
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('all');
  const [enabledFilter, setEnabledFilter] = useState<EnabledFilter>('all');
  const location = useLocation();
  const isNewPath = location.pathname === '/agents/new';
  const [createOpen, setCreateOpen] = useState(isNewPath);

  useEffect(() => {
    if (isNewPath) setCreateOpen(true);
  }, [isNewPath]);

  const closeCreate = () => {
    setCreateOpen(false);
    if (isNewPath) navigate('/agents', { replace: true });
  };
  const [dupId, setDupId] = useState<string | null>(null);
  const [testTarget, setTestTarget] = useState<{ id: string; name: string } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Agent | null>(null);

  const debouncedSearch = useDebounced(search, 180);
  const items = agents.data?.items ?? [];

  const categories = useMemo(
    () => Array.from(new Set(items.map((agent) => agent.category).filter((value): value is string => Boolean(value)))).sort(),
    [items],
  );

  const filtered = useMemo(() => {
    const needle = debouncedSearch.trim().toLowerCase();
    return items.filter((agent) => {
      if (category !== 'all' && agent.category !== category) return false;
      if (enabledFilter === 'enabled' && agent.enabled === false) return false;
      if (enabledFilter === 'disabled' && agent.enabled !== false) return false;
      if (!needle) return true;
      const haystack = [agent.name, agent.slug, agent.role, agent.description, agent.category, ...(agent.tags ?? [])]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(needle);
    });
  }, [items, category, enabledFilter, debouncedSearch]);

  const hasFilters = Boolean(search.trim()) || category !== 'all' || enabledFilter !== 'all';
  const clearFilters = () => {
    setSearch('');
    setCategory('all');
    setEnabledFilter('all');
  };

  const duplicate = async (agent: Agent) => {
    setDupId(agent.id);
    try {
      const copy = await definitions.duplicateAgent(agent.id);
      toast.success(`Duplicated “${agent.name}” as “${copy.name || 'a new draft'}”.`);
      agents.reload();
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setDupId(null);
    }
  };

  const handleCreate = async (input: AgentInput) => {
    const created = await definitions.createAgent(input);
    toast.success(`Agent “${created.name}” created.`);
    setCreateOpen(false);
    navigate(`/agents/${created.id}`);
  };

  return (
    <div className="page agents-page">
      <PageHeader
        eyebrow="Team roster"
        title="Agents"
        description="Design the specialists that make up your virtual company — their voice, capabilities and guardrails."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setCreateOpen(true)}>
            New agent
          </Button>
        }
      />

      <div className="toolbar">
        <div className="toolbar-search">
          <Search size={15} aria-hidden="true" />
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search by name, role, tag…"
            aria-label="Search agents"
            type="search"
          />
        </div>
        <div className="toolbar-field">
          <label htmlFor="agents-category" className="sr-only">
            Filter by category
          </label>
          <Select id="agents-category" value={category} onChange={(event) => setCategory(event.target.value)} aria-label="Filter by category">
            <option value="all">All categories</option>
            {categories.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </Select>
        </div>
        <div className="toolbar-field">
          <label htmlFor="agents-enabled" className="sr-only">
            Filter by status
          </label>
          <Select
            id="agents-enabled"
            value={enabledFilter}
            onChange={(event) => setEnabledFilter(event.target.value as EnabledFilter)}
            aria-label="Filter by enabled status"
          >
            <option value="all">Any status</option>
            <option value="enabled">Enabled only</option>
            <option value="disabled">Disabled only</option>
          </Select>
        </div>
        {hasFilters ? (
          <Button variant="ghost" size="sm" icon={X} onClick={clearFilters}>
            Clear filters
          </Button>
        ) : null}
        <div className="toolbar-spacer" />
        {agents.data ? (
          <div className="toolbar-count" aria-live="polite">
            {hasFilters ? `${filtered.length} of ${items.length} agents` : `${items.length} ${items.length === 1 ? 'agent' : 'agents'}`}
          </div>
        ) : null}
      </div>

      {agents.error && !agents.data ? (
        <ErrorBlock message={agents.error} onRetry={agents.reload} title="Could not load agents" />
      ) : agents.loading && !agents.data ? (
        <SkeletonCards count={6} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Bot}
          title="Your roster is empty"
          message="Create your first AI teammate, or start from a hive template that comes with a ready-made team."
          action={
            <div className="empty-actions">
              <Button variant="primary" icon={Plus} onClick={() => setCreateOpen(true)}>
                Create an agent
              </Button>
              <Link to="/templates" className="btn btn-secondary btn-md">
                <span className="btn-label">Browse templates</span>
              </Link>
            </div>
          }
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={SearchX}
          title="No agents match these filters"
          message="Try a different search term, or clear the filters to see the whole roster."
          action={
            <Button variant="secondary" icon={X} onClick={clearFilters}>
              Clear filters
            </Button>
          }
        />
      ) : (
        <>
          {agents.data && agents.data.total > items.length ? (
            <Callout tone="info">Showing the first {items.length} of {agents.data.total} agents. Search server-side filters are limited in this view.</Callout>
          ) : null}
          <div className="card-grid agent-grid">
            {filtered.map((agent) => {
              const isDisabled = agent.enabled === false;
              return (
                <article key={agent.id} className={cx('agent-card', isDisabled && 'is-disabled')}>
                  <div className="agent-card-head">
                    <Avatar name={agent.name} color={agent.avatar?.color} size="lg" />
                    <div className="agent-card-title">
                      <Link to={`/agents/${agent.id}`} className="agent-card-name">
                        {agent.name || 'Untitled agent'}
                      </Link>
                      <div className="agent-card-role">{agent.role || 'AI teammate'}</div>
                    </div>
                    <Badge tone={isDisabled ? 'neutral' : 'success'}>{isDisabled ? 'Disabled' : 'Enabled'}</Badge>
                  </div>

                  {agent.description ? (
                    <p className="agent-card-desc">{agent.description}</p>
                  ) : (
                    <p className="agent-card-desc is-muted">No description yet.</p>
                  )}

                  <div className="agent-card-tags">
                    {agent.category ? <Badge tone="primary">{agent.category}</Badge> : null}
                    {(agent.tags ?? []).slice(0, 3).map((tag) => (
                      <Tag key={tag}>{tag}</Tag>
                    ))}
                    {(agent.tags ?? []).length > 3 ? <span className="tag-more">+{(agent.tags ?? []).length - 3}</span> : null}
                  </div>

                  <div className="agent-card-stats">
                    <span className={cx('stat-pill', (agent.skills ?? []).length === 0 && 'is-zero')}>
                      {(agent.skills ?? []).length} {agent.skills?.length === 1 ? 'skill' : 'skills'}
                    </span>
                    <span className={cx('stat-pill', (agent.tools ?? []).length === 0 && 'is-zero')}>
                      {(agent.tools ?? []).length} {agent.tools?.length === 1 ? 'tool' : 'tools'}
                    </span>
                    {agent.model_profile ? <span className="stat-pill is-quiet mono">{agent.model_profile}</span> : null}
                  </div>

                  <div className="agent-card-foot">
                    <div className="agent-card-meta">
                      <Badge tone="neutral">v{agent.version ?? 1}</Badge>
                      <span title={agent.updated_at ? formatDate(agent.updated_at) : undefined}>
                        {agent.updated_at ? `Updated ${timeAgo(agent.updated_at)}` : 'Never updated'}
                      </span>
                    </div>
                    <div className="agent-card-actions">
                      <Button
                        variant="soft"
                        size="sm"
                        icon={FlaskConical}
                        onClick={() => setTestTarget({ id: agent.id, name: agent.name || 'Untitled agent' })}
                      >
                        Test
                      </Button>
                      <button
                        type="button"
                        className="icon-action"
                        title="Duplicate agent"
                        aria-label={`Duplicate ${agent.name || 'agent'}`}
                        onClick={() => void duplicate(agent)}
                        disabled={dupId === agent.id}
                      >
                        <Copy size={15} />
                      </button>
                      <button
                        type="button"
                        className="icon-action is-danger"
                        title="Delete agent"
                        aria-label={`Delete ${agent.name || 'agent'}`}
                        onClick={() => setDeleteTarget(agent)}
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
          {hasFilters ? (
            <p className="muted-note muted-note-sm list-footnote">
              Filtered view — {filtered.length} of {items.length} agents shown.
            </p>
          ) : null}
        </>
      )}

      <Modal
        open={createOpen}
        onClose={closeCreate}
        size="xl"
        eyebrow="New teammate"
        title="Create an agent"
        dismissible
      >
        <AgentForm
          categories={categories}
          submitLabel="Create agent"
          onCancel={closeCreate}
          onSubmit={handleCreate}
        />
      </Modal>

      <TestRunDialog
        open={Boolean(testTarget)}
        kind="agent"
        target={testTarget}
        onClose={() => setTestTarget(null)}
      />

      <DeleteDialog
        open={Boolean(deleteTarget)}
        endpoint={deleteTarget ? `/agents/${deleteTarget.id}` : ''}
        name={deleteTarget?.name || 'Untitled agent'}
        entityLabel="agent"
        onClose={() => setDeleteTarget(null)}
        onDeleted={() => agents.reload()}
      />
    </div>
  );
}
