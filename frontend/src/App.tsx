import { lazy, useEffect } from 'react';
import { BrowserRouter, Link, Route, Routes, useLocation } from 'react-router-dom';
import { Compass, LayoutDashboard } from 'lucide-react';
import AppShell from './layout/AppShell';
import { SystemProvider, ThemeProvider, ToastProvider } from './state/AppState';
import { useDocumentTitle } from './lib/hooks';
import { LinkButton } from './components/ui';

/* Pages are code-split so the Mission Control shell boots quickly. Every page
   module has a default export. */
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Agents = lazy(() => import('./pages/Agents'));
const AgentDetail = lazy(() => import('./pages/AgentDetail'));
const Workflows = lazy(() => import('./pages/Workflows'));
const WorkflowEditor = lazy(() => import('./pages/WorkflowEditor'));
const Hives = lazy(() => import('./pages/Hives'));
const HiveEditor = lazy(() => import('./pages/HiveEditor'));
const Runs = lazy(() => import('./pages/Runs'));
const Evaluations = lazy(() => import('./pages/Evaluations'));
const RunDetail = lazy(() => import('./pages/RunDetail'));
const Conversations = lazy(() => import('./pages/Conversations'));
const Consultant = lazy(() => import('./pages/Consultant'));
const Schedules = lazy(() => import('./pages/Schedules'));
const Templates = lazy(() => import('./pages/Templates'));
const Library = lazy(() => import('./pages/Library'));
const Settings = lazy(() => import('./pages/Settings'));
const Tenants = lazy(() => import('./pages/Tenants'));

function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'auto' });
  }, [pathname]);
  return null;
}

function NotFound() {
  useDocumentTitle('Page not found');
  return (
    <div className="page not-found-page">
      <div className="not-found-card panel">
        <span className="not-found-code">404</span>
        <span className="not-found-icon">
          <Compass size={26} aria-hidden="true" />
        </span>
        <h1>This corner of the mission control doesn&apos;t exist</h1>
        <p>
          The page may have moved, or the link might be out of date. Head back to Mission Control to see what your
          virtual company is working on.
        </p>
        <div className="not-found-actions">
          <LinkButton to="/" variant="primary" icon={LayoutDashboard}>
            Go to Mission Control
          </LinkButton>
          <Link to="/runs" className="text-link">
            View recent runs
          </Link>
        </div>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ThemeProvider>
        <ToastProvider>
          <SystemProvider>
            <ScrollToTop />
            <Routes>
                <Route element={<AppShell />}>
                  <Route index element={<Dashboard />} />
                  <Route path="agents" element={<Agents />} />
                  <Route path="agents/new" element={<Agents />} />
                  <Route path="agents/:id" element={<AgentDetail />} />
                  <Route path="workflows" element={<Workflows />} />
                  <Route path="workflows/new" element={<WorkflowEditor />} />
                  <Route path="workflows/:id" element={<WorkflowEditor />} />
                  <Route path="hives" element={<Hives />} />
                  <Route path="hives/new" element={<HiveEditor />} />
                  <Route path="hives/:id" element={<HiveEditor />} />
                  <Route path="runs" element={<Runs />} />
                  <Route path="runs/:id" element={<RunDetail />} />
                  <Route path="evaluations" element={<Evaluations />} />
                  <Route path="conversations" element={<Conversations />} />
                  <Route path="consultant" element={<Consultant />} />
                  <Route path="schedules" element={<Schedules />} />
                  <Route path="templates" element={<Templates />} />
                  <Route path="library" element={<Library />} />
                  <Route path="settings" element={<Settings />} />
                  <Route path="tenants" element={<Tenants />} />
                  <Route path="*" element={<NotFound />} />
                </Route>
            </Routes>
          </SystemProvider>
        </ToastProvider>
      </ThemeProvider>
    </BrowserRouter>
  );
}
