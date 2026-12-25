import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  Check,
  CheckCircle2,
  CircleDot,
  Network,
  Pencil,
  Plus,
  ShieldAlert,
  Sparkles,
  Trash2,
  TriangleAlert,
  UsersRound,
  Workflow,
  X,
} from 'lucide-react';
import type { BlueprintAgent, BlueprintApplyResult, TeamBlueprint } from '../api/types';
import { cx, targetHref, titleCase } from '../lib/format';
import { Avatar, Badge, Button, Callout, Field, Input, LinkButton, Select, Tag, TagInput, Textarea } from './ui';

interface BlueprintCardProps {
  blueprint: TeamBlueprint;
  /** Called with the (possibly edited) draft the user wants to apply. */
  onApply: (mode: 'hive' | 'workflow', blueprint: TeamBlueprint) => void;
  applyingMode?: 'hive' | 'workflow' | null;
  applied?: BlueprintApplyResult | null;
  applyError?: string | null;
}

const TOPOLOGY_OPTIONS: Array<{ value: string; label: string; hint: string }> = [
  { value: 'coordinator', label: 'Coordinator', hint: 'A lead agent splits and delegates the work' },
  { value: 'parallel_specialist', label: 'Parallel specialists', hint: 'Specialists work concurrently, then merge' },
  { value: 'review_debate', label: 'Review & debate', hint: 'Makers and reviewers iterate toward a verdict' },
  { value: 'tournament', label: 'Tournament', hint: 'Bounded knockout rounds select one strongest contribution' },
  { value: 'consensus', label: 'Consensus', hint: 'Review and revise until the team converges' },
  { value: 'market', label: 'Market', hint: 'Fund the strongest proposals and pick the best offer' },
];

function cloneBlueprint(source: TeamBlueprint): TeamBlueprint {
  return {
    ...source,
    agents: (source.agents ?? []).map((agent) => ({
      ...agent,
      skills: [...(agent.skills ?? [])],
      tools: [...(agent.tools ?? [])],
    })),
    skills: [...(source.skills ?? [])],
    tools: [...(source.tools ?? [])],
    success_criteria: [...(source.success_criteria ?? [])],
    assumptions: [...(source.assumptions ?? [])],
    open_questions: [...(source.open_questions ?? [])],
    risks: [...(source.risks ?? [])],
    approval_points: [...(source.approval_points ?? [])],
  };
}

function cleanList(list?: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of list ?? []) {
    const value = raw.trim();
    if (value && !seen.has(value)) {
      seen.add(value);
      out.push(value);
    }
  }
  return out;
}

/** Renders a Consultant Team Blueprint. Users can refine the draft before it is applied. */
export default function BlueprintCard({
  blueprint,
  onApply,
  applyingMode = null,
  applied = null,
  applyError = null,
}: BlueprintCardProps) {
  const propKey = useMemo(() => JSON.stringify(blueprint), [blueprint]);
  const [draft, setDraft] = useState<TeamBlueprint>(() => cloneBlueprint(blueprint));
  const [editing, setEditing] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const lastPropKey = useRef(propKey);

  useEffect(() => {
    if (lastPropKey.current !== propKey) {
      lastPropKey.current = propKey;
      setDraft(cloneBlueprint(blueprint));
      setEditing(false);
      setEditError(null);
    }
  }, [propKey, blueprint]);

  const source = editing ? draft : blueprint;
  const agents = ((source.agents ?? []) as unknown as Array<BlueprintAgent | string>).map((agent) =>
    typeof agent === 'string' ? { name: agent } : agent,
  );
  const success = (source.success_criteria ?? []).filter(Boolean);
  const skills = (source.skills ?? []).filter(Boolean);
  const tools = (source.tools ?? []).filter(Boolean);
  const risks = (source.risks ?? []).filter(Boolean);
  const assumptions = (source.assumptions ?? []).filter(Boolean);
  const openQuestions = (source.open_questions ?? []).filter(Boolean);
  const approvalPoints = (source.approval_points ?? []).filter(Boolean);
  const mode = (source.mode || '').toLowerCase();
  const preferred: 'hive' | 'workflow' = mode === 'workflow' ? 'workflow' : 'hive';
  const busy = Boolean(applyingMode);
  const canApply = agents.length > 0 && agents.every((agent) => Boolean((agent.name ?? '').trim()));

  const startEditing = () => {
    setDraft(cloneBlueprint(blueprint));
    setEditError(null);
    setEditing(true);
  };

  const cancelEditing = () => {
    setDraft(cloneBlueprint(blueprint));
    setEditError(null);
    setEditing(false);
  };

  const updateAgent = (index: number, patch: Partial<BlueprintAgent>) => {
    setDraft((prev) => ({
      ...prev,
      agents: (prev.agents ?? []).map((agent, i) => (i === index ? { ...agent, ...patch } : agent)),
    }));
  };

  const addAgent = () => {
    setDraft((prev) => ({
      ...prev,
      agents: [...(prev.agents ?? []), { name: '', role: '', responsibility: '', skills: [], tools: [] }],
    }));
  };

  const removeAgent = (index: number) => {
    setDraft((prev) => ({ ...prev, agents: (prev.agents ?? []).filter((_, i) => i !== index) }));
  };

  const saveEdit = () => {
    const title = (draft.title ?? '').trim();
    if (!title) {
      setEditError('Give this blueprint a title before saving.');
      return;
    }
    const rawAgents = draft.agents ?? [];
    if (rawAgents.some((agent) => !(agent.name ?? '').trim())) {
      setEditError('Every agent needs a name. Add one, or remove the empty row.');
      return;
    }
    const seenNames = new Set<string>();
    for (const agent of rawAgents) {
      const name = (agent.name ?? '').trim();
      if (seenNames.has(name.toLowerCase())) {
        setEditError(`Two agents are both called “${name}”. Give each a distinct name.`);
        return;
      }
      seenNames.add(name.toLowerCase());
    }
    const normalized: TeamBlueprint = {
      ...draft,
      title,
      summary: (draft.summary ?? '').trim(),
      mode: draft.mode === 'workflow' ? 'workflow' : 'hive',
      topology: draft.topology || 'coordinator',
      skills: cleanList(draft.skills),
      tools: cleanList(draft.tools),
      agents: rawAgents.map((agent) => ({
        ...agent,
        name: (agent.name ?? '').trim(),
        role: (agent.role ?? '').trim(),
        responsibility: (agent.responsibility ?? '').trim(),
        agent_slug: (agent.agent_slug ?? '').trim() || undefined,
        skills: cleanList(agent.skills),
        tools: cleanList(agent.tools),
      })),
    };
    setDraft(normalized);
    setEditError(null);
    setEditing(false);
  };

  return (
    <article className={cx('bp-card', editing && 'is-editing')}>
      {editing ? (
        <>
          <header className="bp-head bp-edit-head">
            <div>
              <span className="bp-kicker">
                <Pencil size={13} aria-hidden="true" /> Editing blueprint
              </span>
              <h3 className="bp-title">Shape the team before you make it real</h3>
              <p className="bp-small">Edits stay local until you apply. Nothing is created in Crewvane until then.</p>
            </div>
            <div className="bp-edit-actions">
              <Button variant="ghost" icon={X} onClick={cancelEditing} disabled={busy}>
                Cancel
              </Button>
              <Button variant="primary" icon={Check} onClick={saveEdit} disabled={busy}>
                Save changes
              </Button>
            </div>
          </header>

          {editError ? (
            <Callout tone="danger" title="Check your blueprint edits" icon={TriangleAlert}>
              {editError}
            </Callout>
          ) : null}

          <div className="bp-edit-grid">
            <Field label="Blueprint title" htmlFor="bp-edit-title" required>
              <Input
                id="bp-edit-title"
                value={draft.title ?? ''}
                onChange={(event) => setDraft((prev) => ({ ...prev, title: event.target.value }))}
                placeholder="e.g. Product launch squad"
              />
            </Field>
            <Field label="Summary" hint="One or two sentences on what this team is for.">
              <Textarea
                rows={2}
                value={draft.summary ?? ''}
                onChange={(event) => setDraft((prev) => ({ ...prev, summary: event.target.value }))}
                placeholder="What this team will deliver…"
              />
            </Field>
            <div className="bp-edit-row">
              <Field label="Apply mode" hint="The consultant's suggestion is highlighted.">
                <div className="bp-mode-switch" role="group" aria-label="Apply mode">
                  {(['hive', 'workflow'] as const).map((option) => {
                    const active = (draft.mode ?? 'hive').toLowerCase() === option;
                    return (
                      <button
                        key={option}
                        type="button"
                        className={cx('bp-mode-option', active && 'is-active')}
                        aria-pressed={active}
                        onClick={() => setDraft((prev) => ({ ...prev, mode: option }))}
                      >
                        {option === 'hive' ? <UsersRound size={15} aria-hidden="true" /> : <Workflow size={15} aria-hidden="true" />}
                        <span>
                          <strong>{option === 'hive' ? 'HIVE team' : 'Workflow'}</strong>
                          <small>{option === 'hive' ? 'Coordinated, adaptive agents' : 'Deterministic stage pipeline'}</small>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </Field>
              <Field label="Topology" htmlFor="bp-edit-topology" hint="Only used when applied as a HIVE.">
                <Select
                  id="bp-edit-topology"
                  value={draft.topology || 'coordinator'}
                  onChange={(event) => setDraft((prev) => ({ ...prev, topology: event.target.value }))}
                >
                  {TOPOLOGY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label} — {option.hint}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
          </div>

          <section className="bp-edit-section" aria-label="Edit agents">
            <div className="bp-edit-section-head">
              <h4 className="bp-section-title">
                <UsersRound size={15} aria-hidden="true" /> Agents
                <span className="bp-count">{agents.length}</span>
              </h4>
              <Button variant="secondary" size="sm" icon={Plus} onClick={addAgent} disabled={busy}>
                Add agent
              </Button>
            </div>
            {agents.length === 0 ? (
              <p className="bp-empty">No agents yet. Add at least one — Crewvane needs a teammate to apply the blueprint.</p>
            ) : (
              <div className="bp-edit-agents">
                {agents.map((agent, index) => (
                  <div className="bp-edit-agent" key={index}>
                    <div className="bp-edit-agent-head">
                      <span className="bp-edit-agent-index">Agent {String(index + 1).padStart(2, '0')}</span>
                      <button
                        type="button"
                        className="icon-action is-danger"
                        onClick={() => removeAgent(index)}
                        aria-label={`Remove ${agent.name || `agent ${index + 1}`}`}
                        title="Remove agent"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                    <div className="bp-edit-agent-grid">
                      <Field label="Name" required>
                        <Input
                          value={agent.name ?? ''}
                          onChange={(event) => updateAgent(index, { name: event.target.value })}
                          placeholder="e.g. Research Lead"
                          aria-label={`Name for agent ${index + 1}`}
                        />
                      </Field>
                      <Field label="Role">
                        <Input
                          value={agent.role ?? ''}
                          onChange={(event) => updateAgent(index, { role: event.target.value })}
                          placeholder="e.g. Lead researcher"
                          aria-label={`Role for agent ${index + 1}`}
                        />
                      </Field>
                      <Field label="Existing agent slug" hint="Optional — bind to an agent that already exists.">
                        <Input
                          value={agent.agent_slug ?? ''}
                          onChange={(event) => updateAgent(index, { agent_slug: event.target.value })}
                          placeholder="e.g. research-lead"
                          aria-label={`Agent slug for agent ${index + 1}`}
                        />
                      </Field>
                    </div>
                    <Field label="Responsibility">
                      <Textarea
                        rows={2}
                        value={agent.responsibility ?? ''}
                        onChange={(event) => updateAgent(index, { responsibility: event.target.value })}
                        placeholder="What this agent owns in the mission…"
                        aria-label={`Responsibility for agent ${index + 1}`}
                      />
                    </Field>
                    <div className="bp-edit-agent-grid bp-edit-agent-grid--two">
                      <Field label="Skills" hint="Enter or comma to add.">
                        <TagInput
                          value={agent.skills ?? []}
                          onChange={(next) => updateAgent(index, { skills: next })}
                          placeholder="Add a skill…"
                          ariaLabel={`Skills for agent ${index + 1}`}
                        />
                      </Field>
                      <Field label="Tools" hint="Give this agent a small, deliberate toolset.">
                        <TagInput
                          value={agent.tools ?? []}
                          onChange={(next) => updateAgent(index, { tools: next })}
                          placeholder="Add a tool…"
                          ariaLabel={`Tools for agent ${index + 1}`}
                        />
                      </Field>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="bp-edit-section" aria-label="Shared capabilities">
            <h4 className="bp-section-title">Shared capabilities</h4>
            <div className="bp-edit-agent-grid bp-edit-agent-grid--two">
              <Field label="Team skills">
                <TagInput
                  value={draft.skills ?? []}
                  onChange={(next) => setDraft((prev) => ({ ...prev, skills: next }))}
                  placeholder="Add a shared skill…"
                  ariaLabel="Team skills"
                />
              </Field>
              <Field label="Team tools">
                <TagInput
                  value={draft.tools ?? []}
                  onChange={(next) => setDraft((prev) => ({ ...prev, tools: next }))}
                  placeholder="Add a shared tool…"
                  ariaLabel="Team tools"
                />
              </Field>
            </div>
          </section>

          <footer className="bp-edit-foot">
            <span className="bp-foot-note">
              <CircleDot size={14} aria-hidden="true" />
              {agents.length === 0
                ? 'Add an agent to make this blueprint applicable.'
                : 'Save, review the card, then apply it as a HIVE or workflow.'}
            </span>
            <div className="bp-foot-actions">
              <Button variant="ghost" icon={X} onClick={cancelEditing} disabled={busy}>
                Cancel
              </Button>
              <Button variant="primary" icon={Check} onClick={saveEdit} disabled={busy}>
                Save changes
              </Button>
            </div>
          </footer>
        </>
      ) : (
        <>
          <header className="bp-head">
            <div className="bp-head-top">
              <span className="bp-kicker">
                <Sparkles size={13} aria-hidden="true" /> Team Blueprint
              </span>
              <div className="bp-badges">
                {source.mode ? <Badge tone="primary">{titleCase(source.mode)}</Badge> : null}
                {source.topology ? <Badge tone="info">{titleCase(source.topology)}</Badge> : null}
                {source.domain ? <Badge tone="neutral">{source.domain}</Badge> : null}
              </div>
            </div>
            <h3 className="bp-title">{source.title || 'Untitled blueprint'}</h3>
            {source.summary ? <p className="bp-summary">{source.summary}</p> : null}
            {source.test_task ? (
              <div className="bp-test-task">
                <span className="bp-test-task-label">Suggested first run</span>
                <p>{source.test_task}</p>
              </div>
            ) : null}
          </header>

          <div className="bp-body">
            <section className="bp-agents" aria-label="Recommended team">
              <h4 className="bp-section-title">
                <UsersRound size={15} aria-hidden="true" /> Recommended team
                <span className="bp-count">{agents.length}</span>
              </h4>
              {agents.length === 0 ? (
                <p className="bp-empty">
                  No individual agents were specified. Use “Edit blueprint” to add at least one teammate — Crewvane needs an
                  agent in order to apply the blueprint.
                </p>
              ) : (
                <div className="bp-agent-list">
                  {agents.map((agent, index) => {
                    const name = agent.name || agent.role || `Agent ${index + 1}`;
                    return (
                      <div className="bp-agent" key={`${name}-${index}`}>
                        <Avatar name={name} color={agent.avatar?.color} size="sm" />
                        <div className="bp-agent-body">
                          <div className="bp-agent-head">
                            <strong>{name}</strong>
                            {agent.role && agent.role !== name ? <span className="bp-agent-role">{agent.role}</span> : null}
                            {agent.agent_slug ? <code className="bp-agent-slug">{agent.agent_slug}</code> : null}
                          </div>
                          {agent.responsibility ? <p className="bp-agent-resp">{agent.responsibility}</p> : null}
                          {(agent.skills ?? []).length > 0 || (agent.tools ?? []).length > 0 ? (
                            <div className="bp-agent-tags">
                              {(agent.skills ?? []).map((skill) => (
                                <Tag key={`skill-${skill}`} tone="primary">
                                  {skill}
                                </Tag>
                              ))}
                              {(agent.tools ?? []).map((tool) => (
                                <Tag key={`tool-${tool}`} tone="info">
                                  {tool}
                                </Tag>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            <aside className="bp-side">
              <section>
                <h4 className="bp-section-title">
                  <Network size={15} aria-hidden="true" /> Topology
                </h4>
                <p className="bp-topology-value">{source.topology ? titleCase(source.topology) : 'Coordinator-led team'}</p>
                <p className="bp-small">
                  {preferred === 'workflow'
                    ? 'The consultant expects deterministic stages. Workflow applies the blueprint as a step pipeline.'
                    : 'The consultant expects coordinated collaboration. HIVE applies it as a team with a coordinator.'}
                </p>
              </section>

              {skills.length > 0 || tools.length > 0 ? (
                <section>
                  <h4 className="bp-section-title">Shared capabilities</h4>
                  <div className="bp-agent-tags">
                    {skills.map((skill) => (
                      <Tag key={`bp-skill-${skill}`} tone="primary">
                        {skill}
                      </Tag>
                    ))}
                    {tools.map((tool) => (
                      <Tag key={`bp-tool-${tool}`} tone="info">
                        {tool}
                      </Tag>
                    ))}
                  </div>
                </section>
              ) : null}

              {success.length > 0 ? (
                <section>
                  <h4 className="bp-section-title">Success criteria</h4>
                  <ul className="bp-checklist">
                    {success.map((item, index) => (
                      <li key={index}>
                        <CheckCircle2 size={14} aria-hidden="true" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}
            </aside>
          </div>

          {risks.length > 0 || assumptions.length > 0 || openQuestions.length > 0 || approvalPoints.length > 0 ? (
            <details className="bp-details">
              <summary>
                <ShieldAlert size={14} aria-hidden="true" /> Assumptions, risks &amp; open questions
              </summary>
              <div className="bp-details-grid">
                {assumptions.length > 0 ? (
                  <div>
                    <h5>Assumptions</h5>
                    <ul>
                      {assumptions.map((item, index) => (
                        <li key={index}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {risks.length > 0 ? (
                  <div>
                    <h5>Risks</h5>
                    <ul>
                      {risks.map((item, index) => (
                        <li key={index}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {openQuestions.length > 0 ? (
                  <div>
                    <h5>Open questions</h5>
                    <ul>
                      {openQuestions.map((item, index) => (
                        <li key={index}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {approvalPoints.length > 0 ? (
                  <div>
                    <h5>Approval points</h5>
                    <ul>
                      {approvalPoints.map((item, index) => (
                        <li key={index}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            </details>
          ) : null}

          {applyError ? (
            <Callout tone="danger" title="Could not apply this blueprint" icon={TriangleAlert}>
              {applyError}
            </Callout>
          ) : null}

          {applied ? (
            <div className="bp-applied">
              <div className="bp-applied-text">
                <CheckCircle2 size={17} aria-hidden="true" />
                <div>
                  <strong>Blueprint applied</strong>
                  <span>
                    Created a {applied.kind === 'workflow' ? 'workflow' : 'hive'}
                    {applied.name ? ` — ${applied.name}` : ''}. You can keep refining it from its editor.
                  </span>
                </div>
              </div>
              <LinkButton to={targetHref(applied.kind, applied.id)} variant="secondary" size="sm" icon={ArrowRight}>
                Open {applied.kind === 'workflow' ? 'workflow' : 'hive'}
              </LinkButton>
            </div>
          ) : (
            <footer className="bp-foot">
              <div className="bp-foot-note">
                {canApply ? (
                  <>
                    <CircleDot size={14} aria-hidden="true" />
                    Apply creates a real definition in Crewvane. You can refine it in the editor before running.
                  </>
                ) : (
                  <>
                    <TriangleAlert size={14} aria-hidden="true" />
                    Add at least one named agent before applying this blueprint.
                  </>
                )}
              </div>
              <div className="bp-foot-actions">
                <Button variant="ghost" icon={Pencil} onClick={startEditing} disabled={busy}>
                  Edit blueprint
                </Button>
                <Button
                  variant={preferred === 'hive' ? 'primary' : 'secondary'}
                  icon={UsersRound}
                  loading={applyingMode === 'hive'}
                  disabled={(busy && applyingMode !== 'hive') || !canApply}
                  title={!canApply ? 'Add at least one named agent before applying' : undefined}
                  onClick={() => onApply('hive', draft)}
                >
                  Apply as HIVE
                </Button>
                <Button
                  variant={preferred === 'workflow' ? 'primary' : 'secondary'}
                  icon={Workflow}
                  loading={applyingMode === 'workflow'}
                  disabled={(busy && applyingMode !== 'workflow') || !canApply}
                  title={!canApply ? 'Add at least one named agent before applying' : undefined}
                  onClick={() => onApply('workflow', draft)}
                >
                  Apply as workflow
                </Button>
              </div>
            </footer>
          )}
        </>
      )}
    </article>
  );
}
