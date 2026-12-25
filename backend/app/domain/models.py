from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.utils import new_id, utcnow


class Base(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


# ── enums ────────────────────────────────────────────────────────────────


class RunStatus(StrEnum):
    CREATED = "CREATED"
    VALIDATING = "VALIDATING"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_INPUT = "WAITING_INPUT"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    PAUSED = "PAUSED"
    RETRYING = "RETRYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TERMINAL_STATUSES = {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED}
ACTIVE_STATUSES = {
    RunStatus.CREATED,
    RunStatus.VALIDATING,
    RunStatus.QUEUED,
    RunStatus.RUNNING,
    RunStatus.WAITING_INPUT,
    RunStatus.WAITING_APPROVAL,
    RunStatus.PAUSED,
    RunStatus.RETRYING,
}


class StepStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING = "WAITING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class OrchestrationType(StrEnum):
    AGENT = "agent"
    WORKFLOW = "workflow"
    HIVE = "hive"


class ToolPermission(StrEnum):
    READ = "read"
    WRITE = "write"
    EXTERNAL_SIDE_EFFECT = "external_side_effect"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class DefinitionStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


# ── agent ────────────────────────────────────────────────────────────────


class Persona(Base):
    style: str = "Principled, concrete and collaborative"
    principles: list[str] = Field(default_factory=list)


class ContextPolicy(Base):
    include_goal: bool = True
    include_shared_artifacts: bool = True
    include_user_constraints: bool = True
    max_input_chars: int = 6000


class ExecutionPolicy(Base):
    max_steps: int = 6
    max_tool_calls: int = 6
    timeout_seconds: int = 120


class ToolPolicy(Base):
    default_permission: Literal["read", "write", "external_side_effect"] = "read"
    require_approval_for: list[str] = Field(default_factory=lambda: ["write", "external_side_effect"])
    denied_permissions: list[str] = Field(default_factory=list)


class Avatar(Base):
    color: str = "#7C3AED"
    icon: str = "bot"


class ScopedRecord(Base):
    """Tenant/App ownership. "general" means a shared template owned by every App."""
    tenant_id: str = "general"
    app_id: str = "general"


class AgentInput(ScopedRecord):
    slug: str = ""
    name: str
    role: str = ""
    description: str = ""
    category: str = "general"
    harness: Literal["native", "deep_agents"] = "native"
    # GitHub Copilot CLI engine options (used when runtime.agent_engine=copilot).
    copilot_model: str = ""
    copilot_reasoning_effort: str = ""
    copilot_context_tier: str = ""
    persona: Persona = Field(default_factory=Persona)
    system_prompt: str = ""
    model_profile: str = "default_reasoning"
    fallback_profiles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    context_policy: ContextPolicy = Field(default_factory=ContextPolicy)
    execution_policy: ExecutionPolicy = Field(default_factory=ExecutionPolicy)
    tool_policy: ToolPolicy = Field(default_factory=ToolPolicy)
    output_schema: dict[str, Any] | None = None
    quality_gate: dict[str, Any] = Field(default_factory=dict)
    memory_policy: dict[str, Any] = Field(
        default_factory=lambda: {"context_window": "last_steps", "include_run_summary": True, "max_chars": 4000}
    )
    avatar: Avatar = Field(default_factory=Avatar)
    tags: list[str] = Field(default_factory=list)
    enabled: bool = True


class Agent(AgentInput):
    id: str = Field(default_factory=lambda: new_id("agt"))
    version: int = 1
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# ── skill ────────────────────────────────────────────────────────────────


class SkillFile(Base):
    """A relative file bundled with a skill (references/, scripts/, assets/)."""

    path: str
    content: str = ""
    # Text is stored verbatim in ``content``. Binary assets (for example
    # .xlsx or images) travel as base64 so they remain JSON-safe.
    encoding: Literal["utf-8", "base64"] = "utf-8"


class SkillExecution(Base):
    """How a skill can be used: prompt-only, inline sandbox code, or a trusted handler."""

    mode: Literal["instructions", "inline", "handler"] = "instructions"
    entrypoint: str = ""
    handler: str = ""
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}}
    )
    timeout_seconds: int = Field(default=8, ge=1, le=30)


class SkillInput(ScopedRecord):
    slug: str = ""
    name: str
    description: str = ""
    category: str = "general"
    version: str = "1.0.0"
    tags: list[str] = Field(default_factory=list)
    instructions: str = ""
    files: list[SkillFile] = Field(default_factory=list)
    license: str = ""
    compatibility: str = ""
    metadata: dict[str, str] = Field(default_factory=dict)
    allowed_tools: list[str] = Field(default_factory=list)
    execution: SkillExecution = Field(default_factory=SkillExecution)
    references: list[dict[str, Any]] = Field(default_factory=list)
    scripts: list[str] = Field(default_factory=list)
    compatible_agent_types: list[str] = Field(default_factory=list)
    enabled: bool = True


class Skill(SkillInput):
    id: str = Field(default_factory=lambda: new_id("skl"))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# ── tool ─────────────────────────────────────────────────────────────────


class ToolInput(ScopedRecord):
    slug: str = ""
    name: str
    description: str = ""
    category: str = "general"
    version: str = "1.0.0"
    implementation_type: Literal["builtin", "http", "python", "mcp"] = "builtin"
    handler: str = ""
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}, "additionalProperties": True}
    )
    output_schema: dict[str, Any] | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = 30
    max_retries: int = 1
    permission: ToolPermission = ToolPermission.READ
    requires_approval: bool = False
    enabled: bool = True
    tags: list[str] = Field(default_factory=list)


class Tool(ToolInput):
    id: str = Field(default_factory=lambda: new_id("tol"))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# ── workflow ─────────────────────────────────────────────────────────────


NodeType = Literal[
    "start",
    "end",
    "agent",
    "tool",
    "condition",
    "parallel",
    "join",
    "human_approval",
    "subflow",
    "transform",
    "delay",
]


class RetryPolicy(Base):
    max_retries: int = 0
    backoff_seconds: float = 0.5


class NodePosition(Base):
    x: float = 0
    y: float = 0


class WorkflowNode(Base):
    id: str
    type: NodeType
    name: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    agent: str | None = None
    tool: str | None = None
    input_mapping: dict[str, Any] = Field(default_factory=dict)
    output_mapping: dict[str, Any] = Field(default_factory=dict)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    timeout_seconds: int | None = None
    position: NodePosition = Field(default_factory=NodePosition)


class WorkflowEdge(Base):
    id: str
    source: str
    target: str
    condition: str | None = None
    label: str | None = None


class WorkflowInput(ScopedRecord):
    slug: str = ""
    name: str
    description: str = ""
    category: str = "general"
    mode: Literal["workflow"] = "workflow"
    status: DefinitionStatus = DefinitionStatus.PUBLISHED
    tags: list[str] = Field(default_factory=list)
    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}, "additionalProperties": True}
    )
    default_input: dict[str, Any] = Field(default_factory=dict)
    viewport: dict[str, Any] = Field(default_factory=dict)


class Workflow(WorkflowInput):
    id: str = Field(default_factory=lambda: new_id("wf"))
    version: int = 1
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# ── hive ─────────────────────────────────────────────────────────────────

HiveTopology = Literal[
    "coordinator", "parallel_specialist", "review_debate", "tournament", "consensus", "market",
]


class HiveMember(Base):
    agent: str
    responsibility: str = ""


class HiveCollaboration(Base):
    max_rounds: int = 2
    max_parallel_tasks: int = 2
    max_tasks: int = 6
    max_parallel_members: int = 3
    require_task_acceptance_criteria: bool = True
    review_required: bool = True
    reviewer: str | None = None
    final_aggregator: str | None = None


class HiveBudget(Base):
    max_total_steps: int = 24
    max_runtime_seconds: int = 300
    max_model_calls: int = 16


class HiveOutput(Base):
    format: Literal["markdown", "json", "text"] = "markdown"
    required_sections: list[str] = Field(
        default_factory=lambda: ["Executive summary", "Findings", "Risks & open questions"]
    )


class HiveInput(ScopedRecord):
    slug: str = ""
    name: str
    description: str = ""
    category: str = "general"
    mode: Literal["hive"] = "hive"
    status: DefinitionStatus = DefinitionStatus.PUBLISHED
    topology: HiveTopology = "coordinator"
    coordinator: str | None = None
    members: list[HiveMember] = Field(default_factory=list)
    collaboration: HiveCollaboration = Field(default_factory=HiveCollaboration)
    budget: HiveBudget = Field(default_factory=HiveBudget)
    output: HiveOutput = Field(default_factory=HiveOutput)
    default_input: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)


class Hive(HiveInput):
    id: str = Field(default_factory=lambda: new_id("hive"))
    version: int = 1
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# ── run / step / event / approval / artifact ─────────────────────────────


class Actor(Base):
    type: Literal["system", "agent", "user", "tool", "hive"] = "system"
    id: str = ""
    name: str = "Crewvane"


class RetryInfo(Base):
    count: int = 0
    max_retries: int = 0
    reason: str = ""


class Step(Base):
    id: str = Field(default_factory=lambda: new_id("stp"))
    run_id: str = ""
    node_id: str = ""
    name: str = ""
    step_type: str = "agent"
    status: StepStatus = StepStatus.PENDING
    actor: Actor | None = None
    input: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    retries: RetryInfo = Field(default_factory=RetryInfo)
    model_profile: str | None = None
    tool_id: str | None = None
    parent_step_id: str | None = None
    round_index: int | None = None
    task_id: str | None = None


class Approval(Base):
    id: str = Field(default_factory=lambda: new_id("apr"))
    run_id: str = ""
    step_id: str = ""
    prompt: str = ""
    details: dict[str, Any] = Field(default_factory=dict)
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = Field(default_factory=utcnow)
    decided_at: datetime | None = None
    decision_note: str | None = None
    decided_by: str | None = None


class Artifact(Base):
    id: str = Field(default_factory=lambda: new_id("art"))
    run_id: str = ""
    step_id: str | None = None
    name: str = ""
    media_type: str = "text/markdown"
    size_bytes: int = 0
    storage_uri: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    description: str = ""


class RunEvent(Base):
    event_id: str = Field(default_factory=lambda: new_id("evt"))
    run_id: str = ""
    trace_id: str = ""
    span_id: str = ""
    parent_span_id: str | None = None
    sequence: int = 0
    event_type: str = ""
    timestamp: datetime = Field(default_factory=utcnow)
    actor: Actor = Field(default_factory=Actor)
    step: dict[str, Any] = Field(default_factory=dict)
    status: str | None = None
    summary: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    visibility: Literal["public", "internal"] = "public"


def _elapsed_seconds(start: datetime | None, end: datetime | None) -> float:
    if start is None or end is None:
        return 0.0
    try:
        return max(0.0, round((end - start).total_seconds(), 2))
    except Exception:  # pragma: no cover - defensive
        return 0.0


class RunSummary(ScopedRecord):
    id: str
    title: str
    orchestration_type: OrchestrationType
    target_id: str = ""
    target_slug: str = ""
    target_name: str = ""
    status: RunStatus
    progress: int = 0
    task: str = ""
    current_step_name: str | None = None
    artifact_count: int = 0
    step_count: int = 0
    retried_from: str | None = None
    error: str | None = None
    source: str = "manual"
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    updated_at: datetime | None = None
    topology: str | None = None
    last_sequence: int = 0
    is_terminal: bool = False
    elapsed_seconds: float = 0.0
    latency_ms: int = 0
    cost_usd: float = 0.0
    workspace_id: str = "ws_default"
    created_by: str = ""


class Run(ScopedRecord):
    id: str = Field(default_factory=lambda: new_id("run"))
    title: str = ""
    orchestration_type: OrchestrationType = OrchestrationType.AGENT
    target_id: str = ""
    target_slug: str = ""
    target_name: str = ""
    target_version: int = 1
    status: RunStatus = RunStatus.CREATED
    progress: int = 0
    task: str = ""
    input: dict[str, Any] = Field(default_factory=dict)
    definition_snapshot: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    error: str | None = None
    current_step_id: str | None = None
    steps: list[Step] = Field(default_factory=list)
    approvals: list[Approval] = Field(default_factory=list)
    artifacts: list[Artifact] = Field(default_factory=list)
    hive_state: dict[str, Any] | None = None
    budget_usage: dict[str, Any] = Field(default_factory=dict)
    retried_from: str | None = None
    source: str = "manual"
    idempotency_key: str | None = None
    workspace_id: str = "ws_default"
    created_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    updated_at: datetime | None = None
    waiting_for: dict[str, Any] | None = None
    model_provider: str | None = None
    latency_ms: int = 0
    cost_usd: float = 0.0

    def summary(self) -> RunSummary:
        current = next((s.name for s in self.steps if s.id == self.current_step_id), None)
        return RunSummary(
            id=self.id,
            title=self.title,
            orchestration_type=self.orchestration_type,
            target_id=self.target_id,
            target_slug=self.target_slug,
            target_name=self.target_name,
            status=self.status,
            progress=self.progress,
            task=self.task,
            current_step_name=current,
            artifact_count=len(self.artifacts),
            step_count=len(self.steps),
            retried_from=self.retried_from,
            error=self.error,
            source=self.source,
            created_at=self.created_at,
            started_at=self.started_at,
            finished_at=self.finished_at,
            updated_at=self.updated_at,
            topology=(self.definition_snapshot or {}).get("topology"),
            is_terminal=self.status in TERMINAL_STATUSES,
            elapsed_seconds=_elapsed_seconds(self.started_at, self.finished_at or (utcnow() if self.status in ACTIVE_STATUSES else None)),
            latency_ms=self.latency_ms,
            cost_usd=self.cost_usd,
            workspace_id=self.workspace_id,
            created_by=self.created_by,
            tenant_id=self.tenant_id,
            app_id=self.app_id,
        )


class RunCreate(Base):
    orchestration_type: OrchestrationType
    target_id: str | None = None
    target_slug: str | None = None
    task: str = ""
    title: str | None = None
    input: dict[str, Any] = Field(default_factory=dict)
    source: str = "manual"
    idempotency_key: str | None = Field(default=None, max_length=200)


class RunControl(Base):
    action: Literal["pause", "resume", "cancel", "retry"]
    note: str = ""


class RunInputSubmit(Base):
    data: dict[str, Any] = Field(default_factory=dict)


class ApprovalDecision(Base):
    decision: Literal["approve", "reject"]
    note: str = ""


# ── conversations / blueprint / template ─────────────────────────────────


class ConversationCreate(ScopedRecord):
    title: str = "New conversation"
    conversation_type: Literal["consultant", "agent", "team", "run"] = "consultant"
    target_type: Literal["agent", "hive", "workflow", "run"] | None = None
    target_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Conversation(ScopedRecord):
    id: str = Field(default_factory=lambda: new_id("cnv"))
    title: str = "New conversation"
    conversation_type: str = "consultant"
    target_type: str | None = None
    target_id: str | None = None
    target_name: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    last_message_preview: str = ""
    message_count: int = 0


class BlueprintAgent(Base):
    name: str
    role: str
    responsibility: str = ""
    agent_slug: str | None = None
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    avatar: Avatar = Field(default_factory=Avatar)


class TeamBlueprint(Base):
    id: str = Field(default_factory=lambda: new_id("bpt"))
    title: str
    summary: str = ""
    prompt: str = ""
    domain: str = "general"
    mode: Literal["hive", "workflow"] = "hive"
    topology: HiveTopology = "coordinator"
    success_criteria: list[str] = Field(default_factory=list)
    agents: list[BlueprintAgent] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    workflow_draft: dict[str, Any] | None = None
    assumptions: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    approval_points: list[str] = Field(default_factory=list)
    test_task: str = ""


class BlueprintPrompt(Base):
    prompt: str
    conversation_id: str | None = None


class BlueprintApply(Base):
    blueprint: TeamBlueprint
    mode: Literal["hive", "workflow"] | None = None


class Message(Base):
    id: str = Field(default_factory=lambda: new_id("msg"))
    conversation_id: str = ""
    role: Literal["user", "assistant", "system"] = "user"
    author_name: str = "You"
    content: str = ""
    content_type: Literal["text", "markdown", "card", "blueprint", "run_ref"] = "text"
    metadata: dict[str, Any] = Field(default_factory=dict)
    run_id: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class MessageCreate(Base):
    content: str


class TemplatePack(ScopedRecord):
    id: str = Field(default_factory=lambda: new_id("tpl"))
    name: str
    description: str = ""
    category: str = "general"
    template_type: Literal["workflow", "hive"] = "workflow"
    tags: list[str] = Field(default_factory=list)
    icon: str = "layout-template"
    accent: str = "#7C3AED"
    definition: dict[str, Any] = Field(default_factory=dict)
    steps_preview: list[str] = Field(default_factory=list)


# ── schedule ─────────────────────────────────────────────────────────────


class ScheduleCreate(ScopedRecord):
    name: str
    description: str = ""
    target_type: Literal["workflow", "hive", "agent"]
    target_id: str
    trigger_type: Literal["date", "interval", "cron"]
    trigger_config: dict[str, Any] = Field(default_factory=dict)
    timezone: str = "Asia/Hong_Kong"
    input_template: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    misfire_policy: Literal["skip", "run_once", "run_all"] = "skip"
    concurrency_policy: Literal["allow", "skip", "queue"] = "skip"
    failure_policy: Literal["notify", "retry", "none"] = "notify"


class Schedule(ScheduleCreate):
    id: str = Field(default_factory=lambda: new_id("sch"))
    slug: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_run_id: str | None = None
    last_status: str | None = None


class SystemConfigUpdate(Base):
    runtime: dict[str, Any] | None = None
    ui: dict[str, Any] | None = None
    app: dict[str, Any] | None = None


# ── identity, workspaces and audit ────────────────────────────────────────

Role = Literal["admin", "operator", "viewer"]


class Workspace(Base):
    id: str = Field(default_factory=lambda: new_id("ws"))
    name: str
    slug: str = ""
    description: str = ""
    owner_id: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class WorkspaceCreate(Base):
    name: str
    slug: str = ""
    description: str = ""


class WorkspaceUpdate(Base):
    name: str | None = None
    slug: str | None = None
    description: str | None = None


class App(ScopedRecord):
    """A product workspace inside a tenant (Workspace). Every app has private
    definitions, runs, conversations, artifacts and preferences."""
    id: str = Field(default_factory=lambda: new_id("app"))
    tenant_id: str = "ws_default"
    app_id: str = ""
    name: str
    slug: str = ""
    description: str = ""
    icon: str = ""
    enabled: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def model_post_init(self, __context: Any) -> None:
        if not self.app_id:
            object.__setattr__(self, "app_id", self.id)


class AppCreate(Base):
    tenant_id: str = "ws_default"
    name: str
    slug: str = ""
    description: str = ""
    icon: str = ""


class AppUpdate(Base):
    name: str | None = None
    slug: str | None = None
    description: str | None = None
    icon: str | None = None
    enabled: bool | None = None


class User(Base):
    id: str = Field(default_factory=lambda: new_id("usr"))
    name: str
    email: str = ""
    role: Role = "operator"
    disabled: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class UserCreate(Base):
    name: str
    email: str = ""
    role: Role = "operator"


class UserUpdate(Base):
    name: str | None = None
    email: str | None = None
    role: Role | None = None
    disabled: bool | None = None


class Membership(Base):
    id: str = Field(default_factory=lambda: new_id("mem"))
    user_id: str
    workspace_id: str
    role: Role = "viewer"
    created_at: datetime = Field(default_factory=utcnow)


class MembershipCreate(Base):
    user_id: str
    role: Role = "viewer"


class TokenRecord(Base):
    """Persisted API token metadata. The raw token is never stored."""

    id: str = Field(default_factory=lambda: new_id("tok"))
    name: str
    token_hash: str = ""
    token_prefix: str = ""
    user_id: str = ""
    workspace_id: str = "ws_default"
    scopes: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime | None = None
    revoked_at: datetime | None = None


class TokenCreate(Base):
    name: str
    user_id: str | None = None
    workspace_id: str | None = None
    scopes: list[str] | None = None
    expires_in_days: int | None = Field(default=30, ge=1, le=3650)
    expires_in_seconds: float | None = Field(default=None, gt=0, le=86400 * 365)


class TokenPublic(Base):
    id: str
    name: str
    token_prefix: str = ""
    user_id: str = ""
    workspace_id: str = "ws_default"
    scopes: list[str] = Field(default_factory=list)
    created_at: datetime
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    active: bool = True


class TokenCreated(Base):
    token: str
    record: TokenPublic


class Principal(Base):
    """The authenticated caller for one request/operation."""

    user_id: str
    name: str
    role: Role
    workspace_id: str
    scopes: list[str] = Field(default_factory=list)
    token_id: str | None = None
    via: str = "token"

    def has(self, scope: str) -> bool:
        return "*" in self.scopes or scope in self.scopes


class AuditEntry(Base):
    id: str = Field(default_factory=lambda: new_id("aud"))
    timestamp: datetime = Field(default_factory=utcnow)
    actor_id: str = ""
    actor_name: str = ""
    actor_type: str = "system"
    workspace_id: str | None = None
    action: str = ""
    resource_type: str = ""
    resource_id: str = ""
    outcome: str = "success"
    detail: dict[str, Any] = Field(default_factory=dict)


# ── webhooks ──────────────────────────────────────────────────────────────

WebhookEvent = Literal["run.completed", "run.failed", "run.cancelled"]


class WebhookTrigger(Base):
    id: str = Field(default_factory=lambda: new_id("whk"))
    name: str
    description: str = ""
    target_type: Literal["agent", "workflow", "hive"]
    target_id: str
    secret_source: str = "generated"
    enabled: bool = True
    created_by: str = ""
    workspace_id: str = "ws_default"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class WebhookTriggerCreate(Base):
    name: str
    target_type: Literal["agent", "workflow", "hive"]
    target_id: str
    description: str = ""
    secret_env: str | None = None
    enabled: bool = True


class WebhookTriggerCreated(Base):
    trigger: WebhookTrigger
    signing_secret: str | None = None
    signature_header: str = "X-Nexus-Signature"
    timestamp_header: str = "X-Nexus-Timestamp"


class WebhookSubscription(Base):
    id: str = Field(default_factory=lambda: new_id("whs"))
    url: str
    events: list[WebhookEvent] = Field(default_factory=list)
    description: str = ""
    secret_source: str = "generated"
    enabled: bool = True
    created_by: str = ""
    workspace_id: str = "ws_default"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class WebhookSubscriptionCreate(Base):
    url: str
    events: list[WebhookEvent] = Field(default_factory=lambda: ["run.completed", "run.failed"])
    description: str = ""
    secret_env: str | None = None
    enabled: bool = True


class WebhookSubscriptionCreated(Base):
    subscription: WebhookSubscription
    signing_secret: str | None = None
    signature_header: str = "X-Nexus-Signature"
    timestamp_header: str = "X-Nexus-Timestamp"


class WebhookDelivery(Base):
    id: str = Field(default_factory=lambda: new_id("whd"))
    subscription_id: str
    workspace_id: str = "ws_default"
    event: WebhookEvent
    status: Literal["pending", "success", "failed"] = "pending"
    response_status: int | None = None
    error: str = ""
    attempts: int = 1
    created_at: datetime = Field(default_factory=utcnow)
    delivered_at: datetime | None = None


# ── MCP server registry ───────────────────────────────────────────────────

McpTransport = Literal["stdio", "streamable_http"]


class McpServer(Base):
    id: str = Field(default_factory=lambda: new_id("mcp"))
    name: str
    description: str = ""
    transport: McpTransport = "stdio"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    env_refs: dict[str, str] = Field(default_factory=dict)
    url: str = ""
    auth_token_env: str | None = None
    enabled: bool = True
    created_by: str = ""
    workspace_id: str = "ws_default"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class McpServerCreate(Base):
    name: str
    description: str = ""
    transport: McpTransport = "stdio"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    env_refs: dict[str, str] = Field(default_factory=dict)
    url: str = ""
    auth_token_env: str | None = None
    enabled: bool = True


class McpImportOptions(Base):
    permission: ToolPermission = ToolPermission.EXTERNAL_SIDE_EFFECT
    requires_approval: bool = True
    enabled: bool = True


# ── cross-run agent memory ───────────────────────────────────────────────


class MemoryEntry(Base):
    """One remembered agent output, scoped to an explicit namespace."""

    id: str = Field(default_factory=lambda: new_id("mem"))
    namespace: str
    run_id: str
    agent_id: str = ""
    agent_name: str = ""
    task: str = ""
    text: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class MemoryNamespace(Base):
    namespace: str
    count: int = 0
    retention: int = 20
    max_chars: int = 4000
    updated_at: datetime | None = None


class MemoryRecallRequest(Base):
    namespace: str
    limit: int = Field(default=5, ge=1, le=50)
    max_chars: int = Field(default=2000, ge=100, le=20000)
    query: str = ""


# ── deterministic evaluation harness ─────────────────────────────────────


class EvaluationTask(Base):
    id: str
    name: str
    prompt: str
    rubric: dict[str, Any] = Field(default_factory=dict)


class EvaluationTaskResult(Base):
    task_id: str
    name: str = ""
    run_id: str = ""
    status: str = "completed"
    score: float = 0.0
    passed: bool = False
    checks: list[dict[str, Any]] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    latency_ms: int = 0
    cost_usd: float = 0.0
    tokens: dict[str, int] = Field(default_factory=dict)
    memory_recalls: int = 0
    output_preview: str = ""
    error: str | None = None
    artifact_id: str | None = None


class EvaluationRunRequest(Base):
    agent_id: str | None = None
    agent_slug: str | None = None
    task_ids: list[str] | None = None
    pass_threshold: float = Field(default=0.67, ge=0.0, le=1.0)


class EvaluationResult(Base):
    id: str = Field(default_factory=lambda: new_id("eval"))
    agent_id: str
    agent_slug: str = ""
    agent_name: str = ""
    status: Literal["completed", "failed"] = "completed"
    created_at: datetime = Field(default_factory=utcnow)
    completed_at: datetime | None = None
    pass_threshold: float = 0.67
    score: float = 0.0
    passed: bool = False
    passed_count: int = 0
    task_count: int = 0
    avg_latency_ms: int = 0
    total_cost_usd: float = 0.0
    total_tokens: int = 0
    total_memory_recalls: int = 0
    regression_score: float = 0.0
    baseline_score: float | None = None
    delta: float = 0.0
    regressed: bool = False
    corpus_version: str = "1"
    results: list[EvaluationTaskResult] = Field(default_factory=list)
    artifact_id: str | None = None
