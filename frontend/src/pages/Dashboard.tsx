import { useEffect, useMemo, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  Bot,
  Clock3,
  Cpu,
  Database,
  LayoutTemplate,
  PlayCircle,
  Radio,
  Rocket,
  Server,
  SlidersHorizontal,
  UsersRound,
  Workflow,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { Agent, Collection, Hive, Run, RunSummary, TemplatePack, Workflow as WorkflowType } from '../api/types';
import { api, errorMessage } from '../api/client';
import { useApi, useDocumentTitle } from '../lib/hooks';
import { ACTIVE_RUN_STATUSES, cx, timeAgo, titleCase, truncate } from '../lib/format';
import {
  Avatar,
  Badge,
  Button,
  Callout,
  EmptyState,
  ErrorBlock,
  LinkButton,
  SectionHead,
  Select,
  Skeleton,
  Textarea,
} from '../components/ui';
import RunRow from '../components/RunRow';
import RunLauncher from '../components/RunLauncher';
import { useSystem, useToast } from '../state/AppState';

type LaunchType = 'workflow' | 'hive' | 'agent';

const LAUNCH_TYPES: Array<{ value: LaunchType; label: string; icon: LucideIcon }> = [
  { value: 'workflow', label: 'Workflow', icon: Workflow },
  { value: 'hive', label: 'Hive', icon: UsersRound },
  { value: 'agent', label: 'Agent', icon: Bot },
];

interface QuickTarget {
  id: string;
  label: string;
}

/* ------------------------------------------------------------ Quick launch */

function QuickLaunch({
  workflows,
  hives,
  agents,
  loading,
  error,
  reload,
  onAdvanced,
}: {
  workflows: WorkflowType[];
  hives: Hive[];
  agents: Agent[];
  loading: boolean;
  error: string | null;
  reload: () => void;
  onAdvanced: () => void;
}) {
  const navigate = useNavigate();
  const toast = useToast();
  const [type, setType] = useState<LaunchType>('workflow');
  const [targetId, setTargetId] = useState('');
  const [task, setTask] = useState('');
  const [busy, setBusy] = useState(false);
  const [launchError, setLaunchError] = useState<string | null>(null);

  const tiltCard = (event: ReactPointerEvent<HTMLDivElement>) => {
    const reduceMotion =
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
      document.documentElement.dataset.reduceMotion === 'true';
    if (event.pointerType === 'touch' || reduceMotion) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width - 0.5;
    const y = (event.clientY - rect.top) / rect.height - 0.5;
    event.currentTarget.style.setProperty('--tilt-x', `${(-y * 10).toFixed(2)}deg`);
    event.currentTarget.style.setProperty('--tilt-y', `${(x * 12).toFixed(2)}deg`);
  };

  const resetTilt = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.currentTarget.style.setProperty('--tilt-x', '0deg');
    event.currentTarget.style.setProperty('--tilt-y', '0deg');
  };

  const targets = useMemo<QuickTarget[]>(() => {
    if (type === 'workflow') {
      return workflows.map((item) => ({ id: item.id, label: item.name || 'Untitled workflow' }));
    }
    if (type === 'hive') return hives.map((item) => ({ id: item.id, label: item.name || 'Untitled hive' }));
    return agents.filter((item) => item.enabled !== false).map((item) => ({ id: item.id, label: item.name || 'Untitled agent' }));
  }, [type, workflows, hives, agents]);

  useEffect(() => {
    if (!targets.some((item) => item.id === targetId)) setTargetId(targets[0]?.id ?? '');
  }, [targets, targetId]);

  const submit = async () => {
    setLaunchError(null);
    if (!targetId) {
      setLaunchError(`Choose a ${type} to run. Create one first if the list is empty.`);
      return;
    }
    if (!task.trim()) {
      setLaunchError('Describe the outcome you want in the task field.');
      return;
    }
    setBusy(true);
    try {
      const run = await api.post<Run>('/runs', {
        orchestration_type: type,
        target_id: targetId,
        task: task.trim(),
      });
      toast.success('Run queued — opening the mission view.');
      setTask('');
      navigate(`/runs/${run.id}`);
    } catch (err) {
      setLaunchError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="quick-launch"
      aria-label="Quick launch a run"
      onPointerMove={tiltCard}
      onPointerLeave={resetTilt}
    >
      <div className="quick-launch-head">
        <span className="quick-launch-icon">
          <Rocket size={16} aria-hidden="true" />
        </span>
        <div>
          <h2>Quick launch</h2>
          <p>Pick a target, set the task, start the run.</p>
        </div>
      </div>

      <div className="ql-types" role="group" aria-label="Orchestration type">
        {LAUNCH_TYPES.map((option) => {
          const Icon = option.icon;
          const selected = option.value === type;
          return (
            <button
              key={option.value}
              type="button"
              className={cx('ql-type', selected && 'is-selected')}
              aria-pressed={selected}
              onClick={() => {
                setType(option.value);
                setTargetId('');
                setLaunchError(null);
              }}
            >
              <Icon size={14} aria-hidden="true" />
              {option.label}
            </button>
          );
        })}
      </div>

      <label className="sr-only" htmlFor="quick-target">
        Target {type}
      </label>
      <Select
        id="quick-target"
        value={targets.some((item) => item.id === targetId) ? targetId : ''}
        onChange={(event) => {
          setTargetId(event.target.value);
          setLaunchError(null);
        }}
        disabled={targets.length === 0}
        aria-label={`Target ${type}`}
      >
        {targets.length === 0 ? (
          <option value="">{loading ? 'Loading targets…' : `No ${type}s yet`}</option>
        ) : null}
        {targets.map((item) => (
          <option key={item.id} value={item.id}>
            {truncate(item.label, 54)}
          </option>
        ))}
      </Select>

      <label className="sr-only" htmlFor="quick-task">
        Task
      </label>
      <Textarea
        id="quick-task"
        rows={2}
        value={task}
        onChange={(event) => {
          setTask(event.target.value);
          setLaunchError(null);
        }}
        placeholder="What should the team accomplish?"
        onKeyDown={(event) => {
          if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') void submit();
        }}
      />

      {error ? (
        <div className="ql-error" role="alert">
          Could not load targets. {error}{' '}
          <button type="button" className="text-link" onClick={reload}>
            Retry
          </button>
        </div>
      ) : null}
      {launchError ? (
        <div className="ql-error" role="alert">
          {launchError}
        </div>
      ) : null}

      <div className="quick-launch-actions">
        <Button variant="primary" icon={Rocket} loading={busy} onClick={submit} className="ql-launch-btn">
          Launch run
        </Button>
        <button
          type="button"
          className="btn btn-secondary btn-icon ql-advanced"
          onClick={onAdvanced}
          aria-label="Advanced options"
          title="Advanced options"
        >
          <SlidersHorizontal size={15} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- Dashboard */

export default function Dashboard() {
  useDocumentTitle('Mission Control');
  const system = useSystem();
  const [launcherOpen, setLauncherOpen] = useState(false);

  const runs = useApi<Collection<RunSummary>>('/runs?limit=12');
  const activeRunsResult = useApi<Collection<RunSummary>>(
    `/runs?limit=50&status=${encodeURIComponent(ACTIVE_RUN_STATUSES.join(','))}`,
  );
  const totalRuns = useApi<Collection<RunSummary>>('/runs?limit=1');
  const liveCount = useApi<Collection<RunSummary>>('/runs?limit=1&status=running');
  const completedCount = useApi<Collection<RunSummary>>('/runs?limit=1&status=completed');
  const agentsCount = useApi<Collection<Agent>>('/agents?limit=1&enabled=true');
  const team = useApi<Collection<Agent>>('/agents?limit=6');
  const workflows = useApi<Collection<WorkflowType>>('/workflows?limit=200');
  const hives = useApi<Collection<Hive>>('/hives?limit=200');
  const templates = useApi<Collection<TemplatePack>>('/templates?limit=4');

  const items = runs.data?.items ?? [];
  const activeRuns = activeRunsResult.data?.items ?? [];
  const recentRuns = items.slice(0, 6);

  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';

  const kpis: Array<{
    label: string;
    value: number | undefined;
    loading: boolean;
    error: boolean;
    tone: string;
    state: string;
    stateDot?: boolean;
    to: string;
  }> = [
    {
      label: 'Total runs',
      value: totalRuns.data?.total,
      loading: totalRuns.loading,
      error: Boolean(totalRuns.error),
      tone: 'primary',
      state:
        workflows.data?.total !== undefined && hives.data?.total !== undefined
          ? `${workflows.data.total.toLocaleString()} workflows · ${hives.data.total.toLocaleString()} hives`
          : 'All orchestration types',
      to: '/runs',
    },
    {
      label: 'Running now',
      value: liveCount.data?.total,
      loading: liveCount.loading,
      error: Boolean(liveCount.error),
      tone: 'info',
      state: 'In flight right now',
      stateDot: true,
      to: '/runs?status=running',
    },
    {
      label: 'Agents',
      value: agentsCount.data?.total,
      loading: agentsCount.loading,
      error: Boolean(agentsCount.error),
      tone: 'success',
      state:
        team.data?.total !== undefined && agentsCount.data?.total !== undefined
          ? agentsCount.data.total === team.data.total
            ? 'All enabled'
            : `${(team.data.total - agentsCount.data.total).toLocaleString()} disabled`
          : 'Enabled teammates',
      stateDot: true,
      to: '/agents',
    },
    {
      label: 'Completed',
      value: completedCount.data?.total,
      loading: completedCount.loading,
      error: Boolean(completedCount.error),
      tone: 'accent',
      state:
        totalRuns.data?.total === undefined || completedCount.data?.total === undefined
          ? 'Runs delivered'
          : totalRuns.data.total === 0
            ? 'No runs yet'
            : `${Math.round((completedCount.data.total / totalRuns.data.total) * 100)}% of all runs`,
      to: '/runs?status=completed',
    },
  ];

  const leadProvider = system.providers.find((provider) => provider.id && !provider.is_demo) ?? system.providers[0];
  const demoActive = Boolean(system.status?.runtime?.demo) || system.providers.some((provider) => provider.is_demo && provider.available);

  return (
    <div className="page dashboard-page">
      <section className="hero">
        <div className="hero-glow" aria-hidden="true" />
        <div className="hero-grid">
          <div className="hero-copy">
            <div className="hero-eyebrow">
              <span className="signal-dot" aria-hidden="true" />
              Mission Control <span className="hero-eyebrow-sep">/</span> {greeting}
            </div>
            <h1 className="hero-title">
              Brief the work.
              <br />
              <span className="text-gradient">Watch it move.</span>
            </h1>
            <p className="hero-lede">
              Brief an agent, run a workflow or convene a hive. Every handoff, review and approval stays on the record while
              the run moves.
            </p>
            <div className="hero-actions">
              <LinkButton to="/runs" variant="secondary" size="lg" icon={PlayCircle}>
                View all runs
              </LinkButton>
            </div>
          </div>

          <QuickLaunch
            workflows={workflows.data?.items ?? []}
            hives={hives.data?.items ?? []}
            agents={team.data?.items ?? []}
            loading={workflows.loading || hives.loading || team.loading}
            error={workflows.error || hives.error || team.error || null}
            reload={() => {
              workflows.reload();
              hives.reload();
              team.reload();
            }}
            onAdvanced={() => setLauncherOpen(true)}
          />
        </div>
      </section>

      <section className="kpi-grid" aria-label="Key metrics">
        {kpis.map((kpi) => (
          <Link key={kpi.label} to={kpi.to} className={cx('kpi-card', `kpi-${kpi.tone}`)}>
            <div className="kpi-top">
              <span className="kpi-label">{kpi.label}</span>
              <ArrowUpRight size={15} className="kpi-arrow" aria-hidden="true" />
            </div>
            <div className="kpi-value">
              {kpi.error ? (
                <span title="Could not load this metric">—</span>
              ) : kpi.loading && kpi.value === undefined ? (
                <Skeleton className="kpi-skeleton" />
              ) : (
                (kpi.value ?? 0).toLocaleString()
              )}
            </div>
            <div className="kpi-state">
              {kpi.stateDot ? <span className="kpi-state-dot" aria-hidden="true" /> : null}
              <span>{kpi.state}</span>
            </div>
          </Link>
        ))}
      </section>

      <div className="dash-cols">
        <div className="dash-main">
          <section className="panel">
            <SectionHead
              icon={Radio}
              title="In flight"
              hint={
                activeRunsResult.error
                  ? 'Could not refresh the active queue'
                  : activeRunsResult.loading && !activeRunsResult.data
                    ? 'Checking the airspace'
                    : `${activeRuns.length} ${activeRuns.length === 1 ? 'mission' : 'missions'} on the board`
              }
              actions={
                <Link to="/runs" className="text-link">
                  View all runs <ArrowRight size={13} aria-hidden="true" />
                </Link>
              }
            />
            {activeRunsResult.error && !activeRunsResult.data ? (
              <ErrorBlock
                message={activeRunsResult.error}
                onRetry={activeRunsResult.reload}
                title="Could not load active runs"
              />
            ) : activeRunsResult.loading && !activeRunsResult.data ? (
              <div className="run-list" aria-label="Loading active runs">
                {[0, 1].map((index) => (
                  <div key={index} className="run-row-skeleton">
                    <Skeleton className="sk-orb" />
                    <div className="sk-col">
                      <Skeleton className="sk-line sk-w-60" />
                      <Skeleton className="sk-line sk-w-35" />
                    </div>
                  </div>
                ))}
              </div>
            ) : activeRuns.length === 0 ? (
              <div className="in-flight-empty">
                <span className="in-flight-empty-signal" aria-hidden="true">
                  <Radio size={16} />
                </span>
                <div className="in-flight-empty-copy">
                  <strong>Airspace is clear.</strong>
                  <p>Nothing is queued or running right now. Start a mission and its live progress will appear here.</p>
                </div>
                <Button variant="secondary" size="sm" icon={Rocket} onClick={() => setLauncherOpen(true)}>
                  Launch a mission
                </Button>
              </div>
            ) : (
              <div className="run-list">
                {activeRuns.map((run) => (
                  <RunRow key={run.id} run={run} />
                ))}
              </div>
            )}
          </section>

          <section className="panel">
            <SectionHead
              icon={Clock3}
              title="Recent runs"
              hint="The latest work across your virtual company"
              actions={
                <Link to="/runs" className="text-link">
                  View all runs <ArrowRight size={13} aria-hidden="true" />
                </Link>
              }
            />
            {runs.error && !runs.data ? (
              <ErrorBlock message={runs.error} onRetry={runs.reload} title="Could not load runs" />
            ) : runs.loading && !runs.data ? (
              <div className="run-list">
                {[0, 1, 2, 3].map((i) => (
                  <div key={i} className="run-row-skeleton">
                    <Skeleton className="sk-orb" />
                    <div className="sk-col">
                      <Skeleton className="sk-line sk-w-60" />
                      <Skeleton className="sk-line sk-w-35" />
                    </div>
                  </div>
                ))}
              </div>
            ) : recentRuns.length === 0 ? (
              <EmptyState
                icon={PlayCircle}
                title="No runs yet"
                message="Launch your first mission and it will appear here with live progress, events and results."
                action={
                  <Button variant="primary" icon={Rocket} onClick={() => setLauncherOpen(true)}>
                    Start your first run
                  </Button>
                }
              />
            ) : (
              <div className="run-list">
                {recentRuns.map((run) => (
                  <RunRow key={run.id} run={run} />
                ))}
              </div>
            )}
          </section>

          <section className="panel">
            <SectionHead
              icon={LayoutTemplate}
              title="Start from a template"
              hint="Proven teams and pipelines, ready to adapt"
              actions={
                <Link to="/templates" className="text-link">
                  All templates <ArrowRight size={13} aria-hidden="true" />
                </Link>
              }
            />
            {templates.loading && !templates.data ? (
              <div className="tpl-mini-grid">
                {[0, 1, 2, 3].map((i) => (
                  <Skeleton key={i} className="tpl-mini-skeleton" />
                ))}
              </div>
            ) : templates.error && !templates.data ? (
              <ErrorBlock message={templates.error} onRetry={templates.reload} title="Could not load templates" />
            ) : (templates.data?.items ?? []).length === 0 ? (
              <p className="muted-note">No templates are available right now.</p>
            ) : (
              <div className="tpl-mini-grid">
                {(templates.data?.items ?? []).slice(0, 4).map((tpl) => (
                  <Link
                    key={tpl.id || tpl.name}
                    to={`/templates?focus=${encodeURIComponent(tpl.id || '')}`}
                    className="tpl-mini"
                  >
                    <span className={cx('tpl-mini-icon', `tpl-type-${(tpl.template_type || 'workflow').toLowerCase()}`)}>
                      {(tpl.template_type || '').toLowerCase() === 'hive' ? (
                        <UsersRound size={16} aria-hidden="true" />
                      ) : (
                        <Workflow size={16} aria-hidden="true" />
                      )}
                    </span>
                    <span className="tpl-mini-text">
                      <span className="tpl-mini-name">{tpl.name}</span>
                      <span className="tpl-mini-desc">{truncate(tpl.description || tpl.category || 'Template', 80)}</span>
                    </span>
                    <ArrowUpRight size={14} className="tpl-mini-arrow" aria-hidden="true" />
                  </Link>
                ))}
              </div>
            )}
          </section>
        </div>

        <aside className="dash-side">
          <section className="panel">
            <SectionHead
              icon={UsersRound}
              title="Your AI team"
              hint="Who is on the roster"
              actions={
                <Link to="/agents" className="text-link">
                  Manage <ArrowUpRight size={13} aria-hidden="true" />
                </Link>
              }
            />
            {team.error && !team.data ? (
              <ErrorBlock message={team.error} onRetry={team.reload} title="Could not load agents" />
            ) : team.loading && !team.data ? (
              <div className="team-mini-list">
                {[0, 1, 2].map((i) => (
                  <div key={i} className="team-mini-skeleton">
                    <Skeleton className="sk-avatar" />
                    <div className="sk-col">
                      <Skeleton className="sk-line sk-w-50" />
                      <Skeleton className="sk-line sk-w-35" />
                    </div>
                  </div>
                ))}
              </div>
            ) : (team.data?.items ?? []).length === 0 ? (
              <EmptyState
                icon={Bot}
                title="No agents yet"
                message="Design your first AI teammate to get started."
                action={
                  <LinkButton to="/agents/new" variant="primary" size="sm">
                    Create an agent
                  </LinkButton>
                }
                className="empty-compact"
              />
            ) : (
              <div className="team-mini-list">
                {(team.data?.items ?? []).map((agent) => (
                  <Link key={agent.id} to={`/agents/${agent.id}`} className="team-mini-row">
                    <Avatar name={agent.name} color={agent.avatar?.color} size="sm" />
                    <span className="team-mini-text">
                      <span className="team-mini-name">{agent.name || 'Untitled agent'}</span>
                      <span className="team-mini-role">{agent.role || agent.category || 'AI teammate'}</span>
                    </span>
                    <span
                      className={cx('mini-presence', agent.enabled === false ? 'is-off' : 'is-on')}
                      title={agent.enabled === false ? 'Disabled' : 'Enabled'}
                    />
                  </Link>
                ))}
              </div>
            )}
            <div className="team-mini-stats">
              <Link to="/hives" className="team-mini-stat">
                <strong>{hives.data?.total ?? '—'}</strong> <span>hives</span>
              </Link>
              <Link to="/workflows" className="team-mini-stat">
                <strong>{workflows.data?.total ?? '—'}</strong> <span>workflows</span>
              </Link>
              <Link to="/library" className="team-mini-stat">
                <strong>Tools</strong> <span>&amp; skills</span>
              </Link>
            </div>
          </section>

          <section className="panel">
            <SectionHead
              icon={Activity}
              title="System status"
              hint="Backend & model providers"
              actions={
                <Link to="/settings" className="text-link">
                  Settings <ArrowUpRight size={13} aria-hidden="true" />
                </Link>
              }
            />
            <div className="status-summary">
              <div className="status-summary-row">
                <span className="status-summary-label">
                  <Server size={14} aria-hidden="true" /> Crewvane backend
                </span>
                {system.loading && !system.status ? (
                  <Badge tone="neutral">Checking…</Badge>
                ) : system.connected ? (
                  <Badge tone="success">Online</Badge>
                ) : (
                  <Badge tone="danger">Unreachable</Badge>
                )}
              </div>
              <div className="status-summary-row">
                <span className="status-summary-label">
                  <Cpu size={14} aria-hidden="true" /> Studio Demo Engine
                </span>
                {demoActive ? <Badge tone="primary">Demo active</Badge> : <Badge tone="neutral">Standby</Badge>}
              </div>
              <div className="status-summary-row">
                <span className="status-summary-label">
                  <Database size={14} aria-hidden="true" /> Storage
                </span>
                {system.status?.storage?.type ? (
                  <Badge tone={system.status.storage.writeable === false ? 'danger' : 'neutral'}>
                    {titleCase(system.status.storage.type)}
                  </Badge>
                ) : (
                  <Badge tone="neutral">—</Badge>
                )}
              </div>
            </div>

            {system.error ? (
              <Callout tone="warning" title="Could not reach the backend">
                {system.error}{' '}
                <button type="button" className="text-link" onClick={system.refresh}>
                  Retry
                </button>
              </Callout>
            ) : null}

            {system.providers.length > 0 ? (
              <div className="provider-mini-list">
                {system.providers.slice(0, 3).map((provider) => (
                  <div key={provider.id} className="provider-mini-row">
                    <span className="provider-mini-name">
                      {provider.label || provider.id}
                      {provider.is_demo ? (
                        <Badge tone="primary" className="demo-badge">
                          Demo
                        </Badge>
                      ) : null}
                    </span>
                    <Badge tone={provider.available ? 'success' : 'neutral'}>
                      {provider.available ? 'Available' : provider.configured === false ? 'Not configured' : 'Unavailable'}
                    </Badge>
                  </div>
                ))}
                {leadProvider?.reason && !leadProvider.available ? (
                  <p className="provider-mini-reason">{truncate(leadProvider.reason, 130)}</p>
                ) : null}
              </div>
            ) : (
              <p className="muted-note">
                No live model provider is configured. The Studio Demo Engine simulates runs so you can explore every screen.
              </p>
            )}

            <p className="muted-note muted-note-sm">
              A Studio Demo run is always labelled <Badge tone="primary">Simulation</Badge> in the run view.
            </p>
            {runs.data?.items?.[0]?.created_at ? (
              <p className="muted-note muted-note-xs">Latest run activity {timeAgo(runs.data.items[0].created_at)}.</p>
            ) : null}
          </section>
        </aside>
      </div>

      <RunLauncher open={launcherOpen} onClose={() => setLauncherOpen(false)} />
    </div>
  );
}
