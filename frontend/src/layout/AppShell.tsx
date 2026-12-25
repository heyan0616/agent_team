import { Suspense, useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  ChevronRight,
  Cpu,
  Database,
  HardDrive,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  Rocket,
  Search,
  Sun,
  Terminal,
} from 'lucide-react';
import { Button, Kbd } from '../components/ui';
import { cx } from '../lib/format';
import { useLocalStorageState } from '../lib/hooks';
import { useSystem, useTheme } from '../state/AppState';
import CommandPalette from '../components/CommandPalette';
import ScopeSwitcher from '../components/ScopeSwitcher';
import RunLauncher from '../components/RunLauncher';
import { NAV_GROUPS, findNavItem, isNavActive } from './nav';

function storageReadout(backend?: string): { value: string; meta: string; note: string } {
  switch ((backend || '').toLowerCase()) {
    case 'filesystem':
    case 'local':
    case 'localfile':
      return { value: 'Local Files', meta: 'FILESYSTEM', note: 'Definitions live on the local filesystem.' };
    case 'postgres':
    case 'postgresql':
    case 'db':
      return { value: 'PostgreSQL', meta: 'DATABASE', note: 'Definitions live in the PostgreSQL database.' };
    case 'memory':
      return { value: 'Memory', meta: 'EPHEMERAL', note: 'Definitions live in process memory.' };
    case '':
    case undefined:
      return { value: 'Discovering', meta: 'WAITING', note: 'Storage backend not reported yet.' };
    default:
      return { value: backend || 'Unknown', meta: 'STORAGE', note: 'Storage backend.' };
  }
}

export default function AppShell() {
  const location = useLocation();
  const { theme, toggle } = useTheme();
  const system = useSystem();
  const [collapsed, setCollapsed] = useLocalStorageState<boolean>('nexus.sidebar.collapsed', false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [launcherOpen, setLauncherOpen] = useState(false);

  const current = findNavItem(location.pathname);
  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || '');
  const online = system.connected;
  const app = system.status?.app;
  const engine = system.status?.agent_engine;
  const storage = storageReadout(system.status?.storage?.definitions_backend || system.status?.storage?.type);
  const StorageIcon = storage.meta === 'DATABASE' ? Database : HardDrive;
  const EngineIcon = engine?.kind === 'cli' ? Terminal : Cpu;
  const engineValue = engine?.short_label || engine?.label || 'Discovering';
  const engineMeta = !engine
    ? 'WAITING'
    : engine.available === false
      ? 'NOT FOUND'
      : engine.kind === 'cli'
        ? `CLI${engine.version ? ` ${engine.version}` : ''}`
        : 'IN-PROCESS';
  const runtimeState = online ? 'LIVE' : system.loading ? 'SYNC' : 'OFFLINE';
  const runtimeTitle = `Runtime status — storage: ${storage.value}; agent engine: ${engineValue}. Click to refresh.`;

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((prev) => !prev);
      }
      if (event.key === 'Escape') setMobileOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div className={cx('app-shell', collapsed && 'is-collapsed')}>
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>

      {mobileOpen ? <div className="sidebar-scrim" onClick={() => setMobileOpen(false)} aria-hidden="true" /> : null}

      <aside className={cx('sidebar', collapsed && 'is-collapsed', mobileOpen && 'is-open')} aria-label="Primary navigation">
        <div className="sidebar-brand-row">
          <Link to="/" className="brand" aria-label="Crewvane — Mission Control">
            <span className="brand-text">
              <span className="brand-name">Crewvane</span>
              <span className="brand-tag">Virtual Team OS</span>
            </span>
          </Link>
          <button
            type="button"
            className="sidebar-collapse"
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}
          </button>
        </div>

        <nav className="sidebar-nav">
          {NAV_GROUPS.map((group) => (
            <div className="nav-group" key={group.label}>
              <div className="nav-group-label">{group.label}</div>
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = isNavActive(item, location.pathname);
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    className={cx('nav-item', active && 'is-active')}
                    title={collapsed ? `${item.label} — ${item.description}` : item.description}
                  >
                    <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
                    <span className="nav-label">{item.label}</span>
                    {active ? <span className="nav-active-bar" aria-hidden="true" /> : null}
                  </NavLink>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="sidebar-foot">
          <button type="button" className="runtime-panel" onClick={system.refresh} title={runtimeTitle} aria-label={runtimeTitle}>
            <span className="runtime-panel-head">
              <span className="runtime-panel-title">
                <span className={cx('runtime-orb', online ? 'is-live' : system.loading ? 'is-syncing' : 'is-offline')} aria-hidden="true" />
                <span className="runtime-panel-eyebrow">Runtime</span>
              </span>
              <span className="runtime-panel-head-right">
                <span className="runtime-panel-version">
                  {app?.name || 'Crewvane'}{app?.version ? ` v${app.version}` : ''}
                </span>
                <span className={cx('runtime-panel-state', online && 'is-live')}>{runtimeState}</span>
                <RefreshCw size={11} className="runtime-panel-refresh" aria-hidden="true" />
              </span>
            </span>
            <span className="runtime-panel-grid">
              <span className="runtime-panel-cell">
                <span className="runtime-panel-icon">
                  <StorageIcon size={13} strokeWidth={1.8} aria-hidden="true" />
                </span>
                <span className="runtime-panel-copy">
                  <span className="runtime-panel-value">{storage.value}</span>
                  <span className="runtime-panel-meta">{storage.meta}</span>
                </span>
              </span>
              <span className={cx('runtime-panel-cell', engine?.available === false && 'is-warning')}>
                <span className="runtime-panel-icon">
                  <EngineIcon size={13} strokeWidth={1.8} aria-hidden="true" />
                </span>
                <span className="runtime-panel-copy">
                  <span className="runtime-panel-value">{engineValue}</span>
                  <span className="runtime-panel-meta">{engineMeta}</span>
                </span>
              </span>
            </span>
          </button>
          {online && system.status?.runtime?.demo ? (
            <div className="sidebar-demo-note" title="No live model provider is configured. Runs use the Studio Demo Engine.">
              <span className="demo-spark" aria-hidden="true" />
              <span>Studio Demo Engine</span>
            </div>
          ) : null}
        </div>
      </aside>

      <div className="app-column">
        <header className="topbar">
          <div className="topbar-left">
            <button type="button" className="icon-btn menu-btn" onClick={() => setMobileOpen(true)} aria-label="Open navigation">
              <Menu size={20} />
            </button>
            <div className="crumbs" aria-label="Breadcrumb">
              <span className="crumbs-root">Crewvane</span>
              <ChevronRight size={13} aria-hidden="true" />
              <span className="crumbs-current">{current?.label ?? 'Mission Control'}</span>
            </div>
          </div>

          <button type="button" className="search-trigger" onClick={() => setPaletteOpen(true)} aria-label="Open global search">
            <Search size={15} aria-hidden="true" />
            <span className="search-label">Search agents, runs, pages…</span>
            <Kbd>{isMac ? '⌘K' : 'Ctrl K'}</Kbd>
          </button>

          <div className="topbar-actions">
            <ScopeSwitcher />
            <Button variant="primary" size="sm" icon={Rocket} className="new-run-btn" onClick={() => setLauncherOpen(true)}>
              New run
            </Button>
            <button
              type="button"
              className="icon-btn"
              onClick={toggle}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            >
              {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
            </button>
          </div>
        </header>

        <main className="app-main" id="main-content">
          <Suspense
            fallback={
              <div className="route-fallback" role="status" aria-live="polite">
                <span className="spinner" aria-hidden="true" />
                <span>Loading workspace…</span>
              </div>
            }
          >
            <Outlet />
          </Suspense>
        </main>
      </div>

      <RunLauncher open={launcherOpen} onClose={() => setLauncherOpen(false)} />
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
    </div>
  );
}
