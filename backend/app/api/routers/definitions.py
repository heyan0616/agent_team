"""CRUD plus test/validate helpers for agents, skills, tools, workflows, hives and templates."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from pydantic import ValidationError

from app.api.deps import get_platform
from app.core.errors import AppError
from app.domain.models import RunCreate, Skill
from app.platform import Platform

router = APIRouter(tags=["definitions"])

DEFINITION_KINDS = ("agents", "skills", "tools", "workflows", "hives")
_ALL_KINDS = (*DEFINITION_KINDS, "templates")


@router.get("/skills/handlers")
def list_skill_handlers(platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    """Trusted server-side handlers that a skill can bind to."""
    return {"items": platform.skill_runtime.handlers()}


@router.get("/tools/handlers")
def list_tool_handlers(platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    """Trusted server-side handlers that a builtin tool can bind to."""
    return {"items": platform.tool_runtime.toolbox.catalog()}


def _skill_or_validation_error(raw: Any) -> Skill:
    if not isinstance(raw, dict):
        raise AppError("validation_error", "A skill payload is required", 422)
    try:
        return Skill.model_validate(raw)
    except ValidationError as exc:
        details = exc.errors(include_url=False)
        clean = [{"loc": [str(x) for x in e.get("loc", [])], "msg": str(e.get("msg", ""))} for e in details]
        message = "; ".join(f"{'.'.join(e['loc'])}: {e['msg']}" for e in clean[:5])
        raise AppError("validation_error", f"The skill is invalid: {message}", 422, {"errors": clean}) from exc


@router.post("/skills/test")
async def test_skill_draft(
    payload: dict[str, Any] = Body(...),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    """Run an unsaved Skill Studio draft against the same runtime as saved skills."""
    skill = _skill_or_validation_error((payload or {}).get("skill"))
    arguments = (payload or {}).get("arguments") or {}
    return await platform.skill_runtime.run(skill, arguments)


@router.post("/skills/validate")
def validate_skill_draft(
    payload: dict[str, Any] = Body(...),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    """Validate an unsaved Skill Studio draft without writing it."""
    skill = _skill_or_validation_error((payload or {}).get("skill"))
    return platform.skill_runtime.validate(skill)


def _register_definition_routes(kind: str) -> None:
    is_template = kind == "templates"

    def list_items(
        search: str | None = Query(None),
        tag: str | None = Query(None),
        enabled: bool | None = Query(None),
        category: str | None = Query(None),
        template_kind: str | None = Query(None, alias="kind", description="Template kind filter (templates only)"),
        platform: Platform = Depends(get_platform),
    ) -> dict[str, Any]:
        items = platform.services.definitions.list(
            kind, search=search, tag=tag, enabled=enabled, category=category,
            template_kind=template_kind if is_template else None,
        )
        return {"items": items, "total": len(items)}

    def create_item(payload: dict[str, Any] = Body(...), platform: Platform = Depends(get_platform)) -> Any:
        if is_template:
            from app.core.errors import AppError

            raise AppError("method_not_allowed", "Templates are read-only", 405)
        return platform.services.definitions.create(kind, payload)

    def get_item(ident: str, platform: Platform = Depends(get_platform)) -> Any:
        return platform.services.definitions.get(kind, ident)

    def replace_item(
        ident: str, payload: dict[str, Any] = Body(...), platform: Platform = Depends(get_platform)
    ) -> Any:
        if is_template:
            from app.core.errors import AppError

            raise AppError("method_not_allowed", "Templates are read-only", 405)
        return platform.services.definitions.update(kind, ident, payload)

    def delete_item(
        ident: str, force: bool = Query(False), platform: Platform = Depends(get_platform)
    ) -> dict[str, Any]:
        if is_template:
            from app.core.errors import AppError

            raise AppError("method_not_allowed", "Templates are read-only", 405)
        platform.services.definitions.delete(kind, ident, force=force)
        return {"deleted": True, "kind": kind, "id": ident}

    def duplicate_item(ident: str, platform: Platform = Depends(get_platform)) -> Any:
        if is_template:
            from app.core.errors import AppError

            raise AppError("method_not_allowed", "Templates are read-only", 405)
        return platform.services.definitions.duplicate(kind, ident)

    router.add_api_route(f"/{kind}", list_items, methods=["GET"], name=f"list_{kind}", tags=[kind])
    if not is_template:
        router.add_api_route(f"/{kind}", create_item, methods=["POST"], status_code=201, name=f"create_{kind}", tags=[kind])
    router.add_api_route(f"/{kind}/{{ident}}", get_item, methods=["GET"], name=f"get_{kind}", tags=[kind])
    if not is_template:
        router.add_api_route(f"/{kind}/{{ident}}", replace_item, methods=["PUT"], name=f"update_{kind}", tags=[kind])
        router.add_api_route(f"/{kind}/{{ident}}", delete_item, methods=["DELETE"], name=f"delete_{kind}", tags=[kind])
        router.add_api_route(f"/{kind}/{{ident}}/duplicate", duplicate_item, methods=["POST"], status_code=201,
                             name=f"duplicate_{kind}", tags=[kind])


for _definition_kind in _ALL_KINDS:
    _register_definition_routes(_definition_kind)


# ── validation / test routes ──────────────────────────────────────────────


@router.post("/workflows/{ident}/validate")
def validate_workflow(ident: str, platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.services.definitions.validate("workflows", ident)


@router.post("/hives/{ident}/validate")
def validate_hive(ident: str, platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.services.definitions.validate("hives", ident)


@router.post("/skills/{ident}/validate")
def validate_skill(ident: str, platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.services.definitions.validate("skills", ident)


@router.post("/tools/{ident}/validate")
def validate_tool(ident: str, platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return platform.services.definitions.validate("tools", ident)


@router.post("/skills/{ident}/test")
async def test_skill(
    ident: str,
    payload: dict[str, Any] = Body(default={}),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    skill = platform.services.definitions.get("skills", ident)
    arguments = (payload or {}).get("arguments") or {}
    return await platform.skill_runtime.run(skill, arguments)


@router.post("/tools/{ident}/test")
async def test_tool(
    ident: str,
    payload: dict[str, Any] = Body(default={}),
    platform: Platform = Depends(get_platform),
) -> dict[str, Any]:
    arguments = payload.get("arguments") if isinstance(payload, dict) else None
    if arguments is None and isinstance(payload, dict):
        arguments = payload or {}
    return await platform.services.definitions.test_tool(ident, arguments)


async def _test_run(kind: str, ident: str, payload: dict[str, Any] | None, platform: Platform) -> dict[str, Any]:
    item = platform.services.definitions.get(kind, ident)
    body = payload or {}
    task = str(body.get("task") or "").strip()
    if not task:
        task = str((getattr(item, "default_input", None) or {}).get("task") or "").strip()
    if not task:
        task = f"Test run for {item.name}"
    request = RunCreate(
        orchestration_type={"workflows": "workflow", "hives": "hive", "agents": "agent"}[kind],
        target_id=item.id,
        target_slug=getattr(item, "slug", None),
        task=task,
        input=body.get("input") or {},
        title=body.get("title") or f"Test · {item.name}",
        source="test",
        model_provider=body.get("model_provider"),
    )
    run = await platform.services.runs.start(request)
    return platform.services.runs.snapshot(run)


@router.post("/workflows/{ident}/test-run", status_code=201)
async def test_workflow(ident: str, payload: dict[str, Any] | None = Body(default=None),
                        platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return await _test_run("workflows", ident, payload, platform)


@router.post("/hives/{ident}/test-run", status_code=201)
async def test_hive(ident: str, payload: dict[str, Any] | None = Body(default=None),
                    platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    return await _test_run("hives", ident, payload, platform)


@router.post("/agents/{ident}/test", status_code=201)
async def test_agent(ident: str, payload: dict[str, Any] = Body(...),
                     platform: Platform = Depends(get_platform)) -> dict[str, Any]:
    if not str((payload or {}).get("task") or "").strip():
        from app.core.errors import validation_error

        raise validation_error("A task is required to test an agent")
    return await _test_run("agents", ident, payload, platform)
