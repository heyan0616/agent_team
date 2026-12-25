"""Conversation read/write service and in-conversation orchestration."""
from __future__ import annotations

from typing import Any

from app.core.errors import not_found, validation_error
from app.domain.models import (
    Conversation,
    ConversationCreate,
    Message,
    MessageCreate,
    OrchestrationType,
    RunCreate,
)


class ConversationService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self.repo = platform.conversations
        self.defs = platform.defs
        self.runs = platform.runs
        self.consultant = platform.services.consultant if platform.services else None

    # ── read model ──────────────────────────────────────────────────────

    def list(self, *, search: str | None = None, conversation_type: str | None = None) -> list[Conversation]:
        items = self.repo.list()
        if conversation_type:
            items = [c for c in items if c.conversation_type == conversation_type]
        if search:
            needle = search.lower()
            items = [c for c in items if needle in f"{c.title} {c.last_message_preview} {c.target_name or ''}".lower()]
        return items

    def get(self, conversation_id: str) -> Conversation:
        return self.repo.require(conversation_id)

    def messages(self, conversation_id: str, order: str = "asc") -> list[Message]:
        items = self.repo.get_messages(conversation_id)
        if (order or "asc").lower() == "desc":
            return list(reversed(items))
        return items

    # ── mutations ───────────────────────────────────────────────────────

    def _resolve_target(self, target_type: str | None, target_id: str | None) -> tuple[str | None, str | None]:
        if not target_type or not target_id:
            return target_type, None
        if target_type == "run":
            run = self.runs.get(target_id)
            return target_type, run.target_name if run else None
        kind = {"agent": "agents", "hive": "hives", "workflow": "workflows"}.get(target_type)
        if kind is None:
            return target_type, None
        item = self.defs.get(kind, target_id)
        if item is None:
            item = self.defs.by_slug(kind, target_id)
        if item is None:
            raise not_found(target_type, target_id)
        return target_type, item.name

    def create(self, payload: ConversationCreate) -> Conversation:
        target_type, target_name = self._resolve_target(payload.target_type, payload.target_id)
        if target_type:
            payload = payload.model_copy(update={"target_type": target_type, "target_id": payload.target_id})
        if target_name and (not payload.title or payload.title == "New conversation"):
            payload = payload.model_copy(update={"title": f"Chat with {target_name}"})
        return self.repo.create(payload, target_name=target_name)

    def update(self, conversation_id: str, title: str) -> Conversation:
        conv = self.repo.require(conversation_id)
        title = (title or "").strip()
        if not title:
            raise validation_error("title cannot be empty")
        conv.title = title[:160]
        return conv

    def delete(self, conversation_id: str) -> None:
        self.repo.delete(conversation_id)

    # ── messaging ───────────────────────────────────────────────────────

    def _publish(self, conversation_id: str, frame_type: str, **payload: Any) -> None:
        try:
            self.platform.bus.publish_conversation(conversation_id, {"type": frame_type, "conversation_id": conversation_id, **payload})
        except Exception:  # pragma: no cover - subscribers are best-effort
            pass

    def _add(self, conversation_id: str, role: str, author_name: str, content: str,
             *, content_type: str = "text", metadata: dict[str, Any] | None = None,
             run_id: str | None = None) -> Message:
        msg = Message(
            conversation_id=conversation_id, role=role, author_name=author_name,
            content=content, content_type=content_type,
            metadata=metadata or {}, run_id=run_id,
        )
        self.repo.add_message(msg)
        self._publish(conversation_id, "message.created", message=msg.model_dump(mode="json"))
        return msg

    async def post_message(self, conversation_id: str, payload: MessageCreate) -> dict[str, Any]:
        conv = self.repo.require(conversation_id)
        content = (payload.content or "").strip()
        if not content:
            raise validation_error("Message content cannot be empty")
        user_message = self._add(conversation_id, "user", "You", content)

        if not conv.target_type or conv.conversation_type == "consultant":
            previous = [
                m.content for m in self.repo.get_messages(conversation_id)
                if m.role == "user" and m.id != user_message.id
            ]
            blueprint = self._consultant().generate(content, conversation_id, previous_prompts=previous)
            lines = [
                f"Here is a proposed **{blueprint.mode}** plan: **{blueprint.title}**",
                "",
                blueprint.summary,
                "",
                "**Suggested team**",
            ]
            for a in blueprint.agents:
                lines.append(f"- **{a.role or a.name}** — {a.responsibility}")
            lines += ["", "Review it, edit any part, then create the team as a Hive or Workflow."]
            if blueprint.open_questions:
                lines += ["", "**Before we build, please confirm:**"] + [f"- {q}" for q in blueprint.open_questions]
                lines += ["", "Reply with answers and I will refine the draft."]
            assistant = self._add(
                conversation_id, "assistant", "Crewvane Consultant", "\n".join(lines),
                content_type="blueprint",
                metadata={"blueprint": blueprint.model_dump(mode="json")},
            )
            return {"user_message": user_message, "assistant_message": assistant, "blueprint": blueprint}

        if conv.target_type == "run":
            assistant = self._add(
                conversation_id, "assistant", "Crewvane", "This conversation is linked to a run. Open the run to inspect its progress and artifacts.",
                content_type="run_ref", metadata={"run_id": conv.target_id}, run_id=conv.target_id,
            )
            return {"user_message": user_message, "assistant_message": assistant}

        if conv.target_type in ("agent", "hive", "workflow"):
            target = self._target_model(conv)
            orchestration = {
                "agent": OrchestrationType.AGENT, "hive": OrchestrationType.HIVE,
                "workflow": OrchestrationType.WORKFLOW,
            }[conv.target_type]
            title_prefix = target.name
            short = content.replace("\n", " ").strip()
            if len(short) > 60:
                short = short[:57] + "…"
            run = await self.platform.run_manager.start(RunCreate(
                orchestration_type=orchestration,
                target_id=target.id, target_slug=getattr(target, "slug", ""),
                task=content, title=f"{title_prefix}: {short}", input={"conversation_id": conv.id},
                source="chat",
            ))
            self._publish(conversation_id, "run.started", run_id=run.id, run=self.platform.run_service.summary(run).model_dump(mode="json"))
            assistant = self._add(
                conversation_id, "assistant", "Crewvane", f"Started **{target.name}** for this request. Run `{run.id}` is now {str(run.status).upper()}.",
                content_type="run_ref", metadata={"run_id": run.id}, run_id=run.id,
            )
            return {"user_message": user_message, "assistant_message": assistant, "run": run}

        raise validation_error(f"Unsupported conversation target type: {conv.target_type}")

    def _consultant(self):
        if self.consultant is not None:
            return self.consultant
        from app.services.consultant_service import ConsultantService

        self.consultant = ConsultantService(self.platform)
        return self.consultant

    def _target_model(self, conv: Conversation):
        kind = {"agent": "agents", "hive": "hives", "workflow": "workflows"}[conv.target_type or ""]
        item = self.defs.get(kind, conv.target_id or "") if conv.target_id else None
        if item is None and conv.target_id:
            item = self.defs.by_slug(kind, conv.target_id)
        if item is None:
            raise not_found(conv.target_type or "target", conv.target_id or "")
        return item
