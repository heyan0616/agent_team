import { useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowUpRight,
  CalendarClock,
  CalendarDays,
  Clock3,
  CloudCog,
  History,
  Pause,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Repeat,
  Search,
  Timer,
  Trash2,
  TriangleAlert,
} from 'lucide-react';
import { definitions, errorMessage } from '../api/client';
import type { Collection, Run, Schedule, ScheduleInput } from '../api/types';
import { useApi, useDebounced, useDocumentTitle, useNow } from '../lib/hooks';
import {
  cx,
  formatDateTime,
  fromLocalInput,
  prettyJson,
  targetHref,
  titleCase,
  toLocalInput,
} from '../lib/format';
import { useToast } from '../state/AppState';
import DeleteDialog from '../components/DeleteDialog';
import {
  Badge,
  Button,
  Callout,
  EmptyState,
  ErrorBlock,
  Field,
  Input,
  LinkButton,
  Modal,
  PageHeader,
  Select,
  StatusBadge,
  Textarea,
  Toggle,
} from '../components/ui';

/* ------------------------------------------------------------------ helpers */

interface TargetLite {
  id: string;
  name?: string | null;
  slug?: string | null;
}

const TARGET_TYPES: Array<{ value: 'workflow' | 'hive' | 'agent'; label: string; path: string }> = [
  { value: 'workflow', label: 'Workflow', path: '/workflows?limit=200' },
  { value: 'hive', label: 'HIVE team', path: '/hives?limit=200' },
  { value: 'agent', label: 'Agent', path: '/agents?limit=200' },
];

const TRIGGER_TYPES: Array<{
  value: 'date' | 'interval' | 'cron';
  label: string;
  blurb: string;
  icon: typeof CalendarDays;
}> = [
  { value: 'date', label: 'Once at a date', blurb: 'Fire a single time', icon: CalendarDays },
  { value: 'interval', label: 'Repeating interval', blurb: 'Every N seconds…weeks', icon: Repeat },
  { value: 'cron', label: 'Cron expression', blurb: 'Five-field schedule', icon: Timer },
];

const INTERVAL_UNITS = ['minutes', 'hours', 'days', 'weeks', 'seconds'] as const;
type IntervalUnit = (typeof INTERVAL_UNITS)[number];

const MISFIRE_OPTIONS = [
  { value: 'skip', label: 'Skip — drop the missed occurrence' },
  { value: 'run_once', label: 'Run once — catch up a single time' },
  { value: 'run_all', label: 'Run all — replay every missed occurrence' },
];

const CONCURRENCY_OPTIONS = [
  { value: 'skip', label: 'Skip — do nothing if a run is active' },
  { value: 'queue', label: 'Queue — wait for the active run to finish' },
  { value: 'allow', label: 'Allow — start another run anyway' },
];

const FAILURE_OPTIONS = [
  { value: 'notify', label: 'Notify — surface the failure' },
  { value: 'retry', label: 'Retry — attempt again automatically' },
  { value: 'none', label: 'None — record the failure only' },
];

const TIMEZONES = ['Asia/Hong_Kong', 'Asia/Shanghai', 'Asia/Tokyo', 'Asia/Singapore', 'UTC', 'Europe/London', 'America/New_York', 'America/Los_Angeles'];

function triggerConfigOf(schedule: Schedule): Record<string, unknown> {
  return schedule.trigger_config && typeof schedule.trigger_config === 'object' ? schedule.trigger_config : {};
}

function triggerSummary(schedule: Schedule): string {
  const config = triggerConfigOf(schedule);
  const type = String(schedule.trigger_type ?? '').toLowerCase();
  if (type === 'date') {
    const raw = config.run_date;
    return raw ? `Once · ${formatDateTime(String(raw))}` : 'Once · no date set';
  }
  if (type === 'interval') {
    for (const unit of INTERVAL_UNITS) {
      const value = config[unit];
      if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
        return `Every ${value} ${value === 1 ? unit.replace(/s$/, '') : unit}`;
      }
    }
    return 'Repeating · interval not set';
  }
  if (type === 'cron') {
    const cron = config.cron;
    if (typeof cron === 'string' && cron.trim()) return `Cron · ${cron.trim()}`;
    return 'Cron · expression not set';
  }
  return titleCase(type) || 'Unknown trigger';
}

function triggerIcon(schedule: Schedule) {
  const type = String(schedule.trigger_type ?? '').toLowerCase();
  if (type === 'date') return CalendarDays;
  if (type === 'interval') return Repeat;
  return Timer;
}

function triggerTone(schedule: Schedule): 'primary' | 'info' | 'warning' {
  const type = String(schedule.trigger_type ?? '').toLowerCase();
  if (type === 'date') return 'info';
  if (type === 'interval') return 'primary';
  return 'warning';
}

/** Convert a stored schedule into a full PUT body (PUT replaces the editable fields). */
function schedulePayload(schedule: Schedule, overrides: Partial<ScheduleInput> = {}): ScheduleInput {
  return {
    name: schedule.name ?? '',
    description: schedule.description ?? '',
    target_type: schedule.target_type ?? 'workflow',
    target_id: schedule.target_id ?? '',
    trigger_type: schedule.trigger_type ?? 'date',
    trigger_config: triggerConfigOf(schedule),
    timezone: schedule.timezone ?? 'Asia/Hong_Kong',
    input_template: schedule.input_template && typeof schedule.input_template === 'object' ? schedule.input_template : {},
    enabled: schedule.enabled ?? true,
    misfire_policy: schedule.misfire_policy ?? 'skip',
    concurrency_policy: schedule.concurrency_policy ?? 'skip',
    failure_policy: schedule.failure_policy ?? 'notify',
    ...overrides,
  };
}

function intervalFromConfig(config: Record<string, unknown>): { value: string; unit: IntervalUnit } {
  for (const unit of INTERVAL_UNITS) {
    const value = config[unit];
    if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
      return { value: String(value), unit };
    }
  }
  return { value: '1', unit: 'hours' };
}

function targetTypeLabel(value: unknown): string {
  const v = String(value ?? '').toLowerCase();
  if (v === 'hive') return 'HIVE team';
  if (v === 'agent') return 'Agent';
  if (v === 'workflow') return 'Workflow';
  return titleCase(v) || 'Target';
}

/* --------------------------------------------------------------------- page */

export default function Schedules() {
  useDocumentTitle('Schedules');
  const toast = useToast();
  const navigate = useNavigate();
  const { data, error, loading, reload } = useApi<Collection<Schedule>>('/schedules', { refreshMs: 30000 });
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebounced(search, 200);
  const [enabledFilter, setEnabledFilter] = useState<'all' | 'on' | 'off'>('all');
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Schedule | null>(null);
  const [deleting, setDeleting] = useState<Schedule | null>(null);
  const [runningId, setRunningId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const now = useNow(30000);

  const workflows = useApi<Collection<TargetLite>>('/workflows?limit=200');
  const hives = useApi<Collection<TargetLite>>('/hives?limit=200');
  const agents = useApi<Collection<TargetLite>>('/agents?limit=200');

  const targetNames = useMemo(() => {
    const map = new Map<string, string>();
    for (const [type, page] of [
      ['workflow', workflows.data],
      ['hive', hives.data],
      ['agent', agents.data],
    ] as const) {
      for (const item of page?.items ?? []) {
        map.set(`${type}:${item.id}`, item.name || item.slug || item.id);
      }
    }
    return map;
  }, [workflows.data, hives.data, agents.data]);

  const all = useMemo(() => data?.items ?? [], [data]);

  const list = useMemo(() => {
    const q = debouncedSearch.trim().toLowerCase();
    return all
      .filter((schedule) => {
        if (enabledFilter === 'on' && !schedule.enabled) return false;
        if (enabledFilter === 'off' && schedule.enabled) return false;
        if (!q) return true;
        const targetName = targetNames.get(`${schedule.target_type}:${schedule.target_id}`) ?? '';
        return [schedule.name, schedule.description, targetName, schedule.target_type, schedule.trigger_type, triggerSummary(schedule)]
          .filter(Boolean)
          .some((value) => String(value).toLowerCase().includes(q));
      })
      .sort((a, b) => {
        const an = a.next_run_at ? new Date(a.next_run_at).getTime() : Number.POSITIVE_INFINITY;
        const bn = b.next_run_at ? new Date(b.next_run_at).getTime() : Number.POSITIVE_INFINITY;
        if (an !== bn) return an - bn;
        return String(b.updated_at ?? b.created_at ?? '').localeCompare(String(a.updated_at ?? a.created_at ?? ''));
      });
  }, [all, debouncedSearch, enabledFilter, targetNames]);

  const stats = useMemo(() => {
    const enabled = all.filter((schedule) => schedule.enabled).length;
    const upcoming = all.filter((schedule) => {
      if (!schedule.next_run_at) return false;
      const time = new Date(schedule.next_run_at).getTime();
      return Number.isFinite(time) && time >= now;
    }).length;
    return { total: all.length, enabled, paused: all.length - enabled, upcoming };
  }, [all, now]);

  const refresh = () => {
    reload();
  };

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const openEdit = (schedule: Schedule) => {
    setEditing(schedule);
    setFormOpen(true);
  };

  const toggleEnabled = async (schedule: Schedule) => {
    setTogglingId(schedule.id);
    try {
      await definitions.updateSchedule(schedule.id, schedulePayload(schedule, { enabled: !schedule.enabled }));
      toast.success(`${schedule.name} ${schedule.enabled ? 'paused' : 'enabled'}`);
      reload();
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setTogglingId(null);
    }
  };

  const runNow = async (schedule: Schedule) => {
    setRunningId(schedule.id);
    try {
      const run = (await definitions.runScheduleNow(schedule.id)) as Run;
      toast.success(`Run started for ${schedule.name}`);
      if (run && run.id) navigate(`/runs/${run.id}`);
      else {
        toast.info('Run started — check Runs for its progress');
        navigate('/runs');
      }
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setRunningId(null);
    }
  };

  return (
    <div className="page schedules-page">
      <PageHeader
        eyebrow="Automation"
        title="Schedules"
        description="Automate runs on a date, an interval or a cron expression. Each schedule fires a workflow, HIVE or agent run with an optional payload."
        actions={
          <>
            <Button variant="ghost" icon={RefreshCw} onClick={refresh} loading={loading && all.length > 0}>
              Refresh
            </Button>
            <Button variant="primary" icon={Plus} onClick={openCreate}>
              New schedule
            </Button>
          </>
        }
      />

      <Callout tone="info" title="In-process scheduler" icon={CloudCog}>
        Schedules are executed by the backend&apos;s in-process scheduler — there is no external job queue. Keep the API
        process running for due jobs to fire; use <strong>Run now</strong> to trigger a schedule immediately from here.
      </Callout>

      <div className="mini-stats sched-stats" aria-label="Schedule totals">
        <div className="mini-stat">
          <span className="mini-stat-label">Schedules</span>
          <span className="mini-stat-value">{stats.total}</span>
        </div>
        <div className="mini-stat">
          <span className="mini-stat-label">
            <span className="signal-dot is-success" aria-hidden="true" /> Enabled
          </span>
          <span className="mini-stat-value">{stats.enabled}</span>
        </div>
        <div className="mini-stat">
          <span className="mini-stat-label">
            <Pause size={12} aria-hidden="true" /> Paused
          </span>
          <span className="mini-stat-value">{stats.paused}</span>
        </div>
        <div className="mini-stat">
          <span className="mini-stat-label">
            <CalendarClock size={12} aria-hidden="true" /> Upcoming
          </span>
          <span className="mini-stat-value">{stats.upcoming}</span>
        </div>
      </div>

      <div className="toolbar sched-toolbar">
        <div className="toolbar-search">
          <Search size={15} aria-hidden="true" />
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search schedules, targets or triggers…"
            aria-label="Search schedules"
          />
        </div>
        <div className="segmented" role="group" aria-label="Filter by state">
          {(
            [
              ['all', 'All'],
              ['on', 'Enabled'],
              ['off', 'Paused'],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={cx('segmented-item', enabledFilter === value && 'is-active')}
              aria-pressed={enabledFilter === value}
              onClick={() => setEnabledFilter(value)}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="toolbar-count">
          {list.length} of {all.length}
        </span>
      </div>

      {loading && all.length === 0 && !data ? (
        <div className="sched-skeleton-list" aria-label="Loading schedules">
          {[0, 1, 2].map((index) => (
            <div className="sched-skeleton panel" key={index}>
              <span className="skeleton-line w-30" />
              <span className="skeleton-line w-60" />
              <span className="skeleton-line w-80" />
            </div>
          ))}
        </div>
      ) : error && all.length === 0 ? (
        <ErrorBlock message={error} onRetry={refresh} title="Could not load schedules" />
      ) : all.length === 0 ? (
        <EmptyState
          icon={CalendarClock}
          title="No schedules yet"
          message="Create a schedule to run an agent, a HIVE team or a workflow automatically — once at a date, on an interval, or with cron."
          action={
            <Button variant="primary" icon={Plus} onClick={openCreate}>
              New schedule
            </Button>
          }
        />
      ) : list.length === 0 ? (
        <EmptyState
          icon={Search}
          title="No schedules match these filters"
          message="Try a different search or clear the state filter."
          action={
            <Button
              variant="secondary"
              onClick={() => {
                setSearch('');
                setEnabledFilter('all');
              }}
            >
              Clear filters
            </Button>
          }
        />
      ) : (
        <div className="sched-list">
          {error ? (
            <Callout tone="warning" title="Could not refresh schedules" icon={TriangleAlert}>
              {error}
            </Callout>
          ) : null}
          {list.map((schedule) => {
            const Icon = triggerIcon(schedule);
            const targetName = targetNames.get(`${schedule.target_type}:${schedule.target_id}`);
            const busy = runningId === schedule.id || togglingId === schedule.id;
            const nextInFuture = schedule.next_run_at ? new Date(schedule.next_run_at).getTime() >= now : false;
            return (
              <article key={schedule.id} className={cx('sched-row panel', !schedule.enabled && 'is-paused')}>
                <div className="sched-row-main">
                  <div className={cx('sched-row-icon', `tone-${triggerTone(schedule)}`)}>
                    <Icon size={19} aria-hidden="true" />
                  </div>
                  <div className="sched-row-body">
                    <div className="sched-row-title-line">
                      <h3 className="sched-row-title">{schedule.name || 'Untitled schedule'}</h3>
                      <Badge tone={triggerTone(schedule)}>
                        {triggerSummary(schedule)}
                      </Badge>
                      <Badge tone={schedule.enabled ? 'success' : 'neutral'}>
                        {schedule.enabled ? 'Enabled' : 'Paused'}
                      </Badge>
                      {schedule.last_status ? (
                        <StatusBadge status={schedule.last_status} />
                      ) : null}
                    </div>
                    {schedule.description ? <p className="sched-row-desc">{schedule.description}</p> : null}
                    <div className="sched-row-meta">
                      <span className="sched-meta-item">
                        <span className="sched-meta-label">Target</span>
                        {schedule.target_id ? (
                          <LinkButton
                            to={targetHref(schedule.target_type, schedule.target_id)}
                            variant="ghost"
                            size="sm"
                            icon={ArrowUpRight}
                          >
                            {targetName || `${targetTypeLabel(schedule.target_type)} · ${schedule.target_id.slice(0, 10)}`}
                          </LinkButton>
                        ) : (
                          <span className="muted">Not set</span>
                        )}
                      </span>
                      <span className="sched-meta-item">
                        <span className="sched-meta-label">
                          <Clock3 size={12} aria-hidden="true" /> Timezone
                        </span>
                        <span className="mono-sm">{schedule.timezone || 'Asia/Hong_Kong'}</span>
                      </span>
                      <span className="sched-meta-item">
                        <span className="sched-meta-label">Next run</span>
                        <span>{schedule.next_run_at ? (nextInFuture ? formatDateTime(schedule.next_run_at) : `Due · ${formatDateTime(schedule.next_run_at)}`) : schedule.enabled ? 'Awaiting scheduler' : '—'}</span>
                      </span>
                      <span className="sched-meta-item">
                        <span className="sched-meta-label">
                          <History size={12} aria-hidden="true" /> Last run
                        </span>
                        {schedule.last_run_id ? (
                          <LinkButton to={`/runs/${schedule.last_run_id}`} variant="ghost" size="sm" icon={ArrowUpRight}>
                            {schedule.last_run_at ? formatDateTime(schedule.last_run_at) : schedule.last_run_id.slice(0, 10)}
                          </LinkButton>
                        ) : (
                          <span className="muted">Never</span>
                        )}
                      </span>
                    </div>
                    <div className="sched-row-policies">
                      <span className="policy-pill">Misfire: {titleCase(schedule.misfire_policy ?? 'skip')}</span>
                      <span className="policy-pill">Concurrency: {titleCase(schedule.concurrency_policy ?? 'skip')}</span>
                      <span className="policy-pill">Failure: {titleCase(schedule.failure_policy ?? 'notify')}</span>
                      {schedule.input_template && Object.keys(schedule.input_template).length > 0 ? (
                        <span className="policy-pill">Payload: {Object.keys(schedule.input_template).length} field{Object.keys(schedule.input_template).length === 1 ? '' : 's'}</span>
                      ) : null}
                    </div>
                  </div>
                </div>
                <div className="sched-row-side">
                  <div className="sched-row-toggle">
                    <Toggle
                      checked={Boolean(schedule.enabled)}
                      onChange={() => void toggleEnabled(schedule)}
                      disabled={busy}
                      label={schedule.enabled ? 'Enabled' : 'Paused'}
                    />
                  </div>
                  <div className="sched-row-actions">
                    <Button
                      variant="primary"
                      size="sm"
                      icon={Play}
                      loading={runningId === schedule.id}
                      disabled={busy}
                      onClick={() => void runNow(schedule)}
                    >
                      Run now
                    </Button>
                    <Button variant="secondary" size="sm" icon={Pencil} onClick={() => openEdit(schedule)} disabled={busy}>
                      Edit
                    </Button>
                    <button
                      type="button"
                      className="icon-btn is-danger"
                      aria-label={`Delete schedule ${schedule.name}`}
                      title="Delete schedule"
                      onClick={() => setDeleting(schedule)}
                      disabled={busy}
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

      {formOpen ? (
        <ScheduleFormModal
          key={editing?.id ?? 'new'}
          editing={editing}
          onClose={() => setFormOpen(false)}
          onSaved={() => {
            setFormOpen(false);
            reload();
          }}
        />
      ) : null}

      {deleting ? (
        <DeleteDialog
          open
          endpoint={`/schedules/${deleting.id}`}
          name={deleting.name || 'this schedule'}
          entityLabel="schedule"
          onClose={() => setDeleting(null)}
          onDeleted={() => {
            const name = deleting.name;
            setDeleting(null);
            toast.success(`Deleted ${name}`);
            reload();
          }}
        />
      ) : null}
    </div>
  );
}

/* ------------------------------------------------------------- form modal */

interface FormState {
  name: string;
  description: string;
  targetType: 'workflow' | 'hive' | 'agent';
  targetId: string;
  triggerType: 'date' | 'interval' | 'cron';
  dateValue: string;
  intervalValue: string;
  intervalUnit: IntervalUnit;
  cron: string;
  timezone: string;
  inputTemplate: string;
  enabled: boolean;
  misfire: string;
  concurrency: string;
  failure: string;
}

function initialForm(schedule: Schedule | null): FormState {
  if (!schedule) {
    return {
      name: '',
      description: '',
      targetType: 'workflow',
      targetId: '',
      triggerType: 'date',
      dateValue: '',
      intervalValue: '1',
      intervalUnit: 'hours',
      cron: '',
      timezone: 'Asia/Hong_Kong',
      inputTemplate: '{}',
      enabled: true,
      misfire: 'skip',
      concurrency: 'skip',
      failure: 'notify',
    };
  }
  const config = triggerConfigOf(schedule);
  const trigger = (['date', 'interval', 'cron'].includes(String(schedule.trigger_type)) ? schedule.trigger_type : 'date') as FormState['triggerType'];
  const interval = intervalFromConfig(config);
  const targetType = (['workflow', 'hive', 'agent'].includes(String(schedule.target_type)) ? schedule.target_type : 'workflow') as FormState['targetType'];
  return {
    name: schedule.name ?? '',
    description: schedule.description ?? '',
    targetType,
    targetId: schedule.target_id ?? '',
    triggerType: trigger,
    dateValue: toLocalInput(config.run_date ? String(config.run_date) : ''),
    intervalValue: interval.value,
    intervalUnit: interval.unit,
    cron: typeof config.cron === 'string' ? config.cron : '',
    timezone: schedule.timezone ?? 'Asia/Hong_Kong',
    inputTemplate: prettyJson(schedule.input_template && Object.keys(schedule.input_template).length > 0 ? schedule.input_template : {}),
    enabled: schedule.enabled ?? true,
    misfire: schedule.misfire_policy ?? 'skip',
    concurrency: schedule.concurrency_policy ?? 'skip',
    failure: schedule.failure_policy ?? 'notify',
  };
}

function ScheduleFormModal({
  editing,
  onClose,
  onSaved,
}: {
  editing: Schedule | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const [form, setForm] = useState<FormState>(() => initialForm(editing));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const targetTypeMeta = TARGET_TYPES.find((entry) => entry.value === form.targetType) ?? TARGET_TYPES[0];
  const targets = useApi<Collection<TargetLite>>(targetTypeMeta.path);
  const targetOptions = targets.data?.items ?? [];
  const triggerMeta = TRIGGER_TYPES.find((entry) => entry.value === form.triggerType) ?? TRIGGER_TYPES[0];

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
    setFieldErrors((previous) => {
      if (!previous[key as string]) return previous;
      const next = { ...previous };
      delete next[key as string];
      return next;
    });
  };

  const changeTargetType = (value: FormState['targetType']) => {
    setForm((previous) => ({ ...previous, targetType: value, targetId: '' }));
    setFieldErrors((previous) => ({ ...previous, targetId: '' }));
  };

  const validate = (): { ok: true; body: ScheduleInput } | { ok: false; errors: Record<string, string> } => {
    const errors: Record<string, string> = {};
    if (!form.name.trim()) errors.name = 'Give this schedule a name.';
    if (!form.targetId) errors.targetId = `Choose a ${targetTypeMeta.label.toLowerCase()} for this schedule.`;
    if (!form.timezone.trim()) errors.timezone = 'Enter an IANA timezone such as Asia/Hong_Kong.';

    let triggerConfig: Record<string, unknown> = {};
    if (form.triggerType === 'date') {
      if (!form.dateValue) errors.dateValue = 'Pick the date and time to run.';
      else {
        const iso = fromLocalInput(form.dateValue);
        if (!iso) errors.dateValue = 'That date does not look valid.';
        else triggerConfig = { run_date: iso };
      }
    } else if (form.triggerType === 'interval') {
      const value = Number(form.intervalValue);
      if (!form.intervalValue.trim() || !Number.isFinite(value) || value <= 0) {
        errors.intervalValue = 'Enter a positive interval.';
      } else {
        triggerConfig = { [form.intervalUnit]: value };
      }
    } else if (form.triggerType === 'cron') {
      if (!form.cron.trim()) errors.cron = 'Enter a five-field cron expression.';
      else triggerConfig = { cron: form.cron.trim() };
    }

    let inputTemplate: Record<string, unknown> = {};
    const raw = form.inputTemplate.trim();
    if (raw) {
      try {
        const parsed: unknown = JSON.parse(raw);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          errors.inputTemplate = 'Payload must be a JSON object, for example {"topic":"launch"}.';
        } else {
          inputTemplate = parsed as Record<string, unknown>;
        }
      } catch (err) {
        errors.inputTemplate = `Payload is not valid JSON: ${(err as Error).message}`;
      }
    }

    if (Object.keys(errors).length > 0) return { ok: false, errors };
    return {
      ok: true,
      body: {
        name: form.name.trim(),
        description: form.description.trim(),
        target_type: form.targetType,
        target_id: form.targetId,
        trigger_type: form.triggerType,
        trigger_config: triggerConfig,
        timezone: form.timezone.trim(),
        input_template: inputTemplate,
        enabled: form.enabled,
        misfire_policy: form.misfire,
        concurrency_policy: form.concurrency,
        failure_policy: form.failure,
      },
    };
  };

  const submit = async (event?: FormEvent) => {
    event?.preventDefault();
    if (saving) return;
    const result = validate();
    if (!result.ok) {
      setFieldErrors(result.errors);
      setError('Fix the highlighted fields before saving.');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      if (editing) await definitions.updateSchedule(editing.id, result.body);
      else await definitions.createSchedule(result.body);
      toast.success(editing ? 'Schedule updated' : 'Schedule created');
      onSaved();
    } catch (err) {
      const message = errorMessage(err);
      setError(message);
      toast.error(message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      size="lg"
      eyebrow={editing ? 'Edit schedule' : 'New schedule'}
      title={editing ? editing.name || 'Edit schedule' : 'Schedule a run'}
      dismissible={!saving}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button variant="primary" icon={CalendarClock} loading={saving} onClick={() => void submit()}>
            {editing ? 'Save changes' : 'Create schedule'}
          </Button>
        </>
      }
    >
      <form className="schedule-form" onSubmit={submit}>
        {error ? (
          <Callout tone="danger" title="Could not save the schedule" icon={TriangleAlert}>
            {error}
          </Callout>
        ) : null}

        <div className="form-section">
          <div className="form-section-head">
            <h3>Basics</h3>
          </div>
          <div className="form-grid cols-2">
            <Field label="Name" htmlFor="sch-name" required error={fieldErrors.name}>
              <Input
                id="sch-name"
                value={form.name}
                onChange={(event) => set('name', event.target.value)}
                placeholder="e.g. Weekday morning launch digest"
                disabled={saving}
                autoFocus
              />
            </Field>
            <Field label="Timezone" htmlFor="sch-timezone" required error={fieldErrors.timezone} hint="IANA timezone; naive dates are read in this zone.">
              <Input
                id="sch-timezone"
                value={form.timezone}
                onChange={(event) => set('timezone', event.target.value)}
                list="schedule-timezones"
                placeholder="Asia/Hong_Kong"
                disabled={saving}
              />
              <datalist id="schedule-timezones">
                {TIMEZONES.map((zone) => (
                  <option key={zone} value={zone} />
                ))}
              </datalist>
            </Field>
            <Field label="Description" htmlFor="sch-description" className="field-span-2" hint="Optional — what is this schedule for?">
              <Input
                id="sch-description"
                value={form.description}
                onChange={(event) => set('description', event.target.value)}
                placeholder="What should this scheduled run accomplish?"
                disabled={saving}
              />
            </Field>
          </div>
        </div>

        <div className="form-section">
          <div className="form-section-head">
            <h3>Target</h3>
            <span className="form-section-hint">What should run when this schedule fires?</span>
          </div>
          <div className="sched-target-row">
            <div className="sched-target-types" role="group" aria-label="Target type">
              {TARGET_TYPES.map((entry) => (
                <button
                  key={entry.value}
                  type="button"
                  className={cx('chip-radio', form.targetType === entry.value && 'is-active')}
                  aria-pressed={form.targetType === entry.value}
                  onClick={() => changeTargetType(entry.value)}
                  disabled={saving}
                >
                  {entry.label}
                </button>
              ))}
            </div>
            <Field
              label={`${targetTypeMeta.label} target`}
              htmlFor="sch-target"
              required
              error={fieldErrors.targetId}
              hint={
                targets.error
                  ? `Could not load targets: ${targets.error}`
                  : targetOptions.length === 0 && !targets.loading
                    ? `No ${targetTypeMeta.label.toLowerCase()}s exist yet — create one first.`
                    : 'The run will be started against this definition.'
              }
            >
              {targets.loading && targetOptions.length === 0 ? (
                <div className="select-placeholder">Loading targets…</div>
              ) : (
                <Select
                  id="sch-target"
                  value={form.targetId}
                  onChange={(event) => set('targetId', event.target.value)}
                  disabled={saving}
                >
                  <option value="">{targetOptions.length === 0 ? `No ${targetTypeMeta.label.toLowerCase()}s available` : `Select a ${targetTypeMeta.label.toLowerCase()}…`}</option>
                  {targetOptions.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.name || option.slug || option.id}
                      {option.name && option.slug ? ` · ${option.slug}` : ''}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          </div>
        </div>

        <div className="form-section">
          <div className="form-section-head">
            <h3>Trigger</h3>
            <span className="form-section-hint">When should the target run?</span>
          </div>
          <div className="type-grid type-grid--three" role="group" aria-label="Trigger type">
            {TRIGGER_TYPES.map((entry) => {
              const Icon = entry.icon;
              const selected = form.triggerType === entry.value;
              return (
                <button
                  key={entry.value}
                  type="button"
                  className={cx('type-card', selected && 'is-selected')}
                  aria-pressed={selected}
                  onClick={() => set('triggerType', entry.value)}
                  disabled={saving}
                >
                  <span className="type-card-icon">
                    <Icon size={17} aria-hidden="true" />
                  </span>
                  <span className="type-card-text">
                    <strong>{entry.label}</strong>
                    <small>{entry.blurb}</small>
                  </span>
                </button>
              );
            })}
          </div>

          <div className="sched-trigger-fields">
            {form.triggerType === 'date' ? (
              <Field
                label="Run at (your local time)"
                htmlFor="sch-date"
                required
                error={fieldErrors.dateValue}
                hint={`Converted to an ISO timestamp. ${triggerMeta.blurb}.`}
              >
                <Input
                  id="sch-date"
                  type="datetime-local"
                  value={form.dateValue}
                  onChange={(event) => set('dateValue', event.target.value)}
                  disabled={saving}
                />
              </Field>
            ) : null}
            {form.triggerType === 'interval' ? (
              <div className="sched-interval-row">
                <Field label="Every" htmlFor="sch-interval-value" required error={fieldErrors.intervalValue}>
                  <Input
                    id="sch-interval-value"
                    type="number"
                    min={1}
                    step={1}
                    value={form.intervalValue}
                    onChange={(event) => set('intervalValue', event.target.value)}
                    disabled={saving}
                  />
                </Field>
                <Field label="Unit" htmlFor="sch-interval-unit">
                  <Select
                    id="sch-interval-unit"
                    value={form.intervalUnit}
                    onChange={(event) => set('intervalUnit', event.target.value as IntervalUnit)}
                    disabled={saving}
                  >
                    {INTERVAL_UNITS.map((unit) => (
                      <option key={unit} value={unit}>
                        {unit}
                      </option>
                    ))}
                  </Select>
                </Field>
              </div>
            ) : null}
            {form.triggerType === 'cron' ? (
              <Field
                label="Cron expression"
                htmlFor="sch-cron"
                required
                error={fieldErrors.cron}
                hint="Five fields: minute hour day-of-month month day-of-week. Example: 0 9 * * 1-5 runs at 09:00 on weekdays."
              >
                <Input
                  id="sch-cron"
                  className="mono"
                  value={form.cron}
                  onChange={(event) => set('cron', event.target.value)}
                  placeholder="0 9 * * 1-5"
                  disabled={saving}
                  spellCheck={false}
                  autoCapitalize="off"
                />
              </Field>
            ) : null}
          </div>
        </div>

        <div className="form-section">
          <div className="form-section-head">
            <h3>Payload &amp; policies</h3>
            <span className="form-section-hint">Input handed to the run, plus how misfires and concurrency are handled.</span>
          </div>
          <Field
            label="Input payload (JSON object)"
            htmlFor="sch-payload"
            error={fieldErrors.inputTemplate}
            hint='Optional. Must be a JSON object, e.g. {"topic": "launch"}. Leave {} for no extra input.'
          >
            <Textarea
              id="sch-payload"
              className="mono textarea-code"
              rows={4}
              value={form.inputTemplate}
              onChange={(event) => set('inputTemplate', event.target.value)}
              spellCheck={false}
              disabled={saving}
            />
          </Field>
          <div className="form-grid cols-3">
            <Field label="Misfire policy" htmlFor="sch-misfire" hint="What happens when a scheduled time is missed.">
              <Select id="sch-misfire" value={form.misfire} onChange={(event) => set('misfire', event.target.value)} disabled={saving}>
                {MISFIRE_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Concurrency policy" htmlFor="sch-concurrency" hint="What happens if a run is still active.">
              <Select id="sch-concurrency" value={form.concurrency} onChange={(event) => set('concurrency', event.target.value)} disabled={saving}>
                {CONCURRENCY_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Failure policy" htmlFor="sch-failure" hint="How a failed run should be treated.">
              <Select id="sch-failure" value={form.failure} onChange={(event) => set('failure', event.target.value)} disabled={saving}>
                {FAILURE_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <div className="sched-enabled-row">
            <Toggle checked={form.enabled} onChange={(next) => set('enabled', next)} disabled={saving} label="Enabled after saving" />
            <span className="muted small">Disabled schedules stay saved but are not armed by the scheduler.</span>
          </div>
        </div>
        <button type="submit" className="sr-only" tabIndex={-1} aria-hidden="true">
          Save schedule
        </button>
      </form>
    </Modal>
  );
}
