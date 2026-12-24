import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Copy,
  FlaskConical,
  GitBranch,
  Layers,
  Pencil,
  Plus,
  Search,
  SearchX,
  Trash2,
  Workflow as WorkflowIcon,
} from 'lucide-react';
import type { Collection, Workflow } from '../api/types';
import { definitions, errorMessage } from '../api/client';
import { useApi, useDebounced, useDocumentTitle } from '../lib/hooks';
import { cx, formatDate, isPlainObject, statusLabel, statusTone, timeAgo } from '../lib/format';
import {
  Badge,
  Button,
  EmptyState,
  ErrorBlock,
  Input,
  PageHeader,
  SkeletonCards,
  Tag,
} from '../components/ui';
import DeleteDialog from '../components/DeleteDialog';
import TestRunDialog from '../components/TestRunDialog';
import { useToast } from '../state/AppState';

export default function Workflows() {
  useDocumentTitle('Workflows');
  const navigate = useNavigate();
  const toast = useToast();
  const workflows = useApi<Collection<Workflow>>('/workflows?limit=500');
  const [search, setSearch] = useState('');
  const debounced = useDebounced(search, 160);
  const [testTarget, setTestTarget] = useState<{ id: string; name: string; task?: string; input?: Record<string, unknown> } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Workflow | null>(null);
  const [dupId, setDupId] = useState<string | null>(null);

  const items = workflows.data?.items ?? [];

  const filtered = useMemo(() => {
    const needle = debounced.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((workflow) =>
      [workflow.name, workflow.slug, workflow.description, workflow.category, workflow.status, ...(workflow.tags ?? [])]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  }, [items, debounced]);

  const duplicate = async (workflow: Workflow) => {
    setDupId(workflow.id);
    try {
      const copy = await definitions.duplicateWorkflow(workflow.id);
      toast.success(`Duplicated “${workflow.name}” as “${copy.name || 'a copy'}”.`);
      workflows.reload();
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setDupId(null);
    }
  };

  const openTest = (workflow: Workflow) => {
    const defaultInput = isPlainObject(workflow.default_input) ? workflow.default_input : {};
    const task = typeof defaultInput.task === 'string' ? defaultInput.task : '';
    setTestTarget({
      id: workflow.id,
      name: workflow.name || 'Untitled workflow',
      task,
      input: defaultInput,
    });
  };

  return (
    <div className="page workflows-page">
      <PageHeader
        eyebrow="Orchestration"
        title="Workflows"
        description="Deterministic pipelines of agent, tool and control steps — for when the path matters as much as the outcome."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => navigate('/workflows/new')}>
            New workflow
          </Button>
        }
      />

      {workflows.error && !workflows.data ? (
        <ErrorBlock title="Could not load workflows" message={workflows.error} onRetry={workflows.reload} />
      ) : workflows.loading && !workflows.data ? (
        <SkeletonCards count={6} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={WorkflowIcon}
          title="No workflows yet"
          message="A workflow chains steps together — an agent drafts, a reviewer checks, a tool publishes. Build one visually or edit the JSON directly."
          action={
            <div className="empty-actions">
              <Button variant="primary" icon={Plus} onClick={() => navigate('/workflows/new')}>
                Build a workflow
              </Button>
              <Link to="/templates" className="btn btn-secondary btn-md">
                <span className="btn-label">Start from a template</span>
              </Link>
            </div>
          }
        />
      ) : (
        <>
          <div className="toolbar">
            <div className="toolbar-search">
              <Search size={15} aria-hidden="true" />
              <Input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search workflows…"
                aria-label="Search workflows"
              />
            </div>
            <div className="toolbar-spacer" />
            <div className="toolbar-count" aria-live="polite">
              {debounced.trim() ? `${filtered.length} of ${items.length} workflows` : `${items.length} ${items.length === 1 ? 'workflow' : 'workflows'}`}
            </div>
          </div>

          {filtered.length === 0 ? (
            <EmptyState
              icon={SearchX}
              title="No workflows match your search"
              message="Try a different term, or clear the search."
              action={
                <Button variant="secondary" onClick={() => setSearch('')}>
                  Clear search
                </Button>
              }
            />
          ) : (
            <div className="card-grid workflow-grid">
              {filtered.map((workflow) => {
                const nodeCount = workflow.nodes?.length ?? 0;
                const edgeCount = workflow.edges?.length ?? 0;
                return (
                  <article key={workflow.id} className="workflow-card">
                    <div className="cap-card-head">
                      <span className="cap-icon is-workflow">
                        <WorkflowIcon size={18} aria-hidden="true" />
                      </span>
                      <div className="cap-card-title">
                        <Link to={`/workflows/${workflow.id}`} className="cap-name-link">
                          {workflow.name || 'Untitled workflow'}
                        </Link>
                        <span className="mono slug">{workflow.slug || workflow.id}</span>
                      </div>
                      <Badge tone={statusTone(workflow.status)}>{statusLabel(workflow.status || 'draft')}</Badge>
                    </div>
                    <p className="agent-card-desc">{workflow.description || <span className="is-muted">No description yet.</span>}</p>
                    <div className="agent-card-tags">
                      {workflow.category ? <Badge tone="primary">{workflow.category}</Badge> : null}
                      {(workflow.tags ?? []).slice(0, 3).map((tag) => (
                        <Tag key={tag}>{tag}</Tag>
                      ))}
                      {(workflow.tags ?? []).length > 3 ? <span className="tag-more">+{(workflow.tags ?? []).length - 3}</span> : null}
                    </div>
                    <div className="flow-stats">
                      <span>
                        <Layers size={14} aria-hidden="true" /> {nodeCount} {nodeCount === 1 ? 'step' : 'steps'}
                      </span>
                      <span>
                        <GitBranch size={14} aria-hidden="true" /> {edgeCount} {edgeCount === 1 ? 'link' : 'links'}
                      </span>
                      <span className="flow-stat-muted">v{workflow.version ?? 1}</span>
                    </div>
                    <div className="agent-card-foot">
                      <div className="agent-card-meta">
                        <span title={workflow.updated_at ? formatDate(workflow.updated_at) : undefined}>
                          {workflow.updated_at ? `Updated ${timeAgo(workflow.updated_at)}` : '—'}
                        </span>
                      </div>
                      <div className="agent-card-actions">
                        <Button
                          variant="soft"
                          size="sm"
                          icon={FlaskConical}
                          onClick={() => openTest(workflow)}
                          disabled={nodeCount === 0}
                          title={nodeCount === 0 ? 'Add at least one node before testing' : 'Start a test run'}
                        >
                          Test
                        </Button>
                        <Link
                          to={`/workflows/${workflow.id}`}
                          className="icon-action"
                          title="Edit workflow"
                          aria-label={`Edit ${workflow.name || 'workflow'}`}
                        >
                          <Pencil size={15} />
                        </Link>
                        <button
                          type="button"
                          className="icon-action"
                          title="Duplicate workflow"
                          aria-label={`Duplicate ${workflow.name || 'workflow'}`}
                          onClick={() => void duplicate(workflow)}
                          disabled={dupId === workflow.id}
                        >
                          <Copy size={15} />
                        </button>
                        <button
                          type="button"
                          className={cx('icon-action', 'is-danger')}
                          title="Delete workflow"
                          aria-label={`Delete ${workflow.name || 'workflow'}`}
                          onClick={() => setDeleteTarget(workflow)}
                        >
                          <Trash2 size={15} />
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}

      <TestRunDialog
        open={Boolean(testTarget)}
        kind="workflow"
        target={testTarget}
        onClose={() => setTestTarget(null)}
      />

      <DeleteDialog
        open={Boolean(deleteTarget)}
        endpoint={deleteTarget ? `/workflows/${deleteTarget.id}` : ''}
        name={deleteTarget?.name || 'Untitled workflow'}
        entityLabel="workflow"
        onClose={() => setDeleteTarget(null)}
        onDeleted={() => workflows.reload()}
      />
    </div>
  );
}
