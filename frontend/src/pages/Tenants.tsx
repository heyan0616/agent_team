import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Building2,
  Check,
  ExternalLink,
  Layers3,
  Pencil,
  Plus,
  Power,
  Trash2,
} from 'lucide-react';
import { errorMessage, tenancy } from '../api/client';
import { getActiveScope, setActiveScope } from '../api/scope';
import type { App, AppCreate, AppUpdate, Workspace, WorkspaceCreate } from '../api/types';
import {
  Badge,
  Button,
  Callout,
  EmptyState,
  Field,
  Input,
  Modal,
  PageHeader,
  PageLoader,
  Textarea,
} from '../components/ui';
import { useDocumentTitle } from '../lib/hooks';
import { cx } from '../lib/format';

type TenantDialogProps = {
  editing: Workspace | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
};

function TenantDialog({ editing, onClose, onSaved }: TenantDialogProps) {
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setName(editing?.name ?? '');
    setSlug(editing?.slug ?? '');
    setDescription(editing?.description ?? '');
    setError('');
  }, [editing]);

  async function save() {
    if (!name.trim()) {
      setError('Give this tenant a name.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      const body: WorkspaceCreate = { name: name.trim(), description: description.trim() };
      if (slug.trim()) body.slug = slug.trim();
      if (editing) await tenancy.updateTenant(editing.id, body);
      else await tenancy.createTenant(body);
      await onSaved();
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      size="md"
      eyebrow={editing ? 'Tenant settings' : 'New tenant'}
      title={editing ? `Rename ${editing.name}` : 'Create a tenant'}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" icon={editing ? Pencil : Plus} loading={saving} onClick={() => void save()}>
            {editing ? 'Save tenant' : 'Create tenant'}
          </Button>
        </>
      }
    >
      <div className="tenant-dialog">
        <Callout tone="info" title="What is a tenant?">
          A tenant is an isolated customer account. Its owner gets an admin membership and one starter App named <strong>Default App</strong>.
        </Callout>
        <Field label="Tenant name" htmlFor="tenant-name" required error={error}>
          <Input id="tenant-name" value={name} onChange={(event) => setName(event.target.value)} placeholder="Acme Studio" autoFocus />
        </Field>
        <Field label="Slug" htmlFor="tenant-slug" hint="Used for URLs and local folders. Leave empty to derive it from the name.">
          <Input id="tenant-slug" value={slug} onChange={(event) => setSlug(event.target.value)} placeholder="acme-studio" />
        </Field>
        <Field label="Description" htmlFor="tenant-description">
          <Textarea id="tenant-description" rows={3} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Who this tenant serves." />
        </Field>
      </div>
    </Modal>
  );
}

type AppDialogProps = {
  tenantId: string;
  editing: App | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
};

function AppDialog({ tenantId, editing, onClose, onSaved }: AppDialogProps) {
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [description, setDescription] = useState('');
  const [icon, setIcon] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setName(editing?.name ?? '');
    setSlug(editing?.slug ?? '');
    setDescription(editing?.description ?? '');
    setIcon(editing?.icon ?? '');
    setError('');
  }, [editing]);

  async function save() {
    if (!name.trim()) {
      setError('Give this App a name.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      if (editing) {
        const body: AppUpdate = {
          name: name.trim(),
          slug: slug.trim(),
          description: description.trim(),
          icon: icon.trim(),
        };
        await tenancy.updateApp(editing.id, body);
      } else {
        const body: AppCreate = {
          tenant_id: tenantId,
          name: name.trim(),
          description: description.trim(),
          icon: icon.trim(),
        };
        if (slug.trim()) body.slug = slug.trim();
        await tenancy.createApp(body);
      }
      await onSaved();
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      size="md"
      eyebrow={editing ? 'App settings' : 'New App'}
      title={editing ? `Edit ${editing.name}` : 'Create an App'}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" icon={editing ? Pencil : Plus} loading={saving} onClick={() => void save()}>
            {editing ? 'Save App' : 'Create App'}
          </Button>
        </>
      }
    >
      <div className="tenant-dialog">
        <Callout tone="info" title="What is an App?">
          An App is one product inside a tenant. It has its own private agents, workflows, hives, skills, tools, runs, files and preferences, while still reading the shared General catalog.
        </Callout>
        <div className="tenant-dialog-grid">
          <Field label="App name" htmlFor="app-name" required error={error}>
            <Input id="app-name" value={name} onChange={(event) => setName(event.target.value)} placeholder="Sales workspace" autoFocus />
          </Field>
          <Field label="Icon" htmlFor="app-icon" hint="One letter or emoji.">
            <Input id="app-icon" value={icon} maxLength={40} onChange={(event) => setIcon(event.target.value)} placeholder="S" />
          </Field>
        </div>
        <Field label="Slug" htmlFor="app-slug" hint="Used in scope headers and local folders. Leave empty to derive it from the name.">
          <Input id="app-slug" value={slug} onChange={(event) => setSlug(event.target.value)} placeholder="sales-workspace" />
        </Field>
        <Field label="Description" htmlFor="app-description">
          <Textarea id="app-description" rows={3} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="What this App is for." />
        </Field>
      </div>
    </Modal>
  );
}

export default function Tenants() {
  useDocumentTitle('Tenants & Apps');
  const [tenants, setTenants] = useState<Workspace[]>([]);
  const [apps, setApps] = useState<App[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState('');
  const [tenantDialog, setTenantDialog] = useState<{ editing: Workspace | null; key: number } | null>(null);
  const [appDialog, setAppDialog] = useState<{ tenantId: string; editing: App | null; key: number } | null>(null);
  const active = getActiveScope();

  const load = useCallback(async () => {
    setError('');
    try {
      const [nextTenants, nextApps] = await Promise.all([tenancy.tenants(), tenancy.apps()]);
      setTenants(nextTenants);
      setApps(nextApps);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const activeLabel = useMemo(() => {
    if (!active) return 'General catalog';
    const app = apps.find((item) => item.id === active.app_id);
    const tenant = tenants.find((item) => item.id === active.tenant_id);
    return app ? `${tenant?.name ?? 'Tenant'} / ${app.name}` : 'Selected App';
  }, [active, apps, tenants]);

  function enterApp(app: App) {
    if (!app.enabled) return;
    setActiveScope({ tenant_id: app.tenant_id, app_id: app.id });
    window.location.assign('/');
  }

  async function toggleApp(app: App) {
    setBusyId(app.id);
    setError('');
    try {
      await tenancy.updateApp(app.id, { enabled: !app.enabled });
      if (app.enabled && active?.app_id === app.id) {
        setActiveScope(null);
        window.location.reload();
        return;
      }
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId('');
    }
  }

  async function deleteApp(app: App) {
    const ok = window.confirm(`Delete the App “${app.name}”? This removes its App registration. Existing tenant/App data remains in storage until cleaned up separately.`);
    if (!ok) return;
    setBusyId(app.id);
    setError('');
    try {
      const wasActive = active?.app_id === app.id;
      await tenancy.deleteApp(app.id);
      if (wasActive) {
        setActiveScope(null);
        window.location.reload();
        return;
      }
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId('');
    }
  }

  async function deleteTenant(tenant: Workspace) {
    if (tenant.id === 'ws_default') return;
    const ok = window.confirm(
      `Delete the tenant “${tenant.name}”? This removes the tenant registration and its memberships. Delete its Apps first.`,
    );
    if (!ok) return;
    setBusyId(tenant.id);
    setError('');
    try {
      await tenancy.deleteTenant(tenant.id);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId('');
    }
  }

  return (
    <div className="page tenants-page">
      <PageHeader
        eyebrow="CONFIGURE"
        title="Tenants & Apps"
        description="Tenants own Apps. General is the shared catalog; each App has its own private config and run history."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setTenantDialog({ editing: null, key: Date.now() })}>
            New tenant
          </Button>
        }
      />

      <Callout tone="info" icon={Layers3} title="Three scopes, one control plane">
        <strong>General</strong> templates are shared by every tenant and App. <strong>Tenant</strong> settings are reserved for tenant-level defaults. A selected <strong>App</strong> sees General + that App's private agents, workflows, hives, skills, tools, runs, conversations, artifacts and preferences. Use the workspace switcher in the top bar to change context.
        <div className="tenants-current">Current context: <strong>{activeLabel}</strong></div>
      </Callout>

      <div className="tenants-summary" aria-label="Scope summary">
        <div><span className="tenants-summary-value">{tenants.length}</span><span className="tenants-summary-label">Tenants</span></div>
        <div><span className="tenants-summary-value">{apps.length}</span><span className="tenants-summary-label">Apps</span></div>
        <div><span className="tenants-summary-value">{apps.filter((app) => app.enabled).length}</span><span className="tenants-summary-label">Enabled Apps</span></div>
        <div className="tenants-summary-note">Tenant membership and login live in <a href="/settings">Settings</a>.</div>
      </div>

      {error ? <Callout tone="danger" title="Could not load or update tenants">{error}</Callout> : null}

      {loading ? (
        <PageLoader label="Loading tenants and Apps…" />
      ) : tenants.length === 0 ? (
        <EmptyState
          icon={Building2}
          title="No tenants yet"
          message="Create a tenant to start issuing Apps with isolated configuration."
          action={<Button variant="primary" icon={Plus} onClick={() => setTenantDialog({ editing: null, key: Date.now() })}>Create a tenant</Button>}
        />
      ) : (
        <div className="tenant-list">
          {tenants.map((tenant) => {
            const tenantApps = apps.filter((app) => app.tenant_id === tenant.id);
            return (
              <section className="panel tenant-card" key={tenant.id} aria-labelledby={`tenant-${tenant.id}`}>
                <header className="tenant-card-head">
                  <span className="tenant-card-mark" aria-hidden="true"><Building2 size={18} /></span>
                  <div className="tenant-card-title">
                    <span className="eyebrow">Tenant</span>
                    <h2 id={`tenant-${tenant.id}`}>{tenant.name}</h2>
                    <p><code>{tenant.slug}</code>{tenant.description ? <span> · {tenant.description}</span> : null}</p>
                  </div>
                  <div className="tenant-card-actions">
                    <Button variant="ghost" size="sm" icon={Pencil} onClick={() => setTenantDialog({ editing: tenant, key: Date.now() })}>
                      Edit tenant
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      icon={Trash2}
                      title={tenantApps.length ? 'Delete Apps before deleting this tenant' : 'Delete tenant'}
                      aria-label={`Delete tenant ${tenant.name}`}
                      disabled={tenant.id === 'ws_default' || tenantApps.length > 0 || busyId === tenant.id}
                      loading={busyId === tenant.id}
                      onClick={() => void deleteTenant(tenant)}
                    />
                    <Button variant="secondary" size="sm" icon={Plus} onClick={() => setAppDialog({ tenantId: tenant.id, editing: null, key: Date.now() })}>
                      New App
                    </Button>
                  </div>
                </header>

                {tenantApps.length === 0 ? (
                  <div className="tenant-apps-empty">No Apps in this tenant yet.</div>
                ) : (
                  <div className="tenant-app-grid">
                    {tenantApps.map((app) => {
                      const current = active?.app_id === app.id;
                      return (
                        <article className={cx('tenant-app-card', !app.enabled && 'is-disabled', current && 'is-current')} key={app.id}>
                          <div className="tenant-app-head">
                            <span className="tenant-app-mark" aria-hidden="true">{app.icon || app.name.slice(0, 1).toUpperCase()}</span>
                            <div className="tenant-app-title">
                              <h3>{app.name}</h3>
                              <code>{app.slug}</code>
                            </div>
                            <div className="tenant-app-badges">
                              {current ? <Badge tone="info"><Check size={11} aria-hidden="true" /> Current</Badge> : null}
                              <Badge tone={app.enabled ? 'success' : 'warning'}>{app.enabled ? 'Enabled' : 'Disabled'}</Badge>
                            </div>
                          </div>
                          <p className="tenant-app-desc">{app.description || 'No description yet.'}</p>
                          <footer className="tenant-app-foot">
                            <Button variant="primary" size="sm" icon={ExternalLink} disabled={!app.enabled} onClick={() => enterApp(app)}>
                              Open App
                            </Button>
                            <div className="tenant-app-tools">
                              <Button variant="ghost" size="icon" icon={Pencil} title="Edit App" aria-label={`Edit ${app.name}`} onClick={() => setAppDialog({ tenantId: tenant.id, editing: app, key: Date.now() })} />
                              <Button variant="ghost" size="icon" icon={Power} title={app.enabled ? 'Disable App' : 'Enable App'} aria-label={`${app.enabled ? 'Disable' : 'Enable'} ${app.name}`} loading={busyId === app.id} onClick={() => void toggleApp(app)} />
                              <Button variant="ghost" size="icon" icon={Trash2} title="Delete App" aria-label={`Delete ${app.name}`} disabled={busyId === app.id} onClick={() => void deleteApp(app)} />
                            </div>
                          </footer>
                        </article>
                      );
                    })}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}

      {tenantDialog ? (
        <TenantDialog key={`tenant-${tenantDialog.key}`} editing={tenantDialog.editing} onClose={() => setTenantDialog(null)} onSaved={load} />
      ) : null}
      {appDialog ? (
        <AppDialog key={`app-${appDialog.key}`} tenantId={appDialog.tenantId} editing={appDialog.editing} onClose={() => setAppDialog(null)} onSaved={load} />
      ) : null}
    </div>
  );
}
