import { useMemo, useState } from 'react';
import { Activity, CircleDot, Plus, RefreshCw, Search, SearchX, TimerReset, X } from 'lucide-react';
import type { Collection, RunSummary } from '../api/types';
import { useApi, useDebounced, useDocumentTitle } from '../lib/hooks';
import { cx, isActiveStatus, statusLabel } from '../lib/format';
import { Button, EmptyState, ErrorBlock, Input, PageHeader, Select, SkeletonCards } from '../components/ui';
import RunRow from '../components/RunRow';
import RunLauncher from '../components/RunLauncher';

type StatusTab = 'all' | 'active' | 'waiting' | 'completed' | 'failed' | 'cancelled';

const STATUS_TABS: Array<{ id: StatusTab; label: string }> = [
  { id: 'all', label: 'All runs' },
  { id: 'active', label: 'Active' },
  { id: 'waiting', label: 'Needs you' },
  { id: 'completed', label: 'Completed' },
  { id: 'failed', label: 'Failed' },
  { id: 'cancelled', label: 'Cancelled' },
];

function matchesTab(run: RunSummary, tab: StatusTab): boolean {
  const status = String(run.status ?? '').toLowerCase();
  switch (tab) {
    case 'active':
      return status === 'queued' || status === 'created' || status === 'validating' || isActiveStatus(status) && status !== 'paused' && !status.startsWith('waiting');
    case 'waiting':
      return status === 'waiting_input' || status === 'waiting_approval' || status === 'waiting' || status === 'paused';
    case 'completed':
      return status === 'completed';
    case 'failed':
      return status === 'failed';
    case 'cancelled':
      return status === 'cancelled' || status === 'canceled';
    default:
      return true;
  }
}

export default function Runs() {
  useDocumentTitle('Runs');
  const runs = useApi<Collection<RunSummary>>('/runs?limit=200', { refreshMs: 6000 });
  const [tab, setTab] = useState<StatusTab>('all');
  const [mode, setMode] = useState('all');
  const [search, setSearch] = useState('');
  const [launcherOpen, setLauncherOpen] = useState(false);
  const debouncedSearch = useDebounced(search, 180);

  const items = runs.data?.items ?? [];

  const counts = useMemo(() => {
    const next: Record<StatusTab, number> = { all: items.length, active: 0, waiting: 0, completed: 0, failed: 0, cancelled: 0 };
    items.forEach((run) => {
      (Object.keys(next) as StatusTab[]).forEach((key) => {
        if (key !== 'all' && matchesTab(run, key)) next[key] += 1;
      });
    });
    return next;
  }, [items]);

  const filtered = useMemo(() => {
    const needle = debouncedSearch.trim().toLowerCase();
    return items.filter((run) => {
      if (!matchesTab(run, tab)) return false;
      if (mode !== 'all' && String(run.orchestration_type ?? '').toLowerCase() !== mode) return false;
      if (!needle) return true;
      return [run.title, run.task, run.target_name, run.target_slug, run.id, run.current_step_name]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(needle);
    });
  }, [items, tab, mode, debouncedSearch]);

  const runningCount = items.filter((run) => String(run.status ?? '').toLowerCase() === 'running').length;
  const hasFilters = tab !== 'all' || mode !== 'all' || Boolean(search.trim());

  function clearFilters() {
    setTab('all');
    setMode('all');
    setSearch('');
  }

  return (
    <div className="runs-page">
      <PageHeader
        eyebrow="Mission log"
        title="Runs"
        description="Every mission an agent, workflow or hive has taken on — what is running now, what is waiting for you, and what already shipped."
        actions={
          <>
            <Button variant="secondary" icon={RefreshCw} onClick={runs.reload} loading={runs.loading && Boolean(runs.data)}>
              Refresh
            </Button>
            <Button variant="primary" icon={Plus} onClick={() => setLauncherOpen(true)}>
              New run
            </Button>
          </>
        }
      />

      <div className="runs-stats" aria-label="Run totals in the loaded history">
        <div className="runs-stat">
          <span className="runs-stat-icon is-primary" aria-hidden="true">
            <Activity size={17} />
          </span>
          <div>
            <strong>{counts.all}</strong>
            <span>Runs in view</span>
          </div>
        </div>
        <div className="runs-stat">
          <span className="runs-stat-icon is-info" aria-hidden="true">
            <CircleDot size={17} />
          </span>
          <div>
            <strong>{runningCount}</strong>
            <span>Running now</span>
          </div>
        </div>
        <div className="runs-stat">
          <span className="runs-stat-icon is-warning" aria-hidden="true">
            <TimerReset size={17} />
          </span>
          <div>
            <strong>{counts.waiting}</strong>
            <span>Waiting on you</span>
          </div>
        </div>
        <div className="runs-stat">
          <span className="runs-stat-icon is-success" aria-hidden="true">
            <CircleDot size={17} />
          </span>
          <div>
            <strong>{counts.completed}</strong>
            <span>Completed</span>
          </div>
        </div>
      </div>

      <div className="runs-tabs" role="tablist" aria-label="Filter runs by status">
        {STATUS_TABS.map((entry) => (
          <button
            key={entry.id}
            type="button"
            role="tab"
            aria-selected={tab === entry.id}
            className={cx('runs-tab', tab === entry.id && 'is-active')}
            onClick={() => setTab(entry.id)}
          >
            {entry.label}
            <span className="runs-tab-count">{counts[entry.id]}</span>
          </button>
        ))}
      </div>

      <div className="toolbar runs-toolbar">
        <div className="toolbar-search">
          <Search size={15} aria-hidden="true" />
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search by title, task, target or run id…"
            aria-label="Search runs"
          />
          {search ? (
            <button type="button" className="toolbar-search-clear" onClick={() => setSearch('')} aria-label="Clear search">
              <X size={14} />
            </button>
          ) : null}
        </div>
        <div className="toolbar-field">
          <label htmlFor="runs-mode-select">Orchestration</label>
          <Select id="runs-mode-select" value={mode} onChange={(event) => setMode(event.target.value)}>
            <option value="all">All modes</option>
            <option value="agent">Agent</option>
            <option value="workflow">Workflow</option>
            <option value="hive">Hive team</option>
          </Select>
        </div>
        {hasFilters ? (
          <Button variant="ghost" size="sm" icon={X} onClick={clearFilters}>
            Clear
          </Button>
        ) : null}
        <div className="toolbar-spacer" />
        <span className="toolbar-count" aria-live="polite">
          {filtered.length} {filtered.length === 1 ? 'run' : 'runs'}
          {hasFilters ? ' match your filters' : ' in view'}
        </span>
      </div>

      {runs.error && !runs.data ? (
        <ErrorBlock title="Could not load runs" message={runs.error} onRetry={runs.reload} />
      ) : runs.loading && !runs.data ? (
        <SkeletonCards count={4} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Activity}
          title="No runs yet"
          message="Start your first mission — choose an agent, a workflow or a whole hive team, give it a task and watch it work. Runs you start from agent tests, workflow test runs and schedules also land here."
          action={
            <Button variant="primary" icon={Plus} onClick={() => setLauncherOpen(true)}>
              Launch the first run
            </Button>
          }
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={SearchX}
          title="No runs match those filters"
          message={
            <>
              Nothing in the loaded history matches {tab !== 'all' ? `${statusLabel(tab)} status` : 'this status'} and your other
              filters. Try a broader search or clear the filters.
            </>
          }
          action={
            <Button variant="secondary" icon={X} onClick={clearFilters}>
              Clear filters
            </Button>
          }
        />
      ) : (
        <div className="runs-list">
          {runs.error ? (
            <p className="runs-refresh-warning" role="status">
              Showing the last loaded results — refreshing failed: {runs.error}
            </p>
          ) : null}
          {filtered.map((run) => (
            <RunRow key={run.id} run={run} dense />
          ))}
          {items.length >= 200 ? (
            <p className="runs-refresh-warning" role="note">
              Showing the newest 200 runs. Older runs are still reachable from their run links and via the API.
            </p>
          ) : null}
        </div>
      )}

      <RunLauncher open={launcherOpen} onClose={() => setLauncherOpen(false)} />
    </div>
  );
}
