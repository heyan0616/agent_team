import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Building2, Check, ChevronDown, Settings2 } from 'lucide-react';
import { errorMessage, tenancy } from '../api/client';
import { getActiveScope, setActiveScope } from '../api/scope';
import type { App, Workspace } from '../api/types';

/** Header control that selects the Tenant/App executed by every API call. */
export default function ScopeSwitcher() {
  const [open, setOpen] = useState(false);
  const [tenants, setTenants] = useState<Workspace[]>([]);
  const [apps, setApps] = useState<App[]>([]);
  const [error, setError] = useState('');
  const ref = useRef<HTMLDivElement>(null);
  const active = getActiveScope();

  useEffect(() => {
    let alive = true;
    Promise.all([tenancy.tenants(), tenancy.apps()])
      .then(([nextTenants, nextApps]) => {
        if (!alive) return;
        setTenants(nextTenants);
        setApps(nextApps);
        setError('');
      })
      .catch((err) => {
        if (alive) setError(errorMessage(err));
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    function onPointerDown(event: MouseEvent) {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(false);
    }
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, []);

  const activeApp = active ? apps.find((app) => app.id === active.app_id) : undefined;
  const activeTenant = active ? tenants.find((tenant) => tenant.id === active.tenant_id) : undefined;

  function choose(app: App | null) {
    if (app && (!app.enabled || app.id === active?.app_id)) return;
    if (!app && active === null) return;
    setActiveScope(app ? { tenant_id: app.tenant_id, app_id: app.id } : null);
    setOpen(false);
    window.location.assign('/');
  }

  return (
    <div className="scope-switcher" ref={ref}>
      <button
        type="button"
        className="scope-trigger"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        title="Select the Tenant and App this page reads and writes"
      >
        <span className="scope-trigger-icon" aria-hidden="true">
          <Building2 size={16} />
        </span>
        <span className="scope-trigger-text">
          <span className="scope-trigger-kicker">{activeApp ? activeTenant?.name || 'Tenant' : 'Shared catalog'}</span>
          <span className="scope-trigger-name">{activeApp ? activeApp.name : 'General scope'}</span>
        </span>
        <ChevronDown size={15} aria-hidden="true" className="scope-chevron" />
      </button>

      {open ? (
        <div className="scope-popover" role="menu" aria-label="Tenant and App scope">
          <div className="scope-popover-kicker">Working context</div>
          <button
            type="button"
            role="menuitemradio"
            aria-checked={active === null}
            className={`scope-option${active === null ? ' is-active' : ''}`}
            onClick={() => choose(null)}
          >
            <span>
              <span className="scope-option-name">General catalog</span>
              <span className="scope-option-meta">Shared templates only</span>
            </span>
            {active === null ? <Check size={15} aria-hidden="true" /> : null}
          </button>
          {error ? <div className="scope-error">{error}</div> : null}
          {tenants.map((tenant) => {
            const tenantApps = apps.filter((app) => app.tenant_id === tenant.id);
            return (
              <div className="scope-tenant" key={tenant.id}>
                <div className="scope-tenant-name">{tenant.name}</div>
                {tenantApps.length ? (
                  tenantApps.map((app) => {
                    const selected = active?.app_id === app.id && active?.tenant_id === app.tenant_id;
                    return (
                      <button
                        key={app.id}
                        type="button"
                        role="menuitemradio"
                        aria-checked={selected}
                        className={`scope-option${selected ? ' is-active' : ''}`}
                        disabled={!app.enabled}
                        onClick={() => choose(app)}
                      >
                        <span>
                          <span className="scope-option-name">{app.name}</span>
                          <span className="scope-option-meta">
                            {app.enabled ? app.slug : 'Disabled — re-enable in Tenants & Apps'}
                          </span>
                        </span>
                        {selected ? <Check size={15} aria-hidden="true" /> : null}
                      </button>
                    );
                  })
                ) : (
                  <div className="scope-empty">No Apps yet</div>
                )}
              </div>
            );
          })}
          {!tenants.length && !error ? <div className="scope-empty">Loading tenants…</div> : null}
          <Link to="/tenants" className="scope-manage" role="menuitem" onClick={() => setOpen(false)}>
            <Settings2 size={14} aria-hidden="true" />
            Manage tenants &amp; Apps
          </Link>
        </div>
      ) : null}
    </div>
  );
}
