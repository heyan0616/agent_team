import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bot, ChevronDown, Rocket, UsersRound, Workflow } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { api, errorMessage } from '../api/client';
import type { Agent, Collection, Hive, Run, Workflow as WorkflowType } from '../api/types';
import { useApi } from '../lib/hooks';
import { isPlainObject, parseJsonText, titleCase, truncate } from '../lib/format';
import { Button, Callout, Field, Input, LinkButton, Modal, Select, Textarea } from './ui';
import { useToast } from '../state/AppState';

type OrchestrationType = 'workflow' | 'hive' | 'agent';

interface TypeOption {
  value: OrchestrationType;
  label: string;
  blurb: string;
  icon: LucideIcon;
}

const TYPES: TypeOption[] = [
  { value: 'workflow', label: 'Workflow', blurb: 'Deterministic, step-by-step pipeline', icon: Workflow },
  { value: 'hive', label: 'Hive', blurb: 'Coordinated team with reviews', icon: UsersRound },
  { value: 'agent', label: 'Single agent', blurb: 'One specialist, one focused task', icon: Bot },
];

interface TargetOption {
  id: string;
  label: string;
  hint: string;
}

export default function RunLauncher({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const toast = useToast();
  const [type, setType] = useState<OrchestrationType>('workflow');
  const [targetId, setTargetId] = useState('');
  const [task, setTask] = useState('');
  const [title, setTitle] = useState('');
  const [inputText, setInputText] = useState('');
  const [showMore, setShowMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const workflows = useApi<Collection<WorkflowType>>(open ? '/workflows?limit=200' : null);
  const hives = useApi<Collection<Hive>>(open ? '/hives?limit=200' : null);
  const agents = useApi<Collection<Agent>>(open ? '/agents?limit=200' : null);

  const targets = useMemo<TargetOption[]>(() => {
    if (type === 'workflow') {
      return (workflows.data?.items ?? []).map((item) => ({
        id: item.id,
        label: item.name || 'Untitled workflow',
        hint: [titleCase(item.status || 'draft'), `${(item.nodes ?? []).length} nodes`].join(' · '),
      }));
    }
    if (type === 'hive') {
      return (hives.data?.items ?? []).map((item) => ({
        id: item.id,
        label: item.name || 'Untitled hive',
        hint: [titleCase(item.topology || 'hive'), `${(item.members ?? []).length} members`].join(' · '),
      }));
    }
    return (agents.data?.items ?? [])
      .filter((item) => item.enabled !== false)
      .map((item) => ({
        id: item.id,
        label: item.name || 'Untitled agent',
        hint: [item.role, item.category].filter(Boolean).join(' · ') || 'AI teammate',
      }));
  }, [type, workflows.data, hives.data, agents.data]);

  const loadingTargets = type === 'workflow' ? workflows.loading : type === 'hive' ? hives.loading : agents.loading;
  const targetError = type === 'workflow' ? workflows.error : type === 'hive' ? hives.error : agents.error;
  const typeOption = TYPES.find((item) => item.value === type) ?? TYPES[0];

  useEffect(() => {
    if (!open) return;
    setType('workflow');
    setTargetId('');
    setTask('');
    setTitle('');
    setInputText('');
    setShowMore(false);
    setError(null);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    if (!targets.some((item) => item.id === targetId)) {
      setTargetId(targets[0]?.id ?? '');
    }
  }, [open, targets, targetId]);

  const reloadTargets = () => {
    if (type === 'workflow') workflows.reload();
    else if (type === 'hive') hives.reload();
    else agents.reload();
  };

  const submit = async () => {
    setError(null);
    if (!targetId) {
      setError(`Choose a ${typeOption.label.toLowerCase()} to run. If the list is empty, create one first.`);
      return;
    }
    if (!task.trim()) {
      setError('Describe the task you want the team to accomplish.');
      return;
    }
    let input: Record<string, unknown> | undefined;
    if (inputText.trim()) {
      const parsed = parseJsonText(inputText, 'Input');
      if (!parsed.ok) {
        setError(parsed.error);
        return;
      }
      if (!isPlainObject(parsed.value)) {
        setError('Input must be a JSON object, for example {"audience": "developers"}.');
        return;
      }
      input = parsed.value as Record<string, unknown>;
    }

    setBusy(true);
    try {
      const run = await api.post<Run>('/runs', {
        orchestration_type: type,
        target_id: targetId,
        task: task.trim(),
        ...(title.trim() ? { title: title.trim() } : {}),
        ...(input ? { input } : {}),
      });
      toast.success('Run queued — opening the mission view.');
      onClose();
      navigate(`/runs/${run.id}`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const createHref = type === 'workflow' ? '/workflows/new' : type === 'hive' ? '/hives/new' : '/agents/new';
  const createLabel = type === 'workflow' ? 'New workflow' : type === 'hive' ? 'New hive' : 'New agent';

  return (
    <Modal
      open={open}
      onClose={onClose}
      size="lg"
      eyebrow="Quick launch"
      title="Start a run"
      dismissible={!busy}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" icon={Rocket} loading={busy} onClick={submit}>
            Launch run
          </Button>
        </>
      }
    >
      <p className="modal-lede">Pick how Crewvane should orchestrate the work, then describe the outcome you want.</p>

      <div className="type-grid" role="group" aria-label="Orchestration type">
        {TYPES.map((option) => {
          const Icon = option.icon;
          const selected = option.value === type;
          return (
            <button
              key={option.value}
              type="button"
              aria-pressed={selected}
              className={`type-card${selected ? ' is-selected' : ''}`}
              onClick={() => {
                setType(option.value);
                setTargetId('');
                setError(null);
              }}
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

      <div className="form-grid">
        <Field
          label={`Target ${typeOption.label.toLowerCase()}`}
          htmlFor="launcher-target"
          hint="Draft definitions can be test-run safely — nothing is published by running them."
          error={targetError ? `Could not load targets: ${targetError}` : null}
        >
          {loadingTargets && targets.length === 0 ? (
            <div className="select-placeholder">Loading targets…</div>
          ) : (
            <Select
              id="launcher-target"
              value={targets.some((item) => item.id === targetId) ? targetId : ''}
              onChange={(event) => {
                setTargetId(event.target.value);
                setError(null);
              }}
              disabled={targets.length === 0}
              aria-label={`Target ${typeOption.label.toLowerCase()}`}
            >
              {targets.length === 0 ? <option value="">No {typeOption.label.toLowerCase()}s available</option> : null}
              {targets.map((item) => (
                <option key={item.id} value={item.id}>
                  {truncate(item.label, 56)}
                  {item.hint ? ` — ${item.hint}` : ''}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>

      {!loadingTargets && !targetError && targets.length === 0 ? (
        <Callout
          tone="warning"
          title={`No ${typeOption.label.toLowerCase()}s yet`}
          actions={
            <LinkButton to={createHref} variant="secondary" size="sm" onClick={onClose}>
              {createLabel}
            </LinkButton>
          }
        >
          You need a target before you can launch this kind of run. {type === 'agent' ? 'Agents must also be enabled.' : ''}
        </Callout>
      ) : null}
      {targetError ? (
        <div className="inline-retry">
          <Button variant="ghost" size="sm" onClick={reloadTargets}>
            Retry loading targets
          </Button>
        </div>
      ) : null}

      <Field
        label="Task"
        htmlFor="launcher-task"
        hint="Be specific about the outcome, the audience and the format you expect."
      >
        <Textarea
          id="launcher-task"
          rows={4}
          value={task}
          onChange={(event) => {
            setTask(event.target.value);
            setError(null);
          }}
          placeholder="e.g. Draft a launch plan for our new analytics workspace, including risks and a rollout checklist."
          onKeyDown={(event) => {
            if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') void submit();
          }}
        />
      </Field>

      <button
        type="button"
        className="more-toggle"
        aria-expanded={showMore}
        aria-controls="launcher-more-options"
        onClick={() => setShowMore((prev) => !prev)}
      >
        <ChevronDown size={15} className={showMore ? 'is-open' : undefined} aria-hidden="true" />
        More options — title and input JSON
      </button>

      {showMore ? (
        <div id="launcher-more-options" className="form-grid">
          <Field label="Run title" htmlFor="launcher-title" hint="Optional. A short label for the run list and mission header.">
            <Input
              id="launcher-title"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="e.g. Q3 launch plan"
            />
          </Field>
          <Field
            label="Input JSON"
            htmlFor="launcher-input"
            hint="Optional object. Leave empty to use the target's default input. Must be valid JSON, e.g. {&quot;audience&quot;: &quot;developers&quot;}."
          >
            <Textarea
              id="launcher-input"
              rows={3}
              className="mono"
              value={inputText}
              onChange={(event) => setInputText(event.target.value)}
              placeholder='{ "audience": "developers" }'
              spellCheck={false}
            />
          </Field>
        </div>
      ) : null}

      {error ? (
        <Callout tone="danger" title="Could not launch this run">
          {error}
        </Callout>
      ) : null}
    </Modal>
  );
}
