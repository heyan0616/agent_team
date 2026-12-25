import { useEffect, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate } from 'react-router-dom';
import { CornerDownLeft, Loader2, Search } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import {
  Bot,
  LayoutTemplate,
  MessagesSquare,
  PlayCircle,
  UsersRound,
  Workflow,
} from 'lucide-react';
import type { Agent, Conversation, Hive, RunSummary, TemplatePack, Workflow as WorkflowType } from '../api/types';
import { collections, errorMessage } from '../api/client';
import { NAV_ITEMS } from '../layout/nav';
import { useBodyScrollLock } from '../lib/hooks';
import { formatDateTime, shortId, statusLabel, truncate } from '../lib/format';
import { Kbd } from './ui';

interface SearchItem {
  id: string;
  group: string;
  title: string;
  subtitle: string;
  to: string;
  icon: LucideIcon;
}

interface PaletteData {
  agents: Agent[];
  workflows: WorkflowType[];
  hives: Hive[];
  runs: RunSummary[];
  templates: TemplatePack[];
  conversations: Conversation[];
}

const EMPTY: PaletteData = { agents: [], workflows: [], hives: [], runs: [], templates: [], conversations: [] };

export default function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const [data, setData] = useState<PaletteData>(EMPTY);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useBodyScrollLock(open);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setIndex(0);
    setLoading(true);
    setError(null);
    let cancelled = false;
    void (async () => {
      try {
        const [agents, workflows, hives, runs, templates, conversations] = await Promise.all([
          collections.agents({ limit: 100 }),
          collections.workflows({ limit: 100 }),
          collections.hives({ limit: 100 }),
          collections.runs({ limit: 20 }),
          collections.templates({ limit: 50 }),
          collections.conversations({ limit: 50 }),
        ]);
        if (cancelled) return;
        setData({
          agents: agents.items ?? [],
          workflows: workflows.items ?? [],
          hives: hives.items ?? [],
          runs: runs.items ?? [],
          templates: templates.items ?? [],
          conversations: conversations.items ?? [],
        });
        setLoaded(true);
      } catch (err) {
        if (!cancelled) setError(errorMessage(err));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    const timer = window.setTimeout(() => inputRef.current?.focus(), 30);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const all = useMemo<SearchItem[]>(() => {
    const pages: SearchItem[] = NAV_ITEMS.map((item) => ({
      id: `page-${item.to}`,
      group: 'Pages',
      title: item.label,
      subtitle: item.description,
      to: item.to,
      icon: item.icon,
    }));
    return [
      ...pages,
      ...data.agents.map((agent) => ({
        id: `agent-${agent.id}`,
        group: 'Agents',
        title: agent.name || 'Untitled agent',
        subtitle: [agent.role, agent.category].filter(Boolean).join(' · ') || 'AI teammate',
        to: `/agents/${agent.id}`,
        icon: Bot as LucideIcon,
      })),
      ...data.workflows.map((workflow) => ({
        id: `workflow-${workflow.id}`,
        group: 'Workflows',
        title: workflow.name || 'Untitled workflow',
        subtitle: truncate(workflow.description || 'Deterministic pipeline', 90),
        to: `/workflows/${workflow.id}`,
        icon: Workflow as LucideIcon,
      })),
      ...data.hives.map((hive) => ({
        id: `hive-${hive.id}`,
        group: 'Hives',
        title: hive.name || 'Untitled hive',
        subtitle: [hive.topology, `${(hive.members ?? []).length} members`].filter(Boolean).join(' · '),
        to: `/hives/${hive.id}`,
        icon: UsersRound as LucideIcon,
      })),
      ...data.runs.map((run) => ({
        id: `run-${run.id}`,
        group: 'Runs',
        title: run.title || truncate(run.task || 'Untitled run', 70),
        subtitle: [`${statusLabel(run.status)}`, run.target_name, formatDateTime(run.created_at)].filter(Boolean).join(' · '),
        to: `/runs/${run.id}`,
        icon: PlayCircle as LucideIcon,
      })),
      ...data.templates.map((tpl) => ({
        id: `template-${tpl.id ?? tpl.name}`,
        group: 'Templates',
        title: tpl.name || 'Template',
        subtitle: truncate(tpl.description || tpl.category || 'Template', 90),
        to: `/templates?focus=${encodeURIComponent(tpl.id ?? '')}`,
        icon: LayoutTemplate as LucideIcon,
      })),
      ...data.conversations.map((conversation) => ({
        id: `conversation-${conversation.id}`,
        group: 'Conversations',
        title: conversation.title || 'Untitled conversation',
        subtitle: [`${conversation.conversation_type || 'conversation'}`, conversation.updated_at ? formatDateTime(conversation.updated_at) : '']
          .filter(Boolean)
          .join(' · '),
        to: `/conversations/${conversation.id}`,
        icon: MessagesSquare as LucideIcon,
      })),
    ];
  }, [data]);

  const results = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return all.slice(0, 40);
    return all
      .filter((item) => `${item.title} ${item.subtitle} ${item.group}`.toLowerCase().includes(needle))
      .slice(0, 40);
  }, [all, query]);

  useEffect(() => {
    setIndex(0);
  }, [query]);

  useEffect(() => {
    if (index > results.length - 1) setIndex(Math.max(0, results.length - 1));
  }, [results.length, index]);

  useEffect(() => {
    if (!open) return;
    const el = document.getElementById(`palette-item-${index}`);
    el?.scrollIntoView({ block: 'nearest' });
  }, [index, open]);

  if (!open) return null;

  const go = (item: SearchItem | undefined) => {
    if (!item) return;
    onClose();
    navigate(item.to);
  };

  const onInputKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setIndex((prev) => Math.min(prev + 1, Math.max(results.length - 1, 0)));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setIndex((prev) => Math.max(prev - 1, 0));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      go(results[index]);
    }
  };

  let lastGroup = '';

  return createPortal(
    <div
      className="palette-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="palette" role="dialog" aria-modal="true" aria-label="Global search">
        <div className="palette-head">
          <Search size={18} aria-hidden="true" />
          <input
            ref={inputRef}
            className="palette-input"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onInputKeyDown}
            placeholder="Search agents, workflows, runs, pages…"
            aria-label="Search Crewvane"
            autoComplete="off"
            spellCheck={false}
            role="combobox"
            aria-expanded="true"
            aria-controls="palette-results"
            aria-activedescendant={results[index] ? `palette-item-${index}` : undefined}
          />
          <Kbd>ESC</Kbd>
        </div>

        <div className="palette-results" id="palette-results" role="listbox" aria-label="Search results">
          {loading && !loaded ? (
            <div className="palette-status">
              <Loader2 size={16} className="spin" aria-hidden="true" /> Searching the workspace…
            </div>
          ) : null}
          {error ? (
            <div className="palette-warn">
              Live results unavailable — {error}
            </div>
          ) : null}
          {!loading && results.length === 0 ? (
            <div className="palette-empty">
              <div className="palette-empty-title">No matches for “{query.trim()}”</div>
              <div>Try a page name, an agent, or a run title.</div>
            </div>
          ) : (
            results.map((item, i) => {
              const heading = item.group !== lastGroup ? item.group : null;
              lastGroup = item.group;
              const Icon = item.icon;
              return (
                <div key={item.id}>
                  {heading ? <div className="palette-group-label">{heading}</div> : null}
                  <button
                    type="button"
                    id={`palette-item-${i}`}
                    role="option"
                    aria-selected={i === index}
                    className={`palette-item${i === index ? ' is-selected' : ''}`}
                    onMouseMove={() => setIndex(i)}
                    onClick={() => go(item)}
                  >
                    <span className="palette-item-icon">
                      <Icon size={16} aria-hidden="true" />
                    </span>
                    <span className="palette-item-text">
                      <span className="palette-item-title">{item.title}</span>
                      <span className="palette-item-sub">{item.subtitle || '—'}</span>
                    </span>
                    {item.group === 'Runs' ? <span className="palette-item-hint">{shortId(item.id.replace('run-', ''))}</span> : null}
                    <CornerDownLeft size={14} className="palette-item-enter" aria-hidden="true" />
                  </button>
                </div>
              );
            })
          )}
        </div>

        <div className="palette-foot">
          <span>
            <Kbd>↑</Kbd> <Kbd>↓</Kbd> to navigate
          </span>
          <span>
            <Kbd>↵</Kbd> to open
          </span>
          <span className="palette-foot-spacer" />
          <span>Crewvane command palette</span>
        </div>
      </div>
    </div>,
    document.body,
  );
}
