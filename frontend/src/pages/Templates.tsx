import { useMemo, useState, type CSSProperties } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowUpRight,
  Boxes,
  FlaskConical,
  GitPullRequest,
  GraduationCap,
  LayoutTemplate,
  Lightbulb,
  PenLine,
  Plus,
  RefreshCw,
  Search,
  SearchX,
  Sparkles,
  Users,
  Workflow,
  type LucideIcon,
} from 'lucide-react';
import type { Collection, HiveInput, TemplatePack, WorkflowInput } from '../api/types';
import { definitions, errorMessage } from '../api/client';
import { useApi, useDebounced, useDocumentTitle } from '../lib/hooks';
import { cx, formatNumber, isPlainObject, slugify, titleCase, truncate, uniqueSlug } from '../lib/format';
import {
  Badge,
  Button,
  EmptyState,
  ErrorBlock,
  Field,
  Input,
  JsonBlock,
  Modal,
  PageHeader,
  Select,
  SectionHead,
  SkeletonCards,
  Tag,
} from '../components/ui';
import { useToast } from '../state/AppState';

type TemplateKindFilter = 'all' | 'workflow' | 'hive';

const ICONS: Record<string, LucideIcon> = {
  'pen-line': PenLine,
  lightbulb: Lightbulb,
  'git-pull-request': GitPullRequest,
  search: Search,
  users: Users,
  'flask-conical': FlaskConical,
  boxes: Boxes,
  'graduation-cap': GraduationCap,
  workflow: Workflow,
};

function templateKind(template: TemplatePack): 'workflow' | 'hive' {
  return String(template.template_type ?? '').toLowerCase() === 'hive' ? 'hive' : 'workflow';
}

function templateIcon(template: TemplatePack): LucideIcon {
  const key = String(template.icon ?? '').toLowerCase();
  return ICONS[key] ?? (templateKind(template) === 'hive' ? Users : LayoutTemplate);
}

function templateStats(template: TemplatePack): { nodes: number; members: number; topology: string; valid: boolean } {
  const definition = isPlainObject(template.definition) ? template.definition : {};
  if (templateKind(template) === 'hive') {
    const members = Array.isArray(definition.members) ? definition.members.length : 0;
    return {
      nodes: 0,
      members,
      topology: typeof definition.topology === 'string' ? definition.topology : '',
      valid: Array.isArray(definition.members),
    };
  }
  const nodes = Array.isArray(definition.nodes) ? definition.nodes.length : 0;
  return {
    nodes,
    members: 0,
    topology: '',
    valid: Array.isArray(definition.nodes) && Array.isArray(definition.edges),
  };
}

export default function Templates() {
  useDocumentTitle('Templates');
  const toast = useToast();
  const navigate = useNavigate();
  const { data, error, loading, reload } = useApi<Collection<TemplatePack>>('/templates');
  const [search, setSearch] = useState('');
  const [kind, setKind] = useState<TemplateKindFilter>('all');
  const [category, setCategory] = useState('all');
  const [inspecting, setInspecting] = useState<TemplatePack | null>(null);
  const [using, setUsing] = useState<TemplatePack | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [quickError, setQuickError] = useState<string | null>(null);
  const debouncedSearch = useDebounced(search.trim().toLowerCase(), 200);

  const items = useMemo(() => data?.items ?? [], [data]);
  const categories = useMemo(
    () =>
      Array.from(new Set(items.map((item) => item.category).filter((value): value is string => Boolean(value))))
        .sort((a, b) => a.localeCompare(b)),
    [items],
  );

  const filtered = useMemo(
    () =>
      items.filter((item) => {
        if (kind !== 'all' && templateKind(item) !== kind) return false;
        if (category !== 'all' && item.category !== category) return false;
        if (!debouncedSearch) return true;
        const haystack = [item.name, item.description ?? '', item.category ?? '', ...(item.tags ?? []), ...(item.steps_preview ?? [])]
          .join(' ')
          .toLowerCase();
        return haystack.includes(debouncedSearch);
      }),
    [items, kind, category, debouncedSearch],
  );

  const counts = useMemo(
    () => ({
      all: items.length,
      workflow: items.filter((item) => templateKind(item) === 'workflow').length,
      hive: items.filter((item) => templateKind(item) === 'hive').length,
    }),
    [items],
  );

  const filtersActive = search.trim() !== '' || kind !== 'all' || category !== 'all';
  function clearFilters() {
    setSearch('');
    setKind('all');
    setCategory('all');
  }

  async function quickCreate(template: TemplatePack) {
    const stats = templateStats(template);
    if (!stats.valid) {
      setQuickError('This template does not include a usable definition.');
      return;
    }
    const definition = (template.definition ?? {}) as Record<string, unknown>;
    const targetKind = templateKind(template);
    setBusyId(template.id);
    setQuickError(null);
    try {
      const body = {
        ...definition,
        name: String(definition.name ?? template.name),
        slug: uniqueSlug(String(definition.slug ?? template.name)),
      };
      const created =
        targetKind === 'hive'
          ? await definitions.createHive(body as unknown as HiveInput)
          : await definitions.createWorkflow(body as unknown as WorkflowInput);
      toast.success(`${targetKind === 'hive' ? 'Hive' : 'Workflow'} created from “${template.name}”.`);
      navigate(targetKind === 'hive' ? `/hives/${created.id}` : `/workflows/${created.id}`);
    } catch (err) {
      setQuickError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="page templates-page">
      <PageHeader
        eyebrow="Playbooks"
        title="Start from a proven playbook"
        description="Proven workflows and HIVE team designs, ready to copy into your workspace. Templates are read-only — using one creates a new, fully editable workflow or hive."
        actions={
          <Button variant="secondary" size="sm" icon={RefreshCw} loading={loading && Boolean(data)} onClick={reload}>
            Refresh
          </Button>
        }
      />

      {quickError ? (
        <div className="tpl-quick-error" role="alert">
          <span>{quickError}</span>
          <button type="button" className="link-button" onClick={() => setQuickError(null)}>
            Dismiss
          </button>
        </div>
      ) : null}

      {!data && loading ? (
        <SkeletonCards count={6} />
      ) : !data && error ? (
        <ErrorBlock title="Could not load templates" message={error} onRetry={reload} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={LayoutTemplate}
          title="No templates yet"
          message="The backend has not published any template packs. You can still build a workflow or hive from scratch."
        />
      ) : (
        <>
          <section className="tpl-toolbar panel" aria-label="Template filters">
            <div className="tpl-search">
              <Search size={16} aria-hidden="true" />
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search templates by name, tag or stage…"
                aria-label="Search templates"
              />
            </div>
            <div className="tpl-kind-tabs" role="group" aria-label="Filter by template kind">
              {(
                [
                  ['all', 'All templates', counts.all],
                  ['workflow', 'Workflows', counts.workflow],
                  ['hive', 'Hive teams', counts.hive],
                ] as Array<[TemplateKindFilter, string, number]>
              ).map(([value, label, count]) => (
                <button
                  key={value}
                  type="button"
                  className={cx('tpl-kind-tab', kind === value && 'is-active')}
                  aria-pressed={kind === value}
                  onClick={() => setKind(value)}
                >
                  {label} <span className="tpl-kind-count">{count}</span>
                </button>
              ))}
            </div>
            <label className="tpl-category-filter" htmlFor="templates-category">
              <span className="muted small">Category</span>
              <Select id="templates-category" value={category} onChange={(event) => setCategory(event.target.value)}>
                <option value="all">All categories</option>
                {categories.map((value) => (
                  <option key={value} value={value}>
                    {titleCase(value)}
                  </option>
                ))}
              </Select>
            </label>
            <div className="tpl-toolbar-meta">
              <span className="muted small" aria-live="polite">
                Showing {filtered.length} of {items.length} template{items.length === 1 ? '' : 's'}
              </span>
              {filtersActive ? (
                <button type="button" className="link-button" onClick={clearFilters}>
                  Clear filters
                </button>
              ) : null}
            </div>
          </section>

          {filtered.length === 0 ? (
            <EmptyState
              icon={SearchX}
              title="No templates match these filters"
              message="Try a different kind, category or search term."
              action={
                <Button variant="secondary" size="sm" onClick={clearFilters}>
                  Clear filters
                </Button>
              }
            />
          ) : (
            <div className="tpl-grid">
              {filtered.map((template) => {
                const Icon = templateIcon(template);
                const stats = templateStats(template);
                const targetKind = templateKind(template);
                const accent = typeof template.accent === 'string' && template.accent ? template.accent : undefined;
                return (
                  <article
                    key={template.id}
                    className="tpl-card panel"
                    style={accent ? ({ '--tpl-accent': accent } as CSSProperties) : undefined}
                  >
                    <header className="tpl-card-head">
                      <span className="tpl-icon" aria-hidden="true">
                        <Icon size={21} />
                      </span>
                      <div className="tpl-kind-row">
                        <Badge tone={targetKind === 'hive' ? 'primary' : 'info'}>
                          {targetKind === 'hive' ? 'Hive team' : 'Workflow'}
                        </Badge>
                        {template.category ? <span className="muted small">{titleCase(template.category)}</span> : null}
                      </div>
                    </header>

                    <h2 className="tpl-name">{template.name}</h2>
                    {template.description ? <p className="tpl-desc">{template.description}</p> : null}

                    {template.steps_preview && template.steps_preview.length > 0 ? (
                      <ol className="tpl-steps">
                        {template.steps_preview.slice(0, 4).map((step, index) => (
                          <li key={`${template.id}-step-${index}`}>
                            <span className="tpl-step-index">{index + 1}</span>
                            <span>{step}</span>
                          </li>
                        ))}
                      </ol>
                    ) : null}

                    {template.tags && template.tags.length > 0 ? (
                      <div className="tpl-tags">
                        {template.tags.slice(0, 5).map((tag) => (
                          <Tag key={tag}>{tag}</Tag>
                        ))}
                      </div>
                    ) : null}

                    <footer className="tpl-card-foot">
                      <span className="tpl-stats muted small">
                        {targetKind === 'hive' ? (
                          <>
                            <Users size={13} aria-hidden="true" /> {formatNumber(stats.members)} members
                            {stats.topology ? ` · ${titleCase(stats.topology)}` : ''}
                          </>
                        ) : (
                          <>
                            <Workflow size={13} aria-hidden="true" /> {formatNumber(stats.nodes)} nodes
                          </>
                        )}
                      </span>
                      <div className="tpl-card-actions">
                        <Button variant="ghost" size="sm" icon={ArrowUpRight} onClick={() => setInspecting(template)}>
                          Inspect
                        </Button>
                        <Button
                          variant="primary"
                          size="sm"
                          icon={Plus}
                          loading={busyId === template.id}
                          disabled={!stats.valid || busyId !== null}
                          title={stats.valid ? 'Create an editable copy from this template' : 'This template has no usable definition'}
                          onClick={() => void quickCreate(template)}
                        >
                          Use template
                        </Button>
                      </div>
                    </footer>
                  </article>
                );
              })}
            </div>
          )}

          <section className="panel tpl-explainer">
            <SectionHead icon={Sparkles} title="How templates work" />
            <p className="muted small">
              Templates are bundled example definitions, not live records. “Use template” creates a new workflow or hive through the
              regular create API using a fresh slug, then opens it in the editor. The original template is never changed. You can
              also inspect a template’s full definition before using it.
            </p>
          </section>
        </>
      )}

      {inspecting ? (
        <TemplateInspector
          template={inspecting}
          onClose={() => setInspecting(null)}
          onUse={() => {
            setUsing(inspecting);
            setInspecting(null);
          }}
        />
      ) : null}

      {using ? <UseTemplateModal template={using} onClose={() => setUsing(null)} /> : null}
    </div>
  );
}

/* ---------------------------------------------------------------- inspect */

function TemplateInspector({ template, onClose, onUse }: { template: TemplatePack; onClose: () => void; onUse: () => void }) {
  const Icon = templateIcon(template);
  const stats = templateStats(template);
  const targetKind = templateKind(template);
  return (
    <Modal
      open
      onClose={onClose}
      size="lg"
      eyebrow="Template"
      title={template.name}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Close
          </Button>
          <Button variant="primary" icon={Plus} disabled={!stats.valid} onClick={onUse}>
            Use this template
          </Button>
        </>
      }
    >
      <div className="tpl-inspect">
        <div className="tpl-inspect-head">
          <span className="tpl-icon" aria-hidden="true">
            <Icon size={22} />
          </span>
          <div>
            <div className="tpl-kind-row">
              <Badge tone={targetKind === 'hive' ? 'primary' : 'info'}>{targetKind === 'hive' ? 'Hive team' : 'Workflow'}</Badge>
              {template.category ? <span className="muted small">{titleCase(template.category)}</span> : null}
            </div>
            <p className="tpl-desc">{template.description || 'No description was provided for this template.'}</p>
          </div>
        </div>

        <dl className="tpl-inspect-stats">
          <div>
            <dt>Kind</dt>
            <dd>{targetKind === 'hive' ? 'HIVE team' : 'Workflow'}</dd>
          </div>
          {targetKind === 'hive' ? (
            <>
              <div>
                <dt>Members</dt>
                <dd>{stats.members}</dd>
              </div>
              <div>
                <dt>Topology</dt>
                <dd>{stats.topology ? titleCase(stats.topology) : '—'}</dd>
              </div>
            </>
          ) : (
            <div>
              <dt>Nodes</dt>
              <dd>{stats.nodes}</dd>
            </div>
          )}
          <div>
            <dt>Definition</dt>
            <dd>{stats.valid ? 'Ready to copy' : 'Missing or incomplete'}</dd>
          </div>
        </dl>

        {template.steps_preview && template.steps_preview.length > 0 ? (
          <div>
            <h3 className="tpl-inspect-subtitle">What happens</h3>
            <ol className="tpl-steps">
              {template.steps_preview.map((step, index) => (
                <li key={index}>
                  <span className="tpl-step-index">{index + 1}</span>
                  <span>{step}</span>
                </li>
              ))}
            </ol>
          </div>
        ) : null}

        {template.tags && template.tags.length > 0 ? (
          <div className="tpl-tags">
            {template.tags.map((tag) => (
              <Tag key={tag}>{tag}</Tag>
            ))}
          </div>
        ) : null}

        <JsonBlock label="Template definition (read-only)" value={template.definition ?? {}} defaultOpen />
      </div>
    </Modal>
  );
}

/* ------------------------------------------------------------- use modal */

function UseTemplateModal({ template, onClose }: { template: TemplatePack; onClose: () => void }) {
  const navigate = useNavigate();
  const toast = useToast();
  const targetKind = templateKind(template);
  const definition = (isPlainObject(template.definition) ? template.definition : {}) as Record<string, unknown>;
  const stats = templateStats(template);
  const [name, setName] = useState(String(definition.name ?? template.name ?? ''));
  const [slug, setSlug] = useState(uniqueSlug(String(definition.slug ?? template.name ?? 'template')));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const trimmedName = name.trim();
  const cleanSlug = slugify(slug);
  const canSubmit = stats.valid && Boolean(trimmedName) && Boolean(cleanSlug) && !busy;

  async function submit() {
    if (!canSubmit) return;
    setBusy(true);
    setError(null);
    try {
      const body = { ...definition, name: trimmedName, slug: cleanSlug };
      const created =
        targetKind === 'hive'
          ? await definitions.createHive(body as unknown as HiveInput)
          : await definitions.createWorkflow(body as unknown as WorkflowInput);
      toast.success(
        `${targetKind === 'hive' ? 'Hive' : 'Workflow'} “${trimmedName}” created from the template. It is now yours to edit.`,
      );
      onClose();
      navigate(targetKind === 'hive' ? `/hives/${created.id}` : `/workflows/${created.id}`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      size="md"
      eyebrow="Use template"
      title={template.name}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" icon={Plus} loading={busy} disabled={!canSubmit} onClick={() => void submit()}>
            Create {targetKind === 'hive' ? 'hive' : 'workflow'}
          </Button>
        </>
      }
    >
      <div className="tpl-use">
        <p className="muted small">
          This copies the template into a new, editable {targetKind === 'hive' ? 'HIVE team' : 'workflow'} using the regular create
          API. The slug gets a short suffix so it never collides with an existing seed {targetKind}.
        </p>
        {!stats.valid ? (
          <p className="tpl-use-empty" role="alert">
            This template does not include a usable definition ({targetKind === 'hive' ? 'members' : 'nodes and edges'} are missing),
            so it cannot be created automatically.
          </p>
        ) : null}
        <Field label="Name" htmlFor="tpl-use-name" required hint="Shown in lists, cards and the editor.">
          <Input
            id="tpl-use-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={120}
            disabled={busy}
            autoFocus
          />
        </Field>
        <Field
          label="Slug"
          htmlFor="tpl-use-slug"
          required
          hint="Lowercase letters, numbers and dashes. Must be unique across this kind."
          error={slug && !cleanSlug ? 'Enter at least one letter or number.' : undefined}
        >
          <Input
            id="tpl-use-slug"
            value={slug}
            onChange={(event) => setSlug(event.target.value)}
            maxLength={80}
            disabled={busy}
            className="mono"
          />
        </Field>
        {template.tags && template.tags.length > 0 ? (
          <div className="tpl-tags">
            {template.tags.slice(0, 6).map((tag) => (
              <Tag key={tag}>{tag}</Tag>
            ))}
          </div>
        ) : null}
        {error ? (
          <div className="tpl-use-error" role="alert">
            <strong>Could not create from template.</strong> {error}
          </div>
        ) : null}
        <p className="muted small">
          After creation you’ll land in the editor, where you can adjust the copy and save your own version. Changes to the new{' '}
          {targetKind === 'hive' ? 'hive' : 'workflow'} never affect the template or any seed content.{' '}
          {truncate('', 0) /* keeps text nodes stable across renders */}
        </p>
      </div>
    </Modal>
  );
}
