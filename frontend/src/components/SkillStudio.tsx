import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent, type KeyboardEvent } from 'react';
import {
  BookOpen,
  Braces,
  CheckCircle2,
  Code2,
  Eye,
  FileCode2,
  FileText,
  FlaskConical,
  FolderOpen,
  PencilLine,
  Plus,
  ShieldCheck,
  Trash2,
  Upload,
  XCircle,
  type LucideIcon,
} from 'lucide-react';
import type {
  JsonObject,
  Skill,
  SkillExecutionMode,
  SkillFile,
  SkillHandler,
  SkillInput,
  SkillRunResult,
  ValidationResult,
} from '../api/types';
import { definitions, errorMessage } from '../api/client';
import { cx, parseJsonText, prettyJson, slugify } from '../lib/format';
import { useApi } from '../lib/hooks';
import { useToast } from '../state/AppState';
import SkillFilePreview, { skillFileByteSize } from './SkillFilePreview';
import {
  Badge,
  Button,
  Callout,
  Field,
  Input,
  Modal,
  Select,
  TagInput,
  Textarea,
  Toggle,
} from './ui';

type StudioTab = 'basics' | 'instructions' | 'files' | 'execution' | 'test';
type MetadataRow = { key: string; value: string };

const TABS: Array<{ id: StudioTab; label: string; icon: LucideIcon }> = [
  { id: 'basics', label: 'Basics', icon: FileText },
  { id: 'instructions', label: 'Instructions', icon: BookOpen },
  { id: 'files', label: 'Files', icon: FolderOpen },
  { id: 'execution', label: 'Execution', icon: Code2 },
  { id: 'test', label: 'Try it', icon: FlaskConical },
];

const MODES: Array<{
  id: SkillExecutionMode;
  label: string;
  summary: string;
  icon: LucideIcon;
}> = [
  {
    id: 'instructions',
    label: 'Prompt only',
    summary: 'A written playbook. No runtime, no extra permissions.',
    icon: BookOpen,
  },
  {
    id: 'inline',
    label: 'Inline Python',
    summary: 'A small script that runs in an isolated worker with limits.',
    icon: Code2,
  },
  {
    id: 'handler',
    label: 'Backend handler',
    summary: 'A reviewed server-side module, selected from a fixed allow-list.',
    icon: Braces,
  },
];

const DEFAULT_INPUT_SCHEMA: JsonObject = {
  type: 'object',
  properties: {
    input: { type: 'string', description: 'What to work on' },
  },
  required: ['input'],
};

const STARTER_SCRIPT = [
  'def run(args: dict) -> dict:',
  '    """Small, deterministic logic executed in the skill worker."""',
  '    text = str(args.get("input", "")).strip()',
  '    if not text:',
  '        raise ValueError("input is required")',
  '    return {',
  '        "summary": text[:240],',
  '        "words": len(text.split()),',
  '        "characters": len(text),',
  '    }',
].join('\n');

const ALLOWED_FILE_ROOTS = ['scripts', 'references', 'assets'];

function fileKind(path: string): { label: string; tone: 'info' | 'success' | 'warning' | 'neutral' } {
  if (path.startsWith('scripts/')) return { label: 'Script', tone: 'info' };
  if (path.startsWith('references/')) return { label: 'Reference', tone: 'success' };
  if (path.startsWith('assets/')) return { label: 'Asset', tone: 'warning' };
  return { label: 'File', tone: 'neutral' };
}

function pathProblem(path: string): string | null {
  if (!path) return 'Enter a file path.';
  if (path.startsWith('/') || path.includes('\\')) return 'Use a relative path with forward slashes.';
  const parts = path.split('/');
  if (parts.some((part) => !part || part === '.' || part === '..')) return 'The path may not contain empty or parent segments.';
  if (!ALLOWED_FILE_ROOTS.includes(parts[0])) return 'Put files under scripts/, references/ or assets/.';
  return null;
}

function lineCount(text: string): number {
  return text.length === 0 ? 0 : text.split('\n').length;
}

const BINARY_FILE_PATTERN = /\.(?:xlsx?|png|jpe?g|gif|webp|bmp|pdf|zip|gz|tgz|7z|woff2?|ttf|otf|mp3|mp4|wav|mov|avi)$/i;

function bytesToBase64(bytes: Uint8Array): string {
  let binary = '';
  const chunk = 0x8000;
  for (let index = 0; index < bytes.length; index += chunk) {
    binary += String.fromCharCode(...bytes.subarray(index, index + chunk));
  }
  return btoa(binary);
}

function needsBase64(name: string, bytes: Uint8Array): boolean {
  if (BINARY_FILE_PATTERN.test(name) || bytes.includes(0)) return true;
  try {
    new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    return false;
  } catch {
    return true;
  }
}

function issueText(issue: unknown): string {
  if (typeof issue === 'string') return issue;
  if (issue && typeof issue === 'object') {
    const record = issue as Record<string, unknown>;
    if (typeof record.message === 'string') return record.message;
  }
  return 'Validation issue';
}

function issueTone(issue: unknown): 'danger' | 'warning' {
  if (issue && typeof issue === 'object' && (issue as { severity?: string }).severity === 'warning') return 'warning';
  return 'danger';
}

export default function SkillStudioModal({
  skill,
  onClose,
  onSaved,
}: {
  skill: Skill | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const editing = Boolean(skill);
  const initialFiles = useMemo<SkillFile[]>(
    () => (skill?.files ?? []).map((file) => ({
      path: file.path,
      content: file.content ?? '',
      encoding: file.encoding ?? 'utf-8',
    })),
    [skill],
  );
  const firstPython = initialFiles.find(
    (file) => file.path.startsWith('scripts/') && file.path.endsWith('.py'),
  )?.path;

  const [tab, setTab] = useState<StudioTab>('basics');
  const [name, setName] = useState(skill?.name ?? '');
  const [slug, setSlug] = useState(skill?.slug ?? '');
  const [category, setCategory] = useState(skill?.category ?? 'general');
  const [version, setVersion] = useState(skill?.version ?? '1.0.0');
  const [description, setDescription] = useState(skill?.description ?? '');
  const [tags, setTags] = useState<string[]>(skill?.tags ?? []);
  const [license, setLicense] = useState(skill?.license ?? '');
  const [compatibility, setCompatibility] = useState(skill?.compatibility ?? '');
  const [metadataRows, setMetadataRows] = useState<MetadataRow[]>(() =>
    Object.entries(skill?.metadata ?? {}).map(([key, value]) => ({ key, value: String(value) })),
  );
  const [allowedTools, setAllowedTools] = useState<string[]>(skill?.allowed_tools ?? []);
  const [enabled, setEnabled] = useState(skill?.enabled ?? true);
  const [instructions, setInstructions] = useState(skill?.instructions ?? '');
  const [files, setFiles] = useState<SkillFile[]>(initialFiles);
  const [activeFile, setActiveFile] = useState(initialFiles[0]?.path ?? '');
  const [fileView, setFileView] = useState<'preview' | 'edit'>('preview');
  const [fileDraft, setFileDraft] = useState('');
  const [fileError, setFileError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<SkillExecutionMode>(skill?.execution?.mode ?? 'instructions');
  const [entrypoint, setEntrypoint] = useState(skill?.execution?.entrypoint ?? firstPython ?? '');
  const [handler, setHandler] = useState(skill?.execution?.handler ?? '');
  const [schemaText, setSchemaText] = useState(
    prettyJson(skill?.execution?.input_schema ?? DEFAULT_INPUT_SCHEMA),
  );
  const [timeout, setTimeoutValue] = useState(String(skill?.execution?.timeout_seconds ?? 8));
  const [testArgs, setTestArgs] = useState('{}');
  const [testError, setTestError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<SkillRunResult | null>(null);
  const [testBusy, setTestBusy] = useState(false);
  const [validateBusy, setValidateBusy] = useState(false);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handlersState = useApi<{ items: SkillHandler[] }>('/skills/handlers');
  const handlerItems = handlersState.data?.items ?? [];
  const selectedHandler = handlerItems.find((item) => item.id === handler);
  const pythonFiles = files.filter((file) => file.path.startsWith('scripts/') && file.path.endsWith('.py'));
  const active = files.find((file) => file.path === activeFile) ?? null;
  const showFileEditor = fileView === 'edit' && active?.encoding !== 'base64';
  const schemaParse = parseJsonText(schemaText, 'Input schema', false);
  const schemaMessage = !schemaParse.ok
    ? schemaParse.error
    : !schemaParse.value || typeof schemaParse.value !== 'object' || Array.isArray(schemaParse.value)
      ? 'Use a JSON object, for example {"type":"object","properties":{}}.'
      : (schemaParse.value as JsonObject).type !== undefined && (schemaParse.value as JsonObject).type !== 'object'
        ? 'The top-level schema type must be "object".'
        : null;
  const issueCount = validation
    ? (validation.errors?.length ?? 0) + (validation.warnings?.length ?? 0)
    : 0;

  useEffect(() => {
    setValidation(null);
    setError(null);
  }, [
    name,
    slug,
    category,
    version,
    description,
    tags,
    license,
    compatibility,
    metadataRows,
    allowedTools,
    enabled,
    instructions,
    files,
    mode,
    entrypoint,
    handler,
    schemaText,
    timeout,
  ]);

  function updateFileContent(content: string) {
    if (!activeFile) return;
    setFiles((current) =>
      current.map((file) => (file.path === activeFile ? { ...file, content } : file)),
    );
  }

  function addFile(rawPath: string, content: string, encoding: 'utf-8' | 'base64' = 'utf-8'): string | null {
    const path = rawPath.trim().replace(/^\.\//, '');
    const problem = pathProblem(path);
    if (problem) {
      setFileError(problem);
      return null;
    }
    if (files.some((file) => file.path === path)) {
      setFileError(`A file already exists at ${path}.`);
      return null;
    }
    setFiles((current) => [...current, { path, content, encoding }]);
    setActiveFile(path);
    setFileError(null);
    return path;
  }

  function nextPath(base: string): string {
    let candidate = base;
    let index = 2;
    while (files.some((file) => file.path === candidate)) {
      candidate = /\.[^./]+$/.test(base)
        ? base.replace(/(\.[^./]+)$/, `-${index}$1`)
        : `${base}-${index}`;
      index += 1;
    }
    return candidate;
  }

  function addStarterScript() {
    const path = addFile(nextPath('scripts/run.py'), STARTER_SCRIPT);
    if (path) {
      setFileView('edit');
      if (mode === 'inline') setEntrypoint(path);
    }
  }

  function addStarterReference() {
    const path = addFile(
      nextPath('references/guide.md'),
      [
        '# Reference guide',
        '',
        'Put long-form examples, policies and edge cases here.',
        'Keep SKILL.md instructions short and load this file only when needed.',
      ].join('\n'),
    );
    if (path) setFileView('edit');
  }

  function addFromDraft() {
    const path = fileDraft.trim().replace(/^\.\//, '');
    if (!path) {
      setFileError('Enter a path such as scripts/check.py.');
      return;
    }
    const isPython = path.startsWith('scripts/') && path.endsWith('.py');
    const added = addFile(path, isPython ? STARTER_SCRIPT : '');
    if (added) {
      setFileDraft('');
      setFileView('edit');
    }
  }

  async function uploadFile(event: ChangeEvent<HTMLInputElement>) {
    const picked = event.target.files?.[0];
    event.target.value = '';
    if (!picked) return;
    if (picked.size > 256 * 1024) {
      setFileError(`${picked.name} exceeds the 256 KB per-file limit.`);
      return;
    }
    const name = picked.name.trim().replace(/[\\/]+/g, '-') || 'upload.bin';
    const lower = name.toLowerCase();
    const root = lower.endsWith('.py')
      ? 'scripts'
      : lower.endsWith('.md') || lower.endsWith('.markdown') || lower.endsWith('.txt')
        ? 'references'
        : 'assets';
    const path = nextPath(`${root}/${name}`);
    try {
      const bytes = new Uint8Array(await picked.arrayBuffer());
      const added = needsBase64(name, bytes)
        ? addFile(path, bytesToBase64(bytes), 'base64')
        : addFile(path, new TextDecoder('utf-8').decode(bytes), 'utf-8');
      if (added) setFileView('preview');
    } catch {
      setFileError(`Could not read ${name}. Try another file.`);
    }
  }

  function removeFile(path: string) {
    const next = files.filter((file) => file.path !== path);
    setFiles(next);
    if (activeFile === path) {
      setActiveFile(next[0]?.path ?? '');
      setFileView('preview');
    }
    if (entrypoint === path) {
      setEntrypoint(
        next.find((file) => file.path.startsWith('scripts/') && file.path.endsWith('.py'))?.path ?? '',
      );
    }
  }

  function addMetadataRow() {
    setMetadataRows((current) => [...current, { key: '', value: '' }]);
  }

  function updateMetadataRow(index: number, part: 'key' | 'value', value: string) {
    setMetadataRows((current) =>
      current.map((row, rowIndex) => (rowIndex === index ? { ...row, [part]: value } : row)),
    );
  }

  function chooseMode(nextMode: SkillExecutionMode) {
    setMode(nextMode);
    if (nextMode === 'inline') {
      if (!entrypoint) setEntrypoint(pythonFiles[0]?.path ?? '');
    } else if (nextMode === 'handler' && !handler && handlerItems.length > 0) {
      chooseHandler(handlerItems[0].id);
    }
  }

  function chooseHandler(id: string) {
    setHandler(id);
    const found = handlerItems.find((item) => item.id === id);
    if (found) {
      setSchemaText(prettyJson(found.input_schema ?? DEFAULT_INPUT_SCHEMA));
      if (found.example) setTestArgs(prettyJson(found.example));
    }
  }

  function buildDraft():
    | { ok: true; input: SkillInput }
    | { ok: false; message: string; tab: StudioTab } {
    if (!name.trim()) return { ok: false, message: 'Give the skill a name.', tab: 'basics' };
    if (!description.trim()) {
      return {
        ok: false,
        message: 'Add a description of what the skill does and when to use it.',
        tab: 'basics',
      };
    }
    if (description.trim().length > 1024) {
      return { ok: false, message: 'Description must be 1024 characters or fewer.', tab: 'basics' };
    }
    if (slug.trim() && !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug.trim())) {
      return { ok: false, message: 'Slug may use lowercase letters, digits and single hyphens.', tab: 'basics' };
    }
    if (compatibility.trim().length > 500) {
      return { ok: false, message: 'Compatibility must be 500 characters or fewer.', tab: 'basics' };
    }

    const cleanFiles = files.map((file) => ({
      path: file.path.trim(),
      content: file.content,
      encoding: file.encoding === 'base64' ? 'base64' as const : 'utf-8' as const,
    }));
    const seenPaths = new Set<string>();
    for (const file of cleanFiles) {
      const problem = pathProblem(file.path);
      if (problem) return { ok: false, message: problem, tab: 'files' };
      if (seenPaths.has(file.path)) {
        return { ok: false, message: `Duplicate file path: ${file.path}.`, tab: 'files' };
      }
      seenPaths.add(file.path);
      if (skillFileByteSize(file) > 256 * 1024) {
        return { ok: false, message: `${file.path} exceeds the 256 KB per-file limit.`, tab: 'files' };
      }
    }

    const metadata: Record<string, string> = {};
    for (const row of metadataRows) {
      const key = row.key.trim();
      if (!key) continue;
      if (Object.prototype.hasOwnProperty.call(metadata, key)) {
        return { ok: false, message: `Duplicate metadata key: ${key}.`, tab: 'basics' };
      }
      metadata[key] = row.value.trim();
    }

    if (!schemaParse.ok) return { ok: false, message: schemaParse.error, tab: 'execution' };
    if (
      !schemaParse.value ||
      typeof schemaParse.value !== 'object' ||
      Array.isArray(schemaParse.value)
    ) {
      return { ok: false, message: 'Input schema must be a JSON object.', tab: 'execution' };
    }
    if (
      (schemaParse.value as JsonObject).type !== undefined &&
      (schemaParse.value as JsonObject).type !== 'object'
    ) {
      return { ok: false, message: 'Input schema top-level type must be "object".', tab: 'execution' };
    }
    const schema = schemaParse.value as JsonObject;
    const timeoutValue = Number(timeout);
    if (!Number.isInteger(timeoutValue) || timeoutValue < 1 || timeoutValue > 30) {
      return { ok: false, message: 'Timeout must be a whole number from 1 to 30 seconds.', tab: 'execution' };
    }
    if (mode === 'inline') {
      if (!entrypoint.trim()) {
        return { ok: false, message: 'Choose an inline script entrypoint.', tab: 'execution' };
      }
      if (!cleanFiles.some((file) => file.path === entrypoint.trim())) {
        return {
          ok: false,
          message: 'The inline entrypoint must be an existing scripts/*.py file.',
          tab: 'files',
        };
      }
    }
    if (mode === 'handler' && !handler.trim()) {
      return { ok: false, message: 'Choose a backend handler.', tab: 'execution' };
    }

    return {
      ok: true,
      input: {
        slug: slug.trim() || slugify(name),
        name: name.trim(),
        description: description.trim(),
        category: category.trim() || 'general',
        version: version.trim() || '1.0.0',
        tags,
        instructions,
        references: skill?.references ?? [],
        scripts: skill?.scripts ?? [],
        compatible_agent_types: skill?.compatible_agent_types ?? [],
        enabled,
        files: cleanFiles,
        license: license.trim(),
        compatibility: compatibility.trim(),
        metadata,
        allowed_tools: allowedTools.map((tool) => tool.trim()).filter(Boolean),
        execution: {
          mode,
          ...(mode === 'inline' ? { entrypoint: entrypoint.trim() } : {}),
          ...(mode === 'handler' ? { handler: handler.trim() } : {}),
          input_schema: schema,
          timeout_seconds: timeoutValue,
        },
      },
    };
  }

  function tabForIssue(issue: unknown): StudioTab | null {
    if (!issue || typeof issue !== 'object') return null;
    const target = String((issue as { target?: unknown; path?: unknown }).target ?? (issue as { path?: unknown }).path ?? '');
    if (/^(execution|entrypoint|handler|input_schema|timeout)/.test(target)) return 'execution';
    if (/^(files|scripts\b|references\b|assets\b)/.test(target)) return 'files';
    if (/^(instructions|body)/.test(target)) return 'instructions';
    return null;
  }

  async function validateDraft() {
    const built = buildDraft();
    if (!built.ok) {
      setError(built.message);
      setTab(built.tab);
      return;
    }
    setValidateBusy(true);
    setError(null);
    setTestError(null);
    try {
      const result = await definitions.validateSkillDraft(built.input);
      setValidation(result);
      toast.success(result.valid === false ? 'Checks found issues to review.' : 'Checks passed.');
    } catch (caught) {
      setTestError(errorMessage(caught));
    } finally {
      setValidateBusy(false);
    }
  }

  async function runDraft() {
    if (mode === 'instructions') {
      setTestError('Switch to Inline Python or a backend handler to run a test.');
      return;
    }
    const built = buildDraft();
    if (!built.ok) {
      setTestError(built.message);
      setTab(built.tab);
      return;
    }
    const args = parseJsonText(testArgs, 'Arguments', true);
    if (!args.ok) {
      setTestError(args.error);
      return;
    }
    if (args.value === null || typeof args.value !== 'object' || Array.isArray(args.value)) {
      setTestError('Arguments must be a JSON object.');
      return;
    }
    setTestBusy(true);
    setTestError(null);
    try {
      const result = await definitions.testSkillDraft(built.input, args.value as Record<string, unknown>);
      setTestResult(result);
      if (!result.ok) setTestError(result.error ?? 'The skill run failed.');
    } catch (caught) {
      setTestError(errorMessage(caught));
    } finally {
      setTestBusy(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const built = buildDraft();
    if (!built.ok) {
      setError(built.message);
      setTab(built.tab);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const checked = await definitions.validateSkillDraft(built.input);
      setValidation(checked);
      if (checked.valid === false) {
        const topIssue = checked.errors?.[0];
        setError(`Fix ${checked.errors?.length ?? 1} validation issue(s) before saving: ${issueText(topIssue)}`);
        const targetTab = tabForIssue(topIssue);
        if (targetTab) setTab(targetTab);
        return;
      }
      if (editing && skill) {
        await definitions.updateSkill(skill.id, built.input);
        toast.success('Skill updated.');
      } else {
        await definitions.createSkill(built.input);
        toast.success('Skill created.');
      }
      onSaved();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  function onTabKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const index = TABS.findIndex((item) => item.id === tab);
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft' && event.key !== 'Home' && event.key !== 'End') {
      return;
    }
    event.preventDefault();
    let nextIndex = index;
    if (event.key === 'ArrowRight') nextIndex = (index + 1) % TABS.length;
    if (event.key === 'ArrowLeft') nextIndex = (index - 1 + TABS.length) % TABS.length;
    if (event.key === 'Home') nextIndex = 0;
    if (event.key === 'End') nextIndex = TABS.length - 1;
    const next = TABS[nextIndex];
    setTab(next.id);
    document.getElementById(`skill-studio-tab-${next.id}`)?.focus();
  }

  const allIssues = validation ? [...(validation.errors ?? []), ...(validation.warnings ?? [])] : [];
  const currentMode = MODES.find((item) => item.id === mode) ?? MODES[0];

  return (
    <Modal
      open
      onClose={onClose}
      size="xl"
      className="skill-studio-modal"
      eyebrow={editing ? 'Capability studio · Edit' : 'Capability studio · New'}
      title="Skill Studio"
      footer={
        <>
          <div className="skill-studio-foot-meta">
            <Badge tone="primary">{currentMode.label}</Badge>
            <span>
              {files.length} file{files.length === 1 ? '' : 's'} · {mode === 'instructions' ? 'prompt only' : 'executable'}
            </span>
          </div>
          <div className="modal-actions">
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" form="skill-studio-form" variant="primary" loading={busy}>
              {editing ? 'Save changes' : 'Create skill'}
            </Button>
          </div>
        </>
      }
    >
      <form id="skill-studio-form" className="skill-studio-form" onSubmit={submit} noValidate>
        <p className="skill-studio-lead">
          A Skill is a reusable package: a discovery description, a playbook, optional files, and an
          optional runtime. Attach it to an agent once and reuse it everywhere.
        </p>
        {error && (
          <Callout tone="danger" title="Could not save yet">
            {error}
          </Callout>
        )}
        <div className="skill-studio-tabs" role="tablist" aria-label="Skill studio sections" onKeyDown={onTabKeyDown}>
          {TABS.map((item) => {
            const Icon = item.icon;
            const badge =
              item.id === 'files'
                ? files.length || null
                : item.id === 'instructions' && !instructions.trim()
                  ? '!'
                  : null;
            return (
              <button
                key={item.id}
                id={`skill-studio-tab-${item.id}`}
                type="button"
                role="tab"
                aria-selected={tab === item.id}
                aria-controls="skill-studio-panel"
                tabIndex={tab === item.id ? 0 : -1}
                className={cx('skill-studio-tab', tab === item.id && 'is-active')}
                onClick={() => setTab(item.id)}
              >
                <Icon size={15} aria-hidden="true" />
                <span>{item.label}</span>
                {badge !== null && (
                  <span className={cx('skill-studio-tab-badge', badge === '!' && 'is-warn')}>{badge}</span>
                )}
              </button>
            );
          })}
        </div>

        <div
          id="skill-studio-panel"
          className="skill-studio-panel"
          role="tabpanel"
          aria-labelledby={`skill-studio-tab-${tab}`}
          tabIndex={-1}
        >
          {tab === 'basics' && (
            <>
              <div className="skill-studio-section-head">
                <div>
                  <span className="eyebrow">Discovery surface</span>
                  <h3>What the agent sees first</h3>
                </div>
                <Badge tone="neutral">Agent Skill</Badge>
              </div>
              <div className="form-grid two">
                <Field label="Name" htmlFor="skill-name" required>
                  <Input
                    id="skill-name"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    placeholder="e.g. Contract redline check"
                    maxLength={120}
                  />
                </Field>
                <Field
                  label="Slug"
                  htmlFor="skill-slug"
                  hint="Unique lowercase id. Leave empty to derive one from the name."
                >
                  <Input
                    id="skill-slug"
                    className="mono"
                    value={slug}
                    onChange={(event) => setSlug(event.target.value)}
                    placeholder="contract-redline-check"
                  />
                </Field>
                <Field label="Category" htmlFor="skill-category">
                  <Input
                    id="skill-category"
                    value={category}
                    onChange={(event) => setCategory(event.target.value)}
                    placeholder="general"
                  />
                </Field>
                <Field label="Version" htmlFor="skill-version" hint="Semantic version, e.g. 1.0.0 or 1.2.0-rc.1.">
                  <Input
                    id="skill-version"
                    className="mono"
                    value={version}
                    onChange={(event) => setVersion(event.target.value)}
                  />
                </Field>
              </div>
              <Field
                label="Description"
                htmlFor="skill-description"
                required
                hint={`Say what it does and when to use it. ${description.trim().length}/1024 characters.`}
              >
                <Textarea
                  id="skill-description"
                  rows={3}
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  placeholder="Use this skill to review a contract clause by clause and flag risky terms..."
                />
              </Field>
              <div className="skill-studio-grid">
                <Field label="Tags" hint="Useful for search and filtering in the library.">
                  <TagInput
                    value={tags}
                    onChange={setTags}
                    placeholder="legal, review, contracts…"
                    ariaLabel="Skill tags"
                  />
                </Field>
                <Field
                  label="Allowed tools"
                  hint="Advisory scope for this skill. Leave empty to use the agent's normal tool access."
                >
                  <TagInput
                    value={allowedTools}
                    onChange={setAllowedTools}
                    placeholder="file.read, web.search…"
                    ariaLabel="Allowed tools"
                  />
                </Field>
              </div>
              <div className="form-grid two">
                <Field label="License" htmlFor="skill-license" hint="Optional, e.g. MIT or Apache-2.0.">
                  <Input
                    id="skill-license"
                    value={license}
                    onChange={(event) => setLicense(event.target.value)}
                    placeholder="MIT"
                  />
                </Field>
                <Field
                  label="Compatibility"
                  htmlFor="skill-compatibility"
                  hint="Optional runtime notes for other Agent Skills clients."
                >
                  <Input
                    id="skill-compatibility"
                    value={compatibility}
                    onChange={(event) => setCompatibility(event.target.value)}
                    placeholder="Requires a workspace with file.read"
                  />
                </Field>
              </div>
              <div>
                <div className="skill-studio-subhead">
                  <div>
                    <span className="eyebrow">Optional metadata</span>
                    <p>Key–value pairs such as author, homepage or source.</p>
                  </div>
                  <Button type="button" size="sm" variant="ghost" icon={Plus} onClick={addMetadataRow}>
                    Add row
                  </Button>
                </div>
                {metadataRows.length === 0 ? (
                  <p className="skill-studio-empty-line">No metadata rows yet.</p>
                ) : (
                  <div className="skill-meta-list">
                    {metadataRows.map((row, index) => (
                      <div className="skill-meta-row" key={index}>
                        <Input
                          aria-label={`Metadata key ${index + 1}`}
                          className="mono"
                          value={row.key}
                          placeholder="key"
                          onChange={(event) => updateMetadataRow(index, 'key', event.target.value)}
                        />
                        <Input
                          aria-label={`Metadata value ${index + 1}`}
                          value={row.value}
                          placeholder="value"
                          onChange={(event) => updateMetadataRow(index, 'value', event.target.value)}
                        />
                        <button
                          type="button"
                          className="icon-action is-danger"
                          aria-label={`Remove metadata key ${row.key || index + 1}`}
                          onClick={() =>
                            setMetadataRows((current) => current.filter((_, rowIndex) => rowIndex !== index))
                          }
                        >
                          <Trash2 size={15} aria-hidden="true" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
              <div className="skill-studio-toggle-row">
                <div>
                  <strong>Enabled</strong>
                  <p>Disabled skills stay in the library but cannot be attached or discovered.</p>
                </div>
                <Toggle checked={enabled} onChange={setEnabled} label="Skill enabled" />
              </div>
            </>
          )}

          {tab === 'instructions' && (
            <>
              <div className="skill-studio-section-head">
                <div>
                  <span className="eyebrow">The playbook</span>
                  <h3>Instructions</h3>
                </div>
                <Badge tone="neutral">{lineCount(instructions)} lines</Badge>
              </div>
              <Callout tone="info" title="Keep the core short and procedural">
                Write the steps, constraints, checks and output format an agent should follow once this
                skill is triggered. Move long examples and domain depth into <code>references/</code> so
                they load only when needed.
              </Callout>
              <Field
                label="Playbook"
                htmlFor="skill-instructions"
                hint="Lead with the outcome, then the method. Reference files by relative path when useful."
              >
                <Textarea
                  id="skill-instructions"
                  className="mono textarea-code skill-studio-playbook"
                  rows={16}
                  value={instructions}
                  onChange={(event) => setInstructions(event.target.value)}
                  placeholder={'1. Read the request and confirm the target file.\n2. Check each clause against the policy...\n3. Return a short verdict, then the evidence.'}
                />
              </Field>
              <div className="skill-studio-editor-meta">
                <span>{lineCount(instructions)} lines</span>
                <span>{instructions.length} characters</span>
                {lineCount(instructions) > 500 && (
                  <span className="skill-studio-warn">Long playbook — consider moving detail to references.</span>
                )}
                <button type="button" className="link-button" onClick={() => setTab('files')}>
                  Manage reference files →
                </button>
              </div>
            </>
          )}

          {tab === 'files' && (
            <>
              <div className="skill-studio-section-head">
                <div>
                  <span className="eyebrow">Skill package</span>
                  <h3>Files</h3>
                </div>
                <Badge tone="neutral">{files.length} files</Badge>
              </div>
              <Callout tone="info" title="A skill folder, not just a prompt">
                Use <code>scripts/</code> for Python entrypoints, <code>references/</code> for longer
                docs and <code>assets/</code> for templates. Relative paths, forward slashes, 256 KB per
                file.
              </Callout>
              <div className="skill-file-layout">
                <aside className="skill-file-list" aria-label="Skill files">
                  <div className="skill-file-list-head">
                    <span>Package files</span>
                    <span className="mono">{files.length}</span>
                  </div>
                  {files.length === 0 ? (
                    <p className="skill-studio-empty-line">No files yet. Add a starter or create one below.</p>
                  ) : (
                    <div className="skill-file-list-scroll">
                      {files.map((file) => {
                        const kind = fileKind(file.path);
                        return (
                          <button
                            key={file.path}
                            type="button"
                            className={cx('skill-file-item', activeFile === file.path && 'is-active')}
                            aria-pressed={activeFile === file.path}
                            onClick={() => {
                              setActiveFile(file.path);
                              setFileView('preview');
                            }}
                            title={file.path}
                          >
                            <span className="skill-file-item-top">
                              <FileCode2 size={14} aria-hidden="true" />
                              <span className={cx('skill-file-kind', `is-${kind.tone}`)}>{kind.label}</span>
                            </span>
                            <code>{file.path}</code>
                          </button>
                        );
                      })}
                    </div>
                  )}
                  <div className="skill-file-add">
                    <label className="sr-only" htmlFor="skill-file-path">
                      New file path
                    </label>
                    <Input
                      id="skill-file-path"
                      className="mono"
                      value={fileDraft}
                      onChange={(event) => {
                        setFileDraft(event.target.value);
                        setFileError(null);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') {
                          event.preventDefault();
                          addFromDraft();
                        }
                      }}
                      placeholder="references/checklist.md"
                    />
                    <Button type="button" variant="secondary" size="sm" icon={Plus} onClick={addFromDraft}>
                      Add
                    </Button>
                  </div>
                  {fileError && <p className="skill-studio-field-error">{fileError}</p>}
                  <div className="skill-file-quick">
                    <input
                      ref={fileInputRef}
                      type="file"
                      className="sr-only"
                      aria-label="Upload a skill file"
                      onChange={uploadFile}
                    />
                    <button
                      type="button"
                      className="skill-file-quick-btn"
                      onClick={() => fileInputRef.current?.click()}
                    >
                      <Upload size={12} aria-hidden="true" /> Upload
                    </button>
                    <button type="button" className="skill-file-quick-btn" onClick={addStarterScript}>
                      + Starter script
                    </button>
                    <button type="button" className="skill-file-quick-btn" onClick={addStarterReference}>
                      + Reference guide
                    </button>
                  </div>
                </aside>
                <div className="skill-file-editor">
                  {active ? (
                    <>
                      <div className="skill-file-editor-head">
                        <div className="skill-file-editor-title">
                          <span className="eyebrow">{showFileEditor ? 'Editing' : 'Preview'}</span>
                          <code>{active.path}</code>
                        </div>
                        <div className="skill-file-editor-tools">
                          <div className="skill-file-view-switch" role="group" aria-label="File view mode">
                            <button
                              type="button"
                              className={cx('skill-file-view-btn', !showFileEditor && 'is-active')}
                              aria-pressed={!showFileEditor}
                              onClick={() => setFileView('preview')}
                            >
                              <Eye size={13} aria-hidden="true" /> Preview
                            </button>
                            {active.encoding !== 'base64' && (
                              <button
                                type="button"
                                className={cx('skill-file-view-btn', showFileEditor && 'is-active')}
                                aria-pressed={showFileEditor}
                                onClick={() => setFileView('edit')}
                              >
                                <PencilLine size={13} aria-hidden="true" /> Edit
                              </button>
                            )}
                          </div>
                          <button
                            type="button"
                            className="icon-action is-danger"
                            aria-label={`Delete ${active.path}`}
                            onClick={() => removeFile(active.path)}
                          >
                            <Trash2 size={15} aria-hidden="true" />
                          </button>
                        </div>
                      </div>
                      {showFileEditor ? (
                        <Textarea
                          aria-label={`Content of ${active.path}`}
                          className="mono textarea-code skill-studio-file"
                          rows={16}
                          spellCheck={false}
                          value={active.content}
                          onChange={(event) => updateFileContent(event.target.value)}
                          placeholder={active.path.endsWith('.md') ? '# Reference\n\nAdd context…' : ''}
                        />
                      ) : (
                        <div className="skill-file-preview-surface">
                          <SkillFilePreview key={active.path} file={active} />
                        </div>
                      )}
                      <div className="skill-studio-editor-meta">
                        <span>{active.encoding === 'base64' ? 'Binary file' : `${lineCount(active.content)} lines`}</span>
                        <span>{skillFileByteSize(active).toLocaleString()} / 262,144 bytes</span>
                        {active.path.startsWith('scripts/') && active.path.endsWith('.py') && (
                          <span>Entrypoint contract: <code>def run(args: dict) → dict</code></span>
                        )}
                      </div>
                    </>
                  ) : (
                    <div className="skill-file-empty">
                      <FolderOpen size={24} aria-hidden="true" />
                      <h4>No file selected</h4>
                      <p>Add a Python script or a reference doc to build the skill package.</p>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}

          {tab === 'execution' && (
            <>
              <div className="skill-studio-section-head">
                <div>
                  <span className="eyebrow">Runtime</span>
                  <h3>How this skill runs</h3>
                </div>
                <Badge tone={mode === 'instructions' ? 'neutral' : 'primary'}>{currentMode.label}</Badge>
              </div>
              <div className="skill-exec-modes" role="radiogroup" aria-label="Skill execution mode">
                {MODES.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      role="radio"
                      aria-checked={mode === item.id}
                      className={cx('skill-exec-mode', mode === item.id && 'is-active')}
                      onClick={() => chooseMode(item.id)}
                    >
                      <span className="skill-exec-mode-top">
                        <span className="skill-exec-mode-icon">
                          <Icon size={16} aria-hidden="true" />
                        </span>
                        <strong>{item.label}</strong>
                      </span>
                      <span className="skill-exec-mode-summary">{item.summary}</span>
                    </button>
                  );
                })}
              </div>

              {mode === 'instructions' && (
                <Callout tone="info" title="Prompt-only skill">
                  Agents receive the instructions when this skill is attached. There is no tool to run
                  and no sandbox process. Perfect for methods, checklists and writing standards.
                </Callout>
              )}

              {mode === 'inline' && (
                <>
                  <Callout tone="warning" title="Inline Python is sandboxed">
                    Runs in a short-lived worker with a 1–30 second limit, an AST allow-list, no network,
                    no filesystem writes and no subprocesses. Imports outside the safe list are rejected.
                    Use a backend handler for anything complex or privileged.
                  </Callout>
                  {pythonFiles.length === 0 ? (
                    <Callout
                      tone="warning"
                      title="No Python entrypoint yet"
                      actions={
                        <Button type="button" size="sm" variant="secondary" icon={Plus} onClick={addStarterScript}>
                          Add starter script
                        </Button>
                      }
                    >
                      Add a <code>scripts/*.py</code> file with a <code>run(args: dict) → dict</code> function.
                    </Callout>
                  ) : (
                    <div className="form-grid two">
                      <Field label="Entrypoint" htmlFor="skill-entrypoint" hint="Must be a scripts/*.py file.">
                        <Select
                          id="skill-entrypoint"
                          value={entrypoint}
                          onChange={(event) => setEntrypoint(event.target.value)}
                        >
                          <option value="">Choose a script…</option>
                          {entrypoint && !pythonFiles.some((file) => file.path === entrypoint) && (
                            <option value={entrypoint}>{entrypoint} (missing)</option>
                          )}
                          {pythonFiles.map((file) => (
                            <option key={file.path} value={file.path}>
                              {file.path}
                            </option>
                          ))}
                        </Select>
                      </Field>
                      <Field label="Timeout (seconds)" htmlFor="skill-timeout" hint="1–30. The process is terminated on timeout.">
                        <Input
                          id="skill-timeout"
                          type="number"
                          min={1}
                          max={30}
                          value={timeout}
                          onChange={(event) => setTimeoutValue(event.target.value)}
                        />
                      </Field>
                    </div>
                  )}
                  <Field
                    label="Input schema"
                    htmlFor="skill-input-schema"
                    hint="JSON Schema object advertised to the agent. The arguments object is passed to run(args)."
                    error={schemaMessage}
                  >
                    <Textarea
                      id="skill-input-schema"
                      className="mono textarea-code skill-studio-schema"
                      rows={9}
                      spellCheck={false}
                      value={schemaText}
                      onChange={(event) => setSchemaText(event.target.value)}
                    />
                  </Field>
                </>
              )}

              {mode === 'handler' && (
                <>
                  <Callout tone="info" title="Handlers are backend code">
                    Handlers are server modules registered in the backend allow-list — the browser
                    cannot upload or edit them. This screen only selects a trusted handler and exposes
                    its schema. Ask engineering to add a handler when a skill needs complex logic.
                  </Callout>
                  {handlersState.loading ? (
                    <p className="skill-studio-empty-line">Loading handlers…</p>
                  ) : handlersState.error ? (
                    <Callout tone="danger" title="Could not load handlers">
                      {handlersState.error}
                    </Callout>
                  ) : handlerItems.length === 0 ? (
                    <Callout tone="warning" title="No handlers registered">
                      Add a Python handler in the backend and restart the server before selecting this
                      execution mode.
                    </Callout>
                  ) : (
                    <>
                      <Field label="Backend handler" htmlFor="skill-handler">
                        <Select
                          id="skill-handler"
                          value={handler}
                          onChange={(event) => chooseHandler(event.target.value)}
                        >
                          <option value="">Choose a handler…</option>
                          {handlerItems.map((item) => (
                            <option key={item.id} value={item.id}>
                              {item.label} ({item.id})
                            </option>
                          ))}
                        </Select>
                      </Field>
                      {selectedHandler && (
                        <div className="skill-handler-card">
                          <div>
                            <span className="eyebrow">Registered handler</span>
                            <strong>{selectedHandler.label}</strong>
                            <p>{selectedHandler.description}</p>
                          </div>
                          <code>{selectedHandler.id}</code>
                          <div className="skill-handler-schema">
                            <span className="eyebrow">Input schema</span>
                            <pre>{prettyJson(selectedHandler.input_schema ?? {})}</pre>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                  <div className="skill-studio-handler-note">
                    <ShieldCheck size={15} aria-hidden="true" />
                    Handler selection is restricted to the allow-list; no arbitrary code is sent from the browser.
                  </div>
                </>
              )}
            </>
          )}

          {tab === 'test' && (
            <>
              <div className="skill-studio-section-head">
                <div>
                  <span className="eyebrow">Draft sandbox</span>
                  <h3>Try it</h3>
                </div>
                <Badge tone={mode === 'instructions' ? 'neutral' : 'primary'}>{currentMode.label}</Badge>
              </div>
              {mode === 'instructions' ? (
                <Callout tone="info" title="Prompt-only skills cannot execute">
                  Switch the Execution tab to Inline Python or a backend handler to run a draft. You can
                  still run checks to validate the skill package.
                </Callout>
              ) : (
                <Callout tone="info" title="Test the draft before saving">
                  The draft is validated and executed in the same sandbox as a saved skill. Nothing is
                  persisted by this test.
                </Callout>
              )}
              <div className="skill-test-layout">
                <div className="skill-test-input">
                  <Field
                    label="Arguments (JSON)"
                    htmlFor="skill-test-args"
                    hint="Must be a JSON object; it becomes the args parameter."
                  >
                    <Textarea
                      id="skill-test-args"
                      className="mono textarea-code"
                      rows={11}
                      spellCheck={false}
                      value={testArgs}
                      onChange={(event) => setTestArgs(event.target.value)}
                    />
                  </Field>
                  <div className="skill-test-actions">
                    <Button
                      type="button"
                      variant="primary"
                      icon={FlaskConical}
                      loading={testBusy}
                      disabled={mode === 'instructions'}
                      onClick={() => void runDraft()}
                    >
                      Run draft
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      icon={ShieldCheck}
                      loading={validateBusy}
                      onClick={() => void validateDraft()}
                    >
                      Run checks
                    </Button>
                    {mode === 'handler' && selectedHandler?.example && (
                      <Button
                        type="button"
                        variant="ghost"
                        onClick={() => setTestArgs(prettyJson(selectedHandler.example))}
                      >
                        Use handler example
                      </Button>
                    )}
                  </div>
                  {schemaMessage && <p className="skill-studio-field-error">{schemaMessage}</p>}
                </div>
                <div className="skill-test-output" aria-live="polite">
                  {testError && (
                    <Callout tone="danger" title="Test error">
                      {testError}
                    </Callout>
                  )}
                  {testResult ? (
                    <div className={cx('skill-run-result', testResult.ok ? 'is-ok' : 'is-bad')}>
                      <div className="skill-run-result-head">
                        {testResult.ok ? (
                          <CheckCircle2 size={16} aria-hidden="true" />
                        ) : (
                          <XCircle size={16} aria-hidden="true" />
                        )}
                        <strong>{testResult.ok ? 'Run succeeded' : 'Run failed'}</strong>
                        {typeof testResult.duration_ms === 'number' && (
                          <span>{testResult.duration_ms} ms</span>
                        )}
                        {testResult.code && <code>{testResult.code}</code>}
                      </div>
                      {testResult.error && <p className="skill-run-error">{testResult.error}</p>}
                      {testResult.ok && (
                        <div className="skill-run-block">
                          <span className="eyebrow">Result</span>
                          <pre>{prettyJson(testResult.result)}</pre>
                        </div>
                      )}
                      {testResult.logs && (
                        <div className="skill-run-block">
                          <span className="eyebrow">Logs</span>
                          <pre>{testResult.logs}</pre>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="skill-test-empty">
                      <FlaskConical size={22} aria-hidden="true" />
                      <p>Run the draft to see its result and logs here.</p>
                    </div>
                  )}
                </div>
              </div>
              {validation && (
                <div className={cx('skill-validation-result', validation.valid === false ? 'is-bad' : 'is-ok')}>
                  <div className="skill-validation-head">
                    <strong>Checks</strong>
                    <Badge tone={validation.valid === false ? 'danger' : 'success'}>
                      {validation.valid === false ? `${validation.errors?.length ?? 0} error(s)` : 'Valid'}
                    </Badge>
                    {issueCount > 0 && <span>{issueCount} item(s) to review</span>}
                  </div>
                  {allIssues.length === 0 ? (
                    <p className="skill-studio-empty-line">No issues found. The skill package is valid.</p>
                  ) : (
                    <ul className="skill-validation-list">
                      {allIssues.map((issue, index) => (
                        <li key={index} className={cx('skill-validation-item', `is-${issueTone(issue)}`)}>
                          {issueTone(issue) === 'warning' ? (
                            <span className="skill-validation-dot" aria-hidden="true" />
                          ) : (
                            <XCircle size={14} aria-hidden="true" />
                          )}
                          <span>{issueText(issue)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </form>
    </Modal>
  );
}
