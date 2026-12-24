import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowUpRight,
  Bot,
  Check,
  ChevronDown,
  ClipboardList,
  Clock,
  Download,
  FileText,
  LayoutGrid,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ScrollText,
  Send,
  ShieldCheck,
  Square,
  Target,
  Timer,
  UsersRound,
  Workflow,
  XCircle,
} from 'lucide-react';
import type { Artifact, Run, RunApproval, RunEvent, RunStep } from '../api/types';
import {
  artifactContentUrl,
  definitions,
  downloadArtifact,
  errorMessage,
} from '../api/client';
import {
  clampPercent,
  cx,
  formatBytes,
  formatDateTime,
  formatDuration,
  formatElapsedSeconds,
  formatTime,
  formatUsd,
  isActiveStatus,
  isPlainObject,
  isTerminalStatus,
  modeLabel,
  parseJsonText,
  prettyJson,
  shortId,
  statusLabel,
  statusTone,
  targetHref,
  timeAgo,
  titleCase,
  truncate,
} from '../lib/format';
import { useDocumentTitle, useNow } from '../lib/hooks';
import { useRunStream, type RunStream } from '../lib/useRunStream';
import { Markdown } from '../lib/markdown';
import {
  Badge,
  Button,
  Callout,
  CopyButton,
  EmptyState,
  ErrorBlock,
  JsonBlock,
  JsonView,
  PageLoader,
  ProgressBar,
  SectionHead,
  StatusBadge,
} from '../components/ui';
import HiveMissionRoom from '../components/HiveMissionRoom';
import { orchestrationIcon, orchestrationTone } from '../components/RunRow';
import { useToast } from '../state/AppState';

type TabKey = 'overview' | 'steps' | 'hive' | 'events';

const TAB_ORDER: TabKey[] = ['overview', 'steps', 'hive', 'events'];

/* -------------------------------------------------------------- utilities */

function lower(value: unknown): string {
  return String(value ?? '').toLowerCase();
}

function runStreamLabel(stream: RunStream['stream']): string {
  if (stream === 'live') return 'Live stream';
  if (stream === 'connecting') return 'Connecting…';
  if (stream === 'reconnecting') return 'Reconnecting…';
  if (stream === 'polling') return 'Polling snapshot';
  return 'Snapshot';
}

function StreamBadge({ stream, terminal }: { stream: RunStream['stream']; terminal: boolean }) {
  const tone = stream === 'live' ? 'is-live' : stream === 'polling' ? 'is-polling' : stream === 'off' ? 'is-off' : 'is-connecting';
  return (
    <span className={cx('stream-status', tone)} title="Run updates arrive over a WebSocket with REST snapshot polling as a fallback.">
      <span className="stream-dot" aria-hidden="true" />
      {terminal && stream === 'off' ? 'Final snapshot' : runStreamLabel(stream)}
    </span>
  );
}

function computeElapsed(run: Run, now: number, terminal: boolean): number {
  if (terminal && typeof run.elapsed_seconds === 'number' && Number.isFinite(run.elapsed_seconds)) {
    return Math.max(0, run.elapsed_seconds);
  }
  if (run.started_at) {
    const start = Date.parse(run.started_at);
    if (Number.isFinite(start)) {
      const end = run.finished_at ? Date.parse(run.finished_at) : now;
      if (Number.isFinite(end)) return Math.max(0, (end - start) / 1000);
    }
  }
  if (typeof run.elapsed_seconds === 'number' && Number.isFinite(run.elapsed_seconds)) return Math.max(0, run.elapsed_seconds);
  return 0;
}

function isDemoRun(run: Run): boolean {
  if (typeof run.model_provider === 'string' && /demo/i.test(run.model_provider)) return true;
  if (run.model_provider && typeof run.model_provider === 'object') {
    const record = run.model_provider as Record<string, unknown>;
    return Boolean(record.is_demo) || /demo/i.test(String(record.label ?? '') + String(record.type ?? ''));
  }
  return false;
}

function approvalPending(approval: RunApproval): boolean {
  const status = lower(approval.status);
  if (status === 'pending' || status === 'requested' || status === 'waiting') return true;
  if (status === 'approved' || status === 'rejected') return false;
  return !approval.decided_at;
}

function resultToText(value: unknown): string {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** Structured orchestration results carry a Markdown deliverable plus metadata. */
function resultMarkdown(value: unknown): string {
  if (!isPlainObject(value)) return '';
  for (const key of ['text', 'final_result']) {
    const candidate = value[key];
    if (typeof candidate === 'string' && candidate.trim()) return candidate;
  }
  return '';
}

function inputTemplate(schema: unknown): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  if (!isPlainObject(schema)) return result;
  const properties = isPlainObject(schema.properties) ? schema.properties : null;
  if (!properties) return result;
  for (const [key, raw] of Object.entries(properties)) {
    const property = isPlainObject(raw) ? raw : {};
    if ('default' in property) result[key] = property.default;
    else if ('example' in property) result[key] = property.example;
    else if (property.type === 'number' || property.type === 'integer') result[key] = 0;
    else if (property.type === 'boolean') result[key] = false;
    else if (property.type === 'array') result[key] = [];
    else if (property.type === 'object') result[key] = {};
    else result[key] = '';
  }
  return result;
}

function isHiveRun(run: Run): boolean {
  return lower(run.orchestration_type) === 'hive' || Boolean(run.hive_state);
}

/* ------------------------------------------------------------------ main */

export default function RunDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const toast = useToast();
  const stream = useRunStream(id);
  const { run, events } = stream;
  const [searchParams, setSearchParams] = useSearchParams();
  const [actionBusy, setActionBusy] = useState<string | null>(null);

  const status = lower(run?.status);
  const terminal = Boolean(run && (run.is_terminal || isTerminalStatus(status)));
  const now = useNow(1000, Boolean(run) && !terminal);

  const showHive = Boolean(run && isHiveRun(run));
  const tabs = useMemo<TabKey[]>(() => (showHive ? TAB_ORDER : TAB_ORDER.filter((entry) => entry !== 'hive')), [showHive]);
  const rawTab = searchParams.get('tab') as TabKey | null;
  const tab: TabKey = rawTab && tabs.includes(rawTab) ? rawTab : 'overview';

  useDocumentTitle(run ? run.title || run.task || 'Run' : 'Run');

  function setTab(next: TabKey) {
    const nextParams = new URLSearchParams(searchParams);
    if (next === 'overview') nextParams.delete('tab');
    else nextParams.set('tab', next);
    setSearchParams(nextParams, { replace: true });
  }

  useEffect(() => {
    setActionBusy(null);
  }, [id]);

  async function handleControl(action: 'pause' | 'resume' | 'cancel' | 'retry') {
    if (!run) return;
    if (action === 'cancel' && !window.confirm('Cancel this run? Work in progress will stop and cannot be resumed.')) return;
    if (
      action === 'retry' &&
      !window.confirm('Retry this run? A new run is created with the same task, target and input. This run stays in the history.')
    ) {
      return;
    }
    setActionBusy(action);
    try {
      const next = await definitions.controlRun(run.id, { action });
      if (action === 'retry' && next?.id && next.id !== run.id) {
        toast.success('Retry started as a new run.');
        navigate(`/runs/${next.id}`);
        return;
      }
      if (next?.id === run.id) stream.applyRun(next);
      toast.success(
        action === 'pause'
          ? 'Run paused.'
          : action === 'resume'
            ? 'Run resumed.'
            : action === 'cancel'
              ? 'Run cancelled.'
              : 'Retry requested.',
      );
      stream.refresh();
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setActionBusy(null);
    }
  }

  function handleRunUpdated(next: Run) {
    stream.applyRun(next);
    stream.refresh();
  }

  if (!run) {
    return (
      <div className="run-detail">
        <div className="run-detail-top">
          <Link to="/runs" className="back-link">
            <ArrowLeft size={15} aria-hidden="true" /> All runs
          </Link>
        </div>
        {stream.loading && !stream.error ? (
          <PageLoader label="Loading run…" />
        ) : stream.error ? (
          <ErrorBlock title="Could not load this run" message={stream.error} onRetry={stream.refresh} />
        ) : (
          <EmptyState
            icon={FileText}
            title="Run not found"
            message="This run may have been removed, or the link is no longer valid."
            action={
              <Link to="/runs" className="btn btn-secondary">
                Back to runs
              </Link>
            }
          />
        )}
      </div>
    );
  }

  const type = lower(run.orchestration_type) || 'agent';
  const ModeIcon = orchestrationIcon(type);
  const title = (run.title || '').trim();
  const taskText = (run.task || '').trim();
  const heading = title || (taskText ? truncate(taskText, 88) : 'Untitled run');
  const showTaskLine = Boolean(taskText) && (title ? taskText !== title : taskText.length > 88);
  const percent = clampPercent(run.progress);
  const elapsed = computeElapsed(run, now, terminal);
  const paused = status === 'paused';
  const waiting = status === 'waiting_input' || status === 'waiting_approval' || status === 'waiting';
  const canPause = !terminal && !paused && !waiting;
  const demo = isDemoRun(run);
  const steps = Array.isArray(run.steps) ? run.steps : [];
  const approvals = Array.isArray(run.approvals) ? run.approvals : [];
  const pendingApprovals = approvals.filter(approvalPending).length;

  const targetLabel = run.target_name || run.target_slug || run.target_id || '—';
  const targetLink = run.target_id ? targetHref(type, run.target_id) : '#';
  const targetIsLink = run.target_id && targetLink !== '#';

  return (
    <div className="run-detail">
      <div className="run-detail-top">
        <Link to="/runs" className="back-link">
          <ArrowLeft size={15} aria-hidden="true" /> All runs
        </Link>
        <span className="run-detail-top-id">
          <span className="muted small">Run</span> <code>{shortId(run.id, 10)}</code>
          <CopyButton text={run.id} label="Copy id" size={12} />
        </span>
      </div>

      <header className={cx('run-hero panel', `run-status-${lower(run.status)}`)}>
        <div className="run-hero-top">
          <div className="run-hero-title-wrap">
            <span className={cx('run-hero-icon', orchestrationTone(type))} aria-hidden="true">
              <ModeIcon size={26} strokeWidth={1.7} />
            </span>
            <div className="run-hero-titles">
              <div className="run-hero-eyebrow">
                <span className="eyebrow">{modeLabel(type)} {type === 'hive' ? 'mission' : 'run'}</span>
                {demo ? (
                  <span className="demo-badge" title="This run was produced by the Studio Demo Engine — deterministic local synthesis, not live model inference.">
                    Simulation · Studio Demo Engine
                  </span>
                ) : null}
                {run.retried_from ? (
                  <Link to={`/runs/${run.retried_from}`} className="run-retry-link">
                    Retried from {shortId(run.retried_from, 8)}
                  </Link>
                ) : null}
              </div>
              <h1 className="run-hero-title">{heading}</h1>
              {showTaskLine ? <p className="run-hero-task">{taskText}</p> : null}
            </div>
          </div>

          <div className="run-hero-status">
            <StatusBadge status={run.status} pulse={!terminal && status === 'running'} />
            <div className="run-controls" role="group" aria-label="Run controls">
              {canPause ? (
                <Button
                  variant="secondary"
                  size="sm"
                  icon={Pause}
                  loading={actionBusy === 'pause'}
                  disabled={actionBusy !== null}
                  onClick={() => void handleControl('pause')}
                >
                  Pause
                </Button>
              ) : null}
              {paused ? (
                <Button
                  variant="primary"
                  size="sm"
                  icon={Play}
                  loading={actionBusy === 'resume'}
                  disabled={actionBusy !== null}
                  onClick={() => void handleControl('resume')}
                >
                  Resume
                </Button>
              ) : null}
              {!terminal ? (
                <Button
                  variant="danger"
                  size="sm"
                  icon={Square}
                  loading={actionBusy === 'cancel'}
                  disabled={actionBusy !== null}
                  onClick={() => void handleControl('cancel')}
                >
                  Cancel
                </Button>
              ) : null}
              {terminal ? (
                <Button
                  variant="secondary"
                  size="sm"
                  icon={RotateCcw}
                  loading={actionBusy === 'retry'}
                  disabled={actionBusy !== null}
                  onClick={() => void handleControl('retry')}
                >
                  Retry as new run
                </Button>
              ) : null}
              <button
                type="button"
                className="icon-btn"
                onClick={stream.refresh}
                title="Refresh snapshot now"
                aria-label="Refresh snapshot now"
              >
                <RefreshCw size={15} className={stream.loading ? 'spin' : ''} aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>

        <div className="run-hero-progress">
          <div className="run-progress-head">
            <span className="run-progress-current">
              {run.current_step_name ? (
                <>
                  <span className="muted">Current step</span> <strong>{run.current_step_name}</strong>
                </>
              ) : terminal ? (
                statusLabel(run.status)
              ) : (
                'Progress'
              )}
            </span>
            <span className="run-progress-pct">{percent}%</span>
          </div>
          <ProgressBar
            value={percent}
            tone={status === 'completed' ? 'success' : status === 'failed' ? 'danger' : status === 'cancelled' || status === 'canceled' ? 'neutral' : 'primary'}
            label={`Run progress ${percent}%`}
          />
        </div>

        <div className="run-hero-meta">
          <span className="run-meta-item">
            <Target size={15} aria-hidden="true" />
            <span className="muted">Target</span>
            {targetIsLink ? (
              <Link to={targetLink} className="run-meta-link">
                {targetLabel}
                {run.target_version != null ? <span className="run-meta-version">v{run.target_version}</span> : null}
              </Link>
            ) : (
              <strong>
                {targetLabel}
                {run.target_version != null ? <span className="run-meta-version">v{run.target_version}</span> : null}
              </strong>
            )}
          </span>
          <span className="run-meta-item">
            <Timer size={15} aria-hidden="true" />
            <span className="muted">Elapsed</span>
            <strong className="run-elapsed">{formatElapsedSeconds(elapsed)}</strong>
          </span>
          <span className="run-meta-item">
            <Clock size={15} aria-hidden="true" />
            <span className="muted">Started</span>
            <span title={run.started_at ? formatDateTime(run.started_at) : undefined}>
              {run.started_at ? timeAgo(run.started_at) : 'Not started yet'}
            </span>
          </span>
          <span className="run-meta-item run-meta-right">
            <StreamBadge stream={stream.stream} terminal={terminal} />
          </span>
        </div>
      </header>

      {stream.pollError ? (
        <Callout
          tone="warning"
          title="Live updates are degraded"
          actions={
            <button type="button" className="link-button" onClick={stream.refresh}>
              Retry now
            </button>
          }
        >
          Showing the last snapshot we received. The last refresh failed: {stream.pollError}
        </Callout>
      ) : null}

      <nav className="run-tabs" role="tablist" aria-label="Run views">
        <button
          type="button"
          role="tab"
          id="run-tab-overview"
          aria-selected={tab === 'overview'}
          className={cx('run-tab', tab === 'overview' && 'is-active')}
          onClick={() => setTab('overview')}
        >
          <LayoutGrid size={15} aria-hidden="true" /> Overview
          {pendingApprovals > 0 ? <span className="run-tab-alert">{pendingApprovals}</span> : null}
        </button>
        <button
          type="button"
          role="tab"
          id="run-tab-steps"
          aria-selected={tab === 'steps'}
          className={cx('run-tab', tab === 'steps' && 'is-active')}
          onClick={() => setTab('steps')}
        >
          <ClipboardList size={15} aria-hidden="true" /> Steps
          <span className="run-tab-count">{steps.length}</span>
        </button>
        {showHive ? (
          <button
            type="button"
            role="tab"
            id="run-tab-hive"
            aria-selected={tab === 'hive'}
            className={cx('run-tab', tab === 'hive' && 'is-active')}
            onClick={() => setTab('hive')}
          >
            <UsersRound size={15} aria-hidden="true" /> Mission room
            {run.hive_state?.tasks?.length ? <span className="run-tab-count">{run.hive_state.tasks.length}</span> : null}
          </button>
        ) : null}
        <button
          type="button"
          role="tab"
          id="run-tab-events"
          aria-selected={tab === 'events'}
          className={cx('run-tab', tab === 'events' && 'is-active')}
          onClick={() => setTab('events')}
        >
          <ScrollText size={15} aria-hidden="true" /> Events
          <span className="run-tab-count">{events.length}</span>
        </button>
        <span className="run-tabs-spacer" />
        <span className="run-tabs-stream">
          <StreamBadge stream={stream.stream} terminal={terminal} />
          {stream.lastUpdatedAt ? <span className="run-tabs-updated">updated {timeAgo(new Date(stream.lastUpdatedAt).toISOString())}</span> : null}
        </span>
      </nav>

      <div className="run-tab-panels">
        {tab === 'overview' ? <RunOverview run={run} onUpdated={handleRunUpdated} /> : null}
        {tab === 'steps' ? <RunSteps run={run} terminal={terminal} /> : null}
        {tab === 'hive' ? <HiveMissionRoom run={run} /> : null}
        {tab === 'events' ? (
          <RunEventsTab events={events} stream={stream.stream} terminal={terminal} trimmed={stream.eventsTrimmed} />
        ) : null}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------- overview */

function RunOverview({ run, onUpdated }: { run: Run; onUpdated: (run: Run) => void }) {
  const status = lower(run.status);
  const terminal = Boolean(run.is_terminal || isTerminalStatus(status));
  const waiting = run.waiting_for ?? null;
  const approvals = Array.isArray(run.approvals) ? run.approvals : [];
  const artifacts = Array.isArray(run.artifacts) ? run.artifacts : [];
  const hiveFinal = run.hive_state?.final_result;
  const isStringResult = typeof run.result === 'string';
  const hasObjectResult = run.result != null && !isStringResult;
  const objectResultText = hasObjectResult ? resultMarkdown(run.result) : '';
  const resultText = isStringResult ? (run.result as string) : objectResultText;
  const fallbackText = resultText || (typeof hiveFinal === 'string' ? hiveFinal : '');
  const hasStructuredResult = hasObjectResult && Object.keys(run.result as Record<string, unknown>).length > 0;
  const resultEmpty = !fallbackText.trim() && !hasStructuredResult;
  const pendingApprovals = approvals.filter(approvalPending);
  const showApprovalSection = approvals.length > 0 || status === 'waiting_approval' || waiting?.type === 'approval';
  const showInputSection = waiting?.type === 'input' || status === 'waiting_input';

  return (
    <div className="run-overview">
      <div className="run-overview-callouts">
        {status === 'failed' ? (
          <Callout tone="danger" title="Run failed">
            {run.error || 'The run ended without recording an error message.'}
          </Callout>
        ) : null}
        {status === 'cancelled' || status === 'canceled' ? (
          <Callout tone="warning" title="Run cancelled">
            {run.error || 'This run was cancelled. Its partial results, steps and events remain below and in the other tabs.'}
          </Callout>
        ) : null}
        {status === 'failed' && run.error ? null : run.error && !terminal ? (
          <Callout tone="warning" title="Runtime reported an error">
            {run.error}
          </Callout>
        ) : null}
        {status === 'paused' ? (
          <Callout tone="warning" title="Run paused">
            This run is paused and nothing is progressing. Its state is preserved — use Resume in the header to continue.
          </Callout>
        ) : null}
        {status === 'waiting_input' ? (
          <Callout tone="info" title="The team needs input">
            Answer the request below and the run will continue where it left off.
          </Callout>
        ) : null}
        {status === 'waiting_approval' ? (
          <Callout tone="warning" title="Approval needed">
            {pendingApprovals.length > 0
              ? 'The run is waiting for a human decision. Approve or reject the pending request below to continue.'
              : waiting?.prompt || 'The run is waiting for you to decide on a pending approval. If no request is shown, try refreshing the snapshot.'}
          </Callout>
        ) : null}
        {status === 'waiting' ? (
          <Callout tone="warning" title="The run is waiting">
            {waiting?.prompt || 'The runtime is waiting before it continues. Check the steps and events tabs for details.'}
          </Callout>
        ) : null}
        {waiting && waiting.type && !['input', 'approval'].includes(waiting.type) ? (
          <Callout tone="info" title={`Waiting for ${waiting.type}`}>
            {waiting.prompt || 'The run is waiting for an external signal.'}
            <JsonBlock label="Waiting-for details" value={waiting} />
          </Callout>
        ) : null}
        {demoNote(run)}
      </div>

      {showApprovalSection ? (
        <ApprovalsPanel run={run} approvals={approvals} onUpdated={onUpdated} />
      ) : null}

      {showInputSection ? (
        <InputRequestForm run={run} onUpdated={onUpdated} />
      ) : status === 'waiting_input' ? (
        <Callout tone="info" title="Waiting for input" actions={<Button variant="secondary" size="sm" onClick={() => onUpdated(run)}>Refresh</Button>}>
          The run is waiting for input, but no input request payload is available yet. Refresh the snapshot in a moment.
        </Callout>
      ) : null}

      <div className="run-overview-grid">
        <div className="run-overview-main">
          <section className={cx('panel run-result-panel', resultEmpty && 'is-empty')}>
            <SectionHead
              icon={FileText}
              title="Result"
              hint={resultEmpty ? 'The synthesised deliverable will appear here.' : 'The deliverable produced by this run.'}
              actions={
                resultEmpty ? undefined : (
                  <CopyButton
                    text={fallbackText || resultToText(run.result)}
                    label="Copy result"
                    size={13}
                  />
                )
              }
            />
            {resultEmpty ? (
              <div className="run-result-empty">
                {terminal ? (
                  <>
                    <FileText size={22} aria-hidden="true" />
                    <div>
                      <strong>No result was recorded</strong>
                      <p className="muted small">
                        This run ended without a text result. Check {status === 'failed' ? 'the error above and ' : ''}the Steps and
                        Events tabs for what happened.
                      </p>
                    </div>
                  </>
                ) : (
                  <>
                    <Loader2 size={20} className="spin" aria-hidden="true" />
                    <div>
                      <strong>The team is still working</strong>
                      <p className="muted small">
                        The result will appear here as soon as the run finishes. Follow live progress on the Steps
                        {isHiveRun(run) ? ' and Mission room' : ''} tabs.
                      </p>
                    </div>
                  </>
                )}
              </div>
            ) : fallbackText.trim() ? (
              <div className="run-result-body md-body">
                <Markdown text={fallbackText} />
              </div>
            ) : hasStructuredResult ? (
              <div className="run-result-body">
                <JsonView value={run.result} />
              </div>
            ) : null}
            {hasStructuredResult && fallbackText.trim() ? (
              <JsonBlock
                label="Structured result"
                value={run.result}
                className="run-result-structured"
              />
            ) : null}
          </section>

          {approvals.length > 0 && !showApprovalSection ? null : null}
          {approvals.length > 0 ? (
            <section className="panel run-approval-history">
              <SectionHead
                icon={ShieldCheck}
                title="Approval history"
                hint="Every human decision made on this run, with its note."
                actions={<span className="run-count-pill">{approvals.length}</span>}
              />
              {approvals.every((approval) => approvalPending(approval)) ? (
                <p className="muted small">No approval decisions have been recorded yet.</p>
              ) : (
                <ul className="approval-history-list">
                  {approvals
                    .filter((approval) => !approvalPending(approval))
                    .map((approval) => (
                      <li key={approval.id} className="approval-history-item">
                        <StatusBadge status={approval.status} />
                        <span className="approval-history-prompt">{approval.prompt || 'Approval request'}</span>
                        <span className="muted small approval-history-meta">
                          {approval.decided_at ? formatDateTime(approval.decided_at) : '—'}
                          {approval.decided_by ? ` · by ${approval.decided_by}` : ''}
                        </span>
                        {approval.decision_note ? (
                          <span className="approval-history-note">“{approval.decision_note}”</span>
                        ) : null}
                      </li>
                    ))}
                </ul>
              )}
            </section>
          ) : null}
        </div>

        <aside className="run-overview-side">
          <RunFacts run={run} />
          <section className="panel run-artifacts">
            <SectionHead
              icon={FileText}
              title="Artifacts"
              hint="Files produced by the run. Open in a new tab or download a copy."
              actions={<span className="run-count-pill">{artifacts.length}</span>}
            />
            {artifacts.length === 0 ? (
              <p className="muted small run-artifacts-empty">
                No artifacts yet.{' '}
                {terminal ? 'This run did not produce any files.' : 'They will appear here as steps create them.'}
              </p>
            ) : (
              <div className="run-artifact-list">
                {artifacts.map((artifact) => (
                  <RunArtifactCard key={artifact.id} artifact={artifact} />
                ))}
              </div>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}

/** A small inline note when the run was produced by the Studio Demo Engine. */
function demoNote(run: Run): React.ReactNode {
  if (!isDemoRun(run)) return null;
  return (
    <Callout tone="info" title="Simulation — Studio Demo Engine">
      This run used the offline Studio Demo Engine: deterministic local synthesis from the agents' inputs, not live model
      inference. Treat its output as a demonstration of the workflow rather than researched fact.
    </Callout>
  );
}

/* ---------------------------------------------------------------- facts */

function RunFacts({ run }: { run: Run }) {
  const type = lower(run.orchestration_type) || 'agent';
  const provider =
    typeof run.model_provider === 'string'
      ? run.model_provider
      : run.model_provider
        ? String((run.model_provider as Record<string, unknown>).label ?? JSON.stringify(run.model_provider))
        : '—';
  return (
    <section className="panel run-facts-panel">
      <SectionHead icon={ScrollText} title="Run facts" hint="Identifiers, timestamps and the settings this run used." />
      <dl className="run-facts">
        <div>
          <dt>Run ID</dt>
          <dd className="run-fact-id">
            <code>{run.id}</code>
            <CopyButton text={run.id} label="Copy" size={12} />
          </dd>
        </div>
        <div>
          <dt>Orchestration</dt>
          <dd>{modeLabel(type)}</dd>
        </div>
        <div>
          <dt>Target</dt>
          <dd>
            {run.target_id ? (
              <Link to={targetHref(type, run.target_id)}>{run.target_name || run.target_slug || run.target_id}</Link>
            ) : (
              run.target_name || '—'
            )}
            {run.target_version != null ? <span className="muted"> · v{run.target_version}</span> : null}
          </dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>{formatDateTime(run.created_at)}</dd>
        </div>
        <div>
          <dt>Started</dt>
          <dd>{formatDateTime(run.started_at)}</dd>
        </div>
        <div>
          <dt>Finished</dt>
          <dd>{formatDateTime(run.finished_at)}</dd>
        </div>
        <div>
          <dt>Source</dt>
          <dd>{run.source ? titleCase(run.source) : '—'}</dd>
        </div>
        <div>
          <dt>Model provider</dt>
          <dd>
            {provider}
            {isDemoRun(run) ? <Badge tone="warning">simulation</Badge> : null}
          </dd>
        </div>
        <div>
          <dt>Latency</dt>
          <dd>{run.latency_ms != null && run.latency_ms > 0 ? formatDuration(run.latency_ms) : '—'}</dd>
        </div>
        <div>
          <dt>Estimated cost</dt>
          <dd>{formatUsd(run.cost_usd)}</dd>
        </div>
        <div>
          <dt>Memory recalls</dt>
          <dd>{Number(run.budget_usage?.memory_recalls ?? 0)}</dd>
        </div>
        {Array.isArray(run.budget_usage?.fallbacks) && run.budget_usage.fallbacks.length > 0 ? (
          <div>
            <dt>Model fallbacks</dt>
            <dd>{run.budget_usage.fallbacks.length}</dd>
          </div>
        ) : null}
        {run.retried_from ? (
          <div>
            <dt>Retried from</dt>
            <dd>
              <Link to={`/runs/${run.retried_from}`}>
                <code>{shortId(run.retried_from, 12)}</code>
              </Link>
            </dd>
          </div>
        ) : null}
        {run.waiting_for ? (
          <div>
            <dt>Waiting for</dt>
            <dd>{titleCase(run.waiting_for.type ?? 'unknown')}</dd>
          </div>
        ) : null}
      </dl>
      <div className="run-facts-input">
        <JsonBlock label="Run input" value={run.input ?? {}} />
      </div>
    </section>
  );
}

/* ------------------------------------------------------------ approvals */

function ApprovalsPanel({
  run,
  approvals,
  onUpdated,
}: {
  run: Run;
  approvals: RunApproval[];
  onUpdated: (run: Run) => void;
}) {
  const pending = approvals.filter(approvalPending).length;
  return (
    <section className="panel run-approvals">
      <SectionHead
        icon={ShieldCheck}
        title="Approvals"
        hint="Human-in-the-loop decisions requested by the runtime. Decide to let the run continue."
        actions={pending > 0 ? <span className="run-count-pill is-warning">{pending} awaiting</span> : undefined}
      />
      <div className="approval-list">
        {approvals.map((approval) => (
          <ApprovalCard key={approval.id} run={run} approval={approval} onUpdated={onUpdated} />
        ))}
      </div>
    </section>
  );
}

function ApprovalCard({
  run,
  approval,
  onUpdated,
}: {
  run: Run;
  approval: RunApproval;
  onUpdated: (run: Run) => void;
}) {
  const toast = useToast();
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null);
  const pending = approvalPending(approval);
  const details = approval.details;
  const hasDetails = details != null && !(isPlainObject(details) && Object.keys(details).length === 0);

  async function decide(decision: 'approve' | 'reject') {
    setBusy(decision);
    try {
      const next = await definitions.decideApproval(run.id, approval.id, decision, note.trim() || undefined);
      toast.success(decision === 'approve' ? 'Approved — the run will continue.' : 'Rejected — the run has been told.');
      if (next?.id === run.id) onUpdated(next);
      setNote('');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <article className={cx('approval-card', pending && 'is-pending')}>
      <header className="approval-head">
        <div className="approval-head-main">
          <span className="approval-icon" aria-hidden="true">
            {pending ? <ShieldCheck size={17} /> : approval.status === 'approved' ? <Check size={17} /> : <XCircle size={17} />}
          </span>
          <div>
            <p className="approval-prompt">{approval.prompt || 'Approval request'}</p>
            <p className="approval-meta muted small">
              Requested {approval.created_at ? formatDateTime(approval.created_at) : '—'}
              {approval.step_id ? ` · step ${shortId(approval.step_id, 8)}` : ''}
              {approval.decided_at ? ` · decided ${formatDateTime(approval.decided_at)}` : ''}
              {approval.decided_by ? ` · by ${approval.decided_by}` : ''}
            </p>
          </div>
        </div>
        <StatusBadge status={approval.status ?? (pending ? 'pending' : 'unknown')} pulse={pending} />
      </header>

      {hasDetails ? (
        <div className="approval-details">
          <JsonBlock label="Request details" value={details} defaultOpen={pending} />
        </div>
      ) : null}

      {approval.decision_note ? (
        <p className="approval-decided-note">
          <strong>Note:</strong> {approval.decision_note}
        </p>
      ) : null}

      {pending ? (
        <div className="approval-decision">
          <label className="approval-note">
            <span className="approval-note-label">Optional note for the record</span>
            <textarea
              rows={2}
              value={note}
              placeholder="Why are you approving or rejecting this?"
              onChange={(event) => setNote(event.target.value)}
              disabled={busy !== null}
            />
          </label>
          <div className="approval-actions">
            <span className="muted small">Approving resumes the run; rejecting tells the runtime to take the failure path.</span>
            <div className="approval-action-buttons">
              <Button
                variant="danger"
                icon={XCircle}
                size="sm"
                loading={busy === 'reject'}
                disabled={busy !== null}
                onClick={() => void decide('reject')}
              >
                Reject
              </Button>
              <Button
                variant="primary"
                icon={Check}
                size="sm"
                loading={busy === 'approve'}
                disabled={busy !== null}
                onClick={() => void decide('approve')}
              >
                Approve
              </Button>
            </div>
          </div>
        </div>
      ) : null}
    </article>
  );
}

/* ----------------------------------------------------------- input request */

function InputRequestForm({ run, onUpdated }: { run: Run; onUpdated: (run: Run) => void }) {
  const toast = useToast();
  const waiting = run.waiting_for;
  const schema = waiting?.schema ?? null;
  const schemaKey = useMemo(() => JSON.stringify(schema ?? null), [schema]);
  const template = useMemo(() => {
    try {
      return prettyJson(inputTemplate(schema));
    } catch {
      return '{}';
    }
  }, [schemaKey]);
  const [text, setText] = useState(template);
  const [localError, setLocalError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setText(template);
    setLocalError(null);
  }, [template, run.id]);

  async function submit() {
    const parsed = parseJsonText(text, 'Input', false);
    if (!parsed.ok) {
      setLocalError(parsed.error);
      return;
    }
    if (!isPlainObject(parsed.value)) {
      setLocalError('Input must be a JSON object, for example {"answer": "…"}.');
      return;
    }
    setBusy(true);
    setLocalError(null);
    try {
      const next = await definitions.submitRunInput(run.id, parsed.value);
      toast.success('Input submitted — the run is continuing.');
      if (next?.id === run.id) onUpdated(next);
    } catch (err) {
      const message = errorMessage(err);
      setLocalError(message);
      toast.error(message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel input-request">
      <SectionHead
        icon={Send}
        title="Input requested"
        hint="The runtime is paused at a step waiting for data from you. Submit a JSON object to continue the run."
      />
      <p className="input-request-prompt">{waiting?.prompt || 'The run needs more information before it can continue.'}</p>
      {schema && !(isPlainObject(schema) && Object.keys(schema).length === 0) ? (
        <div className="input-request-schema">
          <JsonBlock label="Expected input schema" value={schema} defaultOpen />
        </div>
      ) : null}
      <div className="input-request-form">
        <label className="input-request-label" htmlFor="run-input-textarea">
          Your input <span className="muted small">— must be a JSON object</span>
        </label>
        <textarea
          id="run-input-textarea"
          className="code-textarea input-request-textarea"
          rows={8}
          spellCheck={false}
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            if (localError) setLocalError(null);
          }}
          disabled={busy}
          aria-invalid={Boolean(localError)}
          aria-describedby={localError ? 'run-input-error' : undefined}
        />
        {localError ? (
          <p className="input-request-error" id="run-input-error" role="alert">
            <AlertTriangle size={14} aria-hidden="true" /> {localError}
          </p>
        ) : (
          <p className="muted small">
            Not sure what to send? The schema above lists the expected fields; edit the template before submitting.
          </p>
        )}
        <div className="input-request-actions">
          <span className="muted small">Submitting resumes the run at its waiting step.</span>
          <Button
            variant="primary"
            icon={Send}
            loading={busy}
            disabled={busy || !text.trim()}
            onClick={() => void submit()}
          >
            Submit input
          </Button>
        </div>
      </div>
    </section>
  );
}

/* -------------------------------------------------------------- artifacts */

function RunArtifactCard({ artifact }: { artifact: Artifact }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const name = artifact.name || `artifact-${shortId(artifact.id, 6)}`;

  async function handleDownload() {
    setBusy(true);
    try {
      await downloadArtifact(artifact);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="run-artifact">
      <span className="run-artifact-icon" aria-hidden="true">
        <FileText size={17} />
      </span>
      <div className="run-artifact-main">
        <strong className="run-artifact-name" title={name}>
          {name}
        </strong>
        <span className="run-artifact-meta muted small">
          {artifact.media_type || 'file'}
          {artifact.size_bytes != null ? ` · ${formatBytes(artifact.size_bytes)}` : ''}
          {artifact.created_at ? ` · ${timeAgo(artifact.created_at)}` : ''}
        </span>
        {artifact.description ? <p className="run-artifact-desc">{artifact.description}</p> : null}
        <div className="run-artifact-actions">
          <a
            className="btn btn-secondary btn-sm"
            href={artifactContentUrl(artifact.id)}
            target="_blank"
            rel="noopener noreferrer"
            title="Open this artifact in a new tab"
          >
            <ArrowUpRight size={14} aria-hidden="true" />
            <span className="btn-label">Open</span>
          </a>
          <Button variant="secondary" size="sm" icon={Download} loading={busy} onClick={() => void handleDownload()}>
            Download
          </Button>
        </div>
      </div>
    </article>
  );
}

/* ----------------------------------------------------------------- steps */

function stepDuration(step: RunStep): string {
  if (typeof step.duration_ms === 'number' && Number.isFinite(step.duration_ms)) return formatDuration(step.duration_ms);
  if (step.started_at && step.finished_at) {
    const start = Date.parse(step.started_at);
    const end = Date.parse(step.finished_at);
    if (Number.isFinite(start) && Number.isFinite(end) && end >= start) return formatDuration(end - start);
  }
  return step.started_at && !step.finished_at ? 'running…' : '—';
}

function RunSteps({ run, terminal }: { run: Run; terminal: boolean }) {
  const steps = Array.isArray(run.steps) ? run.steps : [];
  const status = lower(run.status);
  return (
    <div className="run-steps-panel panel">
      <SectionHead
        icon={ClipboardList}
        title="Steps & timeline"
        hint="Every planner, agent, tool, review and synthesis step, in the order it ran. Select a step for its input, output and error."
        actions={<span className="run-count-pill">{steps.length} steps</span>}
      />
      {steps.length === 0 ? (
        <EmptyState
          icon={ClipboardList}
          title={terminal ? 'No steps were recorded' : 'No steps yet'}
          message={
            terminal
              ? `This run ended (${statusLabel(status)}) before any steps were recorded.${run.error ? ` Error: ${run.error}` : ''}`
              : 'The runtime records each step as it starts. This list will fill in automatically as the run progresses.'
          }
        />
      ) : (
        <ol className="run-step-list">
          {steps.map((step, index) => (
            <StepCard
              key={step.id ?? `${step.node_id ?? 'step'}-${index}`}
              step={step}
              index={index}
              current={Boolean(step.id) && step.id === run.current_step_id}
            />
          ))}
        </ol>
      )}
    </div>
  );
}

function StepCard({ step, index, current }: { step: RunStep; index: number; current: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const status = lower(step.status);
  const hasInput = step.input != null;
  const hasOutput = step.output != null && !(typeof step.output === 'string' && !step.output.trim());
  const actor = step.actor?.name || step.actor?.id || step.actor?.type || '';
  const retries = step.retries;
  const retryText =
    retries && (retries.count != null || retries.max_retries != null)
      ? `${retries.count ?? 0}${retries.max_retries != null ? ` / ${retries.max_retries}` : ''} retries${retries.reason ? ` · ${retries.reason}` : ''}`
      : '';
  // Polling refresh can replace step objects; keep local expanded state keyed by the step id.
  useEffect(() => {
    setExpanded(false);
  }, [step.id]);

  return (
    <li className={cx('run-step', `step-status-${status}`, current && 'is-current')}>
      <span className="run-step-marker" aria-hidden="true">
        {status === 'running' ? <Loader2 size={14} className="spin" /> : status === 'failed' ? <XCircle size={14} /> : status === 'completed' ? <Check size={14} /> : index + 1}
      </span>
      <div className="run-step-card">
        <button
          type="button"
          className="run-step-head"
          onClick={() => setExpanded((value) => !value)}
          aria-expanded={expanded}
          aria-controls={`step-body-${index}`}
        >
          <span className="run-step-titleline">
            <strong className="run-step-name">{step.name || step.node_id || step.step_type || `Step ${index + 1}`}</strong>
            {current ? <span className="run-step-current-badge">current</span> : null}
            {step.step_type ? <span className="run-step-type muted small">{titleCase(step.step_type)}</span> : null}
            {step.node_id ? <code className="run-step-node">{step.node_id}</code> : null}
          </span>
          <span className="run-step-meta">
            {actor ? <span className="run-step-actor muted small">{actor}</span> : null}
            <span className="run-step-duration">
              <Clock size={12} aria-hidden="true" /> {stepDuration(step)}
            </span>
            <StatusBadge status={step.status ?? 'pending'} />
            <ChevronDown size={15} className={cx('run-step-chevron', expanded && 'is-open')} aria-hidden="true" />
          </span>
        </button>

        {step.error ? (
          <p className="run-step-error" role="note">
            <AlertTriangle size={14} aria-hidden="true" /> {step.error}
          </p>
        ) : null}

        {expanded ? (
          <div className="run-step-body" id={`step-body-${index}`}>
            <dl className="step-facts">
              <div>
                <dt>Step id</dt>
                <dd>
                  <code>{step.id}</code>
                </dd>
              </div>
              {actor ? (
                <div>
                  <dt>Actor</dt>
                  <dd>
                    {actor}
                    {step.actor?.type ? ` · ${step.actor.type}` : ''}
                  </dd>
                </div>
              ) : null}
              {step.round_index != null ? (
                <div>
                  <dt>Round</dt>
                  <dd>{step.round_index}</dd>
                </div>
              ) : null}
              {step.task_id ? (
                <div>
                  <dt>Task</dt>
                  <dd>
                    <code>{step.task_id}</code>
                  </dd>
                </div>
              ) : null}
              {step.started_at ? (
                <div>
                  <dt>Started</dt>
                  <dd title={step.started_at}>{formatDateTime(step.started_at)}</dd>
                </div>
              ) : null}
              {step.finished_at ? (
                <div>
                  <dt>Finished</dt>
                  <dd title={step.finished_at}>{formatDateTime(step.finished_at)}</dd>
                </div>
              ) : null}
              {step.duration_ms != null ? (
                <div>
                  <dt>Duration</dt>
                  <dd>{formatDuration(step.duration_ms)}</dd>
                </div>
              ) : null}
              {step.model_profile ? (
                <div>
                  <dt>Model profile</dt>
                  <dd>{step.model_profile}</dd>
                </div>
              ) : null}
              {step.tool_id ? (
                <div>
                  <dt>Tool</dt>
                  <dd>
                    <code>{step.tool_id}</code>
                  </dd>
                </div>
              ) : null}
              {retryText ? (
                <div>
                  <dt>Retries</dt>
                  <dd>{retryText}</dd>
                </div>
              ) : null}
            </dl>

            {hasInput ? (
              <div className="step-io">
                <JsonBlock label="Step input" value={step.input} />
              </div>
            ) : null}

            <div className="step-io">
              <h4 className="step-io-label">Output</h4>
              {!hasOutput ? (
                <p className="muted small">No output was recorded for this step.</p>
              ) : typeof step.output === 'string' ? (
                <div className="md-body step-output">
                  <Markdown text={step.output} />
                </div>
              ) : (
                <JsonView value={step.output} />
              )}
            </div>
          </div>
        ) : null}
      </div>
    </li>
  );
}

/* ---------------------------------------------------------------- events */

function eventTone(event: RunEvent): string {
  const status = lower(event.status);
  if (status === 'failed' || /failed|cancelled|blocked/.test(lower(event.event_type))) return 'danger';
  if (status === 'completed' || /completed/.test(lower(event.event_type))) return 'success';
  if (/approval|input|paused/.test(lower(event.event_type))) return 'warning';
  return 'neutral';
}

function RunEventsTab({
  events,
  stream,
  terminal,
  trimmed,
}: {
  events: RunEvent[];
  stream: RunStream['stream'];
  terminal: boolean;
  trimmed: boolean;
}) {
  const [typeFilter, setTypeFilter] = useState('all');
  const sorted = useMemo(() => [...events].sort((a, b) => Number(b.sequence) - Number(a.sequence)), [events]);
  const typeCounts = useMemo(() => {
    const counts = new Map<string, number>();
    events.forEach((event) => {
      const type = event.event_type || 'event';
      counts.set(type, (counts.get(type) ?? 0) + 1);
    });
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  }, [events]);
  const filtered = useMemo(
    () => (typeFilter === 'all' ? sorted : sorted.filter((event) => (event.event_type || 'event') === typeFilter)),
    [sorted, typeFilter],
  );

  return (
    <div className="panel run-events-panel">
      <SectionHead
        icon={ScrollText}
        title="Raw event stream"
        hint="Every event persisted for this run, newest first. The live socket appends events and replays anything missed after a reconnect."
        actions={<StreamBadge stream={stream} terminal={terminal} />}
      />
      {events.length === 0 ? (
        <EmptyState
          icon={ScrollText}
          title="No events recorded yet"
          message={
            terminal
              ? 'This run finished without persisting any events.'
              : 'Events (run lifecycle, step changes, approvals, artifacts and more) will appear here as they happen.'
          }
        />
      ) : (
        <>
          <div className="run-events-toolbar">
            <label className="run-events-filter" htmlFor="run-events-type">
              Event type
              <select id="run-events-type" value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)}>
                <option value="all">All types ({events.length})</option>
                {typeCounts.map(([type, count]) => (
                  <option key={type} value={type}>
                    {type} ({count})
                  </option>
                ))}
              </select>
            </label>
            <span className="run-events-count muted small" aria-live="polite">
              Showing {filtered.length} of {events.length} loaded events, newest first
            </span>
          </div>
          {trimmed ? (
            <p className="run-events-note muted small">
              Only the most recent {events.length} events are kept in this view. Older events remain available from the API.
            </p>
          ) : null}
          {filtered.length === 0 ? (
            <p className="muted small run-events-empty">No events match that type filter.</p>
          ) : (
            <ol className="run-event-list">
              {filtered.map((event) => {
                const payload = event.payload;
                const hasPayload =
                  payload != null &&
                  !(typeof payload === 'object' && !Array.isArray(payload) && Object.keys(payload as Record<string, unknown>).length === 0);
                return (
                  <li className="run-event" key={event.event_id ?? `${event.sequence}-${event.event_type ?? ''}`}>
                    <span className="run-event-seq" title={`Sequence ${event.sequence}`}>
                      #{event.sequence}
                    </span>
                    <div className="run-event-main">
                      <div className="run-event-head">
                        <Badge tone={eventTone(event)} className="run-event-type">
                          {event.event_type || 'event'}
                        </Badge>
                        {event.status ? <StatusBadge status={event.status} /> : null}
                        <span className="run-event-time muted small" title={event.timestamp ? formatDateTime(event.timestamp) : undefined}>
                          {event.timestamp ? formatDateTime(event.timestamp) : '—'}
                        </span>
                      </div>
                      {event.summary ? <p className="run-event-summary">{event.summary}</p> : null}
                      {(event.actor?.name || event.actor?.id || event.step?.name || event.step?.id || event.trace_id) && (
                        <p className="run-event-meta muted small">
                          {event.actor?.name || event.actor?.id ? <span>Actor · {event.actor.name || event.actor.id}</span> : null}
                          {event.step?.name || event.step?.id ? <span>Step · {event.step.name || event.step.id}</span> : null}
                          {event.actor?.type ? <span>Type · {event.actor.type}</span> : null}
                          {event.trace_id ? <span title={event.trace_id}>Trace · {shortId(event.trace_id, 12)}</span> : null}
                        </p>
                      )}
                      {hasPayload ? (
                        <details className="run-event-payload">
                          <summary>Payload</summary>
                          <pre className="code-block">{prettyJson(payload)}</pre>
                        </details>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
        </>
      )}
    </div>
  );
}
