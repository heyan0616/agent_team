import type { ValidationIssue } from '../api/types';

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ');
}

export function titleCase(value: unknown): string {
  if (value === null || value === undefined) return '';
  const text = String(value).replace(/[_-]+/g, ' ').trim();
  if (!text) return '';
  if (text === text.toUpperCase() && text.length > 1) {
    return text.charAt(0) + text.slice(1).toLowerCase();
  }
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const STATUS_LABELS: Record<string, string> = {
  created: 'Created',
  validating: 'Validating',
  queued: 'Queued',
  running: 'Running',
  waiting_input: 'Needs input',
  waiting_approval: 'Awaiting approval',
  paused: 'Paused',
  retrying: 'Retrying',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
  canceled: 'Cancelled',
  waiting: 'Waiting',
  pending: 'Pending',
  in_progress: 'In progress',
  review: 'In review',
  revision: 'In revision',
  needs_revision: 'Needs revision',
  blocked: 'Blocked',
  done: 'Done',
  skipped: 'Skipped',
  approved: 'Approved',
  rejected: 'Rejected',
  pass: 'Pass',
  fail: 'Fail',
  draft: 'Draft',
  published: 'Published',
  archived: 'Archived',
  scheduled: 'Scheduled',
};

export function statusLabel(status: unknown): string {
  if (status === null || status === undefined || status === '') return 'Unknown';
  const s = String(status).toLowerCase();
  return STATUS_LABELS[s] ?? titleCase(status);
}

export function statusTone(status: unknown): 'success' | 'danger' | 'warning' | 'info' | 'primary' | 'neutral' {
  const s = String(status ?? '').toLowerCase();
  if (['completed', 'complete', 'done', 'approved', 'pass', 'passed', 'published', 'ok', 'active', 'available', 'online', 'connected'].includes(s)) return 'success';
  if (['failed', 'fail', 'error', 'rejected', 'blocked', 'offline', 'unavailable', 'cancelled', 'canceled', 'invalid', 'reject'].includes(s)) return 'danger';
  if (['running', 'in_progress', 'in progress', 'retrying', 'validating', 'reviewing', 'live'].includes(s)) return 'info';
  if (['waiting', 'waiting_input', 'waiting_approval', 'queued', 'pending', 'review', 'paused', 'needs_revision', 'revision', 'draft', 'scheduled'].includes(s)) return 'warning';
  if (['archived', 'disabled', 'skipped', 'inactive'].includes(s)) return 'neutral';
  return 'neutral';
}

export const ACTIVE_RUN_STATUSES = [
  'created',
  'validating',
  'queued',
  'running',
  'waiting_input',
  'waiting_approval',
  'paused',
  'retrying',
] as const;

export function isActiveStatus(status: unknown): boolean {
  const s = String(status ?? '').toLowerCase();
  return (ACTIVE_RUN_STATUSES as readonly string[]).includes(s);
}

export function isTerminalStatus(status: unknown): boolean {
  const s = String(status ?? '').toLowerCase();
  return ['completed', 'failed', 'cancelled', 'canceled'].includes(s);
}

export function shortId(id: unknown, length = 8): string {
  const s = String(id ?? '');
  return s.length > length ? s.slice(0, length) : s;
}

export function formatDate(value?: string | null, fallback = '—'): string {
  if (!value) return fallback;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return fallback;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

export function formatDateTime(value?: string | null, fallback = '—'): string {
  if (!value) return fallback;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return fallback;
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function formatTime(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function timeAgo(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value).getTime();
  if (Number.isNaN(d)) return '—';
  const diff = Date.now() - d;
  if (diff < 45_000) return 'just now';
  const minutes = Math.round(diff / 60_000);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days}d ago`;
  return formatDate(value);
}

export function formatDuration(ms?: number | null): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) return '—';
  if (ms < 1000) return `${Math.max(0, Math.round(ms))}ms`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  if (m < 60) return `${m}m ${s}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

/** A compact USD amount suitable for run facts and per-task cost ledgers. */
export function formatUsd(value?: number | null): string {
  if (value === null || value === undefined) return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  if (n === 0) return '$0.0000';
  if (Math.abs(n) < 0.01) return `$${n.toFixed(6)}`;
  return `$${n.toFixed(4)}`;
}

/** Formats an elapsed time in seconds as m:ss (or h:mm:ss). */
export function formatElapsedSeconds(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const pad = (n: number) => String(n).padStart(2, '0');
  return h > 0 ? `${h}:${pad(m)}:${pad(sec)}` : `${pad(m)}:${pad(sec)}`;
}

export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}:${String(s % 60).padStart(2, '0')}`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

export function formatBytes(bytes?: number | null): string {
  if (bytes === null || bytes === undefined) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatNumber(value: unknown, fallback = '—'): string {
  if (typeof value === 'number' && Number.isFinite(value)) return value.toLocaleString();
  return fallback;
}

export function clampPercent(value: unknown): number {
  const n = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.min(100, Math.max(0, n));
}

export function slugify(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/['"]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60);
}

export function uniqueSlug(base: string): string {
  const root = slugify(base) || 'copy';
  return `${root}-${Date.now().toString(36).slice(-4)}`;
}

export function issueMessage(issue: string | ValidationIssue): string {
  if (typeof issue === 'string') return issue;
  if (!issue || typeof issue !== 'object') return String(issue);
  return issue.message || issue.target || issue.node_id || issue.path || JSON.stringify(issue);
}

export function truncate(text: string, length = 140): string {
  if (text.length <= length) return text;
  return `${text.slice(0, length - 1).trimEnd()}…`;
}

const AVATAR_COLORS = ['#7C3AED', '#EC4899', '#0EA5E9', '#10B981', '#F59E0B', '#8B5CF6', '#F43F5E', '#14B8A6'];

export function colorForString(value: string): string {
  let hash = 0;
  for (let i = 0; i < value.length; i += 1) hash = (hash * 31 + value.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[hash % AVATAR_COLORS.length];
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function toLocalInput(value?: string | null): string {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fromLocalInput(value: string): string {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '';
  return d.toISOString();
}

export function parseJsonText(text: string, label = 'JSON', allowEmpty = true): { ok: true; value: unknown } | { ok: false; error: string } {
  if (!text.trim()) {
    if (allowEmpty) return { ok: true, value: undefined };
    return { ok: false, error: `${label} is required.` };
  }
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch (err) {
    return { ok: false, error: `${label} is not valid JSON: ${(err as Error).message}` };
  }
}

export function prettyJson(value: unknown): string {
  if (value === undefined) return '';
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function modeLabel(type: unknown): string {
  const t = String(type ?? '').toLowerCase();
  if (t === 'hive') return 'HIVE';
  if (t === 'workflow') return 'Workflow';
  if (t === 'agent') return 'Agent';
  return titleCase(type) || 'Run';
}

export function targetHref(type: unknown, id: unknown): string {
  const t = String(type ?? '').toLowerCase();
  const base = t === 'agent' ? 'agents' : t === 'hive' ? 'hives' : t === 'workflow' ? 'workflows' : t === 'run' ? 'runs' : '';
  return base ? `/${base}/${id}` : '#';
}
