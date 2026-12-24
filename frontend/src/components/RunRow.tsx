import { Link } from 'react-router-dom';
import { Bot, ChevronRight, UsersRound, Workflow } from 'lucide-react';
import type { RunSummary } from '../api/types';
import { clampPercent, cx, formatDateTime, isActiveStatus, timeAgo, titleCase, truncate } from '../lib/format';
import { ProgressBar, StatusBadge } from './ui';

export function orchestrationIcon(type: unknown) {
  const t = String(type ?? '').toLowerCase();
  if (t === 'hive') return UsersRound;
  if (t === 'workflow') return Workflow;
  return Bot;
}

export function orchestrationTone(type: unknown): string {
  const t = String(type ?? '').toLowerCase();
  if (t === 'hive') return 'orch-hive';
  if (t === 'workflow') return 'orch-workflow';
  return 'orch-agent';
}

/** One run in a list. Used on Mission Control and the Runs index. */
export default function RunRow({ run, dense = false }: { run: RunSummary; dense?: boolean }) {
  const type = (run.orchestration_type || 'agent').toLowerCase();
  const Icon = orchestrationIcon(type);
  const active = isActiveStatus(run.status);
  const pct = clampPercent(run.progress);
  const title = run.title || truncate(run.task || 'Untitled run', 84);
  const showTask = Boolean(run.title && run.task && run.task !== run.title);
  const created = run.created_at ? timeAgo(run.created_at) : '';

  return (
    <Link to={`/runs/${run.id}`} className={cx('run-row', dense && 'is-dense')} title={run.title || run.task || 'View run'}>
      <span className={cx('run-orch-icon', orchestrationTone(type))} aria-hidden="true">
        <Icon size={18} strokeWidth={1.8} />
      </span>

      <span className="run-row-main">
        <span className="run-row-titleline">
          <span className="run-row-title">{title}</span>
          <StatusBadge status={run.status} pulse={active} />
        </span>
        <span className="run-row-meta">
          <span className="run-row-target">{run.target_name || titleCase(type)}</span>
          <span className="meta-dot" aria-hidden="true" />
          <span>{titleCase(type)}</span>
          {active && run.current_step_name ? (
            <>
              <span className="meta-dot" aria-hidden="true" />
              <span className="run-row-step">{truncate(run.current_step_name, 46)}</span>
            </>
          ) : null}
        </span>
        {showTask ? <span className="run-row-task">{truncate(run.task ?? '', 120)}</span> : null}
        {active ? (
          <span className="run-row-progress">
            <ProgressBar value={pct} label="Run progress" />
            <span className="run-row-pct">{pct}%</span>
          </span>
        ) : null}
      </span>

      <span className="run-row-side">
        <span className="run-row-time" title={run.created_at ? formatDateTime(run.created_at) : undefined}>
          {created || (run.status ? '' : '—')}
        </span>
        {run.artifact_count ? <span className="run-row-artifacts">{run.artifact_count} {run.artifact_count === 1 ? 'artifact' : 'artifacts'}</span> : null}
        <ChevronRight size={15} aria-hidden="true" className="run-row-chev" />
      </span>
    </Link>
  );
}
