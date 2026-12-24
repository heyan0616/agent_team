import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import { createPortal } from 'react-dom';
import {
  Background,
  BackgroundVariant,
  Controls,
  ReactFlow,
} from '@xyflow/react';
import type { Edge, Node, NodeProps, ReactFlowInstance } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {
  Braces,
  Crown,
  Hexagon,
  Layers,
  MousePointer2,
  Network,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wrench,
  X,
} from 'lucide-react';
import type { Agent } from '../api/types';
import { Avatar, Button, Field, SectionHead, Select, Textarea } from './ui';
import { cx } from '../lib/format';

const NODE_W = 204;
const NODE_H = 176;
const CELL_GAP = 3;

type MemberField = { agent: string; responsibility: string };

type HiveNodeData = {
  index: number | null;
  name: string;
  role: string;
  slug: string;
  responsibility: string;
  agent?: Agent;
  isCoordinator: boolean;
  isReviewer: boolean;
  isUnassigned: boolean;
  onHover: (nodeId: string, element: HTMLElement) => void;
  onLeave: () => void;
  onSelect: (index: number | null) => void;
};

type HiveFlowNode = Node<HiveNodeData, 'hiveAgent'>;
type HiveFlowEdge = Edge;
type HexSlot = { x: number; y: number };

type DossierAnchor = { left: number; top: number; right: number; bottom: number };
type DossierState = { nodeId: string; anchor: DossierAnchor };

const hiveNodeTypes = { hiveAgent: HiveAgentNode };

function twoDigit(value: number): string {
  return String(value + 1).padStart(2, '0');
}

/**
 * Slots on a flat-top honeycomb lattice. Every cell has one size, so the
 * centre-to-centre steps come from the same axial basis for every ring.
 * Small counts use a symmetric rosette; beyond six peers the full rings
 * (12, 18, … cells) are generated on the same lattice rather than an orbit.
 */
function ringSlots(count: number): HexSlot[] {
  const dx = NODE_W * 0.75 + CELL_GAP;
  const dy = NODE_H * 0.5 + CELL_GAP;
  const vertical = NODE_H + CELL_GAP * 1.5;
  const n = { x: 0, y: -vertical };
  const ne = { x: dx, y: -dy };
  const se = { x: dx, y: dy };
  const s = { x: 0, y: vertical };
  const sw = { x: -dx, y: dy };
  const nw = { x: -dx, y: -dy };

  const symmetric: Record<number, HexSlot[]> = {
    0: [],
    1: [n],
    2: [n, s],
    3: [nw, ne, s],
    4: [nw, ne, sw, se],
    5: [n, nw, ne, sw, se],
    6: [n, ne, se, s, sw, nw],
  };
  if (count <= 6) return symmetric[count] ?? [];

  const slots = [...symmetric[6]];

  const clockwiseAngle = (cell: HexSlot) =>
    (Math.atan2(cell.x, -cell.y) + Math.PI * 2) % (Math.PI * 2);

  /**
   * Every cell outside ring one is an integer combination of the two lattice
   * steps. Enumerating by the hex distance (rather than by an ellipse) keeps
   * each ring adjacent to the cells inside it: ring two has 12 cells, ring
   * three 18, and so on.
   */
  const ringCells = (distance: number): HexSlot[] => {
    const cells: HexSlot[] = [];
    for (let q = -distance; q <= distance; q += 1) {
      for (let r = -distance; r <= distance; r += 1) {
        if (Math.max(Math.abs(q), Math.abs(r), Math.abs(q + r)) !== distance) continue;
        cells.push({ x: r * dx, y: -q * vertical - r * dy });
      }
    }
    return cells.sort((a, b) => clockwiseAngle(a) - clockwiseAngle(b));
  };

  /**
   * Fill a partially used ring from the top downwards in mirror pairs so a
   * half-filled ring stays balanced. The second-ring order keeps the familiar
   * top/bottom first, then the next mirrored pair around the compass.
   */
  const partialRing = (cells: HexSlot[], take: number): HexSlot[] => {
    const top = cells[0];
    const bottom = cells[cells.length / 2];
    const pairCount = cells.length / 2 - 1;
    let pairOrder = Array.from({ length: pairCount }, (_, index) => index + 1);

    if (cells.length === 12) {
      pairOrder = [4, 2, 5, 3, 1];
    } else {
      // Spread the pairs around the ring's sides before tightening the gaps.
      pairOrder.sort(
        (a, b) =>
          Math.abs(a - cells.length / 4) - Math.abs(b - cells.length / 4) || a - b,
      );
    }

    const result: HexSlot[] = [top];
    const needsBottom = take % 2 === 0;
    if (needsBottom) result.push(bottom);
    const selectedPairs = Math.floor((take - (needsBottom ? 2 : 1)) / 2);
    pairOrder.slice(0, selectedPairs).forEach((pair) => {
      result.push(cells[pair], cells[cells.length - pair]);
    });
    return result;
  };

  let remaining = count - 6;
  let distance = 2;
  while (remaining > 0) {
    const cells = ringCells(distance);
    if (remaining >= cells.length) {
      slots.push(...cells);
      remaining -= cells.length;
    } else {
      slots.push(...partialRing(cells, remaining));
      remaining = 0;
    }
    distance += 1;
  }
  return slots;
}

interface Placement {
  id: string;
  index: number | null;
  data: HiveNodeData;
  x: number;
  y: number;
  width: number;
  height: number;
}

function buildFlow(
  members: MemberField[],
  coordinator: string,
  reviewer: string,
  agents: Agent[],
  selectedIndex: number | null,
  showDossier: (nodeId: string, element: HTMLElement) => void,
  hideDossier: () => void,
  onSelect: (index: number | null) => void,
): HiveFlowNode[] {
  const agentBySlug = new Map<string, Agent>();
  agents.forEach((agent) => {
    if (agent.slug) agentBySlug.set(agent.slug, agent);
  });

  const coordinatorSlug = coordinator.trim();
  const reviewerSlug = reviewer.trim();
  const leaderIndex = coordinatorSlug
    ? members.findIndex((member) => member.agent.trim() === coordinatorSlug)
    : -1;
  const leaderAgent = coordinatorSlug ? agentBySlug.get(coordinatorSlug) : undefined;
  const peerIndexes = members.map((_, index) => index).filter((index) => index !== leaderIndex);
  const placements: Placement[] = [];

  const memberData = (index: number): HiveNodeData => {
    const member = members[index];
    const slug = member.agent.trim();
    const agent = slug ? agentBySlug.get(slug) : undefined;
    return {
      index,
      slug,
      name: agent?.name || slug || 'Choose an agent',
      role: agent?.role || (slug ? 'Not in the agent registry' : 'Unassigned node'),
      responsibility: member.responsibility.trim(),
      agent,
      isCoordinator: index === leaderIndex && Boolean(coordinatorSlug),
      isReviewer: Boolean(reviewerSlug) && slug === reviewerSlug,
      isUnassigned: !slug,
      onHover: showDossier,
      onLeave: hideDossier,
      onSelect,
    };
  };

  if (coordinatorSlug) {
    if (leaderIndex >= 0) {
      placements.push({
        id: `member-${leaderIndex}`,
        index: leaderIndex,
        data: memberData(leaderIndex),
        x: -NODE_W / 2,
        y: -NODE_H / 2,
        width: NODE_W,
        height: NODE_H,
      });
    } else {
      const id = `coordinator-${coordinatorSlug}`;
      placements.push({
        id,
        index: null,
        data: {
          index: null,
          slug: coordinatorSlug,
          name: leaderAgent?.name || coordinatorSlug,
          role: leaderAgent?.role || 'Coordinator · not in the agent registry',
          responsibility: 'Sets the plan and brings the team’s work together.',
          agent: leaderAgent,
          isCoordinator: true,
          isReviewer: false,
          isUnassigned: false,
          onHover: showDossier,
          onLeave: hideDossier,
          onSelect,
        },
        x: -NODE_W / 2,
        y: -NODE_H / 2,
        width: NODE_W,
        height: NODE_H,
      });
    }
  }

  if (peerIndexes.length > 0) {
    const slots = ringSlots(peerIndexes.length);
    peerIndexes.forEach((index, order) => {
      const slot = slots[order] ?? { x: 0, y: 0 };
      placements.push({
        id: `member-${index}`,
        index,
        data: memberData(index),
        x: slot.x - NODE_W / 2,
        y: slot.y - NODE_H / 2,
        width: NODE_W,
        height: NODE_H,
      });
    });
  }

  const nodes: HiveFlowNode[] = placements.map((placement) => ({
    id: placement.id,
    type: 'hiveAgent',
    position: { x: placement.x, y: placement.y },
    data: placement.data,
    selected: placement.index !== null && placement.index === selectedIndex,
    style: { width: placement.width, height: placement.height },
    draggable: false,
    connectable: false,
  }));

  return nodes;
}

function HiveAgentNode({ id, data, selected }: NodeProps<HiveFlowNode>) {
  const positionLabel = data.isCoordinator
    ? 'Coordinator'
    : data.index !== null
      ? `Node ${twoDigit(data.index)}`
      : 'Node';
  const label = data.isUnassigned
    ? `${positionLabel}. Unassigned node. Select to choose an agent.`
    : `${data.name}, ${data.role}${data.isCoordinator ? ', coordinator' : ''}${
        data.isReviewer ? ', reviewer' : ''
      }. ${data.responsibility || 'No responsibility written yet.'}`;

  return (
    <div className={cx('hive-node-frame', data.isCoordinator && 'is-coordinator')}>
      {data.isCoordinator ? <span className="hive-coordinator-aura" aria-hidden="true" /> : null}
      <button
        type="button"
        className={cx(
          'hive-agent-node',
          'nodrag',
          'nopan',
          selected && 'is-selected',
          data.isCoordinator && 'is-coordinator',
          data.isReviewer && 'is-reviewer',
          data.isUnassigned && 'is-unassigned',
          !data.agent && !data.isUnassigned && 'is-unknown',
        )}
        aria-label={label}
        aria-pressed={selected}
        onClick={() => {
          data.onLeave();
          data.onSelect(data.index);
        }}
        onMouseEnter={(event) => data.onHover(id, event.currentTarget)}
        onFocus={(event) => data.onHover(id, event.currentTarget)}
        onMouseLeave={data.onLeave}
        onBlur={data.onLeave}
      >
        <span className="hive-node-meta">
          <span className="hive-node-kicker">{positionLabel}</span>
          {data.isCoordinator ? (
            <Crown size={13} className="hive-node-crown" aria-hidden="true" />
          ) : data.isReviewer ? (
            <ShieldCheck size={13} className="hive-node-shield" aria-hidden="true" />
          ) : null}
        </span>
        <span className="hive-node-head">
          <span className="hive-node-avatar">
            <Avatar
              name={data.slug || data.name}
              color={data.agent?.avatar?.color}
              size="sm"
            />
          </span>
          <strong className="hive-node-name">{data.name}</strong>
        </span>
        <span className="hive-node-role">{data.role}</span>
        <span className={cx('hive-node-duty', !data.responsibility && 'is-empty')}>
          {data.responsibility || (data.isUnassigned ? 'Select to assign an agent' : 'No responsibility yet')}
        </span>
      </button>
    </div>
  );
}

/* ---------------------------------------------------------- rich hover dossier */

function dossierStyle(anchor: DossierAnchor, height: number): CSSProperties {
  const margin = 12;
  const gap = 14;
  const width = Math.min(364, window.innerWidth - margin * 2);
  let left = anchor.right + gap;
  if (left + width > window.innerWidth - margin) left = anchor.left - width - gap;
  left = Math.max(margin, Math.min(left, window.innerWidth - width - margin));

  const top = Math.max(
    margin,
    Math.min(anchor.top - 18, Math.max(margin, window.innerHeight - height - margin)),
  );

  return { left, top, width };
}

function chipList(items: string[] | undefined, limit: number): string[] {
  return (items ?? []).filter(Boolean).slice(0, limit);
}

function AgentDossier({ data, anchor }: { data: HiveNodeData; anchor: DossierAnchor }) {
  const agent = data.agent;
  const skills = chipList(agent?.skills, 4);
  const tools = chipList(agent?.tools, 3);
  const hasAgent = Boolean(agent);
  const dossierRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<CSSProperties>(() => dossierStyle(anchor, 0));
  const indexLabel = data.isCoordinator ? 'LEAD' : data.index !== null ? twoDigit(data.index) : '—';
  const harnessLabel =
    agent?.harness === 'deep_agents' ? 'Deep Agents' : agent?.harness === 'native' ? 'Native' : agent?.harness || 'Default';

  useLayoutEffect(() => {
    const element = dossierRef.current;
    if (!element) return;
    setPosition(dossierStyle(anchor, element.getBoundingClientRect().height));
  }, [anchor, data]);

  return createPortal(
    <div ref={dossierRef} className="hive-dossier" role="tooltip" style={position}>
      <span className="hive-dossier-glow" aria-hidden="true" />
      <svg className="hive-dossier-mesh" viewBox="0 0 190 150" aria-hidden="true">
        <g fill="none" stroke="currentColor" strokeWidth="1">
          <path d="M61 8l17 10v20L61 48 44 38V18z" />
          <path d="M95 28l17 10v20l-17 10-17-10V38z" />
          <path d="M61 48l17 10v20L61 88 44 78V58z" />
          <path d="M129 48l17 10v20l-17 10-17-10V58z" />
          <path d="M95 68l17 10v20l-17 10-17-10V78z" />
        </g>
      </svg>

      <header className="hive-dossier-head">
        <span className="hive-dossier-avatar">
          <Avatar name={data.slug || data.name} color={agent?.avatar?.color} size="lg" />
          <span
            className={cx('hive-dossier-live', agent?.enabled === false && 'is-off')}
            aria-hidden="true"
          />
        </span>
        <span className="hive-dossier-identity">
          <span className="hive-dossier-kicker">
            Agent dossier <span aria-hidden="true">/</span> {indexLabel}
          </span>
          <strong className="hive-dossier-name">{data.name}</strong>
          <span className="hive-dossier-role">{data.role}</span>
          <span className="hive-dossier-flags">
            {data.isCoordinator ? (
              <span className="hive-dossier-flag is-coordinator">
                <Crown size={10} aria-hidden="true" /> Coordinator
              </span>
            ) : null}
            {data.isReviewer ? (
              <span className="hive-dossier-flag is-reviewer">
                <ShieldCheck size={10} aria-hidden="true" /> Reviewer
              </span>
            ) : null}
            {hasAgent ? (
              <span className={cx('hive-dossier-flag', 'is-status', agent?.enabled === false && 'is-off')}>
                <span className="hive-dossier-status-dot" aria-hidden="true" />
                {agent?.enabled === false ? 'Disabled' : 'Ready'}
              </span>
            ) : null}
          </span>
        </span>
        <span className="hive-dossier-watermark" aria-hidden="true">
          {indexLabel}
        </span>
      </header>

      {agent?.description ? (
        <p className="hive-dossier-description">{agent.description}</p>
      ) : (
        <p className="hive-dossier-description hive-dossier-description-empty">
          {data.isUnassigned
            ? 'This node is waiting for a teammate. Select it, then choose an agent in the inspector.'
            : 'No agent is linked to this slug yet. Pick one in the inspector to complete the node.'}
        </p>
      )}

      {data.responsibility ? (
        <div className="hive-dossier-duty">
          <span className="hive-dossier-label">
            <Hexagon size={11} aria-hidden="true" /> Duty in this hive
          </span>
          <p>{data.responsibility}</p>
        </div>
      ) : null}

      {hasAgent ? (
        <>
          <div className="hive-dossier-grid">
            <div className="hive-dossier-stat">
              <span>Model profile</span>
              <strong>{agent?.model_profile || 'Default'}</strong>
            </div>
            <div className="hive-dossier-stat">
              <span>Harness</span>
              <strong>{harnessLabel}</strong>
            </div>
            <div className="hive-dossier-stat">
              <span>Category</span>
              <strong>{agent?.category || 'general'}</strong>
            </div>
            <div className="hive-dossier-stat">
              <span>Version</span>
              <strong>v{agent?.version ?? 1}</strong>
            </div>
          </div>

          {skills.length > 0 || tools.length > 0 ? (
            <div className="hive-dossier-capabilities">
              {skills.length > 0 ? (
                <div>
                  <span className="hive-dossier-label">Skills</span>
                  <div className="hive-dossier-chips">
                    {skills.map((skill) => (
                      <span key={skill}>{skill}</span>
                    ))}
                    {(agent?.skills?.length ?? 0) > limitFour(agent?.skills) ? (
                      <span className="is-more">+{(agent?.skills?.length ?? 0) - skills.length}</span>
                    ) : null}
                  </div>
                </div>
              ) : null}
              {tools.length > 0 ? (
                <div>
                  <span className="hive-dossier-label">Tool access</span>
                  <div className="hive-dossier-chips is-tools">
                    {tools.map((tool) => (
                      <span key={tool}>
                        <Wrench size={9} aria-hidden="true" />
                        {tool}
                      </span>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}

          {agent?.persona?.style || (agent?.persona?.principles?.length ?? 0) > 0 ? (
            <div className="hive-dossier-persona">
              <span className="hive-dossier-label">
                <Sparkles size={11} aria-hidden="true" /> Operating style
              </span>
              {agent?.persona?.style ? <p>{agent.persona.style}</p> : null}
              {agent?.persona?.principles?.slice(0, 2).map((principle) => (
                <blockquote key={principle}>{principle}</blockquote>
              ))}
            </div>
          ) : null}
        </>
      ) : (
        <div className="hive-dossier-unknown">
          <Braces size={14} aria-hidden="true" />
          <span>
            {data.slug
              ? `No agent in the registry uses “${data.slug}”.`
              : 'No agent selected for this node.'}
          </span>
        </div>
      )}

      <footer className="hive-dossier-foot">
        <span>
          <Layers size={11} aria-hidden="true" />
          {data.slug || 'unassigned'}
        </span>
        <span>Click node to edit</span>
      </footer>
    </div>,
    document.body,
  );
}

function limitFour(items: string[] | undefined): number {
  return Math.min(items?.length ?? 0, 4);
}

/* ------------------------------------------------------------------- inspectors */

interface HiveInspectorProps {
  member: MemberField;
  index: number;
  agent?: Agent;
  agents: Agent[];
  onPatch: (index: number, value: Partial<MemberField>) => void;
  onRemove: (index: number) => void;
  onClose: () => void;
  onOpenForm: () => void;
}

function HiveInspector({
  member,
  index,
  agent,
  agents,
  onPatch,
  onRemove,
  onClose,
  onOpenForm,
}: HiveInspectorProps) {
  const slug = member.agent.trim();
  const unknown = Boolean(slug) && !agent;

  return (
    <aside className="flow-inspector hive-inspector" aria-label={`Member node ${index + 1} inspector`}>
      <div className="flow-inspector-head">
        <div>
          <span className="eyebrow">Member node {twoDigit(index)}</span>
          <h3>{agent?.name || slug || 'Unassigned node'}</h3>
        </div>
        <button
          type="button"
          className="icon-btn"
          onClick={onClose}
          aria-label="Close node inspector"
          title="Close inspector"
        >
          <X size={15} aria-hidden="true" />
        </button>
      </div>

      <div className="hive-inspector-identity">
        <span className="hive-inspector-avatar">
          <Avatar name={slug || `Node ${twoDigit(index)}`} color={agent?.avatar?.color} size="md" />
        </span>
        <div>
          <strong>{agent?.name || (slug ? 'Not in the agent registry' : 'Choose an agent for this node')}</strong>
          <span>{agent?.role || 'Linked by slug in the agent registry.'}</span>
        </div>
        {agent?.skills?.length ? (
          <span className="hive-inspector-count">{agent.skills.length} skills</span>
        ) : null}
      </div>

      {agent?.description ? <p className="hive-inspector-description">{agent.description}</p> : null}

      <div className="flow-inspector-fields">
        <Field
          label="Agent"
          htmlFor={`hive-node-agent-${index}`}
          hint={unknown ? `No agent uses the slug “${slug}”. Validation will flag it.` : undefined}
        >
          <Select
            id={`hive-node-agent-${index}`}
            value={member.agent}
            onChange={(event) => onPatch(index, { agent: event.target.value })}
          >
            <option value="">Unassigned node</option>
            {agents.map((candidate) => (
              <option key={candidate.id} value={candidate.slug ?? ''}>
                {candidate.name}
                {candidate.slug ? ` · ${candidate.slug}` : ''}
              </option>
            ))}
            {slug && !agents.some((candidate) => candidate.slug === slug) ? (
              <option value={slug}>{slug} · not in registry</option>
            ) : null}
          </Select>
        </Field>

        <Field label="Responsibility" htmlFor={`hive-node-responsibility-${index}`}>
          <Textarea
            id={`hive-node-responsibility-${index}`}
            rows={3}
            value={member.responsibility}
            placeholder="What does this node own?"
            onChange={(event) => onPatch(index, { responsibility: event.target.value })}
          />
        </Field>
      </div>

      {agent?.skills?.length || agent?.tools?.length ? (
        <div className="hive-inspector-capabilities">
          {agent?.skills?.length ? (
            <div>
              <span className="hive-inspector-label">Skills</span>
              <div className="hive-inspector-chips">
                {agent.skills.slice(0, 3).map((skill) => (
                  <span key={skill}>{skill}</span>
                ))}
              </div>
            </div>
          ) : null}
          {agent?.tools?.length ? (
            <div>
              <span className="hive-inspector-label">Tools</span>
              <div className="hive-inspector-chips is-tools">
                {agent.tools.slice(0, 3).map((tool) => (
                  <span key={tool}>{tool}</span>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="flow-inspector-actions">
        <Button variant="ghost" size="sm" icon={Layers} onClick={onOpenForm}>
          Open form
        </Button>
        <Button
          variant="danger"
          size="sm"
          icon={Trash2}
          onClick={() => onRemove(index)}
          aria-label={`Remove member node ${index + 1}`}
        >
          Remove node
        </Button>
      </div>
      <p className="variant-hint">
        Full hive settings, snapshots and other fields live in the Form editor tab.
      </p>
    </aside>
  );
}

/* ---------------------------------------------------------------------- canvas */

interface HiveCanvasProps {
  members: MemberField[];
  coordinator: string;
  reviewer: string;
  topologyName: string;
  agents: Agent[];
  selectedIndex: number | null;
  onSelect: (index: number | null) => void;
  onAddMember: () => void;
  onPatchMember: (index: number, value: Partial<MemberField>) => void;
  onRemoveMember: (index: number) => void;
  onOpenForm: () => void;
}

export default function HiveCanvas({
  members,
  coordinator,
  reviewer,
  topologyName,
  agents,
  selectedIndex,
  onSelect,
  onAddMember,
  onPatchMember,
  onRemoveMember,
  onOpenForm,
}: HiveCanvasProps) {
  const flowRef = useRef<ReactFlowInstance<HiveFlowNode, HiveFlowEdge> | null>(null);
  const layoutKey = `${members.length}:${members.map((member) => member.agent).join('|')}:${coordinator}`;
  const [dossier, setDossier] = useState<DossierState | null>(null);

  const showDossier = useCallback((nodeId: string, element: HTMLElement) => {
    if (window.matchMedia('(pointer: coarse)').matches) return;
    const rect = element.getBoundingClientRect();
    setDossier({
      nodeId,
      anchor: { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom },
    });
  }, []);

  const hideDossier = useCallback(() => setDossier(null), []);

  const selectNode = useCallback(
    (index: number | null) => {
      setDossier(null);
      onSelect(index);
    },
    [onSelect],
  );

  const nodes = useMemo(
    () =>
      buildFlow(
        members,
        coordinator,
        reviewer,
        agents,
        selectedIndex,
        showDossier,
        hideDossier,
        selectNode,
      ),
    [members, coordinator, reviewer, agents, selectedIndex, showDossier, hideDossier, selectNode],
  );

  useEffect(() => {
    const instance = flowRef.current;
    if (!instance) return;
    const timer = window.setTimeout(() => {
      const reduceMotion =
        window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
        document.documentElement.dataset.reduceMotion === 'true';
      void instance.fitView({ padding: '5%', duration: reduceMotion ? 0 : 240 });
    }, 70);
    return () => window.clearTimeout(timer);
  }, [layoutKey]);

  useEffect(() => {
    if (!dossier) return;
    if (!nodes.some((node) => node.id === dossier.nodeId)) setDossier(null);
  }, [dossier, nodes]);

  useEffect(() => {
    if (!dossier) return;
    const hide = () => setDossier(null);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setDossier(null);
    };
    window.addEventListener('scroll', hide, true);
    window.addEventListener('resize', hide);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('scroll', hide, true);
      window.removeEventListener('resize', hide);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [dossier]);

  const dossierNode = dossier ? nodes.find((node) => node.id === dossier.nodeId) : undefined;
  const selectedMember = selectedIndex !== null ? members[selectedIndex] : undefined;
  const selectedAgent = selectedMember
    ? agents.find((agent) => agent.slug === selectedMember.agent.trim())
    : undefined;

  const hasNodes = nodes.length > 0;

  return (
    <>
    <section className="panel hive-canvas-panel">
      <SectionHead
        icon={Network}
        title="Hive canvas"
        hint="The coordinator anchors the centre of the honeycomb. Select a node to edit it, or hover or focus a node for its agent dossier and spotlight."
        actions={
          <Button variant="secondary" size="sm" icon={Plus} onClick={onAddMember}>
            Add member
          </Button>
        }
      />
      <div className="hive-canvas-meta">
        <span>
          <Network size={12} aria-hidden="true" /> {topologyName}
        </span>
        <span>
          <Hexagon size={12} aria-hidden="true" /> {members.length} member {members.length === 1 ? 'node' : 'nodes'}
        </span>
        <span className="hive-canvas-meta-hint">
          <MousePointer2 size={12} aria-hidden="true" /> Hover or focus for an agent dossier
        </span>
      </div>

      {hasNodes ? (
        <div className="flow-workspace hive-canvas-workspace">
          <div className="flow-stage hive-canvas-stage">
            <div className="flow-canvas hive-canvas">
              <ReactFlow<HiveFlowNode, HiveFlowEdge>
                nodes={nodes}
                nodeTypes={hiveNodeTypes}
                onInit={(instance) => {
                  flowRef.current = instance;
                  requestAnimationFrame(() => {
                    void instance.fitView({ padding: '5%' });
                  });
                }}
                onPaneClick={() => selectNode(null)}
                onMove={() => setDossier(null)}
                fitView
                fitViewOptions={{ padding: '5%' }}
                minZoom={0.35}
                maxZoom={1.65}
                nodesDraggable={false}
                nodesConnectable={false}
                elementsSelectable
                deleteKeyCode={null}
                zoomOnDoubleClick={false}
                proOptions={{ hideAttribution: true }}
                aria-label={`Hive structure canvas with ${nodes.length} nodes`}
              >
                <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="var(--topology-grid)" />
                <Controls showInteractive={false} />
              </ReactFlow>
            </div>
          </div>

          {selectedMember ? (
            <HiveInspector
              member={selectedMember}
              index={selectedIndex as number}
              agent={selectedAgent}
              agents={agents}
              onPatch={onPatchMember}
              onRemove={onRemoveMember}
              onClose={() => selectNode(null)}
              onOpenForm={onOpenForm}
            />
          ) : (
            <aside className="flow-inspector hive-inspector is-empty" aria-label="Node inspector">
              <span className="eyebrow">Node inspector</span>
              <h3>Select a node to edit the team.</h3>
              <p>
                Each hexagon is a member node. Select one to choose its agent, write the responsibility and remove it from the
                hive.
              </p>
              <p className="variant-hint">
                Hover or keyboard-focus a node to open its agent dossier and spotlight it while the rest soften. Use
                the wheel or the controls to explore the canvas.
              </p>
              <div className="hive-inspector-legend">
                <span>
                  <Crown size={12} aria-hidden="true" /> Coordinator
                </span>
                <span>
                  <ShieldCheck size={12} aria-hidden="true" /> Reviewer
                </span>
                <span>
                  <Hexagon size={12} aria-hidden="true" /> Member node
                </span>
              </div>
            </aside>
          )}
        </div>
      ) : (
        <div className="hive-canvas-empty">
          <span className="hive-canvas-empty-icon" aria-hidden="true">
            <Hexagon size={22} />
          </span>
          <div>
            <strong>No member nodes yet</strong>
            <p>
              Add a member to place the first node on this hive canvas. The coordinator will anchor the honeycomb at the centre.
            </p>
          </div>
          <Button variant="primary" icon={Plus} onClick={onAddMember}>
            Add member
          </Button>
        </div>
      )}

      {hasNodes ? (
        <p className="variant-hint hive-canvas-hint">
          <MousePointer2 size={13} aria-hidden="true" /> Hover or focus a node for its agent dossier. Select a node to
          edit, or open the Form editor for the rest of the hive definition.
        </p>
      ) : null}
    </section>
    {dossier && dossierNode
      ? createPortal(<AgentDossier data={dossierNode.data} anchor={dossier.anchor} />, document.body)
      : null}
    </>
  );
}
