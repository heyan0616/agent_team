import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Copy,
  FlaskConical,
  Pencil,
  Plus,
  Search,
  SearchX,
  Trash2,
  Users,
} from 'lucide-react';
import type { Collection, Hive } from '../api/types';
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
import HiveComb from '../components/HiveComb';
import TestRunDialog from '../components/TestRunDialog';
import { useToast } from '../state/AppState';

export const HIVE_TOPOLOGY_LABELS: Record<string, string> = {
  coordinator: 'Coordinator-led',
  parallel_specialist: 'Parallel specialists',
  review_debate: 'Review & debate',
  tournament: 'Tournament',
  consensus: 'Consensus',
  market: 'Market',
};

export function topologyLabel(topology?: string | null): string {
  if (!topology) return 'Coordinator-led';
  return HIVE_TOPOLOGY_LABELS[topology] ?? topology.replace(/_/g, ' ');
}

export default function Hives() {
  useDocumentTitle('Hives');
  const navigate = useNavigate();
  const toast = useToast();
  const hives = useApi<Collection<Hive>>('/hives?limit=500');
  const [search, setSearch] = useState('');
  const debounced = useDebounced(search, 160);
  const [testTarget, setTestTarget] = useState<{ id: string; name: string; task?: string; input?: Record<string, unknown> } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Hive | null>(null);
  const [dupId, setDupId] = useState<string | null>(null);

  const items = hives.data?.items ?? [];

  const filtered = useMemo(() => {
    const needle = debounced.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((hive) =>
      [
        hive.name,
        hive.slug,
        hive.description,
        hive.category,
        hive.topology,
        hive.coordinator,
        ...(hive.members ?? []).map((m) => m.agent),
        ...(hive.tags ?? []),
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  }, [items, debounced]);

  const duplicate = async (hive: Hive) => {
    setDupId(hive.id);
    try {
      const copy = await definitions.duplicateHive(hive.id);
      toast.success(`Duplicated “${hive.name}” as “${copy.name || 'a copy'}”.`);
      hives.reload();
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setDupId(null);
    }
  };

  const openTest = (hive: Hive) => {
    const defaultInput = isPlainObject(hive.default_input) ? hive.default_input : {};
    const task = typeof defaultInput.task === 'string' ? defaultInput.task : '';
    setTestTarget({ id: hive.id, name: hive.name || 'Untitled hive', task, input: defaultInput });
  };

  return (
    <div className="page hives-page">
      <PageHeader
        eyebrow="AI teams"
        title="Hives"
        description="Give a team of agents a shared goal. A coordinator plans the work, specialists execute, and reviewers check it before delivery."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => navigate('/hives/new')}>
            New hive
          </Button>
        }
      />

      {hives.error && !hives.data ? (
        <ErrorBlock title="Could not load hives" message={hives.error} onRetry={hives.reload} />
      ) : hives.loading && !hives.data ? (
        <SkeletonCards count={6} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Users}
          title="No hives yet"
          message="A hive turns a group of agents into a team — with a coordinator, clear responsibilities and a review loop. Assemble your first team."
          action={
            <div className="empty-actions">
              <Button variant="primary" icon={Plus} onClick={() => navigate('/hives/new')}>
                Assemble a hive
              </Button>
              <Link to="/conversations?consultant=1" className="btn btn-secondary btn-md">
                <span className="btn-label">Plan one with the consultant</span>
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
                placeholder="Search hives, members, topology…"
                aria-label="Search hives"
              />
            </div>
            <div className="toolbar-spacer" />
            <div className="toolbar-count" aria-live="polite">
              {debounced.trim() ? `${filtered.length} of ${items.length} hives` : `${items.length} ${items.length === 1 ? 'hive' : 'hives'}`}
            </div>
          </div>

          {filtered.length === 0 ? (
            <EmptyState
              icon={SearchX}
              title="No hives match your search"
              message="Try a different term, or clear the search."
              action={
                <Button variant="secondary" onClick={() => setSearch('')}>
                  Clear search
                </Button>
              }
            />
          ) : (
            <div className="card-grid hive-grid">
              {filtered.map((hive) => {
                const members = hive.members ?? [];
                const collab = hive.collaboration ?? {};
                return (
                  <article key={hive.id} className="hive-card">
                    <div className="cap-card-head">
                      <span className="cap-icon is-hive">
                        <Users size={18} aria-hidden="true" />
                      </span>
                      <div className="cap-card-title">
                        <Link to={`/hives/${hive.id}`} className="cap-name-link">
                          {hive.name || 'Untitled hive'}
                        </Link>
                        <span className="mono slug">{hive.slug || hive.id}</span>
                      </div>
                      <Badge tone={statusTone(hive.status)}>{statusLabel(hive.status || 'draft')}</Badge>
                    </div>

                    <p className="agent-card-desc">{hive.description || <span className="is-muted">No description yet.</span>}</p>

                    <div className="hive-card-topology">
                      <Badge tone="primary">{topologyLabel(hive.topology)}</Badge>
                      {hive.category ? <Tag>{hive.category}</Tag> : null}
                      {collab.review_required === false ? (
                        <Tag>No review gate</Tag>
                      ) : (
                        <Tag tone="info">Review loop</Tag>
                      )}
                    </div>

                    <div className="hive-roster">
                      <HiveComb members={members} />
                    </div>

                    <div className="hive-card-meta">
                      {hive.coordinator ? (
                        <span>
                          <span className="hive-meta-label">Coordinator</span> {hive.coordinator}
                        </span>
                      ) : (
                        <span className="is-muted">No coordinator</span>
                      )}
                      <span>
                        <span className="hive-meta-label">Rounds</span> {collab.max_rounds ?? 2} · v{hive.version ?? 1}
                      </span>
                    </div>

                    <div className="agent-card-foot">
                      <div className="agent-card-meta">
                        <span title={hive.updated_at ? formatDate(hive.updated_at) : undefined}>
                          {hive.updated_at ? `Updated ${timeAgo(hive.updated_at)}` : '—'}
                        </span>
                      </div>
                      <div className="agent-card-actions">
                        <Button
                          variant="soft"
                          size="sm"
                          icon={FlaskConical}
                          onClick={() => openTest(hive)}
                          disabled={members.length === 0}
                          title={members.length === 0 ? 'Add members before testing this hive' : 'Start a test run'}
                        >
                          Test
                        </Button>
                        <Link
                          to={`/hives/${hive.id}`}
                          className="icon-action"
                          title="Edit hive"
                          aria-label={`Edit ${hive.name || 'hive'}`}
                        >
                          <Pencil size={15} />
                        </Link>
                        <button
                          type="button"
                          className="icon-action"
                          title="Duplicate hive"
                          aria-label={`Duplicate ${hive.name || 'hive'}`}
                          onClick={() => void duplicate(hive)}
                          disabled={dupId === hive.id}
                        >
                          <Copy size={15} />
                        </button>
                        <button
                          type="button"
                          className={cx('icon-action', 'is-danger')}
                          title="Delete hive"
                          aria-label={`Delete ${hive.name || 'hive'}`}
                          onClick={() => setDeleteTarget(hive)}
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

      <TestRunDialog open={Boolean(testTarget)} kind="hive" target={testTarget} onClose={() => setTestTarget(null)} />

      <DeleteDialog
        open={Boolean(deleteTarget)}
        endpoint={deleteTarget ? `/hives/${deleteTarget.id}` : ''}
        name={deleteTarget?.name || 'Untitled hive'}
        entityLabel="hive"
        onClose={() => setDeleteTarget(null)}
        onDeleted={() => hives.reload()}
      />
    </div>
  );
}
