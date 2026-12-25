import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  CircleDot,
  ClipboardList,
  Coins,
  Compass,
  Copy,
  Crown,
  FileText,
  Info,
  Loader2,
  MessageSquare,
  MessagesSquare,
  OctagonAlert,
  RefreshCw,
  ShieldCheck,
  Target,
  Users,
  X,
  type LucideIcon,
} from 'lucide-react';
import type { Artifact, HiveMessage, HiveReview, HiveState, HiveTask, Run } from '../api/types';
import { artifactContentUrl, downloadArtifact, errorMessage } from '../api/client';
import { Markdown } from '../lib/markdown';
import {
  clampPercent,
  cx,
  formatBytes,
  formatDateTime,
  formatElapsedSeconds,
  formatNumber,
  shortId,
  statusLabel,
  statusTone,
  timeAgo,
  titleCase,
  truncate,
} from '../lib/format';
import { Avatar, Badge, EmptyState, ProgressBar, SectionHead, StatusBadge } from './ui';
import { useToast } from '../state/AppState';

/* ------------------------------------------------------------------ tasks */

interface TaskColumn {
  id: string;
  label: string;
  icon: LucideIcon;
}

const TASK_COLUMNS: TaskColumn[] = [
  { id: 'pending', label: 'Pending', icon: CircleDot },
  { id: 'in_progress', label: 'In progress', icon: Loader2 },
  { id: 'review', label: 'In review', icon: MessagesSquare },
  { id: 'revision', label: 'Revision', icon: RefreshCw },
  { id: 'done', label: 'Done', icon: CheckCircle2 },
  { id: 'blocked', label: 'Blocked', icon: OctagonAlert },
];

function normalizeTaskStatus(status: unknown): string {
  const value = String(status ?? 'pending').toLowerCase().replace(/[\s-]+/g, '_');
  if (value === 'inprogress' || value === 'in-progress' || value === 'working') return 'in_progress';
  if (value === 'needs_revision' || value === 'changes_requested') return 'revision';
  if (value === 'completed' || value === 'complete') return 'done';
  if (value === 'in_review' || value === 'reviewing' || value === 'under_review') return 'review';
  return value;
}

/* ---------------------------------------------------------------- helpers */

function messageTone(type: unknown): string {
  const t = String(type ?? '').toLowerCase();
  if (t === 'review') return 'primary';
  if (t === 'final') return 'success';
  if (t === 'blocked') return 'danger';
  if (t === 'revision') return 'warning';
  if (t === 'system') return 'neutral';
  if (t === 'report' || t === 'delegation' || t === 'coordination') return 'info';
  return 'neutral';
}

function issueText(issue: unknown): string {
  if (typeof issue === 'string') return issue;
  if (issue && typeof issue === 'object') {
    const record = issue as Record<string, unknown>;
    const text = record.message ?? record.issue ?? record.title ?? record.description ?? record.text;
    if (typeof text === 'string' && text.trim()) return text;
    try {
      return JSON.stringify(issue, null, 2);
    } catch {
      return String(issue);
    }
  }
  return String(issue ?? '');
}

function issueSeverity(issue: unknown): string | null {
  if (issue && typeof issue === 'object') {
    const severity = (issue as Record<string, unknown>).severity;
    if (typeof severity === 'string') return severity;
  }
  return null;
}

const USAGE_LABELS: Record<string, string> = {
  steps: 'Steps',
  elapsed_seconds: 'Elapsed time',
  model_calls: 'Model calls',
  total_steps: 'Steps',
  runtime_seconds: 'Runtime',
};

const BUDGET_ROWS: Array<{ limit: string; usage: string; label: string; seconds?: boolean }> = [
  { limit: 'max_total_steps', usage: 'steps', label: 'Steps' },
  { limit: 'max_runtime_seconds', usage: 'elapsed_seconds', label: 'Runtime', seconds: true },
  { limit: 'max_model_calls', usage: 'model_calls', label: 'Model calls' },
];

/* --------------------------------------------------------------- subviews */

function ArtifactChip({ artifact, runId }: { artifact: Artifact; runId: string }) {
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
    <div className="artifact-chip">
      <span className="artifact-chip-icon" aria-hidden="true">
        <FileText size={15} />
      </span>
      <span className="artifact-chip-main">
        <strong title={name}>{name}</strong>
        <small>
          {artifact.media_type || 'file'}
          {artifact.size_bytes != null ? ` · ${formatBytes(artifact.size_bytes)}` : ''}
          {artifact.created_at ? ` · ${timeAgo(artifact.created_at)}` : ''}
        </small>
      </span>
      <span className="artifact-chip-actions">
        <a
          className="icon-btn"
          href={artifactContentUrl(artifact.id)}
          target="_blank"
          rel="noopener noreferrer"
          title="Open artifact"
          aria-label={`Open artifact ${name}`}
        >
          <ArrowUpRight size={15} aria-hidden="true" />
        </a>
        <button
          type="button"
          className="icon-btn"
          onClick={() => void handleDownload()}
          disabled={busy}
          title="Download artifact"
          aria-label={`Download artifact ${name}`}
        >
          <FileText size={15} aria-hidden="true" />
        </button>
      </span>
      <code className="artifact-run-id" title={`Run ${runId}`}>
        {shortId(runId, 8)}
      </code>
    </div>
  );
}

function ReviewCard({ review }: { review: HiveReview }) {
  const issues = Array.isArray(review.issues) ? review.issues : [];
  const verdict = review.verdict ?? review.raw_verdict ?? '';
  return (
    <article className="review-card">
      <header className="review-card-head">
        <div className="review-round-badge">
          <span>Round</span>
          <strong>{review.round ?? '—'}</strong>
        </div>
        <div className="review-card-title">
          <strong>
            {review.reviewer_name || review.reviewer || 'Reviewer'}
            <span className="muted"> · {review.reviewer || 'reviewer'}</span>
          </strong>
          <small className="muted">
            {review.created_at ? formatDateTime(review.created_at) : 'No timestamp'}
            {review.raw_verdict && review.verdict && review.raw_verdict !== review.verdict ? ` · raw verdict: ${review.raw_verdict}` : ''}
          </small>
        </div>
        <StatusBadge status={verdict || 'review'} />
      </header>

      {review.summary ? (
        <p className="review-summary">{review.summary}</p>
      ) : review.review_text ? null : (
        <p className="muted small">No review summary was recorded.</p>
      )}

      {issues.length > 0 ? (
        <div className="review-issues">
          <h4 className="hive-subhead">
            <AlertTriangle size={14} aria-hidden="true" /> Issues to resolve
            <span className="hive-subhead-count">{issues.length}</span>
          </h4>
          <ul className="issue-list">
            {issues.map((issue, index) => {
              const severity = issueSeverity(issue);
              return (
                <li key={index} className="issue-item">
                  <span className="issue-bullet" aria-hidden="true">
                    {index + 1}
                  </span>
                  <span>{issueText(issue)}</span>
                  {severity ? <Badge tone={statusTone(severity)}>{severity}</Badge> : null}
                </li>
              );
            })}
          </ul>
        </div>
      ) : (
        <p className="review-no-issues">
          <CheckCircle2 size={14} aria-hidden="true" /> No issues listed for this round.
        </p>
      )}

      {review.review_text ? (
        <details className="review-full">
          <summary>Read the full review</summary>
          <div className="md-body">
            <Markdown text={review.review_text} />
          </div>
        </details>
      ) : null}
    </article>
  );
}

function MessageBody({ content }: { content: string }) {
  const [expanded, setExpanded] = useState(false);
  const isLong = content.length > 480;
  if (!isLong) {
    return (
      <div className="hive-message-body">
        <Markdown text={content} />
      </div>
    );
  }
  return (
    <div className="hive-message-body">
      {expanded ? (
        <Markdown text={content} />
      ) : (
        <p className="hive-message-preview">{truncate(content.replace(/\s+/g, ' '), 340)}</p>
      )}
      <button type="button" className="link-button hive-message-expand" onClick={() => setExpanded((v) => !v)}>
        {expanded ? 'Show less' : 'Show full message'}
      </button>
    </div>
  );
}

function MessageCard({ message, taskTitles }: { message: HiveMessage; taskTitles: Map<string, string> }) {
  const [copied, setCopied] = useState(false);
  const senderName = message.sender_name || message.sender || 'Crewvane';
  const senderType = message.sender_type || 'agent';
  const recipient = message.recipient_name || message.recipient || 'team';
  const type = message.type || 'message';
  const content = message.content || '';
  const taskTitle = message.task_id ? taskTitles.get(message.task_id) : undefined;

  async function copyContent() {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      /* clipboard unavailable */
    }
  }

  return (
    <article className={cx('hive-message', `sender-${senderType}`)}>
      <header className="hive-message-head">
        <Avatar name={senderName} size="sm" />
        <div className="hive-message-who">
          <strong>
            {senderName} <span className="muted">→ {recipient}</span>
          </strong>
          <small className="muted">
            {senderType}
            {message.created_at ? ` · ${timeAgo(message.created_at)}` : ''}
            {message.round_index != null ? ` · round ${message.round_index}` : ''}
            {message.task_id ? ` · task ${shortId(message.task_id, 8)}` : ''}
          </small>
        </div>
        <Badge tone={messageTone(type)} className="hive-message-type">
          {titleCase(type)}
        </Badge>
        <button type="button" className="icon-btn" onClick={() => void copyContent()} title="Copy message content" aria-label="Copy message content">
          <Copy size={13} aria-hidden="true" />
        </button>
      </header>
      {taskTitle ? <p className="hive-message-task">Task · {taskTitle}</p> : null}
      {message.summary && message.summary.trim() && message.summary.trim() !== content.trim() ? (
        <p className="hive-message-summary">{message.summary}</p>
      ) : null}
      {content ? <MessageBody content={content} /> : <p className="muted small">No message content.</p>}
      {copied ? (
        <span className="hive-message-copied" role="status">
          Copied
        </span>
      ) : null}
    </article>
  );
}

/* ------------------------------------------------------------------- main */

export default function HiveMissionRoom({ run }: { run: Run }) {
  const state: HiveState | null = run.hive_state ?? null;
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [messageType, setMessageType] = useState('all');
  const [messageSearch, setMessageSearch] = useState('');

  const tasks = useMemo(() => (Array.isArray(state?.tasks) ? (state.tasks as HiveTask[]) : []), [state]);
  const messages = useMemo(() => (Array.isArray(state?.messages) ? (state.messages as HiveMessage[]) : []), [state]);
  const reviews = useMemo(() => (Array.isArray(state?.reviews) ? (state.reviews as HiveReview[]) : []), [state]);
  const artifacts = useMemo(() => {
    const map = new Map<string, Artifact>();
    for (const artifact of [...(run.artifacts ?? []), ...(state?.artifacts ?? [])]) {
      if (artifact && artifact.id) map.set(artifact.id, artifact);
    }
    return map;
  }, [run.artifacts, state]);
  const taskTitles = useMemo(() => {
    const map = new Map<string, string>();
    tasks.forEach((task) => map.set(task.id, task.title || `Task ${shortId(task.id, 6)}`));
    return map;
  }, [tasks]);

  const messageTypes = useMemo(() => {
    const counts = new Map<string, number>();
    messages.forEach((message) => {
      const type = message.type || 'message';
      counts.set(type, (counts.get(type) ?? 0) + 1);
    });
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  }, [messages]);

  const filteredMessages = useMemo(() => {
    const needle = messageSearch.trim().toLowerCase();
    return messages.filter((message) => {
      if (messageType !== 'all' && (message.type || 'message') !== messageType) return false;
      if (!needle) return true;
      return [message.content, message.summary, message.sender_name, message.sender, message.recipient_name, message.recipient, message.type]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(needle);
    });
  }, [messages, messageType, messageSearch]);

  const messageGroups = useMemo(() => {
    const groups = new Map<number, HiveMessage[]>();
    filteredMessages.forEach((message) => {
      const round = typeof message.round_index === 'number' && Number.isFinite(message.round_index) ? message.round_index : 0;
      const list = groups.get(round) ?? [];
      list.push(message);
      groups.set(round, list);
    });
    return Array.from(groups.entries()).sort((a, b) => a[0] - b[0]);
  }, [filteredMessages]);

  if (!state) {
    return (
      <div className="panel hive-room hive-room-empty">
        <EmptyState
          icon={Users}
          title="No HIVE state for this run yet"
          message={
            <>
              A mission room appears when a hive team has started planning. This run has no <code>hive_state</code> snapshot
              {run.is_terminal || ['completed', 'failed', 'cancelled', 'canceled'].includes(String(run.status).toLowerCase())
                ? ' — it may be an agent or workflow run. Use the Overview, Steps and Events tabs instead.'
                : '. The room will fill in as soon as the coordinator starts planning; polling and the live stream keep it current.'}
            </>
          }
        />
      </div>
    );
  }

  const columns = TASK_COLUMNS.map((column) => ({
    ...column,
    tasks: tasks.filter((task) => normalizeTaskStatus(task.status) === column.id),
  }));
  const knownStatuses = new Set(TASK_COLUMNS.map((column) => column.id));
  const otherTasks = tasks.filter((task) => !knownStatuses.has(normalizeTaskStatus(task.status)));
  if (otherTasks.length > 0) {
    columns.push({ id: 'other', label: 'Other', icon: Info, tasks: otherTasks });
  }

  const selectedTask = selectedTaskId ? tasks.find((task) => task.id === selectedTaskId) ?? null : null;
  const phase = state.phase || 'planning';
  const members = Array.isArray(state.members) ? state.members : [];
  const assignments = Array.isArray(state.assignments) ? state.assignments : [];
  const unresolved = Array.isArray(state.unresolved_issues) ? state.unresolved_issues : [];
  const limitations = Array.isArray(state.limitations) ? state.limitations : [];
  const budget = state.budget ?? null;
  const usage = state.budget_usage ?? {};
  const budgetRows = budget
    ? BUDGET_ROWS.map((row) => {
        const limit = Number((budget as Record<string, unknown>)[row.limit] ?? 0);
        const usedRaw = (usage as Record<string, unknown>)[row.usage];
        const usedNumber = typeof usedRaw === 'number' && Number.isFinite(usedRaw) ? usedRaw : Number(usedRaw ?? 0);
        const used = Number.isFinite(usedNumber) ? usedNumber : 0;
        return { ...row, limit, used, percent: limit > 0 ? clampPercent((used / limit) * 100) : 0 };
      })
    : [];
  const mappedUsage = new Set(BUDGET_ROWS.map((row) => row.usage));
  const extraUsage = Object.entries(usage).filter(([key]) => !mappedUsage.has(key) && !['started_at', 'updated_at'].includes(key));

  const roundsLabel = `${state.rounds_completed ?? state.round_index ?? 0}${state.max_rounds != null ? ` / ${state.max_rounds}` : ''}`;

  return (
    <div className="hive-room">
      <section className="panel hive-room-banner">
        <div className="hive-room-banner-main">
          <span className="hive-room-banner-icon" aria-hidden="true">
            <Target size={18} />
          </span>
          <div>
            <span className="eyebrow">HIVE mission room</span>
            <p className="hive-room-goal">{state.goal || run.task || 'No goal recorded.'}</p>
          </div>
        </div>
        <div className="hive-room-facts">
          <span className="hive-fact">
            <span>Phase</span>
            <Badge tone={statusTone(phase)}>{statusLabel(phase)}</Badge>
          </span>
          <span className="hive-fact">
            <span>Topology</span>
            <strong>{topologyText(state.topology)}</strong>
          </span>
          <span className="hive-fact">
            <span>Reviews</span>
            <strong>{roundsLabel} rounds</strong>
          </span>
          <span className="hive-fact">
            <span>Tasks</span>
            <strong>{tasks.length}</strong>
          </span>
        </div>
      </section>

      {(members.length > 0 || state.coordinator_name || state.reviewer_name || state.aggregator_name) && (
        <section className="hive-team-strip" aria-label="Hive team">
          {state.coordinator_name || state.coordinator ? (
            <span className="hive-team-chip is-coordinator">
              <Crown size={14} aria-hidden="true" />
              <Avatar name={state.coordinator_name || state.coordinator} size="xs" />
              <span>
                <strong>{state.coordinator_name || state.coordinator}</strong>
                <small>Coordinator</small>
              </span>
            </span>
          ) : null}
          {members.map((member, index) => (
            <span className="hive-team-chip" key={`${member.agent ?? index}`} title={member.responsibility || ''}>
              <Avatar name={member.name || member.agent || `Member ${index + 1}`} size="xs" />
              <span>
                <strong>{member.name || member.agent || `Member ${index + 1}`}</strong>
                <small>{member.role || member.responsibility || 'Specialist'}</small>
              </span>
            </span>
          ))}
          {state.reviewer_name || state.reviewer ? (
            <span className="hive-team-chip is-reviewer">
              <ShieldCheck size={14} aria-hidden="true" />
              <span>
                <strong>{state.reviewer_name || state.reviewer}</strong>
                <small>Reviewer</small>
              </span>
            </span>
          ) : null}
          {state.aggregator_name || state.aggregator ? (
            <span className="hive-team-chip">
              <ClipboardList size={14} aria-hidden="true" />
              <span>
                <strong>{state.aggregator_name || state.aggregator}</strong>
                <small>Aggregator</small>
              </span>
            </span>
          ) : null}
        </section>
      )}

      {tasks.length === 0 && messages.length === 0 && !state.coordinator_analysis ? (
        <div className="panel hive-room-waiting">
          <Loader2 size={18} className={run.is_terminal ? undefined : 'spin'} aria-hidden="true" />
          <div>
            <strong>The team is getting started</strong>
            <p className="muted small">
              The coordinator is still reading the goal. Tasks, messages and the analysis will appear here as the team plans and
              works.
            </p>
          </div>
        </div>
      ) : null}

      {state.coordinator_analysis ? (
        <section className="panel hive-analysis">
          <SectionHead
            icon={Compass}
            title="Coordinator analysis"
            hint="How the coordinator read the goal and split the work."
          />
          <div className="md-body">
            <Markdown text={state.coordinator_analysis} />
          </div>
        </section>
      ) : null}

      <section className="panel hive-board-panel">
        <SectionHead
          icon={ClipboardList}
          title="Task board"
          hint="Tasks grouped by status. Select a task to see its brief, result and artifacts."
          actions={<span className="hive-count-pill">{tasks.length} tasks</span>}
        />
        <div className="hive-board" role="list" aria-label="Hive tasks by status">
          {columns.map((column) => {
            const Icon = column.icon;
            return (
              <div className={cx('hive-col', `hive-col-${column.id}`)} role="listitem" key={column.id}>
                <div className="hive-col-head">
                  <span className="hive-col-title">
                    <Icon size={14} aria-hidden="true" />
                    {column.label}
                  </span>
                  <span className="hive-col-count">{column.tasks.length}</span>
                </div>
                <div className="hive-col-body">
                  {column.tasks.length === 0 ? (
                    <p className="hive-col-empty">Nothing here</p>
                  ) : (
                    column.tasks.map((task) => {
                      const status = normalizeTaskStatus(task.status);
                      const selected = selectedTaskId === task.id;
                      const artifactsForTask = Array.isArray(task.artifact_ids) ? task.artifact_ids : [];
                      return (
                        <button
                          type="button"
                          key={task.id}
                          className={cx('hive-task-card', selected && 'is-selected')}
                          onClick={() => setSelectedTaskId(selected ? null : task.id)}
                          aria-pressed={selected}
                          title="Show task details"
                        >
                          <span className="hive-task-title">{task.title || `Task ${shortId(task.id, 6)}`}</span>
                          {task.responsibility ? <span className="hive-task-resp">{task.responsibility}</span> : null}
                          <span className="hive-task-meta">
                            <span className="hive-task-assignee">
                              <Avatar name={task.assignee_name || task.assignee || '?'} size="xs" />
                              {task.assignee_name || task.assignee || 'Unassigned'}
                            </span>
                            {task.round != null ? <span className="hive-task-round">R{task.round}</span> : null}
                            {Array.isArray(task.acceptance_criteria) && task.acceptance_criteria.length > 0 ? (
                              <span className="hive-task-crit" title="Acceptance criteria">
                                ✓ {task.acceptance_criteria.length}
                              </span>
                            ) : null}
                            {artifactsForTask.length > 0 ? (
                              <span className="hive-task-art" title="Artifacts">
                                <FileText size={11} aria-hidden="true" /> {artifactsForTask.length}
                              </span>
                            ) : null}
                          </span>
                          {status === 'blocked' && task.block_reason ? (
                            <span className="hive-task-block">{truncate(task.block_reason, 100)}</span>
                          ) : null}
                          {task.review_verdict ? (
                            <span className="hive-task-verdict">
                              <Badge tone={statusTone(task.review_verdict)}>{statusLabel(task.review_verdict)}</Badge>
                            </span>
                          ) : null}
                        </button>
                      );
                    })
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {selectedTask ? (
          <div className="hive-task-detail" aria-live="polite">
            <header className="hive-task-detail-head">
              <div>
                <span className="eyebrow">Task details</span>
                <h3>{selectedTask.title || `Task ${shortId(selectedTask.id, 6)}`}</h3>
              </div>
              <StatusBadge status={selectedTask.status ?? 'pending'} />
              <button
                type="button"
                className="icon-btn"
                onClick={() => setSelectedTaskId(null)}
                aria-label="Close task details"
                title="Close task details"
              >
                <X size={15} aria-hidden="true" />
              </button>
            </header>

            <div className="hive-task-detail-grid">
              <div className="hive-task-detail-main">
                {selectedTask.description ? (
                  <div className="hive-task-section">
                    <h4 className="hive-subhead">Brief</h4>
                    <p className="pre-wrap">{selectedTask.description}</p>
                  </div>
                ) : null}
                {selectedTask.responsibility ? (
                  <div className="hive-task-section">
                    <h4 className="hive-subhead">Responsibility</h4>
                    <p>{selectedTask.responsibility}</p>
                  </div>
                ) : null}
                {Array.isArray(selectedTask.acceptance_criteria) && selectedTask.acceptance_criteria.length > 0 ? (
                  <div className="hive-task-section">
                    <h4 className="hive-subhead">Acceptance criteria</h4>
                    <ul className="criteria-list">
                      {selectedTask.acceptance_criteria.map((criterion, index) => (
                        <li key={index}>
                          <CheckCircle2 size={13} aria-hidden="true" /> <span>{criterion}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {selectedTask.block_reason ? (
                  <div className="hive-task-block-reason">
                    <AlertTriangle size={15} aria-hidden="true" />
                    <div>
                      <strong>Blocked</strong>
                      <p>{selectedTask.block_reason}</p>
                    </div>
                  </div>
                ) : null}
                {selectedTask.result ? (
                  <div className="hive-task-section">
                    <h4 className="hive-subhead">Result</h4>
                    <div className="md-body hive-task-result">
                      <Markdown text={selectedTask.result} />
                    </div>
                  </div>
                ) : (
                  <p className="muted small hive-task-no-result">No result has been recorded for this task yet.</p>
                )}
              </div>

              <aside className="hive-task-detail-side">
                <dl className="hive-task-facts">
                  <div>
                    <dt>Assignee</dt>
                    <dd>
                      <Avatar name={selectedTask.assignee_name || selectedTask.assignee || '?'} size="xs" />{' '}
                      {selectedTask.assignee_name || selectedTask.assignee || 'Unassigned'}
                      {selectedTask.assignee_role ? <small> · {selectedTask.assignee_role}</small> : null}
                    </dd>
                  </div>
                  <div>
                    <dt>Agent slug</dt>
                    <dd>
                      <code>{selectedTask.assignee || '—'}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>Round</dt>
                    <dd>{selectedTask.round ?? '—'}</dd>
                  </div>
                  <div>
                    <dt>Task id</dt>
                    <dd>
                      <code>{selectedTask.id}</code>
                    </dd>
                  </div>
                  {selectedTask.review_verdict ? (
                    <div>
                      <dt>Review verdict</dt>
                      <dd>
                        <Badge tone={statusTone(selectedTask.review_verdict)}>{statusLabel(selectedTask.review_verdict)}</Badge>
                      </dd>
                    </div>
                  ) : null}
                  {selectedTask.created_at ? (
                    <div>
                      <dt>Created</dt>
                      <dd>{formatDateTime(selectedTask.created_at)}</dd>
                    </div>
                  ) : null}
                  {selectedTask.updated_at ? (
                    <div>
                      <dt>Updated</dt>
                      <dd>{formatDateTime(selectedTask.updated_at)}</dd>
                    </div>
                  ) : null}
                </dl>

                {Array.isArray(selectedTask.artifact_ids) && selectedTask.artifact_ids.length > 0 ? (
                  <div className="hive-task-artifacts">
                    <h4 className="hive-subhead">Artifacts</h4>
                    {selectedTask.artifact_ids.map((id) => {
                      const artifact = artifacts.get(id);
                      return artifact ? (
                        <ArtifactChip key={id} artifact={artifact} runId={run.id} />
                      ) : (
                        <p className="muted small" key={id}>
                          Artifact <code>{id}</code> (metadata not loaded)
                        </p>
                      );
                    })}
                  </div>
                ) : null}
              </aside>
            </div>
          </div>
        ) : tasks.length > 0 ? (
          <p className="hive-task-hint muted small">Select any task card above to open its brief, result and artifacts.</p>
        ) : null}
      </section>

      <div className="hive-room-two-col">
        <section className="panel hive-assignments">
          <SectionHead
            icon={Users}
            title="Assignments"
            hint="Who owns each task, and in which round."
            actions={<span className="hive-count-pill">{assignments.length}</span>}
          />
          {assignments.length === 0 ? (
            <p className="muted small">No assignments have been recorded yet.</p>
          ) : (
            <ul className="assignment-list">
              {assignments.map((assignment, index) => {
                const task = assignment.task_id ? tasks.find((t) => t.id === assignment.task_id) : undefined;
                return (
                  <li className="assignment-row" key={`${assignment.task_id ?? index}-${assignment.agent ?? ''}`}>
                    <span className="assignment-avatar">
                      <Avatar name={assignment.assignee_name || assignment.agent || '?'} size="sm" />
                    </span>
                    <span className="assignment-main">
                      <strong>{task?.title || assignment.title || taskTitles.get(assignment.task_id ?? '') || 'Task'}</strong>
                      <small className="muted">
                        {assignment.assignee_name || assignment.agent || 'Unassigned'}
                        {assignment.agent && assignment.assignee_name ? ` · ${assignment.agent}` : ''}
                        {assignment.round != null ? ` · round ${assignment.round}` : ''}
                      </small>
                    </span>
                    <StatusBadge status={assignment.status ?? task?.status ?? 'pending'} />
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="panel hive-budget">
          <SectionHead icon={Coins} title="Budget usage" hint="What this run has consumed against the hive's hard ceilings." />
          {budgetRows.length === 0 ? (
            <p className="muted small">No budget was recorded for this run.</p>
          ) : (
            <div className="budget-meters">
              {budgetRows.map((row) => {
                const usedText = row.seconds ? formatElapsedSeconds(row.used) : formatNumber(row.used);
                const limitText = row.seconds ? formatElapsedSeconds(row.limit) : formatNumber(row.limit);
                return (
                  <div className="budget-meter" key={row.limit}>
                    <div className="budget-meter-head">
                      <span>{row.label}</span>
                      <span className="budget-meter-values">
                        <strong>{usedText}</strong>
                        <span className="muted"> / {limitText}</span>
                      </span>
                    </div>
                    <ProgressBar
                      value={row.percent}
                      tone={row.percent >= 90 ? 'danger' : row.percent >= 70 ? 'warning' : 'primary'}
                      label={`${row.label}: ${usedText} of ${limitText}`}
                    />
                  </div>
                );
              })}
            </div>
          )}
          {extraUsage.length > 0 ? (
            <div className="budget-extra">
              {extraUsage.map(([key, value]) => (
                <span className="budget-extra-chip" key={key}>
                  {USAGE_LABELS[key] ?? titleCase(key)}: <strong>{typeof value === 'number' ? formatNumber(value) : String(value ?? '—')}</strong>
                </span>
              ))}
            </div>
          ) : null}
          {budget && (Number(usage['model_calls'] ?? 0) >= Number((budget as Record<string, unknown>).max_model_calls ?? Infinity)) ? (
            <p className="budget-note">
              <AlertTriangle size={13} aria-hidden="true" /> The model-call ceiling has been reached; the team may stop before
              finishing.
            </p>
          ) : null}
        </section>
      </div>

      <section className="panel hive-reviews">
        <SectionHead
          icon={ShieldCheck}
          title="Review rounds"
          hint="Every verdict, its open issues and the reviewer's reasoning."
          actions={<span className="hive-count-pill">{reviews.length}</span>}
        />
        {reviews.length === 0 ? (
          <p className="muted small">
            {state.review_required === false
              ? 'Review is disabled for this hive, so no reviews are expected.'
              : 'No reviews yet. Review rounds appear here after the team delivers work.'}
          </p>
        ) : (
          <div className="review-list">
            {reviews.map((review) => (
              <ReviewCard key={review.id} review={review} />
            ))}
          </div>
        )}
      </section>

      <div className="hive-room-two-col">
        <section className="panel hive-unresolved">
          <SectionHead icon={AlertTriangle} title="Unresolved issues" hint="Things the team could not close before delivery." />
          {unresolved.length === 0 ? (
            <p className="muted small">No unresolved issues were recorded.</p>
          ) : (
            <ul className="issue-list">
              {unresolved.map((issue, index) => (
                <li className="issue-item" key={index}>
                  <span className="issue-bullet" aria-hidden="true">
                    {index + 1}
                  </span>
                  <span>{issueText(issue)}</span>
                  {issueSeverity(issue) ? <Badge tone={statusTone(issueSeverity(issue))}>{issueSeverity(issue)}</Badge> : null}
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="panel hive-limitations">
          <SectionHead icon={Info} title="Limitations" hint="Caveats the team flagged about its own work." />
          {limitations.length === 0 ? (
            <p className="muted small">No limitations were recorded.</p>
          ) : (
            <ul className="limitation-list">
              {limitations.map((limitation, index) => (
                <li key={index}>
                  <Info size={13} aria-hidden="true" /> <span>{String(limitation)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {state.final_result && state.final_result !== run.result ? (
        <section className="panel hive-final">
          <SectionHead icon={FileText} title="Final synthesis" hint="The result assembled from the team's task outputs." />
          <div className="md-body">
            <Markdown text={state.final_result} />
          </div>
        </section>
      ) : null}

      <section className="panel hive-messages">
        <SectionHead
          icon={MessageSquare}
          title="Team messages"
          hint="Coordination, delegation, reports, reviews and system notes — grouped by round."
          actions={<span className="hive-count-pill">{messages.length}</span>}
        />
        {messages.length === 0 ? (
          <p className="muted small">No messages yet. The team feed fills in as the coordinator delegates and specialists report back.</p>
        ) : (
          <>
            <div className="hive-message-filters">
              <div className="hive-type-chips" role="group" aria-label="Filter messages by type">
                <button
                  type="button"
                  className={cx('chip-button', messageType === 'all' && 'is-active')}
                  onClick={() => setMessageType('all')}
                  aria-pressed={messageType === 'all'}
                >
                  All <span>{messages.length}</span>
                </button>
                {messageTypes.map(([type, count]) => (
                  <button
                    key={type}
                    type="button"
                    className={cx('chip-button', messageType === type && 'is-active')}
                    onClick={() => setMessageType(type)}
                    aria-pressed={messageType === type}
                  >
                    {titleCase(type)} <span>{count}</span>
                  </button>
                ))}
              </div>
              <label className="hive-message-search">
                <MessageSquare size={14} aria-hidden="true" />
                <span className="sr-only">Search team messages</span>
                <input
                  type="search"
                  value={messageSearch}
                  onChange={(event) => setMessageSearch(event.target.value)}
                  placeholder="Search messages, senders…"
                />
              </label>
            </div>
            {filteredMessages.length === 0 ? (
              <p className="muted small hive-messages-empty">
                No messages match {messageType !== 'all' ? `the “${titleCase(messageType)}” type` : 'your search'}.
              </p>
            ) : (
              <div className="hive-message-groups">
                {messageGroups.map(([round, group]) => (
                  <div className="hive-message-group" key={round}>
                    <h4 className="hive-message-round-head">
                      <span>{round > 0 ? `Round ${round}` : 'Setup & planning'}</span>
                      <span className="hive-count-pill">{group.length}</span>
                    </h4>
                    <div className="hive-message-list">
                      {group.map((message) => (
                        <MessageCard key={message.id} message={message} taskTitles={taskTitles} />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {messages.length > filteredMessages.length ? (
              <p className="muted small hive-messages-filter-note">
                Showing {filteredMessages.length} of {messages.length} messages.
              </p>
            ) : null}
          </>
        )}
      </section>
    </div>
  );
}

function topologyText(topology: unknown): string {
  const value = String(topology ?? '').toLowerCase();
  if (value === 'coordinator') return 'Coordinator-led';
  if (value === 'parallel_specialist') return 'Parallel specialists';
  if (value === 'review_debate') return 'Review & debate';
  if (value === 'tournament') return 'Tournament';
  if (value === 'consensus') return 'Consensus';
  if (value === 'market') return 'Market';
  return value ? titleCase(value) : '—';
}
