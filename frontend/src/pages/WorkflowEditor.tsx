import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
  type OnEdgesChange,
  type OnNodesChange,
  type ReactFlowInstance,
  type Viewport,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {
  ArrowLeft,
  Bot,
  Braces,
  CheckCircle2,
  Cpu,
  FlaskConical,
  GitBranch,
  HelpCircle,
  Layers,
  LayoutGrid,
  List,
  Play,
  Plus,
  Save,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Timer,
  Trash2,
  Wrench,
  X,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { definitions, errorMessage } from '../api/client';
import type {
  Agent,
  AgentEngineStatus,
  Collection,
  JsonObject,
  Tool,
  ValidationResult,
  Workflow,
  WorkflowEdge,
  WorkflowInput,
  WorkflowNode,
} from '../api/types';
import { useApi, useDocumentTitle } from '../lib/hooks';
import { useSystem, useToast } from '../state/AppState';
import {
  Button,
  Callout,
  CopyButton,
  EmptyState,
  ErrorBlock,
  Field,
  Input,
  PageHeader,
  PageLoader,
  SectionHead,
  Select,
  TagInput,
  Textarea,
} from '../components/ui';
import ValidationPanel from '../components/ValidationPanel';
import TestRunDialog, { type TestTarget } from '../components/TestRunDialog';
import { cx, formatDateTime, isPlainObject, parseJsonText, prettyJson, slugify } from '../lib/format';

const NODE_TYPES = [
  'start',
  'end',
  'agent',
  'tool',
  'condition',
  'parallel',
  'join',
  'human_approval',
  'subflow',
  'transform',
  'delay',
] as const;
const NODE_TYPE_SET = new Set<string>(NODE_TYPES);

type View = 'canvas' | 'form' | 'json';

const NODE_ICONS: Record<string, LucideIcon> = {
  start: Play,
  end: CheckCircle2,
  agent: Bot,
  tool: Wrench,
  condition: GitBranch,
  human_approval: ShieldAlert,
  parallel: Layers,
  join: Layers,
  transform: Sparkles,
  delay: Timer,
  subflow: GitBranch,
};

function iconForNode(type: string): LucideIcon {
  return NODE_ICONS[type] ?? HelpCircle;
}

function nodeTypeLabel(type: string): string {
  return type.replace(/_/g, ' ');
}

/* ------------------------------------------------------------------ fields */

interface Fields {
  name: string;
  slug: string;
  description: string;
  category: string;
  status: string;
  tags: string[];
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  inputSchemaText: string;
  defaultInputText: string;
  viewportText: string;
}

function defaultFields(): Fields {
  return {
    name: '',
    slug: '',
    description: '',
    category: 'general',
    status: 'draft',
    tags: [],
    nodes: [
      { id: 'start', type: 'start', name: 'Start', config: {}, position: { x: 60, y: 80 } },
      { id: 'end', type: 'end', name: 'End', config: {}, position: { x: 500, y: 80 } },
    ],
    edges: [{ id: 'edge-start-end', source: 'start', target: 'end', condition: null, label: null }],
    inputSchemaText: prettyJson({ type: 'object', properties: {} }),
    defaultInputText: '{}',
    viewportText: '{}',
  };
}

function fieldsFromWorkflow(wf: Workflow): Fields {
  const schema = wf.input_schema && Object.keys(wf.input_schema).length > 0
    ? wf.input_schema
    : { type: 'object', properties: {} };
  return {
    name: wf.name ?? '',
    slug: wf.slug ?? '',
    description: wf.description ?? '',
    category: wf.category ?? 'general',
    status: wf.status ?? 'draft',
    tags: Array.isArray(wf.tags) ? [...wf.tags] : [],
    nodes: Array.isArray(wf.nodes) ? wf.nodes.map((n) => ({ ...n })) : [],
    edges: Array.isArray(wf.edges) ? wf.edges.map((e) => ({ ...e })) : [],
    inputSchemaText: prettyJson(schema),
    defaultInputText: prettyJson(wf.default_input ?? {}),
    viewportText: prettyJson(wf.viewport ?? {}),
  };
}

function parseObject(text: string, label: string): { ok: true; value: JsonObject } | { ok: false; error: string } {
  const parsed = parseJsonText(text, label, false);
  if (!parsed.ok) return parsed;
  if (!isPlainObject(parsed.value)) return { ok: false, error: `${label} must be a JSON object.` };
  return { ok: true, value: parsed.value };
}

/* ------------------------------------------------------- React Flow canvas */

const FLOW_NODE_W = 206;
const FLOW_TERMINAL_W = 136;
const FLOW_FIT_VIEW_OPTIONS = { padding: '2%', minZoom: 0.6 } as const;

type FlowNodeData = {
  label: string;
  nodeType: string;
  reference?: string | null;
};
type FlowNode = Node<FlowNodeData, 'nexus'>;
type FlowEdge = Edge;
type FlowHandlePair = { sourceHandle: string; targetHandle: string };

function isTerminalFlowNode(type: string): boolean {
  return type === 'start' || type === 'end';
}

function flowNodeWidth(type: string): number {
  return isTerminalFlowNode(type) ? FLOW_TERMINAL_W : FLOW_NODE_W;
}

function fallbackFlowPosition(index: number) {
  return { x: 60 + (index % 3) * 300, y: 80 + Math.floor(index / 3) * 140 };
}

function flowNodePosition(node: WorkflowNode, index: number): { x: number; y: number } {
  const px = node.position?.x;
  const py = node.position?.y;
  return typeof px === 'number' && Number.isFinite(px) && typeof py === 'number' && Number.isFinite(py)
    ? { x: px, y: py }
    : fallbackFlowPosition(index);
}

function toFlowNodes(nodes: WorkflowNode[], selectedId: string | null): FlowNode[] {
  return nodes.map((node, index) => ({
    id: node.id,
    type: 'nexus',
    position: flowNodePosition(node, index),
    data: {
      label: node.name || node.id,
      nodeType: node.type,
      reference: node.agent || node.tool || null,
    },
    selected: node.id === selectedId,
    style: { width: flowNodeWidth(node.type) },
  }));
}

/**
 * Pick the port pair from the relative position of the two nodes. Side ports
 * keep the left-to-right flow readable; branches that drop below a step use
 * the bottom/top ports so the edge no longer loops back across its own card.
 */
function flowEdgeHandles(
  source: WorkflowNode,
  sourceIndex: number,
  target: WorkflowNode,
  targetIndex: number,
): FlowHandlePair {
  const sourcePosition = flowNodePosition(source, sourceIndex);
  const targetPosition = flowNodePosition(target, targetIndex);
  const sourceCentre = sourcePosition.x + flowNodeWidth(source.type) / 2;
  const targetCentre = targetPosition.x + flowNodeWidth(target.type) / 2;
  const dx = targetCentre - sourceCentre;
  const dy = targetPosition.y - sourcePosition.y;

  if (Math.abs(dx) < 138 && dy > 34) {
    return { sourceHandle: 'source-bottom', targetHandle: 'target-top' };
  }
  if (dx >= 0) return { sourceHandle: 'source-right', targetHandle: 'target-left' };
  // A leftward step with no downward offset still gets a clean U-route below
  // the source card instead of doubling back through both cards.
  return { sourceHandle: 'source-bottom', targetHandle: 'target-top' };
}

function toFlowEdges(edges: WorkflowEdge[], nodes: WorkflowNode[]): FlowEdge[] {
  const nodeById = new Map<string, { node: WorkflowNode; index: number }>();
  nodes.forEach((node, index) => nodeById.set(node.id, { node, index }));

  return edges.map((edge) => {
    const source = nodeById.get(edge.source);
    const target = nodeById.get(edge.target);
    const handles = source && target
      ? flowEdgeHandles(source.node, source.index, target.node, target.index)
      : { sourceHandle: 'source-right', targetHandle: 'target-left' };
    return {
      id: edge.id,
      source: edge.source,
      target: edge.target,
      ...handles,
      label: edge.label || edge.condition || undefined,
      type: 'smoothstep',
      markerEnd: { type: MarkerType.ArrowClosed, width: 15, height: 15, color: 'var(--primary)' },
      style: { stroke: 'var(--border-strong)', strokeWidth: 1.6 },
      labelStyle: { fill: 'var(--muted)', fontSize: 9, fontFamily: 'var(--font-mono)' },
      labelBgStyle: { fill: 'var(--bg-deep)', fillOpacity: 0.88 },
    };
  });
}

function FlowNodeCard({ data, selected }: NodeProps<FlowNode>) {
  const Icon = iconForNode(data.nodeType);
  const known = NODE_TYPE_SET.has(data.nodeType);
  const terminal = isTerminalFlowNode(data.nodeType);
  const subtitle = data.reference ? `${nodeTypeLabel(data.nodeType)} · ${data.reference}` : nodeTypeLabel(data.nodeType);
  return (
    <>
      <Handle type="target" position={Position.Left} id="target-left" className="flow-handle flow-handle--main" />
      <Handle type="source" position={Position.Right} id="source-right" className="flow-handle flow-handle--main" />
      {!terminal ? (
        <>
          <Handle type="source" position={Position.Bottom} id="source-bottom" className="flow-handle flow-handle--aux" />
          <Handle type="target" position={Position.Top} id="target-top" className="flow-handle flow-handle--aux" />
        </>
      ) : null}
      <div
        className={cx(
          'flow-node',
          `flow-node-${data.nodeType}`,
          terminal && 'flow-node--terminal',
          selected && 'is-selected',
          !known && 'is-unknown',
        )}
        title={`${data.label} · ${nodeTypeLabel(data.nodeType)}${data.reference ? ` · ${data.reference}` : ''}`}
      >
        <span className="flow-node-icon">
          <Icon size={terminal ? 13 : 16} strokeWidth={1.9} aria-hidden="true" />
        </span>
        <span className="flow-node-copy">
          <strong className="flow-node-title">{data.label}</strong>
          {!terminal ? <span className="flow-node-sub">{subtitle}</span> : null}
        </span>
      </div>
    </>
  );
}

const flowNodeTypes = { nexus: FlowNodeCard };

function viewportFromText(text: string): Viewport | null {
  try {
    const parsed: unknown = JSON.parse(text || '{}');
    if (!isPlainObject(parsed)) return null;
    const { x, y, zoom } = parsed as Record<string, unknown>;
    if (
      typeof x === 'number' &&
      Number.isFinite(x) &&
      typeof y === 'number' &&
      Number.isFinite(y) &&
      typeof zoom === 'number' &&
      Number.isFinite(zoom) &&
      zoom > 0
    ) {
      return { x, y, zoom };
    }
  } catch {
    // Invalid intermediate text while the form is being edited is harmless.
  }
  return null;
}

interface FlowCanvasProps {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  selectedId: string | null;
  initialViewport: Viewport | null;
  onSelect: (id: string | null) => void;
  onMoveNode: (id: string, position: { x: number; y: number }) => void;
  onDeleteNodes: (ids: string[]) => void;
  onDeleteEdges: (ids: string[]) => void;
  onConnect: (connection: Connection) => void;
}

function WorkflowCanvas({
  nodes,
  edges,
  selectedId,
  initialViewport,
  onSelect,
  onMoveNode,
  onDeleteNodes,
  onDeleteEdges,
  onConnect,
}: FlowCanvasProps) {
  const [flowNodes, setFlowNodes] = useState<FlowNode[]>(() => toFlowNodes(nodes, selectedId));
  const [flowEdges, setFlowEdges] = useState<FlowEdge[]>(() => toFlowEdges(edges, nodes));
  const canvasRef = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<ReactFlowInstance<FlowNode, FlowEdge> | null>(null);
  const nodeCountRef = useRef(nodes.length);
  const nodesSignature = JSON.stringify(nodes);
  const edgesSignature = JSON.stringify(edges);

  // The form / JSON editor stay the source of truth. Rebuild the controlled
  // React Flow elements whenever those definitions change from outside.
  useEffect(() => {
    setFlowNodes(toFlowNodes(nodes, selectedId));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodesSignature, selectedId]);
  useEffect(() => {
    setFlowEdges(toFlowEdges(edges, nodes));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [edgesSignature, nodesSignature]);
  useEffect(() => {
    const grew = nodes.length > nodeCountRef.current;
    nodeCountRef.current = nodes.length;
    if (!grew) return;
    // A palette click often places the new step just beyond the current
    // viewport. Re-frame the graph so the step that was just added is visible.
    requestAnimationFrame(() => {
      if (instanceRef.current) void instanceRef.current.fitView(FLOW_FIT_VIEW_OPTIONS);
    });
  }, [nodes.length]);

  const handleNodesChange: OnNodesChange<FlowNode> = (changes) => {
    setFlowNodes((current) => changes.applyTo(current));
  };
  const handleEdgesChange: OnEdgesChange<FlowEdge> = (changes) => {
    setFlowEdges((current) => changes.applyTo(current));
  };
  const handleInit = (instance: ReactFlowInstance<FlowNode, FlowEdge>) => {
    instanceRef.current = instance;
    // A workflow can carry a saved viewport from an older, wider layout. Honour
    // it only when every step is already inside the stage; otherwise fit the
    // whole graph so no node starts hidden behind the inspector.
    const container = canvasRef.current;
    if (!container) return;
    requestAnimationFrame(() => {
      if (!initialViewport) {
        void instance.fitView(FLOW_FIT_VIEW_OPTIONS);
        return;
      }
      const bounds = instance.getNodesBounds(instance.getNodes());
      if (!bounds || bounds.width === 0 || bounds.height === 0) {
        void instance.fitView(FLOW_FIT_VIEW_OPTIONS);
        return;
      }
      const { width, height } = container.getBoundingClientRect();
      const left = bounds.x * initialViewport.zoom + initialViewport.x;
      const top = bounds.y * initialViewport.zoom + initialViewport.y;
      const right = (bounds.x + bounds.width) * initialViewport.zoom + initialViewport.x;
      const bottom = (bounds.y + bounds.height) * initialViewport.zoom + initialViewport.y;
      const visible = left >= -8 && top >= -8 && right <= width + 8 && bottom <= height + 8;
      if (!visible) void instance.fitView(FLOW_FIT_VIEW_OPTIONS);
    });
  };

  return (
    <div
      className="flow-canvas"
      ref={canvasRef}
      aria-label={`Workflow canvas with ${nodes.length} nodes and ${edges.length} edges`}
    >
      <ReactFlow<FlowNode, FlowEdge>
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={flowNodeTypes}
        onNodesChange={handleNodesChange}
        onEdgesChange={handleEdgesChange}
        onInit={handleInit}
        onConnect={onConnect}
        onNodeClick={(_, node) => onSelect(node.id)}
        onPaneClick={() => onSelect(null)}
        onNodeDragStop={(_, node) => onMoveNode(node.id, node.position)}
        onNodesDelete={(deleted) => onDeleteNodes(deleted.map((node) => node.id))}
        onEdgesDelete={(deleted) => onDeleteEdges(deleted.map((edge) => edge.id))}
        defaultViewport={initialViewport ?? undefined}
        fitView={!initialViewport}
        fitViewOptions={FLOW_FIT_VIEW_OPTIONS}
        minZoom={0.2}
        maxZoom={2}
        deleteKeyCode={['Backspace', 'Delete']}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="var(--topology-grid)" />
        <Controls />
        <MiniMap
          pannable
          zoomable
          nodeColor="var(--primary)"
          nodeStrokeColor="var(--primary-strong)"
          maskColor="var(--bg-deep)"
        />
      </ReactFlow>
    </div>
  );
}

interface NodeInspectorProps {
  node: WorkflowNode;
  index: number;
  agents: Agent[];
  tools: Tool[];
  onPatch: (patch: Partial<WorkflowNode>) => void;
  onRename: (nextId: string) => void;
  onRemove: () => void;
  onClose: () => void;
}

interface CopilotNodeFieldsProps {
  config?: JsonObject;
  engine?: AgentEngineStatus;
  idPrefix: string;
  onPatch: (patch: Record<string, string>) => void;
}

/**
 * Per-node Copilot CLI overrides. These live in `node.config` because that is
 * the backend's engine_settings contract; empty fields inherit the agent.
 */
function CopilotNodeFields({ config, engine, idPrefix, onPatch }: CopilotNodeFieldsProps) {
  const valueOf = (key: string) => (typeof config?.[key] === 'string' ? (config[key] as string) : '');
  const model = valueOf('copilot_model');
  const effort = valueOf('copilot_reasoning_effort');
  const contextTier = valueOf('copilot_context_tier');
  const isAuto = model.trim().toLowerCase() === 'auto';
  const models = mergeOptions(engine?.model_options, model);
  const efforts = engine?.reasoning_efforts ?? ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'];
  const tiers = engine?.context_tiers ?? ['default', 'long_context'];

  return (
    <div className="flow-copilot-fields">
      <div className="flow-copilot-fields-head">
        <Cpu size={14} aria-hidden="true" />
        <span>Copilot CLI override</span>
        <span className="flow-copilot-optional">optional</span>
      </div>
      <p className="field-note">
        Empty fields inherit from the selected agent. This node can pin its own —model and reasoning flags when the
        workflow needs a different Copilot budget.
      </p>
      <Field
        label="Model override"
        htmlFor={`${idPrefix}-copilot-model`}
        hint="Passed to Copilot CLI as --model for this node only."
      >
        <>
          <Input
            id={`${idPrefix}-copilot-model`}
            list={`${idPrefix}-copilot-models`}
            value={model}
            onChange={(event) => onPatch({ copilot_model: event.target.value })}
            placeholder="Inherit from agent"
            autoComplete="off"
            spellCheck={false}
            className="mono"
          />
          <datalist id={`${idPrefix}-copilot-models`}>
            {models.map((item) => (
              <option key={item} value={item} />
            ))}
          </datalist>
        </>
      </Field>
      <div className="form-grid two">
        <Field
          label="Reasoning effort override"
          htmlFor={`${idPrefix}-copilot-effort`}
          hint="Passed as --reasoning-effort. auto cannot take an explicit effort."
        >
          <Select
            id={`${idPrefix}-copilot-effort`}
            value={effort}
            disabled={isAuto}
            onChange={(event) => onPatch({ copilot_reasoning_effort: event.target.value })}
          >
            <option value="">Inherit from agent</option>
            {efforts.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label="Context tier override"
          htmlFor={`${idPrefix}-copilot-context`}
          hint="Passed as --context; default and long_context are the Copilot tiers."
        >
          <Select
            id={`${idPrefix}-copilot-context`}
            value={contextTier}
            onChange={(event) => onPatch({ copilot_context_tier: event.target.value })}
          >
            <option value="">Inherit from agent</option>
            {tiers.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      {isAuto ? (
        <p className="field-note">auto decides its own model and effort; no explicit effort override is sent.</p>
      ) : null}
    </div>
  );
}

function mergeOptions(configured: string[] | undefined, current: string): string[] {
  const values = [...(configured ?? [])];
  if (current.trim() && !values.includes(current.trim())) values.push(current.trim());
  return values;
}

function NodeInspector({
  node,
  index,
  agents,
  tools,
  onPatch,
  onRename,
  onRemove,
  onClose,
}: NodeInspectorProps) {
  const systems = useSystem();
  const copilotEngine = systems.status?.agent_engine?.id === 'copilot';
  const configSignature = JSON.stringify(node.config ?? {});
  const [configText, setConfigText] = useState(() => prettyJson(node.config ?? {}));
  const [configError, setConfigError] = useState<string | null>(null);

  useEffect(() => {
    setConfigText(prettyJson(node.config ?? {}));
    setConfigError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [node.id, configSignature]);

  function applyConfig() {
    const parsed = parseObject(configText, 'Node config');
    if (!parsed.ok) {
      setConfigError(parsed.error);
      return;
    }
    setConfigError(null);
    onPatch({ config: parsed.value });
  }

  function patchCopilotConfig(patch: Record<string, string>) {
    const next: JsonObject = { ...(node.config ?? {}) };
    for (const [key, value] of Object.entries(patch)) {
      if (value.trim()) next[key] = value.trim();
      else delete next[key];
    }
    onPatch({ config: next });
  }

  return (
    <aside className="flow-inspector" aria-label={`Node inspector for ${node.name || node.id}`}>
      <div className="flow-inspector-head">
        <div>
          <span className="eyebrow">Node inspector</span>
          <h3>{node.name || node.id || 'Untitled step'}</h3>
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close node inspector" title="Close inspector">
          <X size={15} aria-hidden="true" />
        </button>
      </div>

      <div className="flow-inspector-fields">
        <Field label="Name" htmlFor="flow-node-name">
          <Input
            id="flow-node-name"
            value={node.name ?? ''}
            placeholder="Describe this step"
            onChange={(event) => onPatch({ name: event.target.value })}
          />
        </Field>
        <Field label="Node id" htmlFor="flow-node-id" hint="Referenced by edges.">
          <Input id="flow-node-id" value={node.id} onChange={(event) => onRename(event.target.value)} />
        </Field>
        <Field label="Type" htmlFor="flow-node-type">
          <Select
            id="flow-node-type"
            value={NODE_TYPE_SET.has(node.type) ? node.type : ''}
            onChange={(event) => onPatch({ type: event.target.value })}
          >
            {!NODE_TYPE_SET.has(node.type) ? <option value="">{node.type || 'Choose a type'}</option> : null}
            {NODE_TYPES.map((type) => (
              <option key={type} value={type}>
                {nodeTypeLabel(type)}
              </option>
            ))}
          </Select>
        </Field>
        <div className="form-grid two">
          <Field label="Agent slug" htmlFor="flow-node-agent" hint="Used by agent nodes.">
            <Input
              id="flow-node-agent"
              list="flow-agent-options"
              value={node.agent ?? ''}
              placeholder="researcher"
              onChange={(event) => onPatch({ agent: event.target.value.trim() ? event.target.value : null })}
            />
          </Field>
          <Field label="Tool slug" htmlFor="flow-node-tool" hint="Used by tool nodes.">
            <Input
              id="flow-node-tool"
              list="flow-tool-options"
              value={node.tool ?? ''}
              placeholder="web-search"
              onChange={(event) => onPatch({ tool: event.target.value.trim() ? event.target.value : null })}
            />
          </Field>
        </div>
        <Field label="Timeout (seconds)" htmlFor="flow-node-timeout" hint="Empty = platform default.">
          <Input
            id="flow-node-timeout"
            type="number"
            min={0}
            value={node.timeout_seconds ?? ''}
            placeholder="Default"
            onChange={(event) => {
              const raw = event.target.value;
              if (raw === '') {
                onPatch({ timeout_seconds: null });
                return;
              }
              const value = Number(raw);
              if (Number.isFinite(value)) onPatch({ timeout_seconds: Math.max(0, value) });
            }}
          />
        </Field>
        {node.type === 'agent' && copilotEngine ? (
          <CopilotNodeFields
            config={node.config}
            engine={systems.status?.agent_engine}
            idPrefix="flow-node"
            onPatch={patchCopilotConfig}
          />
        ) : null}
        <Field label="Config JSON" htmlFor="flow-node-config" error={configError}>
          <Textarea
            id="flow-node-config"
            rows={5}
            spellCheck={false}
            value={configText}
            onChange={(event) => {
              setConfigText(event.target.value);
              setConfigError(null);
            }}
          />
        </Field>
        <div className="flow-inspector-actions">
          <Button variant="secondary" size="sm" onClick={applyConfig}>
            Apply config
          </Button>
          <Button variant="danger" size="sm" icon={Trash2} onClick={onRemove}>
            Remove node
          </Button>
        </div>
        <p className="variant-hint">
          Step #{index + 1} · full mappings, retry policy and edge settings live in the Form and JSON tabs.
        </p>
      </div>

      <datalist id="flow-agent-options">
        {agents.map((agent) => (
          <option key={agent.id} value={agent.slug ?? ''}>
            {agent.name}
          </option>
        ))}
      </datalist>
      <datalist id="flow-tool-options">
        {tools.map((tool) => (
          <option key={tool.id} value={tool.slug ?? ''}>
            {tool.name}
          </option>
        ))}
      </datalist>
    </aside>
  );
}

/* ------------------------------------------------------------------- editor */

export default function WorkflowEditor() {
  const { id } = useParams<{ id: string }>();
  const isNew = !id || id === 'new';
  const navigate = useNavigate();
  const toast = useToast();
  const system = useSystem();
  const copilotEngine = system.status?.agent_engine?.id === 'copilot';

  const [fields, setFields] = useState<Fields>(() => defaultFields());
  const [savedSnapshot, setSavedSnapshot] = useState<string>(() => JSON.stringify(defaultFields()));
  const [hydratedId, setHydratedId] = useState<string | null>(null);
  const [view, setView] = useState<View>(isNew ? 'form' : 'canvas');
  const [jsonNodes, setJsonNodes] = useState('[]');
  const [jsonEdges, setJsonEdges] = useState('[]');
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [validating, setValidating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [testTarget, setTestTarget] = useState<TestTarget | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  useDocumentTitle(isNew ? 'New workflow' : fields.name || 'Workflow editor');

  const workflow = useApi<Workflow>(isNew ? null : `/workflows/${id}`);
  const agents = useApi<Collection<Agent>>('/agents?limit=500');
  const tools = useApi<Collection<Tool>>('/tools?limit=500');

  const snapshot = JSON.stringify(fields);
  const dirty = snapshot !== savedSnapshot;
  const hydrated = !isNew && hydratedId === id;

  // Pull fresh server state into the editor once per loaded workflow id.
  useEffect(() => {
    const wf = workflow.data;
    if (isNew || !wf || wf.id !== id || hydratedId === wf.id) return;
    const next = fieldsFromWorkflow(wf);
    setFields(next);
    setSavedSnapshot(JSON.stringify(next));
    setHydratedId(wf.id);
    setView('canvas');
    setSelectedNodeId(null);
    setValidation(null);
    setSaveError(null);
  }, [workflow.data, hydratedId, id, isNew]);

  // Any edit makes the previous validation result stale.
  useEffect(() => {
    setValidation(null);
  }, [snapshot]);

  function patch(patchValue: Partial<Fields>) {
    setFields((prev) => ({ ...prev, ...patchValue }));
  }

  const nodeIdSet = new Set(fields.nodes.map((n) => n.id));

  function patchNode(index: number, nodePatch: Partial<WorkflowNode>) {
    setFields((prev) => ({
      ...prev,
      nodes: prev.nodes.map((node, i) => (i === index ? { ...node, ...nodePatch } : node)),
    }));
  }

  function patchNodeCopilotConfig(index: number, patch: Record<string, string>) {
    const node = fields.nodes[index];
    if (!node) return;
    const next: JsonObject = { ...(node.config ?? {}) };
    for (const [key, value] of Object.entries(patch)) {
      if (value.trim()) next[key] = value.trim();
      else delete next[key];
    }
    patchNode(index, { config: next });
  }

  function changeNodeId(index: number, nextId: string) {
    const previousId = fields.nodes[index]?.id;
    if (previousId && selectedNodeId === previousId) setSelectedNodeId(nextId || null);
    setFields((prev) => {
      const oldId = prev.nodes[index]?.id;
      const nodes = prev.nodes.map((node, i) => (i === index ? { ...node, id: nextId } : node));
      const edges = oldId
        ? prev.edges.map((edge) => ({
            ...edge,
            source: edge.source === oldId ? nextId : edge.source,
            target: edge.target === oldId ? nextId : edge.target,
          }))
        : prev.edges;
      return { ...prev, nodes, edges };
    });
  }

  function changeNodePosition(index: number, axis: 'x' | 'y', raw: string) {
    const value = raw === '' ? 0 : Number(raw);
    if (!Number.isFinite(value)) return;
    const node = fields.nodes[index];
    if (!node) return;
    patchNode(index, { position: { x: node.position?.x ?? 0, y: node.position?.y ?? 0, [axis]: value } });
  }

  const NODE_ID_PREFIX: Record<string, string> = {
    start: 'start',
    end: 'end',
    agent: 'step',
    tool: 'tool',
    condition: 'check',
    parallel: 'parallel',
    join: 'join',
    human_approval: 'approval',
    subflow: 'subflow',
    transform: 'transform',
    delay: 'delay',
  };

  function addNode(type: string = 'agent') {
    const ids = new Set(fields.nodes.map((n) => n.id));
    const prefix = NODE_ID_PREFIX[type] ?? 'step';
    let n = fields.nodes.length + 1;
    while (ids.has(`${prefix}_${n}`)) n += 1;
    const node: WorkflowNode = {
      id: `${prefix}_${n}`,
      type,
      name: `New ${nodeTypeLabel(type)}`,
      config: {},
      position: {
        x: 60 + (fields.nodes.length % 3) * 300,
        y: 80 + Math.floor(fields.nodes.length / 3) * 140,
      },
    };
    setFields((prev) => ({ ...prev, nodes: [...prev.nodes, node] }));
    setSelectedNodeId(node.id);
  }

  function removeNode(index: number) {
    const selected = fields.nodes[index]?.id;
    setFields((prev) => {
      const removed = prev.nodes[index];
      if (!removed) return prev;
      return {
        ...prev,
        nodes: prev.nodes.filter((_, i) => i !== index),
        edges: prev.edges.filter((e) => e.source !== removed.id && e.target !== removed.id),
      };
    });
    if (selected && selectedNodeId === selected) setSelectedNodeId(null);
  }

  function removeNodes(ids: string[]) {
    if (ids.length === 0) return;
    setFields((prev) => ({
      ...prev,
      nodes: prev.nodes.filter((node) => !ids.includes(node.id)),
      edges: prev.edges.filter((edge) => !ids.includes(edge.source) && !ids.includes(edge.target)),
    }));
    setSelectedNodeId((current) => (current && ids.includes(current) ? null : current));
  }

  function removeEdges(ids: string[]) {
    if (ids.length === 0) return;
    setFields((prev) => ({ ...prev, edges: prev.edges.filter((edge) => !ids.includes(edge.id)) }));
  }

  function moveNode(id: string, position: { x: number; y: number }) {
    const index = fields.nodes.findIndex((node) => node.id === id);
    if (index < 0) return;
    const x = Math.round(position.x);
    const y = Math.round(position.y);
    const node = fields.nodes[index];
    if (node.position?.x === x && node.position?.y === y) return;
    patchNode(index, { position: { x, y } });
  }

  function connectNodes(connection: Connection) {
    if (!connection.source || !connection.target) return;
    if (connection.source === connection.target) {
      toast.info('A step cannot connect to itself.');
      return;
    }
    if (fields.edges.some((edge) => edge.source === connection.source && edge.target === connection.target)) {
      toast.info('These steps are already connected.');
      return;
    }
    setFields((prev) => {
      const ids = new Set(prev.edges.map((e) => e.id));
      let n = prev.edges.length + 1;
      while (ids.has(`edge_${n}`)) n += 1;
      const edge: WorkflowEdge = {
        id: `edge_${n}`,
        source: connection.source as string,
        target: connection.target as string,
        condition: null,
        label: null,
      };
      return { ...prev, edges: [...prev.edges, edge] };
    });
  }

  function addEdge() {
    if (fields.nodes.length < 2) {
      toast.info('Add at least two nodes before connecting them.');
      return;
    }
    setFields((prev) => {
      const ids = new Set(prev.edges.map((e) => e.id));
      let n = prev.edges.length + 1;
      while (ids.has(`edge_${n}`)) n += 1;
      const edge: WorkflowEdge = {
        id: `edge_${n}`,
        source: prev.nodes[0]?.id ?? '',
        target: prev.nodes[1]?.id ?? '',
        condition: null,
        label: null,
      };
      return { ...prev, edges: [...prev.edges, edge] };
    });
  }

  function patchEdge(index: number, edgePatch: Partial<WorkflowEdge>) {
    setFields((prev) => ({
      ...prev,
      edges: prev.edges.map((edge, i) => (i === index ? { ...edge, ...edgePatch } : edge)),
    }));
  }

  function removeEdge(index: number) {
    setFields((prev) => ({ ...prev, edges: prev.edges.filter((_, i) => i !== index) }));
  }

  const selectedNodeIndex = selectedNodeId
    ? fields.nodes.findIndex((node) => node.id === selectedNodeId)
    : -1;
  const selectedNode = selectedNodeIndex >= 0 ? fields.nodes[selectedNodeIndex] : null;
  const initialViewport = viewportFromText(fields.viewportText);

  function switchView(next: View) {
    if (next === view) return;
    if (next === 'json') {
      setJsonNodes(prettyJson(fields.nodes));
      setJsonEdges(prettyJson(fields.edges));
      setJsonError(null);
    }
    setView(next);
  }

  function applyJson() {
    const nodesParsed = parseJsonText(jsonNodes, 'Nodes', false);
    if (!nodesParsed.ok) {
      setJsonError(nodesParsed.error);
      return;
    }
    if (!Array.isArray(nodesParsed.value)) {
      setJsonError('Nodes must be a JSON array.');
      return;
    }
    const edgesParsed = parseJsonText(jsonEdges, 'Edges', false);
    if (!edgesParsed.ok) {
      setJsonError(edgesParsed.error);
      return;
    }
    if (!Array.isArray(edgesParsed.value)) {
      setJsonError('Edges must be a JSON array.');
      return;
    }
    for (let i = 0; i < nodesParsed.value.length; i += 1) {
      const node: unknown = nodesParsed.value[i];
      if (!isPlainObject(node)) {
        setJsonError(`Node ${i + 1} must be a JSON object.`);
        return;
      }
      if (typeof node.id !== 'string' || !node.id.trim()) {
        setJsonError(`Node ${i + 1} needs a non-empty string "id".`);
        return;
      }
      if (typeof node.type !== 'string' || !node.type.trim()) {
        setJsonError(`Node ${i + 1} needs a non-empty string "type".`);
        return;
      }
    }
    for (let i = 0; i < edgesParsed.value.length; i += 1) {
      const edge: unknown = edgesParsed.value[i];
      if (!isPlainObject(edge)) {
        setJsonError(`Edge ${i + 1} must be a JSON object.`);
        return;
      }
      if (
        typeof edge.id !== 'string' ||
        !edge.id.trim() ||
        typeof edge.source !== 'string' ||
        !edge.source.trim() ||
        typeof edge.target !== 'string' ||
        !edge.target.trim()
      ) {
        setJsonError(`Edge ${i + 1} needs string "id", "source" and "target" fields.`);
        return;
      }
    }
    const nextNodes = nodesParsed.value as WorkflowNode[];
    const nextEdges = edgesParsed.value as WorkflowEdge[];
    setFields((prev) => ({ ...prev, nodes: nextNodes, edges: nextEdges }));
    setJsonNodes(prettyJson(nextNodes));
    setJsonEdges(prettyJson(nextEdges));
    setJsonError(null);
    toast.success('JSON applied to the editor. Save the workflow to keep these changes.');
  }

  function buildInput(): { ok: true; input: WorkflowInput } | { ok: false; error: string } {
    if (!fields.name.trim()) return { ok: false, error: 'Give this workflow a name.' };
    const schema = parseObject(fields.inputSchemaText, 'Input schema');
    if (!schema.ok) return schema;
    const defaultInput = parseObject(fields.defaultInputText, 'Default input');
    if (!defaultInput.ok) return defaultInput;
    const viewport = parseObject(fields.viewportText, 'Viewport');
    if (!viewport.ok) return viewport;

    const nodeIds = new Set<string>();
    for (let i = 0; i < fields.nodes.length; i += 1) {
      const node = fields.nodes[i];
      const nodeId = String(node.id ?? '').trim();
      if (!nodeId) return { ok: false, error: `Node ${i + 1} needs an id.` };
      if (nodeIds.has(nodeId)) return { ok: false, error: `Node id "${nodeId}" is used more than once.` };
      if (!NODE_TYPE_SET.has(node.type)) {
        return { ok: false, error: `Node "${nodeId}" has unknown type "${node.type}".` };
      }
      nodeIds.add(nodeId);
    }
    const edgeIds = new Set<string>();
    for (let i = 0; i < fields.edges.length; i += 1) {
      const edge = fields.edges[i];
      const edgeId = String(edge.id ?? '').trim();
      if (!edgeId) return { ok: false, error: `Edge ${i + 1} needs an id.` };
      if (edgeIds.has(edgeId)) return { ok: false, error: `Edge id "${edgeId}" is used more than once.` };
      if (!String(edge.source ?? '').trim() || !String(edge.target ?? '').trim()) {
        return { ok: false, error: `Edge "${edgeId}" needs both a source and a target.` };
      }
      edgeIds.add(edgeId);
    }

    return {
      ok: true,
      input: {
        name: fields.name.trim(),
        slug: fields.slug.trim() || slugify(fields.name),
        description: fields.description.trim(),
        category: fields.category.trim() || 'general',
        mode: 'workflow',
        status: fields.status,
        tags: fields.tags,
        nodes: fields.nodes,
        edges: fields.edges,
        input_schema: schema.value,
        default_input: defaultInput.value,
        viewport: viewport.value,
      },
    };
  }

  async function handleSave() {
    const built = buildInput();
    if (!built.ok) {
      setSaveError(built.error);
      toast.error(built.error);
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      if (isNew) {
        const created = await definitions.createWorkflow(built.input);
        toast.success(`Workflow “${created.name || built.input.name}” created.`);
        setSavedSnapshot(snapshot);
        navigate(`/workflows/${created.id}`, { replace: true });
      } else {
        const updated = await definitions.updateWorkflow(id as string, built.input);
        setSavedSnapshot(snapshot);
        toast.success(`Workflow saved${updated.version ? ` · v${updated.version}` : ''}.`);
        workflow.reload();
      }
    } catch (err) {
      const message = errorMessage(err);
      setSaveError(message);
      toast.error(message);
    } finally {
      setSaving(false);
    }
  }

  async function handleValidate() {
    if (isNew) {
      toast.info('Save the workflow first, then validate it.');
      return;
    }
    if (dirty) {
      toast.info('Save your changes first — validation checks the saved version.');
      return;
    }
    setValidating(true);
    try {
      const result = await definitions.validateWorkflow(id as string);
      setValidation(result);
      if (result.valid) toast.success('Validation passed.');
      else toast.error('Validation found issues. See the panel above.');
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setValidating(false);
    }
  }

  function openTestRun() {
    if (isNew || !id) {
      toast.info('Save the workflow first, then test-run it.');
      return;
    }
    const defaultInput = parseObject(fields.defaultInputText, 'Default input');
    if (!defaultInput.ok) {
      toast.error(defaultInput.error);
      return;
    }
    const task = typeof defaultInput.value.task === 'string' ? defaultInput.value.task : undefined;
    setTestTarget({ id, name: fields.name.trim() || 'Workflow', task, input: defaultInput.value });
  }

  if (!isNew && !hydrated) {
    if (workflow.error && !workflow.loading) {
      return (
        <div className="editor-page">
          <Link to="/workflows" className="back-link">
            <ArrowLeft size={15} aria-hidden="true" /> Back to workflows
          </Link>
          <ErrorBlock message={workflow.error} onRetry={workflow.reload} title="Could not load this workflow" />
        </div>
      );
    }
    return <PageLoader label="Loading workflow…" />;
  }

  const title = isNew ? 'New workflow' : fields.name.trim() || 'Workflow editor';

  return (
    <div className="editor-page">
      <Link to="/workflows" className="back-link">
        <ArrowLeft size={15} aria-hidden="true" /> Back to workflows
      </Link>

      <PageHeader
        eyebrow={isNew ? 'Workflow builder' : 'Workflow editor'}
        title={title}
        description="Chain agents, tools and control steps. Preview the graph, edit nodes and edges, then validate the saved version."
        actions={
          <>
            <Button
              variant="secondary"
              icon={ShieldCheck}
              loading={validating}
              onClick={() => void handleValidate()}
              title={isNew ? 'Save the workflow before validating' : dirty ? 'Save your changes before validating' : 'Validate the saved workflow'}
            >
              Validate
            </Button>
            <Button
              variant="secondary"
              icon={FlaskConical}
              onClick={openTestRun}
              disabled={isNew}
              title={isNew ? 'Save the workflow before test-running' : 'Start a test run with the saved workflow'}
            >
              Test run
            </Button>
            <Button variant="primary" icon={Save} loading={saving} onClick={() => void handleSave()}>
              {isNew ? 'Create workflow' : 'Save changes'}
            </Button>
          </>
        }
      />

      {(dirty || isNew) && (
        <div className="editor-status-row">
          <span className="editor-dirty-badge">● Unsaved changes</span>
          {!isNew && dirty ? (
            <span className="muted small">
              Validate and Test run use the last saved version — save first to check your edits.
            </span>
          ) : (
            <span className="muted small">Fill in the details below, then create the workflow.</span>
          )}
        </div>
      )}

      {workflow.error && hydrated ? (
        <Callout tone="warning" title="Could not refresh workflow">
          {workflow.error}{' '}
          <button type="button" className="link-button" onClick={workflow.reload}>
            Try again
          </button>
        </Callout>
      ) : null}

      {!isNew && !dirty ? (
        <div className="editor-meta-row">
          <span className="mono chip">{id}</span>
          <CopyButton text={id ?? ''} />
          <span className="muted small">
            v{workflow.data?.version ?? 1}
            {workflow.data?.updated_at ? ` · Updated ${formatDateTime(workflow.data.updated_at)}` : ''}
          </span>
        </div>
      ) : null}

      {saveError ? (
        <Callout tone="danger" title="Could not save workflow">
          {saveError}
        </Callout>
      ) : null}

      {validation ? <ValidationPanel result={validation} /> : null}

      <div className="view-tabs" role="tablist" aria-label="Workflow editor view">
        <button
          type="button"
          role="tab"
          aria-selected={view === 'canvas'}
          className={cx('view-tab', view === 'canvas' && 'is-active')}
          onClick={() => switchView('canvas')}
        >
          <LayoutGrid size={15} aria-hidden="true" /> Canvas
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={view === 'form'}
          className={cx('view-tab', view === 'form' && 'is-active')}
          onClick={() => switchView('form')}
        >
          <List size={15} aria-hidden="true" /> Form editor
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={view === 'json'}
          className={cx('view-tab', view === 'json' && 'is-active')}
          onClick={() => switchView('json')}
        >
          <Braces size={15} aria-hidden="true" /> JSON
        </button>
      </div>

      {view === 'canvas' ? (
        <section className="panel canvas-panel">
          <SectionHead
            icon={LayoutGrid}
            title="Workflow canvas"
            hint="Drag steps to arrange them, pull from an output handle to a target handle to connect them, and select a step to inspect it."
            actions={
              <Button variant="secondary" size="sm" icon={Plus} onClick={() => addNode()}>
                Add agent step
              </Button>
            }
          />
          {fields.nodes.length === 0 ? (
            <EmptyState
              icon={GitBranch}
              title="No nodes yet"
              message="Add a step with the button above, or switch to the Form editor to start building."
              action={
                <Button variant="primary" icon={Plus} onClick={() => addNode()}>
                  Add node
                </Button>
              }
            />
          ) : (
            <>
              <div className="flow-palette" role="toolbar" aria-label="Add a node">
                <span className="flow-palette-label">Add node</span>
                {NODE_TYPES.map((type) => {
                  const Icon = iconForNode(type);
                  return (
                    <button
                      key={type}
                      type="button"
                      className="flow-palette-item"
                      onClick={() => addNode(type)}
                      title={`Add a ${nodeTypeLabel(type)} node`}
                    >
                      <Icon size={13} aria-hidden="true" />
                      <span>{nodeTypeLabel(type)}</span>
                    </button>
                  );
                })}
              </div>
              <div className="flow-workspace">
                <div className="flow-stage">
                  <WorkflowCanvas
                    nodes={fields.nodes}
                    edges={fields.edges}
                    selectedId={selectedNodeId}
                    initialViewport={initialViewport}
                    onSelect={setSelectedNodeId}
                    onMoveNode={moveNode}
                    onDeleteNodes={removeNodes}
                    onDeleteEdges={removeEdges}
                    onConnect={connectNodes}
                  />
                </div>
                {selectedNode && selectedNodeIndex >= 0 ? (
                  <NodeInspector
                    node={selectedNode}
                    index={selectedNodeIndex}
                    agents={agents.data?.items ?? []}
                    tools={tools.data?.items ?? []}
                    onPatch={(nodePatch) => patchNode(selectedNodeIndex, nodePatch)}
                    onRename={(nextId) => changeNodeId(selectedNodeIndex, nextId)}
                    onRemove={() => removeNode(selectedNodeIndex)}
                    onClose={() => setSelectedNodeId(null)}
                  />
                ) : (
                  <aside className="flow-inspector is-empty" aria-label="Node inspector">
                    <span className="eyebrow">Node inspector</span>
                    <p>Select a step on the canvas to edit its name, type, references and configuration here.</p>
                    <p className="variant-hint">
                      Drag from a node&apos;s output handle to a target handle to connect steps. With a step or edge selected,
                      press Delete or Backspace to remove it.
                    </p>
                  </aside>
                )}
              </div>
            </>
          )}
          <p className="variant-hint">
            <HelpCircle size={13} aria-hidden="true" /> {fields.nodes.length} nodes · {fields.edges.length} edges. Layout changes
            are saved as each node&apos;s position; advanced mappings and retry settings live in the Form editor and JSON tab.
          </p>
        </section>
      ) : null}

      {view === 'form' ? (
        <>
          <section className="panel editor-panel">
            <SectionHead icon={Layers} title="Details" hint="How this workflow is named and organised in the library." />
            <div className="form-grid two">
              <Field label="Name" htmlFor="wf-name" required>
                <Input
                  id="wf-name"
                  value={fields.name}
                  placeholder="e.g. Weekly research brief"
                  onChange={(e) => patch({ name: e.target.value })}
                />
              </Field>
              <Field label="Slug" htmlFor="wf-slug" hint="Leave empty to generate it from the name.">
                <Input
                  id="wf-slug"
                  value={fields.slug}
                  placeholder="weekly-research-brief"
                  onChange={(e) => patch({ slug: e.target.value })}
                />
              </Field>
            </div>
            <div className="form-grid three">
              <Field label="Category" htmlFor="wf-category">
                <Input
                  id="wf-category"
                  value={fields.category}
                  placeholder="general"
                  onChange={(e) => patch({ category: e.target.value })}
                />
              </Field>
              <Field label="Status" htmlFor="wf-status" hint="Published workflows appear as ready-to-run.">
                <Select id="wf-status" value={fields.status} onChange={(e) => patch({ status: e.target.value })}>
                  <option value="draft">Draft</option>
                  <option value="published">Published</option>
                  <option value="archived">Archived</option>
                </Select>
              </Field>
              <Field label="Version" hint="Managed by the server.">
                <Input value={isNew ? '—' : `v${workflow.data?.version ?? 1}`} readOnly disabled />
              </Field>
            </div>
            <Field label="Description" htmlFor="wf-description" hint="What does this workflow accomplish?">
              <Textarea
                id="wf-description"
                rows={3}
                value={fields.description}
                placeholder="Collect sources, draft a brief, then review it with a human editor…"
                onChange={(e) => patch({ description: e.target.value })}
              />
            </Field>
            <Field label="Tags" hint="Used for filtering and discovery.">
              <TagInput value={fields.tags} onChange={(tags) => patch({ tags })} placeholder="e.g. research, weekly" />
            </Field>
          </section>

          <section className="panel editor-panel">
            <SectionHead
              icon={GitBranch}
              title="Nodes"
              hint="Each node is one step. Agent and tool nodes reference definitions by slug."
              actions={
                <Button variant="secondary" size="sm" icon={Plus} onClick={() => addNode()}>
                  Add node
                </Button>
              }
            />
            {fields.nodes.length === 0 ? (
              <EmptyState
                icon={GitBranch}
                title="This workflow has no nodes"
                message="Add the first step to get started. You can also start from a template."
                action={
                  <Button variant="primary" icon={Plus} onClick={() => addNode()}>
                    Add node
                  </Button>
                }
              />
            ) : (
              <div className="node-editor-list">
                {fields.nodes.map((node, index) => (
                  <div className="node-editor" key={index}>
                    <div className="node-editor-head">
                      <span className="node-order">#{index + 1}</span>
                      <span className="node-editor-title">{node.name || node.id || 'Untitled step'}</span>
                      <span className="muted small node-type-chip">{nodeTypeLabel(node.type)}</span>
                      <button
                        type="button"
                        className="icon-btn danger"
                        onClick={() => removeNode(index)}
                        title="Remove node (also removes its edges)"
                        aria-label={`Remove node ${node.name || node.id}`}
                      >
                        <Trash2 size={15} aria-hidden="true" />
                      </button>
                    </div>
                    <div className="form-grid three">
                      <Field label="Node id" htmlFor={`wf-node-${index}-id`} hint="Referenced by edges.">
                        <Input
                          id={`wf-node-${index}-id`}
                          value={node.id}
                          onChange={(e) => changeNodeId(index, e.target.value)}
                        />
                      </Field>
                      <Field label="Type" htmlFor={`wf-node-${index}-type`}>
                        <Select
                          id={`wf-node-${index}-type`}
                          value={NODE_TYPE_SET.has(node.type) ? node.type : ''}
                          onChange={(e) => patchNode(index, { type: e.target.value })}
                        >
                          {!NODE_TYPE_SET.has(node.type) ? <option value="">{node.type || 'Choose a type'}</option> : null}
                          {NODE_TYPES.map((type) => (
                            <option key={type} value={type}>
                              {nodeTypeLabel(type)}
                            </option>
                          ))}
                        </Select>
                      </Field>
                      <Field label="Name" htmlFor={`wf-node-${index}-name`}>
                        <Input
                          id={`wf-node-${index}-name`}
                          value={node.name ?? ''}
                          placeholder="Describe this step"
                          onChange={(e) => patchNode(index, { name: e.target.value })}
                        />
                      </Field>
                    </div>
                    {copilotEngine && node.type === 'agent' ? (
                      <CopilotNodeFields
                        config={node.config}
                        engine={system.status?.agent_engine}
                        idPrefix={`wf-node-${index}`}
                        onPatch={(patch) => patchNodeCopilotConfig(index, patch)}
                      />
                    ) : null}
                    <div className="form-grid three">
                      <Field label="Agent slug" htmlFor={`wf-node-${index}-agent`} hint="Used by agent nodes.">
                        <Input
                          id={`wf-node-${index}-agent`}
                          list="wf-agent-options"
                          value={node.agent ?? ''}
                          placeholder="researcher"
                          onChange={(e) => patchNode(index, { agent: e.target.value.trim() ? e.target.value : null })}
                        />
                      </Field>
                      <Field label="Tool slug" htmlFor={`wf-node-${index}-tool`} hint="Used by tool nodes.">
                        <Input
                          id={`wf-node-${index}-tool`}
                          list="wf-tool-options"
                          value={node.tool ?? ''}
                          placeholder="web-search"
                          onChange={(e) => patchNode(index, { tool: e.target.value.trim() ? e.target.value : null })}
                        />
                      </Field>
                      <Field label="Timeout (seconds)" htmlFor={`wf-node-${index}-timeout`} hint="Empty = platform default.">
                        <Input
                          id={`wf-node-${index}-timeout`}
                          type="number"
                          min={0}
                          value={node.timeout_seconds ?? ''}
                          placeholder="Default"
                          onChange={(e) => {
                            const raw = e.target.value;
                            if (raw === '') {
                              patchNode(index, { timeout_seconds: null });
                              return;
                            }
                            const value = Number(raw);
                            if (Number.isFinite(value)) patchNode(index, { timeout_seconds: Math.max(0, value) });
                          }}
                        />
                      </Field>
                    </div>
                    <div className="form-grid three">
                      <Field label="Position X" htmlFor={`wf-node-${index}-x`}>
                        <Input
                          id={`wf-node-${index}-x`}
                          type="number"
                          value={node.position?.x ?? 0}
                          onChange={(e) => changeNodePosition(index, 'x', e.target.value)}
                        />
                      </Field>
                      <Field label="Position Y" htmlFor={`wf-node-${index}-y`}>
                        <Input
                          id={`wf-node-${index}-y`}
                          type="number"
                          value={node.position?.y ?? 0}
                          onChange={(e) => changeNodePosition(index, 'y', e.target.value)}
                        />
                      </Field>
                      <div className="node-advanced-hint">
                        <HelpCircle size={13} aria-hidden="true" />
                        <span>
                          Config, mappings, retry policy and other node fields can be edited in the <strong>JSON</strong> tab.
                        </span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
            <datalist id="wf-agent-options">
              {(agents.data?.items ?? []).map((agent) => (
                <option key={agent.id} value={agent.slug ?? ''}>
                  {agent.name}
                </option>
              ))}
            </datalist>
            <datalist id="wf-tool-options">
              {(tools.data?.items ?? []).map((tool) => (
                <option key={tool.id} value={tool.slug ?? ''}>
                  {tool.name}
                </option>
              ))}
            </datalist>
          </section>

          <section className="panel editor-panel">
            <SectionHead
              icon={GitBranch}
              title="Edges"
              hint="Connect steps. Use a condition to branch based on upstream output."
              actions={
                <Button
                  variant="secondary"
                  size="sm"
                  icon={Plus}
                  onClick={addEdge}
                  disabled={fields.nodes.length < 2}
                  title={fields.nodes.length < 2 ? 'Add at least two nodes first' : undefined}
                >
                  Add edge
                </Button>
              }
            />
            {fields.edges.length === 0 ? (
              <p className="muted node-editor-empty">
                No connections yet. Add an edge to describe how work flows from one step to the next.
              </p>
            ) : (
              <div className="edge-editor-list">
                {fields.edges.map((edge, index) => (
                  <div className="edge-editor" key={index}>
                    <div className="form-grid four">
                      <Field label="Edge id" htmlFor={`wf-edge-${index}-id`}>
                        <Input
                          id={`wf-edge-${index}-id`}
                          value={edge.id}
                          onChange={(e) => patchEdge(index, { id: e.target.value })}
                        />
                      </Field>
                      <Field label="From" htmlFor={`wf-edge-${index}-source`}>
                        <Select
                          id={`wf-edge-${index}-source`}
                          value={edge.source}
                          onChange={(e) => patchEdge(index, { source: e.target.value })}
                        >
                          {!nodeIdSet.has(edge.source) ? (
                            <option value={edge.source}>{edge.source || '—'} (missing node)</option>
                          ) : null}
                          {fields.nodes.map((node, n) => (
                            <option key={`${n}-${node.id}`} value={node.id}>
                              {node.name || node.id}
                            </option>
                          ))}
                        </Select>
                      </Field>
                      <Field label="To" htmlFor={`wf-edge-${index}-target`}>
                        <Select
                          id={`wf-edge-${index}-target`}
                          value={edge.target}
                          onChange={(e) => patchEdge(index, { target: e.target.value })}
                        >
                          {!nodeIdSet.has(edge.target) ? (
                            <option value={edge.target}>{edge.target || '—'} (missing node)</option>
                          ) : null}
                          {fields.nodes.map((node, n) => (
                            <option key={`${n}-${node.id}`} value={node.id}>
                              {node.name || node.id}
                            </option>
                          ))}
                        </Select>
                      </Field>
                      <div className="edge-remove-cell">
                        <button
                          type="button"
                          className="icon-btn danger"
                          onClick={() => removeEdge(index)}
                          title="Remove edge"
                          aria-label={`Remove edge ${edge.id}`}
                        >
                          <Trash2 size={15} aria-hidden="true" />
                        </button>
                      </div>
                    </div>
                    <div className="form-grid two">
                      <Field label="Condition (optional)" htmlFor={`wf-edge-${index}-condition`} hint="Leave empty for an unconditional edge.">
                        <Input
                          id={`wf-edge-${index}-condition`}
                          value={edge.condition ?? ''}
                          placeholder='e.g. output.score >= 0.8'
                          onChange={(e) => patchEdge(index, { condition: e.target.value || null })}
                        />
                      </Field>
                      <Field label="Label (optional)" htmlFor={`wf-edge-${index}-label`}>
                        <Input
                          id={`wf-edge-${index}-label`}
                          value={edge.label ?? ''}
                          placeholder="Shown on the graph preview"
                          onChange={(e) => patchEdge(index, { label: e.target.value || null })}
                        />
                      </Field>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="panel editor-panel">
            <SectionHead
              icon={Braces}
              title="Inputs & viewport"
              hint="JSON objects sent with every run. Keep the defaults small — the task field is what users edit in the launcher."
            />
            <div className="json-editor-grid">
              <Field label="Input schema" htmlFor="wf-input-schema" hint="JSON Schema describing the run input.">
                <Textarea
                  id="wf-input-schema"
                  className="code-textarea"
                  rows={8}
                  spellCheck={false}
                  value={fields.inputSchemaText}
                  onChange={(e) => patch({ inputSchemaText: e.target.value })}
                />
              </Field>
              <Field label="Default input" htmlFor="wf-default-input" hint="Starting values for input; often a task string.">
                <Textarea
                  id="wf-default-input"
                  className="code-textarea"
                  rows={8}
                  spellCheck={false}
                  value={fields.defaultInputText}
                  onChange={(e) => patch({ defaultInputText: e.target.value })}
                />
              </Field>
              <Field label="Viewport" htmlFor="wf-viewport" hint="Optional UI hint (x, y, zoom) — stored as-is.">
                <Textarea
                  id="wf-viewport"
                  className="code-textarea"
                  rows={8}
                  spellCheck={false}
                  value={fields.viewportText}
                  onChange={(e) => patch({ viewportText: e.target.value })}
                />
              </Field>
            </div>
          </section>
        </>
      ) : null}

      {view === 'json' ? (
        <section className="panel editor-panel">
          <SectionHead
            icon={Braces}
            title="Nodes & edges JSON"
            hint="Full control for config, input/output mappings, retry policy and condition expressions. Apply to load the text into the editor — nothing is saved until you press Save."
            actions={
              <Button variant="primary" size="sm" icon={Braces} onClick={applyJson}>
                Apply JSON
              </Button>
            }
          />
          {jsonError ? (
            <Callout tone="danger" title="JSON could not be applied">
              {jsonError}
            </Callout>
          ) : null}
          <div className="json-editor-grid two">
            <Field label="Nodes" htmlFor="wf-json-nodes" hint="Array of WorkflowNode objects (id, type, name, config, agent, tool, position…).">
              <Textarea
                id="wf-json-nodes"
                className="code-textarea json-textarea"
                rows={20}
                spellCheck={false}
                value={jsonNodes}
                onChange={(e) => setJsonNodes(e.target.value)}
              />
            </Field>
            <Field label="Edges" htmlFor="wf-json-edges" hint="Array of WorkflowEdge objects (id, source, target, condition, label).">
              <Textarea
                id="wf-json-edges"
                className="code-textarea json-textarea"
                rows={20}
                spellCheck={false}
                value={jsonEdges}
                onChange={(e) => setJsonEdges(e.target.value)}
              />
            </Field>
          </div>
          <p className="variant-hint">
            <HelpCircle size={13} aria-hidden="true" /> Unknown node fields are kept. Node types include start, end, agent, tool,
            condition, parallel, join, human_approval, subflow, transform and delay.
          </p>
        </section>
      ) : null}

      <div className="editor-footer">
        <Link to="/workflows" className="btn btn-ghost">
          Cancel
        </Link>
        <div className="editor-footer-actions">
          <Button variant="primary" icon={Save} loading={saving} onClick={() => void handleSave()}>
            {isNew ? 'Create workflow' : 'Save changes'}
          </Button>
        </div>
      </div>

      <TestRunDialog open={Boolean(testTarget)} kind="workflow" target={testTarget} onClose={() => setTestTarget(null)} />
    </div>
  );
}
