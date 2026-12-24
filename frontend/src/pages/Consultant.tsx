import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Boxes,
  CheckCircle2,
  ClipboardList,
  GitBranch,
  MessagesSquare,
  PencilLine,
  Rocket,
  Sparkles,
  TriangleAlert,
  UsersRound,
} from 'lucide-react';
import { definitions, errorMessage } from '../api/client';
import type { TeamBlueprint } from '../api/types';
import { useDocumentTitle } from '../lib/hooks';
import { cx } from '../lib/format';
import { useToast } from '../state/AppState';
import BlueprintPanel from '../components/BlueprintPanel';
import { Button, Callout, LinkButton, PageHeader } from '../components/ui';

const EXAMPLE_PROMPTS = [
  'Design a go-to-market squad for a B2B analytics launch',
  'Build a customer research team to size a new market',
  'Set up an engineering review board for a security audit',
];

const HOW_IT_WORKS = [
  {
    step: '01',
    icon: PencilLine,
    title: 'Describe the mission',
    body: 'Write the outcome, constraints and any team shape you have in mind. A sentence or two is enough to start.',
  },
  {
    step: '02',
    icon: Boxes,
    title: 'Review the blueprint',
    body: 'You get a recommended topology, agents with responsibilities, shared skills and tools — all editable before you commit.',
  },
  {
    step: '03',
    icon: Rocket,
    title: 'Apply it in one click',
    body: 'Save the blueprint as a governed HIVE team or as a step-by-step workflow. Re-generating is free; nothing is created until you apply.',
  },
];

export default function Consultant() {
  useDocumentTitle('Team Architect');
  const toast = useToast();
  const navigate = useNavigate();
  const [prompt, setPrompt] = useState('');
  const [blueprint, setBlueprint] = useState<TeamBlueprint | null>(null);
  const [generation, setGeneration] = useState(0);
  const [lastPrompt, setLastPrompt] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const resultRef = useRef<HTMLDivElement>(null);
  const MAX_PROMPT = 4000;

  const scrollToResult = () => {
    window.setTimeout(() => {
      const el = resultRef.current;
      if (!el) return;
      const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
    }, 60);
  };

  const generate = async (event?: FormEvent) => {
    event?.preventDefault();
    const text = prompt.trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await definitions.generateBlueprint(text);
      setBlueprint(result);
      setLastPrompt(text);
      setGeneration((value) => value + 1);
      toast.success('Blueprint ready — review and edit before applying');
      scrollToResult();
    } catch (err) {
      const message = errorMessage(err);
      setError(message);
      toast.error(message);
    } finally {
      setBusy(false);
    }
  };

  const useExample = (example: string) => {
    setPrompt(example);
    textareaRef.current?.focus();
  };

  return (
    <div className="page consultant-page">
      <PageHeader
        eyebrow="Consultant"
        title="Team Architect"
        description="Describe an outcome. The Consultant designs a team blueprint you can edit, then apply as a HIVE team or a workflow."
        actions={
          <LinkButton to="/conversations" variant="secondary" icon={MessagesSquare}>
            Open conversations
          </LinkButton>
        }
      />

      <section className="consultant-hero" aria-label="Describe your team">
        <div className="consultant-hero-copy">
          <span className="eyebrow">
            <Sparkles size={12} aria-hidden="true" />
            AI team design
          </span>
          <h2 className="consultant-headline">
            Describe the outcome.
            <span className="text-gradient"> Get the team.</span>
          </h2>
          <p className="consultant-lede">
            The Consultant turns a short brief into a structured Team Blueprint — recommended agents, clear
            responsibilities, the skills and tools they need, and the topology that fits the work.
          </p>
          <ul className="consultant-points">
            <li>
              <CheckCircle2 size={15} aria-hidden="true" />
              Edit every field before anything is created
            </li>
            <li>
              <CheckCircle2 size={15} aria-hidden="true" />
              Apply as a HIVE team or a workflow
            </li>
            <li>
              <CheckCircle2 size={15} aria-hidden="true" />
              No side effects until you press Apply
            </li>
          </ul>
          <div className="consultant-hero-note">
            <span className="consultant-hero-note-title">How it works</span>
            <span className="consultant-hero-note-row">
              <span className="consultant-note-step">Brief</span>
              <ArrowRight size={13} aria-hidden="true" />
              <span className="consultant-note-step">Blueprint</span>
              <ArrowRight size={13} aria-hidden="true" />
              <span className="consultant-note-step">HIVE or workflow</span>
            </span>
          </div>
        </div>

        <form className="consultant-prompt panel" onSubmit={generate}>
          <label className="consultant-prompt-label" htmlFor="consultant-brief">
            <span className="consultant-prompt-label-main">
              <ClipboardList size={16} aria-hidden="true" />
              What do you want to build or achieve?
            </span>
            <span className="consultant-prompt-count">
              {prompt.length} / {MAX_PROMPT}
            </span>
          </label>
          <textarea
            id="consultant-brief"
            ref={textareaRef}
            className="textarea consultant-textarea"
            rows={6}
            value={prompt}
            maxLength={MAX_PROMPT}
            onChange={(event) => setPrompt(event.target.value)}
            placeholder="Example: We want to launch a B2B analytics product in four weeks. I need a squad to research buyers, create the launch narrative and plan the rollout."
            disabled={busy}
          />
          <div className="consultant-prompt-actions">
            <span className="consultant-prompt-tip">Tip: include deliverables and constraints for a sharper plan.</span>
            <Button type="submit" variant="primary" icon={Sparkles} loading={busy} disabled={busy || !prompt.trim()}>
              {busy ? 'Designing your team…' : blueprint ? 'Design a new team' : 'Design my team'}
            </Button>
          </div>
          <div className="consultant-examples">
            <span className="consultant-examples-label">Need a spark?</span>
            {EXAMPLE_PROMPTS.map((example) => (
              <button
                type="button"
                key={example}
                className="chat-starter"
                onClick={() => useExample(example)}
                disabled={busy}
              >
                {example}
              </button>
            ))}
          </div>
        </form>
      </section>

      {error ? (
        <Callout
          tone="danger"
          title="The Consultant could not design a blueprint"
          icon={TriangleAlert}
          actions={
            <Button variant="secondary" size="sm" onClick={() => void generate()}>
              Try again
            </Button>
          }
        >
          {error}
        </Callout>
      ) : null}

      <div ref={resultRef} className="consultant-result-region" aria-live="polite">
        {busy && !blueprint ? (
          <section className="consultant-thinking panel" role="status" aria-label="Designing your team">
            <div className="consultant-thinking-head">
              <span className="consultant-thinking-icon">
                <Sparkles size={18} aria-hidden="true" />
              </span>
              <div>
                <strong>Designing your team blueprint…</strong>
                <span>The Consultant is choosing agents, responsibilities and a topology.</span>
              </div>
            </div>
            <div className="consultant-thinking-grid">
              {[0, 1, 2].map((index) => (
                <div className="consultant-thinking-card" key={index}>
                  <span className="skeleton-line w-40" />
                  <span className="skeleton-line w-80" />
                  <span className="skeleton-line w-70" />
                </div>
              ))}
            </div>
          </section>
        ) : null}

        {blueprint ? (
          <section className="consultant-result" aria-label="Team blueprint">
            <div className="consultant-result-head">
              <div>
                <span className="eyebrow">
                  {lastPrompt ? 'Designed for' : 'Team blueprint'}
                </span>
                <h2>{lastPrompt ? `“${lastPrompt.length > 96 ? `${lastPrompt.slice(0, 96)}…` : lastPrompt}”` : 'Your team blueprint'}</h2>
                <p className="muted">
                  Everything here is a draft until you apply it. Use <strong>Edit blueprint</strong> to change names, agents,
                  responsibilities, skills, tools or topology.
                </p>
              </div>
              <div className="consultant-result-head-side">
                <Button
                  variant="ghost"
                  size="sm"
                  icon={Sparkles}
                  loading={busy}
                  onClick={() => void generate()}
                  title="Generate a fresh blueprint from the same prompt"
                >
                  Regenerate
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  icon={GitBranch}
                  onClick={() => navigate('/templates')}
                >
                  Browse templates
                </Button>
              </div>
            </div>
            <BlueprintPanel key={generation} blueprint={blueprint} navigateOnApply />
            <div className="consultant-result-foot">
              <p>
                <UsersRound size={14} aria-hidden="true" /> Applied as a <strong>HIVE</strong>, the blueprint becomes a
                coordinated team with a shared task board. As a <strong>workflow</strong>, it becomes ordered steps you
                can edit.
              </p>
              <Button
                variant="ghost"
                size="sm"
                icon={Sparkles}
                onClick={() => {
                  setBlueprint(null);
                  setError(null);
                  setPrompt('');
                  textareaRef.current?.focus();
                }}
              >
                Start a new brief
              </Button>
            </div>
          </section>
        ) : null}

        {!blueprint && !busy ? (
          <section className="consultant-guide" aria-label="How the Consultant works">
            <div className="consultant-guide-head">
              <span className="eyebrow">From brief to team in three steps</span>
            </div>
            <div className="consultant-guide-grid">
              {HOW_IT_WORKS.map((item) => {
                const Icon = item.icon;
                return (
                  <article className="consultant-guide-card panel" key={item.step}>
                    <div className="consultant-guide-card-top">
                      <span className="consultant-guide-icon">
                        <Icon size={18} aria-hidden="true" />
                      </span>
                      <span className="consultant-guide-step">{item.step}</span>
                    </div>
                    <h3>{item.title}</h3>
                    <p>{item.body}</p>
                  </article>
                );
              })}
            </div>
            <div className="consultant-guide-foot">
              <span>
                Prefer to talk it through? The same Consultant is available inside{' '}
                <button type="button" className="text-link" onClick={() => navigate('/conversations')}>
                  Conversations
                </button>
                .
              </span>
              <span className="consultant-guide-foot-badge">
                <span className={cx('signal-dot')} aria-hidden="true" /> Team Blueprints are drafts until applied
              </span>
            </div>
          </section>
        ) : null}
      </div>
    </div>
  );
}
