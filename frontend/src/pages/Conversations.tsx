import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowUpRight,
  Bot,
  Clock3,
  MessagesSquare,
  PlayCircle,
  Plus,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Trash2,
  TriangleAlert,
  UserRound,
  UsersRound,
  Workflow,
  type LucideIcon,
} from 'lucide-react';
import { definitions, errorMessage } from '../api/client';
import type {
  Collection,
  Conversation,
  ConversationInput,
  Message,
  Run,
  RunSummary,
  TeamBlueprint,
} from '../api/types';
import { useApi, useDebounced, useDocumentTitle } from '../lib/hooks';
import { cx, formatDateTime, shortId, targetHref, titleCase, truncate } from '../lib/format';
import { Markdown } from '../lib/markdown';
import { useToast } from '../state/AppState';
import BlueprintPanel from '../components/BlueprintPanel';
import DeleteDialog from '../components/DeleteDialog';
import {
  Badge,
  Button,
  Callout,
  ErrorBlock,
  Field,
  Input,
  LinkButton,
  Modal,
  PageHeader,
  Select,
  StatusBadge,
} from '../components/ui';

/* ------------------------------------------------------------------ helpers */

type Kind = 'consultant' | 'agent' | 'hive' | 'workflow';
type Tone = 'primary' | 'info' | 'success' | 'warning' | 'neutral';

interface TargetOption {
  id: string;
  name?: string | null;
  slug?: string | null;
}

const KIND_OPTIONS: Array<{ value: Kind; label: string; blurb: string; icon: LucideIcon }> = [
  {
    value: 'consultant',
    label: 'Consultant',
    blurb: 'Design a team blueprint you can edit and apply',
    icon: Sparkles,
  },
  { value: 'agent', label: 'An agent', blurb: 'Each message launches a single-agent run', icon: Bot },
  { value: 'hive', label: 'A HIVE team', blurb: 'Each message launches a coordinated team run', icon: UsersRound },
  { value: 'workflow', label: 'A workflow', blurb: 'Each message launches a workflow run', icon: Workflow },
];

interface ConvDisplay {
  label: string;
  icon: LucideIcon;
  tone: Tone;
  /** Blueprint-style consultant chat (no run is started). */
  consult: boolean;
}

function conversationDisplay(conversation: Conversation | null | undefined): ConvDisplay {
  if (!conversation || conversation.conversation_type === 'consultant' || !conversation.target_type) {
    return { label: 'Consultant', icon: Sparkles, tone: 'primary', consult: true };
  }
  const type = String(conversation.target_type).toLowerCase();
  if (type === 'agent') return { label: 'Agent chat', icon: Bot, tone: 'info', consult: false };
  if (type === 'hive') return { label: 'HIVE chat', icon: UsersRound, tone: 'success', consult: false };
  if (type === 'workflow') return { label: 'Workflow chat', icon: Workflow, tone: 'warning', consult: false };
  if (type === 'run') return { label: 'Run chat', icon: PlayCircle, tone: 'neutral', consult: false };
  return { label: titleCase(type), icon: MessagesSquare, tone: 'neutral', consult: false };
}

function conversationIconClass(display: ConvDisplay): string {
  return `conv-tones-${display.tone}`;
}

/** Stable chronological ordering (ISO timestamps sort naturally; missing stays in place). */
function sortMessages(items: Message[] | undefined): Message[] {
  const list = [...(items ?? [])];
  return list
    .map((message, index) => ({ message, index }))
    .sort((a, b) => {
      const at = a.message.created_at ?? '';
      const bt = b.message.created_at ?? '';
      if (at && bt && at !== bt) return at < bt ? -1 : 1;
      return a.index - b.index;
    })
    .map((entry) => entry.message);
}

function mergeMessages(current: Message[], incoming: Message[]): Message[] {
  const byId = new Map<string, Message>();
  for (const message of current) byId.set(message.id, message);
  for (const message of incoming) {
    const previous = byId.get(message.id);
    byId.set(message.id, previous ? { ...previous, ...message, metadata: { ...(previous.metadata ?? {}), ...(message.metadata ?? {}) } } : message);
  }
  return sortMessages(Array.from(byId.values()));
}

function blueprintFromMessage(message: Message): TeamBlueprint | null {
  const meta = message.metadata?.blueprint;
  if (meta && typeof meta === 'object' && !Array.isArray(meta)) return meta as TeamBlueprint;
  return null;
}

function conversationTitle(conversation: Conversation | null | undefined): string {
  return conversation?.title?.trim() || 'Untitled conversation';
}

/* --------------------------------------------------------------------- page */

export default function Conversations() {
  useDocumentTitle('Conversations');
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedId = searchParams.get('c');
  const [query, setQuery] = useState('');
  const debouncedQuery = useDebounced(query, 200);
  const [newOpen, setNewOpen] = useState(false);
  const consultantNew = searchParams.get('consultant') === '1';
  const newModalOpen = newOpen || (consultantNew && !selectedId);

  const { data, error, loading, reload } = useApi<Collection<Conversation>>('/conversations?limit=100', { refreshMs: 20000 });
  const all = useMemo(() => data?.items ?? [], [data]);

  const list = useMemo(() => {
    const q = debouncedQuery.trim().toLowerCase();
    return all
      .filter((conversation) => {
        if (!q) return true;
        const display = conversationDisplay(conversation);
        return [conversation.title, conversation.last_message_preview, conversation.target_name, conversation.target_type, display.label]
          .filter(Boolean)
          .some((value) => String(value).toLowerCase().includes(q));
      })
      .sort((a, b) => String(b.updated_at ?? b.created_at ?? '').localeCompare(String(a.updated_at ?? a.created_at ?? '')));
  }, [all, debouncedQuery]);

  const selected = selectedId ? all.find((conversation) => conversation.id === selectedId) ?? null : null;

  const select = useCallback(
    (id: string | null) => {
      const next = new URLSearchParams(searchParams);
      next.delete('consultant');
      if (id) next.set('c', id);
      else next.delete('c');
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  const closeNew = () => {
    setNewOpen(false);
    if (consultantNew) {
      const next = new URLSearchParams(searchParams);
      next.delete('consultant');
      setSearchParams(next, { replace: true });
    }
  };

  const handleCreated = (conversation: Conversation) => {
    setNewOpen(false);
    select(conversation.id);
    reload();
  };

  const handleDeleted = (id: string) => {
    if (selectedId === id) select(null);
    reload();
  };

  return (
    <div className="page conversations-page">
      <PageHeader
        eyebrow="Collaborate"
        title="Conversations"
        description="Talk to the Consultant for a team blueprint — or send a task straight to an agent, hive or workflow."
        actions={
          <>
            <Button variant="ghost" icon={Sparkles} onClick={() => setNewOpen(true)}>
              New conversation
            </Button>
            <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
              Start a conversation
            </Button>
          </>
        }
      />

      <div className="conv-layout">
        <aside className="conv-list panel" aria-label="Conversations">
          <div className="conv-list-head">
            <div className="conv-search">
              <Search size={15} aria-hidden="true" />
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search conversations…"
                aria-label="Search conversations"
              />
            </div>
            <button
              type="button"
              className="icon-btn"
              onClick={reload}
              aria-label="Refresh conversations"
              title="Refresh conversations"
            >
              <RefreshCw size={15} className={loading && all.length > 0 ? 'spin' : undefined} />
            </button>
          </div>

          <div className="conv-list-meta">
            <span>
              {list.length} of {all.length} conversation{all.length === 1 ? '' : 's'}
            </span>
            {debouncedQuery ? (
              <button type="button" className="text-link" onClick={() => setQuery('')}>
                Clear search
              </button>
            ) : null}
          </div>

          <div className="conv-list-scroll">
            {loading && all.length === 0 ? (
              <div className="conv-skeleton-list" aria-label="Loading conversations">
                {[0, 1, 2, 3].map((index) => (
                  <div className="conv-skeleton" key={index}>
                    <span className="skeleton-orb" />
                    <span className="conv-skeleton-text">
                      <span className="skeleton-line w-60" />
                      <span className="skeleton-line w-80" />
                    </span>
                  </div>
                ))}
              </div>
            ) : error && all.length === 0 ? (
              <ErrorBlock message={error} onRetry={reload} title="Could not load conversations" />
            ) : list.length === 0 ? (
              <div className="conv-list-empty">
                <MessagesSquare size={20} aria-hidden="true" />
                <p>{all.length === 0 ? 'No conversations yet.' : 'No conversation matches your search.'}</p>
                {all.length === 0 ? (
                  <Button variant="secondary" size="sm" icon={Plus} onClick={() => setNewOpen(true)}>
                    Start one
                  </Button>
                ) : null}
              </div>
            ) : (
              <ul className="conv-items">
                {list.map((conversation) => {
                  const display = conversationDisplay(conversation);
                  const Icon = display.icon;
                  const active = conversation.id === selectedId;
                  return (
                    <li key={conversation.id}>
                      <button
                        type="button"
                        className={cx('conv-item', active && 'is-active')}
                        onClick={() => select(conversation.id)}
                        aria-current={active ? 'true' : undefined}
                      >
                        <span className={cx('conv-item-icon', conversationIconClass(display))}>
                          <Icon size={16} aria-hidden="true" />
                        </span>
                        <span className="conv-item-body">
                          <span className="conv-item-top">
                            <span className="conv-item-title">{conversationTitle(conversation)}</span>
                            <span className="conv-item-time">{formatDateTime(conversation.updated_at ?? conversation.created_at)}</span>
                          </span>
                          <span className="conv-item-preview">
                            {conversation.last_message_preview
                              ? truncate(conversation.last_message_preview, 110)
                              : 'No messages yet'}
                          </span>
                          <span className="conv-item-meta">
                            <span className="conv-item-kind">{display.label}</span>
                            {conversation.target_name ? <span className="conv-item-target">{conversation.target_name}</span> : null}
                            {typeof conversation.message_count === 'number' ? (
                              <span className="conv-item-count">{conversation.message_count} msg</span>
                            ) : null}
                          </span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </aside>

        <section className="conv-chat panel" aria-label="Conversation">
          {selectedId ? (
            <ConversationChat
              key={selectedId}
              conversationId={selectedId}
              initial={selected}
              onBack={() => select(null)}
              onListChanged={reload}
              onDeleted={handleDeleted}
            />
          ) : (
            <div className="conv-welcome">
              <span className="conv-welcome-icon">
                <MessagesSquare size={26} aria-hidden="true" />
              </span>
              <h2>Pick a conversation — or start a new one</h2>
              <p>
                The Consultant turns a prompt into a structured team blueprint. Once you apply it, your agents, hives and
                workflows can pick up work straight from chat.
              </p>
              <div className="conv-welcome-actions">
                <Button variant="primary" icon={Sparkles} onClick={() => setNewOpen(true)}>
                  Ask the Consultant
                </Button>
                <Button variant="secondary" icon={Plus} onClick={() => setNewOpen(true)}>
                  New conversation
                </Button>
              </div>
              {all.length > 0 ? (
                <div className="conv-welcome-recent">
                  <span className="conv-welcome-label">Recent</span>
                  <div className="conv-welcome-chips">
                    {all.slice(0, 4).map((conversation) => {
                      const display = conversationDisplay(conversation);
                      const Icon = display.icon;
                      return (
                        <button
                          key={conversation.id}
                          type="button"
                          className="conv-chip"
                          onClick={() => select(conversation.id)}
                        >
                          <Icon size={13} aria-hidden="true" />
                          {truncate(conversationTitle(conversation), 36)}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>

      {newModalOpen ? (
        <NewConversationModal
          onClose={closeNew}
          onCreated={(conversation) => {
            toast.success('Conversation started');
            handleCreated(conversation);
          }}
        />
      ) : null}
    </div>
  );
}

/* ------------------------------------------------------- new conversation */

function NewConversationModal({ onClose, onCreated }: { onClose: () => void; onCreated: (conversation: Conversation) => void }) {
  const [kind, setKind] = useState<Kind>('consultant');
  const [title, setTitle] = useState('');
  const [targetId, setTargetId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const targetPath = kind === 'agent' ? '/agents?limit=200' : kind === 'hive' ? '/hives?limit=200' : kind === 'workflow' ? '/workflows?limit=200' : null;
  const targets = useApi<Collection<TargetOption>>(targetPath);
  const options = targets.data?.items ?? [];
  const selectedTarget = options.find((option) => option.id === targetId);

  useEffect(() => {
    setTargetId('');
    setError(null);
  }, [kind]);

  useEffect(() => {
    if (kind !== 'consultant' && targetId && options.length > 0 && !options.some((option) => option.id === targetId)) {
      setTargetId('');
    }
  }, [kind, targetId, options]);

  const kindOption = KIND_OPTIONS.find((option) => option.value === kind) ?? KIND_OPTIONS[0];
  const targetLabel = kind === 'agent' ? 'agent' : kind === 'hive' ? 'HIVE team' : kind === 'workflow' ? 'workflow' : '';

  const submit = async (event?: FormEvent) => {
    event?.preventDefault();
    if (kind !== 'consultant' && !targetId) {
      setError(`Pick a ${targetLabel} to talk to.`);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const type = kind === 'consultant' ? 'consultant' : kind === 'agent' ? 'agent' : 'team';
      const fallbackTitle =
        kind === 'consultant'
          ? 'New consultation'
          : `Chat with ${selectedTarget?.name || selectedTarget?.slug || targetLabel}`;
      const body: ConversationInput = {
        title: title.trim() || fallbackTitle,
        conversation_type: type,
      };
      if (kind !== 'consultant') {
        body.target_type = kind;
        body.target_id = targetId;
      }
      const created = await definitions.createConversation(body);
      onCreated(created);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      eyebrow="Conversations"
      title="Start a conversation"
      size="lg"
      dismissible={!busy}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" icon={kind === 'consultant' ? Sparkles : Send} loading={busy} onClick={() => void submit()}>
            {kind === 'consultant' ? 'Start consulting' : 'Start conversation'}
          </Button>
        </>
      }
    >
      <form className="conv-new-form" onSubmit={submit}>
        <p className="modal-lede">
          {kind === 'consultant'
            ? 'The Consultant designs a team blueprint from your prompt. You can edit it before applying.'
            : `Each message you send starts a new run with the selected ${targetLabel}. You can follow it from the link in the reply.`}
        </p>

        <div className="type-grid" role="group" aria-label="Who should you talk to?">
          {KIND_OPTIONS.map((option) => {
            const Icon = option.icon;
            const selectedOption = option.value === kind;
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={selectedOption}
                className={cx('type-card', selectedOption && 'is-selected')}
                onClick={() => setKind(option.value)}
                disabled={busy}
              >
                <span className="type-card-icon">
                  <Icon size={18} aria-hidden="true" />
                </span>
                <span className="type-card-text">
                  <strong>{option.label}</strong>
                  <small>{option.blurb}</small>
                </span>
              </button>
            );
          })}
        </div>

        {error ? (
          <Callout tone="danger" title="Could not start the conversation" icon={TriangleAlert}>
            {error}
          </Callout>
        ) : null}

        <div className="form-grid cols-2">
          {kind !== 'consultant' ? (
            <Field
              label={`${targetLabel[0].toUpperCase()}${targetLabel.slice(1)} to talk to`}
              htmlFor="conv-new-target"
              required
              hint={targets.data && options.length === 0 ? `No ${targetLabel}s found yet. Create one first.` : `The ${kindOption.label.toLowerCase()} target that receives your messages.`}
              error={targets.error ? `Could not load targets: ${targets.error}` : null}
            >
              {targets.loading && options.length === 0 ? (
                <div className="select-placeholder">Loading {targetLabel}s…</div>
              ) : (
                <Select
                  id="conv-new-target"
                  value={targetId}
                  onChange={(event) => setTargetId(event.target.value)}
                  disabled={busy}
                >
                  <option value="">{options.length === 0 ? `No ${targetLabel}s available` : `Select a ${targetLabel}…`}</option>
                  {options.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.name || option.slug || option.id}
                      {option.slug && option.name ? ` · ${option.slug}` : ''}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          ) : null}

          <Field
            label="Conversation title"
            htmlFor="conv-new-title"
            hint={kind === 'consultant' ? 'Optional — defaults to “New consultation”.' : 'Optional — defaults to the target name.'}
          >
            <Input
              id="conv-new-title"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder={kind === 'consultant' ? 'e.g. Launch squad planning' : `Chat with my ${targetLabel}`}
              disabled={busy}
            />
          </Field>
        </div>
        {/* Lets Enter in an input submit the form. The footer button calls submit() directly. */}
        <button type="submit" className="sr-only" tabIndex={-1} aria-hidden="true">
          Submit
        </button>
      </form>
    </Modal>
  );
}

/* --------------------------------------------------------------- chat panel */

interface ConversationChatProps {
  conversationId: string;
  initial?: Conversation | null;
  onBack: () => void;
  onListChanged: () => void;
  onDeleted: (id: string) => void;
}

function ConversationChat({ conversationId, initial, onBack, onListChanged, onDeleted }: ConversationChatProps) {
  const toast = useToast();
  const [conversation, setConversation] = useState<Conversation | null>(initial ?? null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [recentRuns, setRecentRuns] = useState<Record<string, Run | RunSummary>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    Promise.all([definitions.conversation(conversationId), definitions.conversationMessages(conversationId)])
      .then(([conv, page]) => {
        if (!alive) return;
        setConversation(conv);
        setMessages(sortMessages(page.items ?? []));
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setError(errorMessage(err));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [conversationId, reloadNonce]);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [messages, sending]);

  const display = conversationDisplay(conversation);
  const DisplayIcon = display.icon;

  const reloadMessages = useCallback(async () => {
    try {
      const [page, conv] = await Promise.all([definitions.conversationMessages(conversationId), definitions.conversation(conversationId)]);
      setMessages(sortMessages(page.items ?? []));
      setConversation(conv);
      setError(null);
    } catch (err) {
      toast.error(errorMessage(err));
    }
  }, [conversationId, toast]);

  const submit = async () => {
    const content = input.trim();
    if (!content || sending) return;
    setSending(true);
    setSendError(null);
    try {
      const response = await definitions.sendMessage(conversationId, content);
      setInput('');
      const incoming: Message[] = [];
      if (response.user_message) incoming.push(response.user_message);
      if (response.assistant_message) {
        const assistant = response.assistant_message;
        incoming.push(
          response.blueprint && !assistant.metadata?.blueprint
            ? { ...assistant, metadata: { ...(assistant.metadata ?? {}), blueprint: response.blueprint } }
            : assistant,
        );
      }
      if (incoming.length > 0) setMessages((prev) => mergeMessages(prev, incoming));
      if (response.run) {
        const run = response.run;
        setRecentRuns((prev) => ({ ...prev, [run.id]: run }));
      }
      setSending(false);
      // Pull the canonical transcript (server-rich metadata and ids), but keep what we just merged if this fails.
      try {
        const page = await definitions.conversationMessages(conversationId);
        setMessages(sortMessages(page.items ?? []));
        const conv = await definitions.conversation(conversationId);
        setConversation(conv);
      } catch {
        /* the merged optimistic response remains visible */
      }
      onListChanged();
      window.setTimeout(() => textareaRef.current?.focus(), 50);
    } catch (err) {
      const message = errorMessage(err);
      setSendError(message);
      toast.error(message);
    } finally {
      setSending(false);
    }
  };

  const onComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      if ((event.nativeEvent as unknown as { isComposing?: boolean }).isComposing) return;
      event.preventDefault();
      void submit();
    }
  };

  const starters =
    display.consult && messages.length === 0
      ? [
          'Design a product launch team for a consumer app',
          'Assemble a research squad for a competitive analysis',
          'Plan a customer onboarding workflow',
        ]
      : [];

  return (
    <>
      <header className="chat-head">
        <div className="chat-head-main">
          <button type="button" className="icon-btn conv-back" onClick={onBack} aria-label="Back to conversation list" title="All conversations">
            <ArrowLeft size={17} />
          </button>
          <span className={cx('conv-item-icon', conversationIconClass(display))}>
            <DisplayIcon size={18} aria-hidden="true" />
          </span>
          <div className="chat-head-text">
            <h2 className="chat-title">{conversationTitle(conversation)}</h2>
            <div className="chat-sub">
              <Badge tone={display.tone}>{display.label}</Badge>
              {conversation?.target_type && conversation.target_id && !display.consult ? (
                <LinkButton
                  to={targetHref(conversation.target_type, conversation.target_id)}
                  variant="ghost"
                  size="sm"
                  icon={ArrowUpRight}
                >
                  {conversation.target_name || titleCase(conversation.target_type)}
                </LinkButton>
              ) : null}
              <span className="chat-sub-count">
                {messages.length} message{messages.length === 1 ? '' : 's'}
              </span>
            </div>
          </div>
        </div>
        <div className="chat-head-actions">
          <button type="button" className="icon-btn" onClick={() => setReloadNonce((n) => n + 1)} aria-label="Reload messages" title="Reload messages">
            <RefreshCw size={15} />
          </button>
          <button type="button" className="icon-btn is-danger" onClick={() => setDeleteOpen(true)} aria-label="Delete conversation" title="Delete conversation">
            <Trash2 size={15} />
          </button>
        </div>
      </header>

      <div className="chat-scroll" ref={scrollRef}>
        {loading && messages.length === 0 ? (
          <div className="chat-loading" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>Loading conversation…</span>
          </div>
        ) : error && messages.length === 0 ? (
          <div className="chat-error-wrap">
            <ErrorBlock message={error} onRetry={() => setReloadNonce((n) => n + 1)} title="Could not load this conversation" />
          </div>
        ) : messages.length === 0 ? (
          <div className="chat-empty">
            <span className={cx('chat-empty-icon', conversationIconClass(display))}>
              <DisplayIcon size={24} aria-hidden="true" />
            </span>
            <h3>{display.consult ? 'Describe the team you need' : `Send ${conversation?.target_name || `your ${display.label.replace(' chat', '').toLowerCase()}`} its first task`}</h3>
            <p>
              {display.consult
                ? 'The Consultant replies with a structured Team Blueprint: recommended agents, responsibilities, skills, tools and topology. Edit it, then apply it as a HIVE or a workflow.'
                : 'Your message becomes the task for a new run. You will get a link to follow the run live — approvals and inputs can be handled there.'}
            </p>
            {starters.length > 0 ? (
              <div className="chat-starters">
                {starters.map((starter) => (
                  <button
                    key={starter}
                    type="button"
                    className="chat-starter"
                    onClick={() => {
                      setInput(starter);
                      window.setTimeout(() => textareaRef.current?.focus(), 20);
                    }}
                  >
                    <Sparkles size={13} aria-hidden="true" />
                    {starter}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : (
          <div className="chat-messages">
            {messages.map((message) => (
              <ChatMessage key={message.id} message={message} conversation={conversation} recentRuns={recentRuns} />
            ))}
            {sending ? (
              <div className="chat-msg is-assistant" aria-live="polite">
                <span className={cx('chat-avatar', display.consult ? 'is-consultant' : 'is-assistant')}>
                  {display.consult ? <Sparkles size={15} aria-hidden="true" /> : <Bot size={15} aria-hidden="true" />}
                </span>
                <div className="chat-msg-body">
                  <div className="chat-msg-meta">
                    <strong>{display.consult ? 'Crewvane Consultant' : 'Crewvane'}</strong>
                  </div>
                  <div className="chat-bubble chat-typing">
                    <span className="chat-typing-dots" aria-hidden="true">
                      <i />
                      <i />
                      <i />
                    </span>
                    <span>{display.consult ? 'Drafting a blueprint…' : 'Dispatching your task…'}</span>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        )}
      </div>

      {error && messages.length > 0 ? (
        <div className="chat-inline-error">
          <Callout tone="warning" title="Could not refresh the conversation" icon={TriangleAlert}>
            {error}
          </Callout>
        </div>
      ) : null}
      {sendError ? (
        <div className="chat-inline-error">
          <Callout tone="danger" title="Message not sent" icon={TriangleAlert}>
            {sendError}
          </Callout>
        </div>
      ) : null}

      <form
        className="chat-composer"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <label className="sr-only" htmlFor="chat-composer-input">
          Message
        </label>
        <textarea
          id="chat-composer-input"
          ref={textareaRef}
          className="textarea chat-input"
          rows={2}
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={onComposerKeyDown}
          placeholder={
            display.consult
              ? 'Describe the outcome and the team you have in mind…'
              : `Describe a task for ${conversation?.target_name || display.label.toLowerCase()}…`
          }
          disabled={sending || loading}
        />
        <div className="chat-composer-bar">
          <span className="chat-composer-hint">
            <kbd className="chat-kbd">Enter</kbd> to send · <kbd className="chat-kbd">Shift + Enter</kbd> for a new line
          </span>
          <Button type="submit" variant="primary" icon={Send} loading={sending} disabled={sending || loading || !input.trim()}>
            Send
          </Button>
        </div>
      </form>

      <DeleteDialog
        open={deleteOpen}
        endpoint={`/conversations/${conversationId}`}
        name={conversationTitle(conversation)}
        entityLabel="conversation"
        onClose={() => setDeleteOpen(false)}
        onDeleted={() => {
          onDeleted(conversationId);
          onListChanged();
        }}
      />
    </>
  );
}

/* ----------------------------------------------------------------- message */

function ChatMessage({
  message,
  conversation,
  recentRuns,
}: {
  message: Message;
  conversation: Conversation | null;
  recentRuns: Record<string, Run | RunSummary>;
}) {
  const isUser = message.role === 'user';
  const display = conversationDisplay(conversation);
  const blueprint = isUser ? null : blueprintFromMessage(message);
  const run = message.run_id ? recentRuns[message.run_id] : undefined;
  const content = message.content ?? '';
  const author = message.author_name || (display.consult ? 'Crewvane Consultant' : 'Crewvane');
  const isConsultant = Boolean(display.consult || (message.content_type === 'blueprint' && blueprint));

  return (
    <article className={cx('chat-msg', isUser ? 'is-user' : 'is-assistant')}>
      {!isUser ? (
        <span className={cx('chat-avatar', isConsultant ? 'is-consultant' : 'is-assistant')}>
          {isConsultant ? <Sparkles size={15} aria-hidden="true" /> : <Bot size={15} aria-hidden="true" />}
        </span>
      ) : (
        <span className="chat-avatar is-user">
          <UserRound size={15} aria-hidden="true" />
        </span>
      )}
      <div className="chat-msg-body">
        <div className="chat-msg-meta">
          <strong>{isUser ? 'You' : author}</strong>
          {message.created_at ? (
            <time dateTime={message.created_at}>
              <Clock3 size={11} aria-hidden="true" /> {formatDateTime(message.created_at)}
            </time>
          ) : null}
        </div>

        {blueprint ? (
          <div className="chat-bubble chat-bubble--blueprint">
            {content && message.content_type !== 'blueprint' ? <Markdown text={content} /> : null}
            <BlueprintPanel blueprint={blueprint} />
            {content && message.content_type === 'blueprint' ? (
              <details className="chat-consultant-notes">
                <summary>View consultant notes</summary>
                <Markdown text={content} />
              </details>
            ) : null}
          </div>
        ) : content ? (
          <div className={cx('chat-bubble', isUser && 'is-user')}>
            {isUser ? <p className="chat-text">{content}</p> : <Markdown text={content} />}
          </div>
        ) : null}

        {message.run_id ? (
          <div className="chat-run-ref">
            <span className="chat-run-ref-icon">
              <PlayCircle size={17} aria-hidden="true" />
            </span>
            <div className="chat-run-ref-main">
              <span className="chat-run-ref-label">Run {run ? 'started' : 'reference'}</span>
              <strong className="chat-run-ref-title">{run?.title || shortId(message.run_id, 14)}</strong>
              <span className="chat-run-ref-meta">
                {run ? (
                  <>
                    <StatusBadge status={run.status} /> <span>{titleCase(run.orchestration_type)}</span>
                  </>
                ) : (
                  <span className="mono">{message.run_id}</span>
                )}
              </span>
            </div>
            <LinkButton to={`/runs/${message.run_id}`} variant="secondary" size="sm" icon={ArrowUpRight}>
              View run
            </LinkButton>
          </div>
        ) : null}
      </div>
    </article>
  );
}
