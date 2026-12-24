from __future__ import annotations

from collections import defaultdict

from app.core.errors import not_found
from app.core.utils import utcnow
from app.domain.models import (
    Conversation,
    ConversationCreate,
    Message,
    Run,
    RunEvent,
)


class MemoryRunRepository:
    """In-memory runtime store. Events are immutable once appended."""

    def __init__(self) -> None:
        self.runs: dict[str, Run] = {}
        self.events: dict[str, list[RunEvent]] = defaultdict(list)

    def save(self, run: Run) -> None:
        self.runs[run.id] = run

    def get(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)

    def require(self, run_id: str) -> Run:
        run = self.runs.get(run_id)
        if run is None:
            raise not_found("run", run_id)
        return run

    def list(self) -> list[Run]:
        return sorted(self.runs.values(), key=lambda r: r.created_at, reverse=True)

    def append_event(self, event: RunEvent) -> None:
        self.events[event.run_id].append(event)

    def get_events(self, run_id: str, after_sequence: int = 0, limit: int | None = None) -> list[RunEvent]:
        items = [e for e in self.events.get(run_id, []) if e.sequence > after_sequence]
        return items[:limit] if limit is not None else items

    def last_sequence(self, run_id: str) -> int:
        items = self.events.get(run_id, [])
        return items[-1].sequence if items else 0

    def find_artifact(self, artifact_id: str):
        for run in self.runs.values():
            for artifact in run.artifacts:
                if artifact.id == artifact_id:
                    return artifact
        return None

    def find_approval(self, approval_id: str):
        for run in self.runs.values():
            for approval in run.approvals:
                if approval.id == approval_id:
                    return approval, run
        return None, None


class MemoryConversationRepository:
    def __init__(self) -> None:
        self.conversations: dict[str, Conversation] = {}
        self.messages: dict[str, list[Message]] = defaultdict(list)

    def create(self, payload: ConversationCreate, target_name: str | None = None) -> Conversation:
        conv = Conversation(
            title=payload.title,
            conversation_type=payload.conversation_type,
            target_type=payload.target_type,
            target_id=payload.target_id,
            target_name=target_name,
            metadata=payload.metadata,
        )
        self.conversations[conv.id] = conv
        return conv

    def get(self, conversation_id: str) -> Conversation | None:
        return self.conversations.get(conversation_id)

    def require(self, conversation_id: str) -> Conversation:
        conv = self.get(conversation_id)
        if conv is None:
            raise not_found("conversation", conversation_id)
        return conv

    def list(self) -> list[Conversation]:
        return sorted(self.conversations.values(), key=lambda c: c.updated_at, reverse=True)

    def delete(self, conversation_id: str) -> None:
        self.require(conversation_id)
        self.messages.pop(conversation_id, None)
        del self.conversations[conversation_id]

    def add_message(self, message: Message) -> Message:
        if not message.conversation_id:
            raise ValueError("message needs conversation_id")
        conv = self.require(message.conversation_id)
        self.messages[conv.id].append(message)
        conv.updated_at = utcnow()
        conv.message_count = len(self.messages[conv.id])
        preview = message.content.replace("\n", " ").strip()
        conv.last_message_preview = preview[:160]
        if conv.title in ("New conversation", "新对话", "") and message.role == "user":
            conv.title = preview[:56] or "New conversation"
        return message

    def get_messages(self, conversation_id: str) -> list[Message]:
        self.require(conversation_id)
        return list(self.messages.get(conversation_id, []))


class MemoryScheduleRuntime:
    """Tracks process-local scheduler activity attached to schedule records."""

    def __init__(self) -> None:
        self.running: set[str] = set()
        self.last_error: dict[str, str] = {}

