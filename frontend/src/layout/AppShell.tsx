import { Suspense, useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { ChevronRight, Menu, Moon, PanelLeftClose, PanelLeftOpen, Rocket, Search, Sun } from 'lucide-react';
import { Button, Kbd } from '../components/ui';
import { cx } from '../lib/format';
import { useLocalStorageState } from '../lib/hooks';
import { useSystem, useTheme } from '../state/AppState';
import CommandPalette from '../components/CommandPalette';
import RunLauncher from '../components/RunLauncher';
import { NAV_GROUPS, findNavItem, isNavActive } from './nav';

export function BrandMark({ size = 36 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <rect x="2.5" y="2.5" width="35" height="35" rx="8" fill="var(--primary)" />
      <rect x="3" y="3" width="34" height="34" rx="7.5" fill="none" stroke="var(--primary-ink)" strokeOpacity="0.22" strokeWidth="1" />
      <path d="M12 27.5V12.5l16 15v-15" fill="none" stroke="var(--primary-ink)" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="28" cy="12.5" r="2.3" fill="var(--primary-ink)" />
    </svg>
  );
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
          <Link to="/" className="brand" aria-label="Nexus — Mission Control">
            <BrandMark />
            <span className="brand-text">
              <span className="brand-name">Nexus</span>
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
          <button type="button" className="conn-card" onClick={system.refresh} title="Re-check the backend connection">
            <span className={cx('conn-dot', online ? 'is-online' : system.loading ? 'is-checking' : 'is-offline')} aria-hidden="true" />
            <span className="conn-text">
              <span className="conn-title">{online ? 'Backend connected' : system.loading ? 'Checking backend…' : 'Backend unreachable'}</span>
              <span className="conn-sub">
                {online
                  ? `${app?.name || 'Nexus'}${app?.version ? ` · v${app.version}` : ''}`
                  : 'Click to retry'}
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
              <span className="crumbs-root">Nexus</span>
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
