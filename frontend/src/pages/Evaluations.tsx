import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Brain,
  CheckCircle2,
  Coins,
  Download,
  FlaskConical,
  ListChecks,
  Play,
  RefreshCw,
  Timer,
  XCircle,
} from 'lucide-react';
import type {
  Agent,
  Collection,
  EvaluationCorpus,
  EvaluationResult,
  EvaluationTaskResult,
} from '../api/types';
import { errorMessage, evaluations } from '../api/client';
import { useApi, useDocumentTitle } from '../lib/hooks';
import { cx, formatDateTime, formatDuration, formatNumber, formatUsd, prettyJson, shortId, truncate } from '../lib/format';
import {
  Badge,
  Button,
  EmptyState,
  ErrorBlock,
  Field,
  Input,
  PageHeader,
  PageLoader,
  ProgressBar,
  SectionHead,
  SkeletonCards,
} from '../components/ui';
import { useToast } from '../state/AppState';

function scorePercent(score: unknown): number {
  const n = Number(score);
  if (!Number.isFinite(n)) return 0;
  return Math.round(Math.min(1, Math.max(0, n)) * 100);
}

function deltaLabel(value: unknown): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  return `${n > 0 ? '+' : ''}${(n * 100).toFixed(1)} pts`;
}

export default function Evaluations() {
  useDocumentTitle('Evaluations');
  const toast = useToast();
  const agents = useApi<Collection<Agent>>('/agents?limit=200');
  const corpus = useApi<EvaluationCorpus>('/evaluations/corpus');
  const history = useApi<Collection<EvaluationResult>>('/evaluations?limit=50');

  const [agentId, setAgentId] = useState('');
  const [selectedTasks, setSelectedTasks] = useState<string[] | null>(null);
  const [threshold, setThreshold] = useState('0.67');
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [current, setCurrent] = useState<EvaluationResult | null>(null);

  const agentItems = agents.data?.items ?? [];
  const activeAgentId = agentId || agentItems[0]?.id || '';
  const activeAgent = agentItems.find((item) => item.id === activeAgentId) ?? null;
  const tasks = corpus.data?.tasks ?? [];
  const allTaskIds = useMemo(() => tasks.map((task) => task.id), [tasks]);
  const pickedTaskIds = useMemo(
    () => (selectedTasks === null ? allTaskIds : selectedTasks.filter((id) => allTaskIds.includes(id))),
    [selectedTasks, allTaskIds],
  );
  const pickedSet = useMemo(() => new Set(pickedTaskIds), [pickedTaskIds]);
  const historyItems = history.data?.items ?? [];
  const result = current ?? historyItems[0] ?? null;

  function toggleTask(taskId: string) {
    setSelectedTasks((previous) => {
      const base = previous === null ? allTaskIds : previous;
      return base.includes(taskId) ? base.filter((id) => id !== taskId) : [...base, taskId];
    });
  }

  async function runBenchmark() {
    if (!activeAgentId) {
      setRunError('Create or enable an agent first, then return to run the benchmark.');
      return;
    }
    if (pickedTaskIds.length === 0) {
      setRunError('Select at least one golden task.');
      return;
    }
    const parsedThreshold = Number(threshold);
    if (!Number.isFinite(parsedThreshold) || parsedThreshold < 0 || parsedThreshold > 1) {
      setRunError('Pass threshold must be a number between 0 and 1.');
      return;
    }
    setRunError(null);
    setRunning(true);
    try {
      const next = await evaluations.run({
        agent_id: activeAgentId,
        task_ids: selectedTasks === null || pickedTaskIds.length === allTaskIds.length ? undefined : pickedTaskIds,
        pass_threshold: parsedThreshold,
      });
      setCurrent(next);
      history.reload();
      toast.success(`Benchmark finished: ${scorePercent(next.score)}% mean score.`);
    } catch (err) {
      const message = errorMessage(err);
      setRunError(message);
      toast.error(message);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="page evaluations-page">
      <PageHeader
        eyebrow="Quality lab"
        title="Evaluation benchmarks"
        description="Run a deterministic golden-task corpus against an agent and compare score, latency, token cost and memory recall. Every benchmark task is a normal run, scored locally from an inspectable rubric."
        actions={
          <Button variant="secondary" size="sm" icon={RefreshCw} loading={history.loading && Boolean(history.data)} onClick={history.reload}>
            Refresh history
          </Button>
        }
      />

      <div className="eval-stats" aria-label="Benchmark overview">
        <div className="eval-stat">
          <span className="eval-stat-icon is-primary" aria-hidden="true"><FlaskConical size={18} /></span>
          <div><strong>{formatNumber(history.data?.total ?? 0)}</strong><span>Benchmark reports</span></div>
        </div>
        <div className="eval-stat">
          <span className="eval-stat-icon is-success" aria-hidden="true"><CheckCircle2 size={18} /></span>
          <div><strong>{result?.score != null ? `${scorePercent(result.score)}%` : '—'}</strong><span>Latest mean score</span></div>
        </div>
        <div className="eval-stat">
          <span className="eval-stat-icon is-info" aria-hidden="true"><Timer size={18} /></span>
          <div><strong>{result?.avg_latency_ms != null ? formatDuration(result.avg_latency_ms) : '—'}</strong><span>Latest avg latency</span></div>
        </div>
        <div className="eval-stat">
          <span className="eval-stat-icon is-warning" aria-hidden="true"><Coins size={18} /></span>
          <div><strong>{result?.total_cost_usd != null ? formatUsd(result.total_cost_usd) : '—'}</strong><span>Latest report cost</span></div>
        </div>
      </div>

      <div className="eval-layout">
        <div className="eval-main">
          <section className="panel eval-run-panel">
            <SectionHead
              icon={Play}
              title="New benchmark run"
              hint="Pick an agent and a subset of the golden corpus. Results are stored in the workspace and exported as JSONL."
            />
            {runError ? <div className="eval-error" role="alert">{runError}</div> : null}
            <div className="eval-run-grid">
              <Field label="Agent" htmlFor="eval-agent" hint={activeAgent ? `${activeAgent.name} — ${activeAgent.role || activeAgent.category || 'Specialist'}` : 'No agents available yet.'}>
                <select
                  id="eval-agent"
                  className="select"
                  value={activeAgentId}
                  onChange={(event) => setAgentId(event.target.value)}
                  disabled={agentItems.length === 0 || running}
                >
                  {agentItems.length === 0 ? <option value="">No agents</option> : null}
                  {agentItems.map((agent) => (
                    <option key={agent.id} value={agent.id}>{agent.name} · {agent.role || agent.slug}</option>
                  ))}
                </select>
              </Field>
              <Field label="Pass threshold" htmlFor="eval-threshold" hint="Mean score needed for a passing report (0–1).">
                <Input
                  id="eval-threshold"
                  type="number"
                  min={0}
                  max={1}
                  step={0.05}
                  value={threshold}
                  onChange={(event) => setThreshold(event.target.value)}
                  disabled={running}
                />
              </Field>
            </div>

            <div className="eval-task-picker">
              <div className="eval-picker-head">
                <div>
                  <h3>Golden tasks <span className="count-pill">{pickedTaskIds.length}/{tasks.length}</span></h3>
                  <p className="muted small">Rubrics are deterministic: required terms, minimum length and optional forbidden phrases.</p>
                </div>
                <div className="eval-picker-actions">
                  <Button variant="ghost" size="sm" onClick={() => setSelectedTasks(null)} disabled={running || pickedTaskIds.length === tasks.length}>
                    Select all
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setSelectedTasks([])} disabled={running || pickedTaskIds.length === 0}>
                    Clear
                  </Button>
                </div>
              </div>
              {corpus.loading && !corpus.data ? <PageLoader label="Loading corpus…" /> : corpus.error && !corpus.data ? (
                <ErrorBlock title="Could not load the evaluation corpus" message={corpus.error} onRetry={corpus.reload} />
              ) : tasks.length === 0 ? (
                <p className="muted small">This corpus is empty. Add tasks to the evaluation corpus file, then reload.</p>
              ) : (
                <div className="eval-task-options" role="group" aria-label="Golden tasks">
                  {tasks.map((task) => {
                    const checked = pickedSet.has(task.id);
                    return (
                      <label key={task.id} className={cx('eval-task-option', checked && 'is-checked')}>
                        <input type="checkbox" checked={checked} onChange={() => toggleTask(task.id)} disabled={running} />
                        <span className="eval-task-option-body">
                          <strong>{task.name}</strong>
                          <span>{truncate(task.prompt, 180)}</span>
                          <code>{task.id}</code>
                        </span>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="eval-run-actions">
              <Button
                variant="primary"
                icon={FlaskConical}
                loading={running}
                disabled={!activeAgentId || tasks.length === 0 || pickedTaskIds.length === 0 || corpus.loading}
                onClick={() => void runBenchmark()}
              >
                {running ? 'Running benchmark…' : `Run benchmark · ${pickedTaskIds.length} tasks`}
              </Button>
              {running ? <span className="muted small" role="status">Each task runs the selected agent end-to-end. This can take a few seconds.</span> : null}
            </div>

            {corpus.data && corpus.error ? <p className="muted small">Corpus refresh issue: {corpus.error}</p> : null}
          </section>

          {result ? (
            <EvaluationDetail result={result} />
          ) : history.loading && !history.data ? (
            <SkeletonCards count={2} />
          ) : (
            <section className="panel eval-empty-panel">
              <EmptyState
                icon={FlaskConical}
                title="No benchmark reports yet"
                message="Choose an agent and run the golden corpus to establish a baseline. Later runs will be compared against the most recent completed score."
              />
            </section>
          )}
        </div>

        <aside className="eval-side">
          <section className="panel eval-history-panel">
            <SectionHead icon={ListChecks} title="History" hint="Each run is persisted for regression comparisons and JSONL export." />
            {history.error && !history.data ? (
              <ErrorBlock title="Could not load history" message={history.error} onRetry={history.reload} />
            ) : historyItems.length === 0 ? (
              <p className="muted small">Reports will show up here after your first benchmark run.</p>
            ) : (
              <div className="eval-history-list" role="list">
                {historyItems.map((item) => {
                  const active = result?.id === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      role="listitem"
                      className={cx('eval-history-item', active && 'is-active')}
                      onClick={() => setCurrent(item)}
                      aria-current={active ? 'true' : undefined}
                    >
                      <span className="eval-history-top">
                        <strong>{item.agent_name || item.agent_slug || 'Agent'}</strong>
                        <Badge tone={item.passed ? 'success' : 'warning'}>{scorePercent(item.score)}%</Badge>
                      </span>
                      <span className="eval-history-meta">
                        {item.task_count ?? 0} tasks · {formatDuration(item.avg_latency_ms)} · {formatUsd(item.total_cost_usd)}
                      </span>
                      <span className="eval-history-date">{formatDateTime(item.created_at)}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          <section className="panel eval-corpus-note">
            <SectionHead icon={Brain} title="About this benchmark" />
            <ul className="eval-note-list">
              <li>The corpus ships deterministic prompts and inspectable rubric fields.</li>
              <li>Scoring is local: no external judge model is called.</li>
              <li>Scores are compared with the same agent&apos;s previous completed report; drops of more than 5 points are flagged.</li>
              <li>Memory recalls, token usage and per-task cost come straight from the run ledger.</li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}

function EvaluationDetail({ result }: { result: EvaluationResult }) {
  const passed = Boolean(result.passed);
  const taskResults = result.results ?? [];
  const delta = Number(result.delta ?? 0);
  const hasBaseline = result.baseline_score !== null && result.baseline_score !== undefined;
  return (
    <section className="panel eval-detail" aria-label="Selected evaluation report">
      <div className="eval-detail-head">
        <div>
          <div className="eyebrow">Benchmark report · {shortId(result.id, 12)}</div>
          <h2>{result.agent_name || result.agent_slug || 'Agent benchmark'}</h2>
          <p className="muted small">
            {formatDateTime(result.created_at)} · corpus v{result.corpus_version || '—'} · threshold {scorePercent(result.pass_threshold)}%
          </p>
        </div>
        <div className="eval-detail-actions">
          <Badge tone={passed ? 'success' : 'warning'}>{passed ? 'Passed' : 'Needs work'}</Badge>
          {result.regressed ? <Badge tone="danger">Regressed</Badge> : null}
          <a className="btn btn-secondary btn-sm" href={evaluations.exportUrl(result.id)} download>
            <Download size={15} aria-hidden="true" /><span className="btn-label">Export JSONL</span>
          </a>
        </div>
      </div>

      <div className="eval-score-row">
        <div className="eval-score-main">
          <span className="eval-score-num">{scorePercent(result.score)}%</span>
          <span className="muted small">mean rubric score</span>
          <ProgressBar value={scorePercent(result.score)} tone={passed ? 'success' : 'warning'} label="Evaluation score" />
        </div>
        <div className="eval-score-side">
          <span><strong>{result.passed_count ?? 0}/{result.task_count ?? taskResults.length}</strong> tasks passed</span>
          <span><strong>{formatNumber(result.total_tokens)}</strong> tokens</span>
          <span><strong>{result.total_memory_recalls ?? 0}</strong> memory recalls</span>
        </div>
      </div>

      <div className="eval-metric-grid">
        <div><span>Avg latency</span><strong>{formatDuration(result.avg_latency_ms)}</strong></div>
        <div><span>Total cost</span><strong>{formatUsd(result.total_cost_usd)}</strong></div>
        <div>
          <span>Regression delta</span>
          <strong className={cx(delta < 0 && 'is-down', delta > 0 && 'is-up')}>{hasBaseline ? deltaLabel(delta) : 'No baseline'}</strong>
        </div>
        <div><span>Baseline score</span><strong>{hasBaseline ? `${scorePercent(result.baseline_score)}%` : '—'}</strong></div>
      </div>

      <div className="eval-task-results">
        {taskResults.map((task) => <TaskResultCard key={task.task_id} task={task} />)}
      </div>
    </section>
  );
}

function TaskResultCard({ task }: { task: EvaluationTaskResult }) {
  const passed = Boolean(task.passed);
  const checks = task.checks ?? [];
  return (
    <article className={cx('eval-task-result', passed ? 'is-passed' : 'is-failed')}>
      <header className="eval-task-result-head">
        <span className="eval-task-result-icon" aria-hidden="true">
          {passed ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
        </span>
        <div className="eval-task-result-title">
          <h3>{task.name || task.task_id}</h3>
          <span className="muted small">
            {task.latency_ms != null ? formatDuration(task.latency_ms) : '—'} · {formatUsd(task.cost_usd)} ·
            {' '}{formatNumber(task.tokens?.total_tokens ?? 0)} tokens
            {task.memory_recalls ? ` · ${task.memory_recalls} memory recalls` : ''}
          </span>
        </div>
        <Badge tone={passed ? 'success' : 'danger'}>{scorePercent(task.score)}%</Badge>
      </header>
      <ProgressBar value={scorePercent(task.score)} tone={passed ? 'success' : 'danger'} label={`${task.name || task.task_id} score`} />
      {task.missing?.length ? (
        <p className="eval-missing"><strong>Missing:</strong> {task.missing.join(' · ')}</p>
      ) : null}
      {task.error ? <p className="eval-task-error">{task.error}</p> : null}
      {task.output_preview ? <blockquote className="eval-output-preview">{task.output_preview}</blockquote> : null}
      <div className="eval-task-result-foot">
        {task.run_id ? <Link className="text-link" to={`/runs/${task.run_id}`}>View source run</Link> : <span className="muted small">No run recorded</span>}
        {checks.length > 0 ? (
          <details className="eval-checks">
            <summary>{checks.filter((check) => check.passed).length}/{checks.length} rubric checks</summary>
            <pre>{prettyJson(checks)}</pre>
          </details>
        ) : null}
      </div>
    </article>
  );
}
