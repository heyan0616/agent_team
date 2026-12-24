import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FlaskConical, Play } from 'lucide-react';
import { api, errorMessage } from '../api/client';
import type { Run } from '../api/types';
import { isPlainObject, parseJsonText } from '../lib/format';
import { Button, Callout, Field, Input, Modal, Textarea } from './ui';
import { useToast } from '../state/AppState';

export type TestKind = 'agent' | 'workflow' | 'hive';

export interface TestTarget {
  id: string;
  name: string;
  task?: string;
  input?: unknown;
}

const COPY: Record<TestKind, { title: string; taskLabel: string; placeholder: string; hint: string }> = {
  agent: {
    title: 'Test agent',
    taskLabel: 'Task for the agent',
    placeholder: 'e.g. Review this onboarding email and suggest three improvements…',
    hint: 'The agent runs on its own with a fresh context. Nothing about the definition changes.',
  },
  workflow: {
    title: 'Test workflow',
    taskLabel: 'Task (optional)',
    placeholder: 'Leave empty to use the workflow default input, or describe a task for this run…',
    hint: 'Draft workflows can be test-run safely. Use the default input below or override it for this run only.',
  },
  hive: {
    title: 'Test hive',
    taskLabel: 'Task (optional)',
    placeholder: 'Leave empty to use the hive default input, or describe a task for this run…',
    hint: 'A test run does not publish or change the hive. Review loops and approvals still apply.',
  },
};

export default function TestRunDialog({
  open,
  kind,
  target,
  onClose,
}: {
  open: boolean;
  kind: TestKind;
  target: TestTarget | null;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const toast = useToast();
  const [task, setTask] = useState('');
  const [title, setTitle] = useState('');
  const [inputText, setInputText] = useState('');
  const [showInput, setShowInput] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const copy = COPY[kind];

  const inputKey = useMemo(() => {
    if (target?.input === undefined || target?.input === null) return '';
    try {
      return JSON.stringify(target.input);
    } catch {
      return '';
    }
  }, [target?.input]);

  useEffect(() => {
    if (!open) return;
    setTask(target?.task ?? '');
    setTitle('');
    setInputText(inputKey ? JSON.stringify(JSON.parse(inputKey), null, 2) : '');
    setShowInput(Boolean(inputKey));
    setError(null);
  }, [open, target?.id, target?.task, inputKey]);

  const submit = async () => {
    if (!target) return;
    setError(null);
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
    if (kind === 'agent' && !task.trim()) {
      setError('Describe the task the agent should perform.');
      return;
    }
    if (kind !== 'agent' && !task.trim() && !input) {
      setError('Enter a task, or provide a JSON input for this test run.');
      return;
    }

    const body: Record<string, unknown> = {
      ...(task.trim() ? { task: task.trim() } : {}),
      ...(title.trim() ? { title: title.trim() } : {}),
      ...(input ? { input } : {}),
    };

    setBusy(true);
    try {
      const run =
        kind === 'agent'
          ? await api.post<Run>(`/agents/${target.id}/test`, { task: task.trim() })
          : kind === 'workflow'
            ? await api.post<Run>(`/workflows/${target.id}/test-run`, body)
            : await api.post<Run>(`/hives/${target.id}/test-run`, body);
      toast.success('Test run started — opening the mission view.');
      onClose();
      navigate(`/runs/${run.id}`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      eyebrow="Dry run"
      title={copy.title}
      size="md"
      dismissible={!busy}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" icon={Play} loading={busy} onClick={submit} disabled={!target}>
            Start test run
          </Button>
        </>
      }
    >
      {target ? (
        <div className="test-target">
          <span className="test-target-icon">
            <FlaskConical size={16} aria-hidden="true" />
          </span>
          <div>
            <div className="test-target-name">{target.name || 'Untitled'}</div>
            <div className="test-target-sub">Test runs are recorded like any other run and stay linked to this definition.</div>
          </div>
        </div>
      ) : null}

      <Field label={copy.taskLabel} htmlFor="test-task" hint={kind === 'agent' ? copy.hint : undefined}>
        <Textarea
          id="test-task"
          rows={4}
          value={task}
          onChange={(event) => {
            setTask(event.target.value);
            setError(null);
          }}
          placeholder={copy.placeholder}
        />
      </Field>

      {kind !== 'agent' ? <p className="field-note">{copy.hint}</p> : null}

      {kind !== 'agent' && !showInput ? (
        <button type="button" className="more-toggle" onClick={() => setShowInput(true)}>
          Override the input JSON for this test
        </button>
      ) : kind !== 'agent' ? (
        <div className="form-grid">
          <Field label="Run title" htmlFor="test-title" hint="Optional label shown on the run.">
            <Input id="test-title" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="e.g. Smoke test — launch plan" />
          </Field>
          <Field
            label="Input JSON"
            htmlFor="test-input"
            hint="Optional object. This replaces the definition's default input for this test only."
          >
            <Textarea
              id="test-input"
              rows={4}
              className="mono"
              value={inputText}
              onChange={(event) => setInputText(event.target.value)}
              placeholder={'{\n  "audience": "developers"\n}'}
              spellCheck={false}
            />
          </Field>
        </div>
      ) : null}

      {error ? (
        <Callout tone="danger" title="Could not start the test run">
          {error}
        </Callout>
      ) : null}
    </Modal>
  );
}
