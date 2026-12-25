import { useId, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { Bot, Check, Cpu, Loader2, Palette, Save, Settings2, ShieldCheck, Sparkles, Wrench } from 'lucide-react';
import type { Agent, AgentInput, Collection, QualityGate, Skill, Tool } from '../api/types';
import { errorMessage } from '../api/client';
import { useApi } from '../lib/hooks';
import { cx } from '../lib/format';
import { useSystem } from '../state/AppState';
import {
  Avatar,
  Button,
  Callout,
  Field,
  Input,
  Select,
  TagInput,
  Textarea,
  Toggle,
} from './ui';

const AVATAR_COLORS = ['#8b5cf6', '#6366f1', '#0ea5e9', '#14b8a6', '#22c55e', '#f59e0b', '#f97316', '#ec4899', '#ef4444', '#a8a29e'];
const DEFAULT_CATEGORIES = ['general', 'research', 'content', 'engineering', 'design', 'analysis', 'operations', 'product'];

function asStringList(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}

function initialQualityEnabled(value: QualityGate | undefined): boolean {
  if (!value) return false;
  if (value.enabled === false) return false;
  return value.enabled === true || Object.keys(value).some((key) => key !== 'enabled');
}

interface AgentFormProps {
  initial?: Agent | null;
  categories?: string[];
  submitLabel?: string;
  onCancel?: () => void;
  onSubmit: (input: AgentInput) => Promise<void>;
}

export default function AgentForm({ initial = null, categories = [], submitLabel = 'Save agent', onCancel, onSubmit }: AgentFormProps) {
  const system = useSystem();
  const uid = useId();
  const isEdit = Boolean(initial?.id);
  const engineStatus = system.status?.agent_engine;
  const copilotEngine = engineStatus?.id === 'copilot';

  const [name, setName] = useState(initial?.name ?? '');
  const [slug, setSlug] = useState(initial?.slug ?? '');
  const [role, setRole] = useState(initial?.role ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');
  const [category, setCategory] = useState(initial?.category ?? 'general');
  const [harness, setHarness] = useState<AgentInput['harness']>(initial?.harness ?? 'native');
  const [tags, setTags] = useState<string[]>(initial?.tags ?? []);
  const [enabled, setEnabled] = useState(initial?.enabled !== false);
  const [avatarColor, setAvatarColor] = useState(initial?.avatar?.color || AVATAR_COLORS[0]);

  const [personaStyle, setPersonaStyle] = useState(initial?.persona?.style ?? '');
  const [principles, setPrinciples] = useState<string[]>(initial?.persona?.principles ?? []);
  const [systemPrompt, setSystemPrompt] = useState(initial?.system_prompt ?? '');
  const [modelProfile, setModelProfile] = useState(initial?.model_profile ?? '');
  const [fallbackProfiles, setFallbackProfiles] = useState<string[]>(initial?.fallback_profiles ?? []);
  const [copilotModel, setCopilotModel] = useState(initial?.copilot_model ?? engineStatus?.default_model ?? '');
  const [copilotEffort, setCopilotEffort] = useState(
    initial?.copilot_reasoning_effort ?? engineStatus?.default_reasoning_effort ?? '',
  );
  const [copilotContextTier, setCopilotContextTier] = useState(
    initial?.copilot_context_tier ?? engineStatus?.default_context_tier ?? '',
  );

  const [skills, setSkills] = useState<string[]>(initial?.skills ?? []);
  const [tools, setTools] = useState<string[]>(initial?.tools ?? []);

  const [maxSteps, setMaxSteps] = useState(initial?.execution_policy?.max_steps != null ? String(initial.execution_policy.max_steps) : '');
  const [maxToolCalls, setMaxToolCalls] = useState(
    initial?.execution_policy?.max_tool_calls != null ? String(initial.execution_policy.max_tool_calls) : '',
  );
  const [timeoutSeconds, setTimeoutSeconds] = useState(
    initial?.execution_policy?.timeout_seconds != null ? String(initial.execution_policy.timeout_seconds) : '',
  );

  const initialMemory = initial?.memory_policy ?? { context_window: 'last_steps', include_run_summary: true, max_chars: 4000 };
  const [memoryEnabled, setMemoryEnabled] = useState(initialMemory.enabled !== false);
  const [memoryNamespace, setMemoryNamespace] = useState(initialMemory.namespace ?? '');
  const [memoryRetention, setMemoryRetention] = useState(
    initialMemory.retention != null ? String(initialMemory.retention) : '',
  );
  const [memoryRecallLimit, setMemoryRecallLimit] = useState(
    initialMemory.recall_limit != null ? String(initialMemory.recall_limit) : '',
  );
  const [memoryMaxChars, setMemoryMaxChars] = useState(
    initialMemory.max_chars != null ? String(initialMemory.max_chars) : '',
  );

  const initialQuality = initial?.quality_gate ?? {};
  const [qualityEnabled, setQualityEnabled] = useState(initialQualityEnabled(initial?.quality_gate));
  const [qualityAttempts, setQualityAttempts] = useState(
    initialQuality.max_attempts != null ? String(initialQuality.max_attempts) : '',
  );
  const [qualityMinWords, setQualityMinWords] = useState(
    initialQuality.min_words != null ? String(initialQuality.min_words) : '',
  );
  const [qualityMinChars, setQualityMinChars] = useState(
    initialQuality.min_chars != null ? String(initialQuality.min_chars) : '',
  );
  const [qualityRequiredTerms, setQualityRequiredTerms] = useState<string[]>(asStringList(initialQuality.required_terms));
  const [qualityRequiredAny, setQualityRequiredAny] = useState<string[]>(asStringList(initialQuality.required_any));
  const [qualityMustNotContain, setQualityMustNotContain] = useState<string[]>(
    asStringList(initialQuality.must_not_contain),
  );
  const [qualityRevisionHint, setQualityRevisionHint] = useState(
    typeof initialQuality.revision_hint === 'string' ? initialQuality.revision_hint : '',
  );

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const skillsApi = useApi<Collection<Skill>>('/skills?limit=200');
  const toolsApi = useApi<Collection<Tool>>('/tools?limit=200');

  const availableSkills = skillsApi.data?.items ?? [];
  const availableTools = toolsApi.data?.items ?? [];
  const skillSlugSet = useMemo(() => new Set(availableSkills.map((skill) => skill.slug || skill.id)), [availableSkills]);
  const toolSlugSet = useMemo(() => new Set(availableTools.map((tool) => tool.slug || tool.id)), [availableTools]);

  const customSkills = skills.filter((skill) => !skillSlugSet.has(skill));
  const customTools = tools.filter((tool) => !toolSlugSet.has(tool));
  const pickedSkills = skills.filter((skill) => skillSlugSet.has(skill));
  const pickedTools = tools.filter((tool) => toolSlugSet.has(tool));

  const categoryOptions = useMemo(() => {
    const set = new Set<string>([...DEFAULT_CATEGORIES, ...categories, category].filter(Boolean));
    return [...set];
  }, [categories, category]);

  const profileOptions = useMemo(() => {
    const set = new Set<string>();
    for (const profile of system.profiles) {
      if (profile.id) set.add(profile.id);
    }
    if (modelProfile) set.add(modelProfile);
    return [...set];
  }, [system.profiles, modelProfile]);

  const copilotModelOptions = useMemo(() => {
    const set = new Set<string>(engineStatus?.model_options ?? []);
    if (copilotModel.trim()) set.add(copilotModel.trim());
    if (engineStatus?.default_model) set.add(engineStatus.default_model);
    return [...set];
  }, [engineStatus, copilotModel]);

  const toggleIn = (list: string[], value: string, checked: boolean) =>
    checked ? (list.includes(value) ? list : [...list, value]) : list.filter((item) => item !== value);

  const parseCount = (raw: string, label: string): number | undefined => {
    if (!raw.trim()) return undefined;
    const n = Number(raw);
    if (!Number.isFinite(n) || !Number.isInteger(n) || n < 0) {
      throw new Error(`${label} must be a non-negative whole number.`);
    }
    return n;
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (!name.trim()) {
      setError('Give this agent a name.');
      return;
    }
    if (slug.trim() && !/^[a-z0-9][a-z0-9_-]*$/.test(slug.trim())) {
      setError('Slug may only contain lowercase letters, numbers, hyphens and underscores.');
      return;
    }
    if (copilotEngine) {
      if (engineStatus?.requires_model && !copilotModel.trim() && !engineStatus?.default_model) {
        setError('Choose a Copilot model for this agent (or set runtime.copilot.default_model).');
        return;
      }
      if (
        copilotModel.trim().toLowerCase() !== 'auto' &&
        !copilotEffort.trim() &&
        !engineStatus?.default_reasoning_effort
      ) {
        setError('Choose a Copilot reasoning effort for this agent.');
        return;
      }
    }
    let parsedSteps: number | undefined;
    let parsedCalls: number | undefined;
    let parsedTimeout: number | undefined;
    let parsedMemoryRetention: number | undefined;
    let parsedMemoryRecallLimit: number | undefined;
    let parsedMemoryMaxChars: number | undefined;
    let parsedQualityAttempts: number | undefined;
    let parsedQualityMinWords: number | undefined;
    let parsedQualityMinChars: number | undefined;
    try {
      parsedSteps = parseCount(maxSteps, 'Max steps');
      parsedCalls = parseCount(maxToolCalls, 'Max tool calls');
      parsedTimeout = parseCount(timeoutSeconds, 'Timeout');
      parsedMemoryRetention = parseCount(memoryRetention, 'Memory retention');
      parsedMemoryRecallLimit = parseCount(memoryRecallLimit, 'Memory recall limit');
      parsedMemoryMaxChars = parseCount(memoryMaxChars, 'Memory character budget');
      parsedQualityAttempts = parseCount(qualityAttempts, 'Quality-gate attempts');
      parsedQualityMinWords = parseCount(qualityMinWords, 'Minimum words');
      parsedQualityMinChars = parseCount(qualityMinChars, 'Minimum characters');
    } catch (err) {
      setError(errorMessage(err));
      return;
    }

    const execution_policy: Record<string, number> = {};
    if (parsedSteps !== undefined) execution_policy.max_steps = parsedSteps;
    if (parsedCalls !== undefined) execution_policy.max_tool_calls = parsedCalls;
    if (parsedTimeout !== undefined) execution_policy.timeout_seconds = parsedTimeout;

    const memory_policy: Record<string, unknown> = { ...initialMemory };
    memory_policy.enabled = memoryEnabled;
    if (memoryNamespace.trim()) memory_policy.namespace = memoryNamespace.trim();
    else delete memory_policy.namespace;
    if (parsedMemoryRetention !== undefined) memory_policy.retention = parsedMemoryRetention;
    else delete memory_policy.retention;
    if (parsedMemoryRecallLimit !== undefined) memory_policy.recall_limit = parsedMemoryRecallLimit;
    else delete memory_policy.recall_limit;
    if (parsedMemoryMaxChars !== undefined) memory_policy.max_chars = parsedMemoryMaxChars;
    else delete memory_policy.max_chars;

    const quality_gate: QualityGate = { ...initialQuality };
    if (qualityEnabled) {
      quality_gate.enabled = true;
      if (parsedQualityAttempts !== undefined) quality_gate.max_attempts = parsedQualityAttempts;
      else delete quality_gate.max_attempts;
      if (parsedQualityMinWords !== undefined) quality_gate.min_words = parsedQualityMinWords;
      else delete quality_gate.min_words;
      if (parsedQualityMinChars !== undefined) quality_gate.min_chars = parsedQualityMinChars;
      else delete quality_gate.min_chars;
      quality_gate.required_terms = qualityRequiredTerms;
      quality_gate.required_any = qualityRequiredAny;
      quality_gate.must_not_contain = qualityMustNotContain;
      if (qualityRevisionHint.trim()) quality_gate.revision_hint = qualityRevisionHint.trim();
      else delete quality_gate.revision_hint;
    } else if (initial?.quality_gate && Object.keys(initial.quality_gate).length > 0) {
      quality_gate.enabled = false;
    }

    const input: AgentInput = {
      name: name.trim(),
      slug: slug.trim(),
      role: role.trim(),
      description: description.trim(),
      category: category.trim() || 'general',
      harness: harness ?? 'native',
      persona: { ...(initial?.persona ?? {}), style: personaStyle.trim(), principles },
      system_prompt: systemPrompt,
      model_profile: modelProfile.trim() || 'default_reasoning',
      fallback_profiles: fallbackProfiles.map((item) => item.trim()).filter(Boolean),
      ...(copilotEngine
        ? {
            copilot_model: copilotModel.trim() || undefined,
            copilot_reasoning_effort: copilotModel.trim().toLowerCase() === 'auto' ? '' : copilotEffort.trim(),
            copilot_context_tier: copilotContextTier.trim(),
          }
        : {}),
      skills,
      tools,
      execution_policy: execution_policy as AgentInput['execution_policy'],
      enabled,
      tags,
      avatar: { ...(initial?.avatar ?? {}), color: avatarColor, icon: initial?.avatar?.icon },
      memory_policy: memory_policy as AgentInput['memory_policy'],
      quality_gate,
      ...(initial
        ? {
            context_policy: initial.context_policy,
            tool_policy: initial.tool_policy,
            output_schema: initial.output_schema ?? null,
          }
        : {}),
    };

    setBusy(true);
    try {
      await onSubmit(input);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="agent-form form-stack" onSubmit={handleSubmit} noValidate>
      {error ? (
        <Callout tone="danger" title="Could not save this agent">
          {error}
        </Callout>
      ) : null}

      <section className="form-section">
        <header className="form-section-head">
          <span className="form-section-icon">
            <Bot size={15} aria-hidden="true" />
          </span>
          <div>
            <h3>Identity</h3>
            <p>Who this teammate is and how they appear across Crewvane.</p>
          </div>
        </header>

        <div className="agent-identity-preview">
          <Avatar name={name || 'New agent'} color={avatarColor} size="lg" />
          <div>
            <div className="agent-preview-name">{name || 'Unnamed agent'}</div>
            <div className="agent-preview-role">{role || category || 'AI teammate'}</div>
          </div>
        </div>

        <div className="form-grid cols-2">
          <Field label="Name" htmlFor={`${uid}-name`} required hint="Shown on cards, runs and team rosters.">
            <Input
              id={`${uid}-name`}
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Mira — Research Lead"
              autoComplete="off"
            />
          </Field>
          <Field label="Slug" htmlFor={`${uid}-slug`} hint="Optional stable handle, e.g. mira-research. Lowercase letters, numbers, hyphens.">
            <Input
              id={`${uid}-slug`}
              value={slug}
              onChange={(event) => setSlug(event.target.value)}
              placeholder="mira-research"
              autoComplete="off"
              spellCheck={false}
              className="mono"
            />
          </Field>
          <Field label="Role" htmlFor={`${uid}-role`} hint="The job title this agent plays on a team.">
            <Input
              id={`${uid}-role`}
              value={role}
              onChange={(event) => setRole(event.target.value)}
              placeholder="e.g. Research Lead"
              autoComplete="off"
            />
          </Field>
          <Field label="Category" htmlFor={`${uid}-category`} hint="Used for grouping and filtering.">
            <>
              <Input
                id={`${uid}-category`}
                list={`${uid}-categories`}
                value={category}
                onChange={(event) => setCategory(event.target.value)}
                placeholder="general"
                autoComplete="off"
              />
              <datalist id={`${uid}-categories`}>
                {categoryOptions.map((item) => (
                  <option key={item} value={item} />
                ))}
              </datalist>
            </>
          </Field>
        </div>

        <Field label="Description" htmlFor={`${uid}-description`} hint="One or two sentences on what this agent is for and when to reach for them.">
          <Textarea
            id={`${uid}-description`}
            rows={2}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="e.g. Turns rough briefs into crisp research plans with sources and open questions."
          />
        </Field>

        <div className="form-grid cols-2">
          <Field label="Tags" htmlFor={`${uid}-tags`} hint="Press Enter or comma to add. Used for filtering and discovery.">
            <TagInput id={`${uid}-tags`} value={tags} onChange={setTags} placeholder="research, launch, strategy" ariaLabel="Agent tags" />
          </Field>
          <Field label="Avatar color" hint="A signature accent for this teammate.">
            <div className="color-field">
              <span className="avatar-color-preview" style={{ background: avatarColor }} aria-hidden="true">
                <Palette size={14} />
              </span>
              <div className="swatch-row" role="group" aria-label="Avatar color presets">
                {AVATAR_COLORS.map((color) => (
                  <button
                    key={color}
                    type="button"
                    className={cx('swatch', avatarColor.toLowerCase() === color.toLowerCase() && 'is-selected')}
                    style={{ background: color }}
                    onClick={() => setAvatarColor(color)}
                    aria-label={`Use avatar color ${color}`}
                    aria-pressed={avatarColor.toLowerCase() === color.toLowerCase()}
                  >
                    {avatarColor.toLowerCase() === color.toLowerCase() ? <Check size={11} aria-hidden="true" /> : null}
                  </button>
                ))}
              </div>
              <label className="color-native">
                <span>Custom</span>
                <input
                  type="color"
                  value={/^#[0-9a-fA-F]{6}$/.test(avatarColor) ? avatarColor : '#8b5cf6'}
                  onChange={(event) => setAvatarColor(event.target.value)}
                  aria-label="Custom avatar color"
                />
              </label>
            </div>
          </Field>
        </div>

        <div className="toggle-row">
          <Toggle checked={enabled} onChange={setEnabled} label="Agent enabled" id={`${uid}-enabled`} />
          <div>
            <label htmlFor={`${uid}-enabled`} className="toggle-title">
              Enabled
            </label>
            <p className="field-note">Disabled agents stay in your workspace but cannot be picked for new runs or teams.</p>
          </div>
        </div>
      </section>

      <section className="form-section">
        <header className="form-section-head">
          <span className="form-section-icon">
            <Sparkles size={15} aria-hidden="true" />
          </span>
          <div>
            <h3>Personality &amp; instructions</h3>
            <p>How the agent thinks, talks and behaves when it is briefed.</p>
          </div>
        </header>

        <div className="form-grid cols-2">
          <Field label="Persona style" htmlFor={`${uid}-style`} hint="e.g. Calm, rigorous, evidence-first. Asks one sharp question at a time.">
            <Input
              id={`${uid}-style`}
              value={personaStyle}
              onChange={(event) => setPersonaStyle(event.target.value)}
              placeholder="Rigorous, concise, evidence-first"
            />
          </Field>
          <Field label="Principles" htmlFor={`${uid}-principles`} hint="Operating rules the agent should always honour. Enter to add.">
            <TagInput
              id={`${uid}-principles`}
              value={principles}
              onChange={setPrinciples}
              placeholder="Cite assumptions, Prefer specifics"
              ariaLabel="Agent principles"
            />
          </Field>
        </div>

        <Field
          label="System prompt"
          htmlFor={`${uid}-prompt`}
          hint="The standing brief for every task. Describe the role, the process and what a great output looks like."
        >
          <Textarea
            id={`${uid}-prompt`}
            rows={8}
            value={systemPrompt}
            onChange={(event) => setSystemPrompt(event.target.value)}
            placeholder="You are a careful research lead. Before answering, identify the audience, the decision and the evidence needed…"
            spellCheck={false}
          />
        </Field>
      </section>

      <section className="form-section">
        <header className="form-section-head">
          <span className="form-section-icon">
            <Wrench size={15} aria-hidden="true" />
          </span>
          <div>
            <h3>Capabilities</h3>
            <p>
              {copilotEngine
                ? 'Choose the Copilot CLI model and the skills and tools this agent may use.'
                : 'Choose the model profile, skills and tools this agent may use.'}
            </p>
          </div>
        </header>

        {copilotEngine ? (
          <div className="copilot-agent-fields">
            <Callout tone={engineStatus?.available === false ? 'warning' : 'info'} title="GitHub Copilot CLI engine is active">
              {engineStatus?.available === false
                ? 'The Copilot CLI was not found on the server. Install it or set runtime.copilot.executable.'
                : 'Every agent call runs through the local Copilot CLI. The model and effort below are passed as CLI flags; workflow nodes can override them.'}
            </Callout>
            <div className="form-grid cols-2">
              <Field
                label="Copilot model"
                htmlFor={`${uid}-copilot-model`}
                required={engineStatus?.requires_model !== false}
                hint="The Copilot model passed to --model. Model availability is governed by your Copilot subscription."
              >
                <>
                  <Input
                    id={`${uid}-copilot-model`}
                    list={`${uid}-copilot-models`}
                    value={copilotModel}
                    onChange={(event) => setCopilotModel(event.target.value)}
                    placeholder={engineStatus?.default_model || 'e.g. auto or a model id'}
                    autoComplete="off"
                    spellCheck={false}
                    className="mono"
                  />
                  <datalist id={`${uid}-copilot-models`}>
                    {copilotModelOptions.map((item) => (
                      <option key={item} value={item} />
                    ))}
                  </datalist>
                </>
              </Field>
              <Field
                label="Reasoning effort"
                htmlFor={`${uid}-copilot-effort`}
                required={copilotModel.trim().toLowerCase() !== 'auto'}
                hint="Passed as --reasoning-effort. Copilot's auto model chooses its own effort; no effort flag is sent for auto."
              >
                <Select
                  id={`${uid}-copilot-effort`}
                  value={copilotEffort}
                  onChange={(event) => setCopilotEffort(event.target.value)}
                  disabled={copilotModel.trim().toLowerCase() === 'auto'}
                >
                  <option value="">
                    {engineStatus?.default_reasoning_effort
                      ? `Platform default (${engineStatus.default_reasoning_effort})`
                      : 'Choose effort…'}
                  </option>
                  {(engineStatus?.reasoning_efforts ?? []).map((item) => (
                    <option key={item} value={item}>
                      {item}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <Field
              label="Context tier"
              htmlFor={`${uid}-copilot-context`}
              hint="Optional --context tier for this agent. Leave at platform default unless the task needs a longer context."
            >
              <Select
                id={`${uid}-copilot-context`}
                value={copilotContextTier}
                onChange={(event) => setCopilotContextTier(event.target.value)}
              >
                <option value="">
                  {engineStatus?.default_context_tier
                    ? `Platform default (${engineStatus.default_context_tier})`
                    : 'Platform default'}
                </option>
                {(engineStatus?.context_tiers ?? ['default', 'long_context']).map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </Select>
            </Field>
            <p className="field-note copilot-agent-note">
              <Cpu size={13} aria-hidden="true" /> Copilot CLI executes its own tools in the current App scope; the native
              execution harness and model-profile fallbacks are not used while this engine is selected.
            </p>
          </div>
        ) : (
          <>
        <Field label="Model profile" htmlFor={`${uid}-model`} hint="Leave empty to inherit the platform default. Profiles are defined by the backend.">
          <>
            <Input
              id={`${uid}-model`}
              list={`${uid}-profiles`}
              value={modelProfile}
              onChange={(event) => setModelProfile(event.target.value)}
              placeholder="default_reasoning"
              autoComplete="off"
              spellCheck={false}
              className="mono"
            />
            <datalist id={`${uid}-profiles`}>
              {profileOptions.map((item) => {
                const profile = system.profiles.find((entry) => entry.id === item);
                return <option key={item} value={item} label={profile?.label || profile?.model || item} />;
              })}
            </datalist>
          </>
        </Field>

        <Field
          label="Fallback model profiles"
          htmlFor={`${uid}-fallback-profiles`}
          hint="Tried in order when the primary profile is unavailable or over budget. Enter profile ids and press Enter."
        >
          <TagInput
            id={`${uid}-fallback-profiles`}
            value={fallbackProfiles}
            onChange={setFallbackProfiles}
            placeholder="e.g. default_fast, local_creative"
            ariaLabel="Fallback model profiles"
          />
        </Field>
        <Field
          label="Execution harness"
          htmlFor={`${uid}-harness`}
          hint="Native is the built-in model/tool loop. Deep Agents runs this same agent through the LangGraph-based Deep Agents runtime with the same tool policy, approvals and audit trail."
        >
          <Select
            id={`${uid}-harness`}
            value={harness ?? 'native'}
            onChange={(event) => setHarness(event.target.value as AgentInput['harness'])}
          >
            <option value="native">Native loop</option>
            <option value="deep_agents">Deep Agents runtime</option>
          </Select>
        </Field>
          </>
        )}

        <div className="pick-grid">
          <div>
            <div className="pick-head">
              <div>
                <div className="pick-title">Skills</div>
                <div className="field-note">
                  {pickedSkills.length > 0 ? `${pickedSkills.length} selected` : 'None selected'} — reusable playbooks this agent can bring to a task.
                </div>
              </div>
              {skillsApi.loading ? <Loader2 size={14} className="spin" aria-hidden="true" /> : null}
            </div>
            {skillsApi.error ? (
              <Callout tone="warning">Could not load skills: {skillsApi.error}</Callout>
            ) : availableSkills.length === 0 && !skillsApi.loading ? (
              <p className="muted-note muted-note-sm">No skills exist yet. Add them below or create them under Tools &amp; Skills.</p>
            ) : (
              <div className="pick-list" role="group" aria-label="Skills">
                {availableSkills.map((skill) => {
                  const value = skill.slug || skill.id;
                  const checked = skills.includes(value);
                  return (
                    <label key={skill.id} className={cx('pick-item', checked && 'is-checked')}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(event) => setSkills(toggleIn(skills, value, event.target.checked))}
                      />
                      <span className="pick-item-check" aria-hidden="true">
                        {checked ? <Check size={11} /> : null}
                      </span>
                      <span className="pick-item-text">
                        <span className="pick-item-label">{skill.name || value}</span>
                        {skill.category ? <span className="pick-item-sub">{skill.category}</span> : null}
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
            <Field
              label="Additional skill slugs"
              htmlFor={`${uid}-custom-skills`}
              hint="Not in the list? Type a slug and press Enter. It will be validated when the agent is saved."
            >
              <TagInput
                id={`${uid}-custom-skills`}
                value={customSkills}
                onChange={(next) => setSkills([...pickedSkills, ...next])}
                placeholder="custom-skill-slug"
                ariaLabel="Additional skill slugs"
              />
            </Field>
          </div>

          <div>
            <div className="pick-head">
              <div>
                <div className="pick-title">Tools</div>
                <div className="field-note">
                  {pickedTools.length > 0 ? `${pickedTools.length} selected` : 'None selected'} — callable capabilities, subject to tool policy and approval.
                </div>
              </div>
              {toolsApi.loading ? <Loader2 size={14} className="spin" aria-hidden="true" /> : null}
            </div>
            {toolsApi.error ? (
              <Callout tone="warning">Could not load tools: {toolsApi.error}</Callout>
            ) : availableTools.length === 0 && !toolsApi.loading ? (
              <p className="muted-note muted-note-sm">No tools exist yet. Add them below or create them under Tools &amp; Skills.</p>
            ) : (
              <div className="pick-list" role="group" aria-label="Tools">
                {availableTools.map((tool) => {
                  const value = tool.slug || tool.id;
                  const checked = tools.includes(value);
                  return (
                    <label key={tool.id} className={cx('pick-item', checked && 'is-checked')}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(event) => setTools(toggleIn(tools, value, event.target.checked))}
                      />
                      <span className="pick-item-check" aria-hidden="true">
                        {checked ? <Check size={11} /> : null}
                      </span>
                      <span className="pick-item-text">
                        <span className="pick-item-label">{tool.name || value}</span>
                        <span className="pick-item-sub">{tool.category || 'tool'}{tool.permission ? ` · ${tool.permission}` : ''}</span>
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
            <Field
              label="Additional tool slugs"
              htmlFor={`${uid}-custom-tools`}
              hint="Not in the list? Type a slug and press Enter. It will be validated when the agent is saved."
            >
              <TagInput
                id={`${uid}-custom-tools`}
                value={customTools}
                onChange={(next) => setTools([...pickedTools, ...next])}
                placeholder="custom-tool-slug"
                ariaLabel="Additional tool slugs"
              />
            </Field>
          </div>
        </div>
      </section>

      <section className="form-section">
        <header className="form-section-head">
          <span className="form-section-icon">
            <ShieldCheck size={15} aria-hidden="true" />
          </span>
          <div>
            <h3>Reliability &amp; memory</h3>
            <p>Cross-run recall and an automatic quality gate that can ask the agent to revise its answer.</p>
          </div>
        </header>

        <div className="toggle-row">
          <Toggle checked={memoryEnabled} onChange={setMemoryEnabled} label="Use cross-run memory" id={`${uid}-memory-enabled`} />
          <div>
            <label htmlFor={`${uid}-memory-enabled`} className="toggle-title">
              Use cross-run memory
            </label>
            <p className="field-note">When a namespace is set, successful outputs are remembered and recalled into later runs of this agent. Leave the namespace empty to stay stateless.</p>
          </div>
        </div>

        <div className="form-grid cols-2">
          <Field label="Memory namespace" htmlFor={`${uid}-memory-namespace`} hint="A shared label, e.g. product-research. Use the same namespace on agents that should share recall.">
            <Input
              id={`${uid}-memory-namespace`}
              value={memoryNamespace}
              onChange={(event) => setMemoryNamespace(event.target.value)}
              placeholder="stateless"
              autoComplete="off"
              spellCheck={false}
              className="mono"
              disabled={!memoryEnabled}
            />
          </Field>
          <Field label="Recall limit" htmlFor={`${uid}-memory-recall`} hint="Maximum memories recalled per run (1–50).">
            <Input
              id={`${uid}-memory-recall`}
              type="number"
              min={1}
              max={50}
              step={1}
              value={memoryRecallLimit}
              onChange={(event) => setMemoryRecallLimit(event.target.value)}
              placeholder="Default (5)"
              disabled={!memoryEnabled}
            />
          </Field>
          <Field label="Retention" htmlFor={`${uid}-memory-retention`} hint="How many outputs to keep for this namespace (1–200).">
            <Input
              id={`${uid}-memory-retention`}
              type="number"
              min={1}
              max={200}
              step={1}
              value={memoryRetention}
              onChange={(event) => setMemoryRetention(event.target.value)}
              placeholder="Default (20)"
              disabled={!memoryEnabled}
            />
          </Field>
          <Field label="Memory character budget" htmlFor={`${uid}-memory-chars`} hint="Upper bound on recalled text per run and on each remembered output.">
            <Input
              id={`${uid}-memory-chars`}
              type="number"
              min={500}
              max={20000}
              step={500}
              value={memoryMaxChars}
              onChange={(event) => setMemoryMaxChars(event.target.value)}
              placeholder="Default (4000)"
              disabled={!memoryEnabled}
            />
          </Field>
        </div>

        <div className="toggle-row">
          <Toggle checked={qualityEnabled} onChange={setQualityEnabled} label="Enable quality gate" id={`${uid}-quality-enabled`} />
          <div>
            <label htmlFor={`${uid}-quality-enabled`} className="toggle-title">
              Enable quality gate
            </label>
            <p className="field-note">Check the final answer against deterministic criteria. Failed checks prompt the agent to revise, up to the attempt limit.</p>
          </div>
        </div>

        {qualityEnabled ? (
          <>
            <div className="form-grid cols-3">
              <Field label="Max quality attempts" htmlFor={`${uid}-quality-attempts`} hint="Total answer attempts including the first (1–5).">
                <Input
                  id={`${uid}-quality-attempts`}
                  type="number"
                  min={1}
                  max={5}
                  step={1}
                  value={qualityAttempts}
                  onChange={(event) => setQualityAttempts(event.target.value)}
                  placeholder="Default (2)"
                />
              </Field>
              <Field label="Minimum words" htmlFor={`${uid}-quality-words`} hint="A minimum length for the final answer.">
                <Input
                  id={`${uid}-quality-words`}
                  type="number"
                  min={0}
                  step={10}
                  value={qualityMinWords}
                  onChange={(event) => setQualityMinWords(event.target.value)}
                  placeholder="No minimum"
                />
              </Field>
              <Field label="Minimum characters" htmlFor={`${uid}-quality-chars`} hint="A minimum character count for the final answer.">
                <Input
                  id={`${uid}-quality-chars`}
                  type="number"
                  min={0}
                  step={100}
                  value={qualityMinChars}
                  onChange={(event) => setQualityMinChars(event.target.value)}
                  placeholder="No minimum"
                />
              </Field>
            </div>

            <div className="form-grid cols-2">
              <Field label="Required terms" htmlFor={`${uid}-quality-terms`} hint="Every term must appear in the final answer. Press Enter to add.">
                <TagInput
                  id={`${uid}-quality-terms`}
                  value={qualityRequiredTerms}
                  onChange={setQualityRequiredTerms}
                  placeholder="e.g. recommendation, risk"
                  ariaLabel="Required quality terms"
                />
              </Field>
              <Field label="At least one of" htmlFor={`${uid}-quality-any`} hint="At least one of these alternatives must appear. Press Enter to add.">
                <TagInput
                  id={`${uid}-quality-any`}
                  value={qualityRequiredAny}
                  onChange={setQualityRequiredAny}
                  placeholder="e.g. next step, next action"
                  ariaLabel="Required quality alternatives"
                />
              </Field>
              <Field label="Forbidden phrases" htmlFor={`${uid}-quality-forbidden`} hint="The final answer fails if it contains any of these phrases.">
                <TagInput
                  id={`${uid}-quality-forbidden`}
                  value={qualityMustNotContain}
                  onChange={setQualityMustNotContain}
                  placeholder="e.g. as an AI language model"
                  ariaLabel="Forbidden quality phrases"
                />
              </Field>
              <Field label="Revision hint" htmlFor={`${uid}-quality-hint`} hint="Optional guidance sent with a revision request.">
                <Input
                  id={`${uid}-quality-hint`}
                  value={qualityRevisionHint}
                  onChange={(event) => setQualityRevisionHint(event.target.value)}
                  placeholder="Be concrete and cite the checklist."
                />
              </Field>
            </div>
          </>
        ) : null}
      </section>

      <section className="form-section">
        <header className="form-section-head">
          <span className="form-section-icon">
            <Settings2 size={15} aria-hidden="true" />
          </span>
          <div>
            <h3>Execution policy</h3>
            <p>Guardrails for each run. Leave a field empty to use the platform default.</p>
          </div>
        </header>
        <div className="form-grid cols-3">
          <Field label="Max steps" htmlFor={`${uid}-steps`} hint="Reasoning/tool loop ceiling.">
            <Input
              id={`${uid}-steps`}
              type="number"
              min={0}
              step={1}
              inputMode="numeric"
              value={maxSteps}
              onChange={(event) => setMaxSteps(event.target.value)}
              placeholder="Default"
            />
          </Field>
          <Field label="Max tool calls" htmlFor={`${uid}-calls`} hint="Total tool invocations allowed.">
            <Input
              id={`${uid}-calls`}
              type="number"
              min={0}
              step={1}
              inputMode="numeric"
              value={maxToolCalls}
              onChange={(event) => setMaxToolCalls(event.target.value)}
              placeholder="Default"
            />
          </Field>
          <Field label="Timeout (seconds)" htmlFor={`${uid}-timeout`} hint="Wall-clock budget for the agent.">
            <Input
              id={`${uid}-timeout`}
              type="number"
              min={0}
              step={1}
              inputMode="numeric"
              value={timeoutSeconds}
              onChange={(event) => setTimeoutSeconds(event.target.value)}
              placeholder="Default"
            />
          </Field>
        </div>
        {isEdit && initial ? (
          <p className="muted-note muted-note-sm">
            Editing updates the definition in place and increments its version. Saved fields not shown here (context policy, tool
            policy, output schema) are preserved as they are.
          </p>
        ) : null}
      </section>

      <div className="form-actions">
        {onCancel ? (
          <Button variant="ghost" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        ) : null}
        <Button type="submit" variant="primary" icon={Save} loading={busy}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
