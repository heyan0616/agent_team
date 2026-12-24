import { useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  CheckCircle2,
  Database,
  HardDrive,
  Info,
  Moon,
  RefreshCw,
  Save,
  Server,
  Settings2,
  ShieldCheck,
  Sun,
  TimerReset,
  XCircle,
} from 'lucide-react';
import type { SystemConfigResponse, SystemProvider } from '../api/types';
import { definitions, errorMessage } from '../api/client';
import { useApi, useDocumentTitle } from '../lib/hooks';
import { cx, formatDate, formatNumber } from '../lib/format';
import {
  Badge,
  Button,
  Callout,
  ErrorBlock,
  Field,
  Input,
  JsonBlock,
  JsonView,
  PageHeader,
  PageLoader,
  SectionHead,
  Select,
  Toggle,
} from '../components/ui';
import { applyReduceMotion, useSystem, useTheme, useToast } from '../state/AppState';

interface SettingsForm {
  demo_pacing_ms: string;
  max_inline_payload_chars: string;
  theme: string;
  reduce_motion: boolean;
}

const DEFAULT_FORM: SettingsForm = {
  demo_pacing_ms: '150',
  max_inline_payload_chars: '8000',
  theme: 'dark',
  reduce_motion: false,
};

function readForm(data: SystemConfigResponse | null): SettingsForm {
  const runtime = (data?.config?.runtime ?? {}) as Record<string, unknown>;
  const ui = (data?.config?.ui ?? {}) as Record<string, unknown>;
  return {
    demo_pacing_ms: runtime.demo_pacing_ms !== undefined ? String(runtime.demo_pacing_ms) : '',
    max_inline_payload_chars:
      runtime.max_inline_payload_chars !== undefined ? String(runtime.max_inline_payload_chars) : '',
    theme: typeof ui.theme === 'string' ? ui.theme : 'dark',
    reduce_motion: Boolean(ui.reduce_motion),
  };
}

function providerTone(provider: SystemProvider): 'success' | 'warning' | 'neutral' | 'info' {
  if (provider.is_demo) return 'info';
  if (provider.available) return 'success';
  if (provider.configured) return 'warning';
  return 'neutral';
}

export default function Settings() {
  useDocumentTitle('Settings');
  const { status, error: statusError, refresh: refreshSystem } = useSystem();
  const theme = useTheme();
  const toast = useToast();
  const config = useApi<SystemConfigResponse>('/system/config');

  const [form, setForm] = useState<SettingsForm>(DEFAULT_FORM);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);

  useEffect(() => {
    if (config.data) setForm(readForm(config.data));
  }, [config.data]);

  const initialForm = useMemo(() => readForm(config.data), [config.data]);
  const dirty = useMemo(() => JSON.stringify(form) !== JSON.stringify(initialForm), [form, initialForm]);

  const editable = config.data?.editable;
  const canEdit = (group: 'runtime' | 'ui', key: string): boolean => {
    const allowed = editable?.[group];
    if (!allowed || allowed.length === 0) return true;
    return allowed.includes(key);
  };

  const update = <K extends keyof SettingsForm>(key: K, value: SettingsForm[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    setSaveError(null);

    const pacing = Number(form.demo_pacing_ms);
    const inline = Number(form.max_inline_payload_chars);
    if (!Number.isFinite(pacing) || pacing < 0) {
      setSaveError('Demo pacing must be a non-negative number of milliseconds.');
      return;
    }
    if (!Number.isFinite(inline) || inline < 0) {
      setSaveError('Inline payload limit must be a non-negative number of characters.');
      return;
    }

    const runtime: Record<string, unknown> = {};
    const ui: Record<string, unknown> = {};
    if (canEdit('runtime', 'demo_pacing_ms')) runtime.demo_pacing_ms = pacing;
    if (canEdit('runtime', 'max_inline_payload_chars')) runtime.max_inline_payload_chars = inline;
    if (canEdit('ui', 'theme')) ui.theme = form.theme;
    if (canEdit('ui', 'reduce_motion')) ui.reduce_motion = form.reduce_motion;

    const payload: Record<string, unknown> = {};
    if (Object.keys(runtime).length > 0) payload.runtime = runtime;
    if (Object.keys(ui).length > 0) payload.ui = ui;
    if (Object.keys(payload).length === 0) return;

    setSaving(true);
    try {
      const saved = await definitions.updateSystemConfig(payload);
      config.setData(saved);
      toast.success('Settings saved.');
      setSavedAt(Date.now());
      if ((ui.theme === 'dark' || ui.theme === 'light') && ui.theme !== theme.theme) theme.setTheme(ui.theme);
      if (typeof ui.reduce_motion === 'boolean') applyReduceMotion(ui.reduce_motion);
      refreshSystem();
    } catch (err) {
      setSaveError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const providers = status?.providers ?? [];
  const demoProvider = providers.find((provider) => provider.is_demo);
  const hasDemo = Boolean(demoProvider) || Boolean(status?.runtime?.demo);

  return (
    <div className="page settings-page">
      <PageHeader
        eyebrow="System"
        title="Settings"
        description="Tune the demo engine, inspect the live runtime and see where each setting comes from."
        actions={
          <Button variant="secondary" icon={RefreshCw} onClick={() => { config.reload(); refreshSystem(); }}>
            Refresh
          </Button>
        }
      />

      {config.error && !config.data ? (
        <ErrorBlock title="Could not load configuration" message={config.error} onRetry={config.reload} />
      ) : config.loading && !config.data ? (
        <PageLoader label="Reading effective configuration…" />
      ) : (
        <div className="settings-layout">
          <div className="settings-main">
            <form className="panel settings-form" onSubmit={(event) => void handleSave(event)}>
              <SectionHead
                icon={Settings2}
                title="Editable settings"
                hint="A small, safe subset of runtime and interface settings you can change without touching config files."
              />
              {hasDemo ? (
                <Callout tone="info" title="Studio Demo Engine is active">
                  Runs may be simulated by the local demo engine. Pacing controls how fast demo events appear.
                </Callout>
              ) : null}
              {saveError ? (
                <Callout tone="danger" title="Could not save settings">
                  {saveError}
                </Callout>
              ) : null}
              {savedAt && !dirty ? (
                <Callout tone="success" title="Saved">
                  Applied at {formatDate(new Date(savedAt).toISOString())}.
                </Callout>
              ) : null}

              <div className="form-section">
                <h3 className="form-section-title">Runtime</h3>
                <p className="form-section-desc">These values apply to new and running demo work on this backend.</p>
                <div className="form-grid cols-2">
                  <Field
                    label="Demo pacing (ms)"
                    htmlFor="setting-demo-pacing"
                    hint="Delay between simulated events. Set to 0 for instant demo runs."
                    error={!canEdit('runtime', 'demo_pacing_ms') ? 'This field is locked by server configuration.' : undefined}
                  >
                    <Input
                      id="setting-demo-pacing"
                      type="number"
                      min={0}
                      step={10}
                      value={form.demo_pacing_ms}
                      disabled={!canEdit('runtime', 'demo_pacing_ms')}
                      onChange={(event) => update('demo_pacing_ms', event.target.value)}
                    />
                  </Field>
                  <Field
                    label="Max inline payload (characters)"
                    htmlFor="setting-inline-payload"
                    hint="Large tool or text payloads beyond this limit are stored as artifacts instead."
                    error={!canEdit('runtime', 'max_inline_payload_chars') ? 'This field is locked by server configuration.' : undefined}
                  >
                    <Input
                      id="setting-inline-payload"
                      type="number"
                      min={0}
                      step={100}
                      value={form.max_inline_payload_chars}
                      disabled={!canEdit('runtime', 'max_inline_payload_chars')}
                      onChange={(event) => update('max_inline_payload_chars', event.target.value)}
                    />
                  </Field>
                </div>
              </div>

              <div className="form-section">
                <h3 className="form-section-title">Interface</h3>
                <p className="form-section-desc">Defaults stored on the backend. Your local browser theme is remembered separately.</p>
                <div className="form-grid cols-2">
                  <Field label="Default UI theme" htmlFor="setting-ui-theme" hint="Your browser’s theme toggle always takes precedence here.">
                    <Select
                      id="setting-ui-theme"
                      value={form.theme}
                      disabled={!canEdit('ui', 'theme')}
                      onChange={(event) => update('theme', event.target.value)}
                    >
                      <option value="dark">Dark — mission control</option>
                      <option value="light">Light — daylight ops</option>
                    </Select>
                  </Field>
                  <Field label="Reduce motion" hint="Turn off decorative animation across the interface.">
                    <div className="toggle-row">
                      <Toggle
                        checked={form.reduce_motion}
                        onChange={(next) => update('reduce_motion', next)}
                        disabled={!canEdit('ui', 'reduce_motion')}
                        label={form.reduce_motion ? 'Motion reduced' : 'Motion enabled'}
                        id="setting-reduce-motion"
                      />
                    </div>
                  </Field>
                </div>
              </div>

              <div className="form-actions">
                {dirty ? <span className="dirty-note">You have unsaved changes.</span> : null}
                <Button
                  variant="secondary"
                  type="button"
                  disabled={!dirty || saving}
                  onClick={() => {
                    setForm(readForm(config.data));
                    setSaveError(null);
                  }}
                >
                  Discard
                </Button>
                <Button variant="primary" type="submit" icon={Save} loading={saving} disabled={!dirty}>
                  Save changes
                </Button>
              </div>
            </form>

            <section className="panel">
              <SectionHead
                icon={Server}
                title="Providers"
                hint="Where model calls are routed. The Studio Demo Engine is a local simulation — it is not a real provider."
                actions={
                  <Button variant="ghost" size="sm" icon={RefreshCw} onClick={refreshSystem}>
                    Re-check
                  </Button>
                }
              />
              {providers.length === 0 ? (
                <p className="muted-note">No providers reported by the backend.</p>
              ) : (
                <ul className="provider-list">
                  {providers.map((provider) => (
                    <li key={provider.id} className={cx('provider-row', provider.is_demo && 'is-demo')}>
                      <span className={cx('provider-icon', provider.available ? 'is-up' : 'is-down')}>
                        {provider.available ? <CheckCircle2 size={16} /> : <XCircle size={16} />}
                      </span>
                      <div className="provider-main">
                        <div className="provider-name">
                          {provider.label || provider.id}
                          {provider.is_demo ? <Badge tone="info">Studio Demo Engine · simulation</Badge> : null}
                          {!provider.is_demo && provider.configured ? <Badge tone="neutral">Configured</Badge> : null}
                        </div>
                        <div className="provider-sub">
                          <span>{provider.type || 'provider'}</span>
                          {provider.model ? <span className="mono">{provider.model}</span> : null}
                          {provider.reason ? <span>{provider.reason}</span> : null}
                        </div>
                      </div>
                      <Badge tone={providerTone(provider)}>
                        {provider.is_demo ? 'Demo' : provider.available ? 'Available' : provider.configured ? 'Unavailable' : 'Not configured'}
                      </Badge>
                    </li>
                  ))}
                </ul>
              )}
              {providers.some((provider) => provider.is_demo) ? (
                <p className="muted-note muted-note-sm">
                  “Studio Demo Engine” produces deterministic simulated output for local exploration. Connect a real provider in the backend config files for live model calls.
                </p>
              ) : null}
              {statusError ? <Callout tone="warning" title="System status unavailable">{statusError}</Callout> : null}
            </section>

            <section className="panel">
              <SectionHead
                icon={ShieldCheck}
                title="Effective configuration"
                hint="Read-only view of exactly what the backend reports as effective. Keep credentials in config files — never in the browser."
              />
              {config.data?.config ? (
                <>
                  <div className="config-groups">
                    {Object.entries(config.data.config).map(([group, value]) => (
                      <JsonBlock key={group} label={group} value={value} defaultOpen={group === 'runtime' || group === 'ui'} />
                    ))}
                  </div>
                  <Callout tone="info" icon={Info} title="Read-only reference">
                    The fields above are the server’s effective configuration. Only the safe fields in “Editable settings” can be changed from this interface; everything else lives in the backend’s config files.
                  </Callout>
                  {config.data.config_dir || config.data.workspace_dir ? (
                    <dl className="kv-list">
                      {config.data.config_dir ? (
                        <div>
                          <dt>Config directory</dt>
                          <dd className="mono">{config.data.config_dir}</dd>
                        </div>
                      ) : null}
                      {config.data.workspace_dir ? (
                        <div>
                          <dt>Workspace directory</dt>
                          <dd className="mono">{config.data.workspace_dir}</dd>
                        </div>
                      ) : null}
                    </dl>
                  ) : null}
                  {config.data.sources ? (
                    <JsonBlock label="Where these values come from" value={config.data.sources} />
                  ) : null}
                </>
              ) : (
                <p className="muted-note">No configuration reported.</p>
              )}
            </section>
          </div>

          <aside className="settings-side">
            <section className="panel">
              <SectionHead icon={TimerReset} title="Runtime" />
              <dl className="kv-list">
                <div>
                  <dt>Status</dt>
                  <dd>{status?.status ? <Badge tone={status.status === 'ok' || status.status === 'healthy' ? 'success' : 'neutral'}>{status.status}</Badge> : '—'}</dd>
                </div>
                <div>
                  <dt>Active runs</dt>
                  <dd>{formatNumber(status?.runtime?.active_runs, '0')} / {formatNumber(status?.runtime?.max_concurrent_runs, '—')}</dd>
                </div>
                <div>
                  <dt>Demo engine</dt>
                  <dd>{status?.runtime?.demo ? <Badge tone="info">Studio Demo Engine</Badge> : 'Not simulating'}</dd>
                </div>
                <div>
                  <dt>Demo pacing</dt>
                  <dd>{status?.runtime?.demo_pacing_ms !== undefined ? `${status.runtime.demo_pacing_ms} ms` : '—'}</dd>
                </div>
                <div>
                  <dt>App version</dt>
                  <dd>{status?.app?.version || '—'}</dd>
                </div>
              </dl>
            </section>

            <section className="panel">
              <SectionHead icon={HardDrive} title="Storage" />
              <dl className="kv-list">
                <div>
                  <dt>Backend</dt>
                  <dd>{status?.storage?.type || '—'}</dd>
                </div>
                <div>
                  <dt>Writeable</dt>
                  <dd>{status?.storage?.writeable === undefined ? '—' : status.storage.writeable ? <Badge tone="success">Yes</Badge> : <Badge tone="danger">No</Badge>}</dd>
                </div>
                <div>
                  <dt>Artifacts</dt>
                  <dd>{formatNumber(status?.storage?.artifact_count, '0')}</dd>
                </div>
                {status?.storage?.workspace ? (
                  <div>
                    <dt>Workspace</dt>
                    <dd className="mono wrap">{status.storage.workspace}</dd>
                  </div>
                ) : null}
              </dl>
            </section>

            <section className="panel">
              <SectionHead icon={Database} title="Scheduler" />
              <dl className="kv-list">
                <div>
                  <dt>State</dt>
                  <dd>{status?.scheduler?.running ? <Badge tone="success">Running</Badge> : <Badge tone="neutral">Not running</Badge>}</dd>
                </div>
                <div>
                  <dt>Scheduled jobs</dt>
                  <dd>{formatNumber(status?.scheduler?.job_count, '0')}</dd>
                </div>
              </dl>
              <Callout tone="info" title="In-process scheduler">
                {status?.scheduler?.note ||
                  'Scheduled jobs live only while the backend process is running. Restarting the backend reloads schedules from storage and re-registers future jobs.'}
              </Callout>
            </section>

            <section className="panel theme-note">
              <SectionHead icon={theme.theme === 'dark' ? Moon : Sun} title="Your view" />
              <p className="muted-note">
                The interface currently uses the <strong>{theme.theme}</strong> theme, saved in this browser’s <span className="mono">localStorage</span>.
              </p>
              <Button variant="secondary" size="sm" icon={theme.theme === 'dark' ? Sun : Moon} onClick={theme.toggle}>
                Switch to {theme.theme === 'dark' ? 'light' : 'dark'} theme
              </Button>
            </section>
          </aside>
        </div>
      )}
    </div>
  );
}
