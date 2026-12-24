"""Tool runtime verification: path guard, permission policy, approvals,
argument validation and tool-node execution."""
from __future__ import annotations

import asyncio

import pytest
from app.core.errors import AppError
from conftest import Env, edge, new_platform_app, node
from fastapi.testclient import TestClient

PATH_SCHEMA = {
    "type": "object",
    "properties": {"path": {"type": "string"}},
    "required": ["path"],
    "additionalProperties": True,
}
WRITE_SCHEMA = {
    "type": "object",
    "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
    "required": ["path", "content"],
    "additionalProperties": True,
}


def _exec(env: Env, run_id: str, slug: str, args, agent: dict | None = None):
    return asyncio.run(env.platform.tool_runtime.execute(run_id, slug, args, agent=agent))


def _parked_run(env: Env, slug: str, *, tool_slugs=(), agents=()):
    """Create a run parked at a human_approval gate so the snapshot has tools
    and agents resolved, then return (run_id, snapshot)."""
    nodes = [node("start", "start"), node("gate", "human_approval", "Gate", config={"prompt": "Park this run"})]
    edges = [edge("start", "gate")]
    prev = "gate"
    for i, slug_ in enumerate(tool_slugs):
        nid = f"t{i}"
        nodes.append(node(nid, "tool", f"Tool {slug_}", tool=slug_))
        edges.append(edge(prev, nid))
        prev = nid
    for i, agent_slug in enumerate(agents):
        nid = f"a{i}"
        nodes.append(node(nid, "agent", f"Agent {agent_slug}", agent=agent_slug))
        edges.append(edge(prev, nid))
        prev = nid
    nodes.append(node("end", "end"))
    edges.append(edge(prev, "end"))
    env.workflow(slug, nodes, edges)
    run = env.start_workflow(slug)
    snap = env.wait_waiting_approval(run["id"])
    return run["id"], snap


def _cancel_and_wait(env: Env, run_id: str) -> None:
    r = env.control(run_id, "cancel")
    assert r.status_code == 200, r.text
    env.poll(run_id, until=lambda s: s.get("is_terminal"), timeout=8.0)


def test_tool_nodes_execute_in_sequence_and_pass_templated_arguments(env):
    env.tool("open-writer", "workspace.write", max_retries=0, permission="read", input_schema=WRITE_SCHEMA)
    env.tool("ws-read", "workspace.read", max_retries=0, input_schema=PATH_SCHEMA)
    nodes = [
        node("start", "start"),
        node(
            "write", "tool", "Write note", tool="open-writer",
            config={"arguments": {"path": "notes/out.txt", "content": "value {{ task }} / {{ input.topic }}"}},
        ),
        node("read", "tool", "Read note", tool="ws-read", config={"arguments": {"path": "notes/out.txt"}}),
        node("end", "end"),
    ]
    edges = [edge("start", "write"), edge("write", "read"), edge("read", "end")]
    env.workflow("tool-roundtrip", nodes, edges)

    run = env.start("workflow", "tool-roundtrip", task="hello", input={"topic": "TopicX"})
    snap = env.wait_terminal(run["id"])

    expected = "value hello / TopicX"
    assert snap["status"] == "COMPLETED", snap
    assert (env.root / "notes" / "out.txt").read_text(encoding="utf-8") == expected
    assert snap["result"]["text"] == expected

    steps = {s["node_id"]: s for s in snap["steps"]}
    assert steps["write"]["status"] == "COMPLETED"
    assert steps["read"]["status"] == "COMPLETED"
    assert steps["read"]["output"]["result"]["content"] == expected
    assert steps["write"]["output"]["result"]["bytes_written"] == len(expected.encode())

    items = env.events(run["id"])["items"]
    types = [e["event_type"] for e in items]
    assert types[-1] == "run.completed"
    tool_starts = [e for e in items if e["event_type"] == "step.started" and (e.get("step") or {}).get("step_type") == "tool"]
    assert {e["step"]["node_id"] for e in tool_starts} == {"write", "read"}

    # The workflow result artifact mirrors the final text.
    art = env.get(f"/artifacts/{snap['result']['artifact_id']}")
    assert art.status_code == 200
    content = env.get(f"/artifacts/{snap['result']['artifact_id']}/content")
    assert content.status_code == 200 and content.text == expected

    # Invalid arguments never reach the handler.
    bad = env.post("/workflows", {"slug": "bad-args", "name": "Bad args", "nodes": [
        node("start", "start"),
        node("w", "tool", "Bad write", tool="open-writer", config={"arguments": {"path": "x.txt"}}),
        node("end", "end"),
    ], "edges": [edge("start", "w"), edge("w", "end")]})
    assert bad.status_code == 201, bad.text
    run2 = env.start("workflow", "bad-args")
    snap2 = env.wait_terminal(run2["id"])
    assert snap2["status"] == "FAILED", snap2
    assert "Invalid arguments" in (snap2["error"] or "")
    assert not (env.root / "x.txt").exists()
    types2 = [e["event_type"] for e in env.events(run2["id"])["items"]]
    assert "tool.validation_failed" in types2
    failed = [e for e in env.events(run2["id"])["items"] if e["event_type"] == "tool.validation_failed"][-1]
    assert failed["payload"]["code"] == "tool_input_invalid"


def test_path_guard_blocks_escape_absolute_and_symlink(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("top secret", encoding="utf-8")

    platform, app = new_platform_app(ws)
    with TestClient(app) as client:
        env = Env(ws, platform, client)
        env.tool("ws-read", "workspace.read", max_retries=0, input_schema=PATH_SCHEMA)
        env.tool("ws-write", "workspace.write", max_retries=0, permission="read", input_schema=WRITE_SCHEMA)
        run_id, snap = _parked_run(env, "guard-wf", tool_slugs=["ws-read", "ws-write"])
        assert "ws-read" in snap["definition_snapshot"]["_resolved"]["tools"]

        (ws / "note.txt").write_text("inside content", encoding="utf-8")
        (ws / "escape-link.txt").symlink_to(outside)

        ok = _exec(env, run_id, "ws-read", {"path": "note.txt"})
        assert ok["ok"] is True
        assert ok["output"]["content"] == "inside content"
        assert ok["output"]["path"] == "note.txt"

        for path in ("../outside.txt", str(outside), "/etc/hosts", "escape-link.txt"):
            blocked = _exec(env, run_id, "ws-read", {"path": path})
            assert blocked["ok"] is False, (path, blocked)
            assert blocked["code"] == "policy_denied", (path, blocked)
            assert "outside the workspace allowlist" in blocked["error"], (path, blocked)

        blocked_write = _exec(env, run_id, "ws-write", {"path": "../escaped.txt", "content": "nope"})
        assert blocked_write["ok"] is False
        assert blocked_write["code"] == "policy_denied"
        assert not (tmp_path / "escaped.txt").exists()

        # A normal relative path inside the workspace still works.
        good = _exec(env, run_id, "ws-write", {"path": "sub/out.txt", "content": "safe"})
        assert good["ok"] is True, good
        assert (ws / "sub" / "out.txt").read_text(encoding="utf-8") == "safe"

        # Missing files surface as file_not_found, and do not escape the workspace.
        missing = _exec(env, run_id, "ws-read", {"path": "missing.txt"})
        assert missing["ok"] is False
        assert missing["code"] == "file_not_found"
        assert "File not found" in missing["error"]

        snap_now = env.run(run_id)
        failed_steps = [s for s in snap_now["steps"] if s["status"] == "FAILED"]
        assert len(failed_steps) >= 5
        assert all(s["step_type"] == "tool" for s in failed_steps)
        assert any("outside the workspace allowlist" in (s.get("error") or "") for s in failed_steps)

        _cancel_and_wait(env, run_id)


def test_agent_policy_denies_unassigned_tool_and_denied_permission(env):
    env.tool("ws-read", "workspace.read", max_retries=0, input_schema=PATH_SCHEMA)
    env.tool("ws-write", "workspace.write", max_retries=0, permission="write", input_schema=WRITE_SCHEMA)
    env.agent("worker", tools=["ws-read", "ws-write"], tool_policy={"denied_permissions": ["write"]})
    env.agent("reader", tools=["ws-read"])

    run_id, snap = _parked_run(env, "policy-wf", agents=["worker", "reader"])
    resolved = snap["definition_snapshot"]["_resolved"]
    worker = resolved["agents"]["worker"]
    reader = resolved["agents"]["reader"]
    assert "ws-write" in resolved["tools"]

    (env.root / "note.txt").write_text("read me", encoding="utf-8")

    denied = _exec(env, run_id, "ws-write", {"path": "blocked.txt", "content": "x"}, agent=worker)
    assert denied["ok"] is False
    assert denied["code"] == "policy_denied"
    assert denied["error"] == "Policy denied: permission 'write' is not allowed for this agent."
    assert not (env.root / "blocked.txt").exists()

    unassigned = _exec(env, run_id, "ws-write", {"path": "blocked2.txt", "content": "x"}, agent=reader)
    assert unassigned["ok"] is False
    assert unassigned["code"] == "policy_denied"
    assert "is not assigned to this agent" in unassigned["error"]
    assert not (env.root / "blocked2.txt").exists()

    allowed = _exec(env, run_id, "ws-read", {"path": "note.txt"}, agent=worker)
    assert allowed["ok"] is True, allowed
    assert allowed["output"]["content"] == "read me"

    items = env.events(run_id)["items"]
    denied_events = [e for e in items if e["event_type"] == "tool.denied"]
    assert len(denied_events) == 2
    assert all(e["payload"]["code"] == "policy_denied" for e in denied_events)
    assert {e["payload"]["tool"] for e in denied_events} == {"ws-write"}
    assert any("denied by this agent's policy" in e["payload"]["message"] for e in denied_events)
    assert any("may not use tool" in e["payload"]["message"] for e in denied_events)

    _cancel_and_wait(env, run_id)


def test_unknown_tool_and_non_object_arguments(env):
    env.tool("ws-read", "workspace.read", max_retries=0, input_schema=PATH_SCHEMA)
    run_id, _ = _parked_run(env, "invalid-tool-wf", tool_slugs=["ws-read"])

    with pytest.raises(AppError) as excinfo:
        _exec(env, run_id, "no-such-tool", {})
    assert excinfo.value.code == "tool_not_found"
    assert excinfo.value.status == 404

    missing = _exec(env, run_id, "ws-read", {})
    assert missing["ok"] is False
    assert missing["code"] == "tool_input_invalid"
    assert "Invalid arguments for tool 'ws-read'" in missing["error"]

    wrong_type = _exec(env, run_id, "ws-read", {"path": 123})
    assert wrong_type["ok"] is False
    assert wrong_type["code"] == "tool_input_invalid"

    weird = _exec(env, run_id, "ws-read", "not-an-object")  # type: ignore[arg-type]
    assert weird["ok"] is False
    assert weird["code"] == "tool_input_invalid"
    assert "must be a JSON object" in weird["error"]

    _cancel_and_wait(env, run_id)


def test_write_permission_tool_waits_for_approval_then_completes(env):
    env.tool("ws-write", "workspace.write", max_retries=0, permission="write", input_schema=WRITE_SCHEMA)
    nodes = [
        node("start", "start"),
        node("write", "tool", "Write approved", tool="ws-write",
             config={"arguments": {"path": "approved.txt", "content": "approved body"}}),
        node("end", "end"),
    ]
    env.workflow("write-approval-wf", nodes, [edge("start", "write"), edge("write", "end")])

    run = env.start_workflow("write-approval-wf")
    snap = env.wait_waiting_approval(run["id"])
    assert snap["status"] == "WAITING_APPROVAL"
    assert not (env.root / "approved.txt").exists()

    approval_id = snap["waiting_for"]["approval_id"]
    approval = next(a for a in snap["approvals"] if a["id"] == approval_id)
    assert approval["status"] == "pending"
    assert "(write)" in approval["prompt"]
    assert "Write approved" in approval["prompt"]
    assert approval["details"]["tool"] == "ws-write"
    assert approval["details"]["permission"] == "write"
    assert approval["details"]["arguments"]["path"] == "approved.txt"

    write_steps = [s for s in snap["steps"] if s["node_id"] == "write"]
    assert len(write_steps) == 1
    assert write_steps[0]["status"] == "WAITING"
    assert write_steps[0]["step_type"] == "tool"

    # Pause is refused while a tool approval is pending.
    r = env.control(run["id"], "pause")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "run_waiting"

    r = env.approve(run["id"], approval_id, "approve", "go ahead")
    assert r.status_code == 200, r.text

    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    assert (env.root / "approved.txt").read_text(encoding="utf-8") == "approved body"
    step = next(s for s in snap["steps"] if s["node_id"] == "write")
    assert step["status"] == "COMPLETED"
    assert step["output"]["result"]["bytes_written"] == len("approved body")

    types = [e["event_type"] for e in env.events(run["id"])["items"]]
    assert types.index("approval.requested") < types.index("approval.approved") < types.index("step.completed") < types.index("run.completed")


def test_write_permission_tool_rejection_fails_run_without_side_effect(env):
    env.tool("ws-write", "workspace.write", max_retries=0, permission="write", input_schema=WRITE_SCHEMA)
    nodes = [
        node("start", "start"),
        node("write", "tool", "Write rejected", tool="ws-write",
             config={"arguments": {"path": "rejected.txt", "content": "nope"}}),
        node("end", "end"),
    ]
    env.workflow("write-reject-wf", nodes, [edge("start", "write"), edge("write", "end")])

    run = env.start_workflow("write-reject-wf")
    snap = env.wait_waiting_approval(run["id"])
    approval_id = snap["waiting_for"]["approval_id"]

    r = env.approve(run["id"], approval_id, "reject", "do not write")
    assert r.status_code == 200, r.text

    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "FAILED", snap
    assert "rejected" in (snap["error"] or "").lower()
    assert not (env.root / "rejected.txt").exists()
    assert snap["is_terminal"] is True

    items = env.events(run["id"])["items"]
    types = [e["event_type"] for e in items]
    assert "approval.rejected" in types
    assert "run.completed" not in types
    assert types[-1] == "run.failed"
    failed = [e for e in items if e["event_type"] == "run.failed"][-1]
    assert failed["payload"]["code"] == "approval_rejected"
    approval = next(a for a in snap["approvals"] if a["id"] == approval_id)
    assert approval["status"] == "rejected"
    assert approval["decision_note"] == "do not write"
    step = next(s for s in snap["steps"] if s["node_id"] == "write")
    assert step["status"] == "FAILED"


def test_builtin_handler_catalog_lists_trusted_runtime_handlers(env):
    response = env.get("/tools/handlers")
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    by_name = {item["name"]: item for item in items}

    from app.runtime.builtin_tools import BuiltinToolbox

    assert set(by_name) == set(BuiltinToolbox.HANDLERS)
    assert by_name["workspace.read"]["label"] == "Read a workspace file"
    assert "path" in by_name["workspace.read"]["arguments"]
    assert all(item["description"] for item in items)
    assert all(item["group"] for item in items)

    # It must be a static route, not swallowed by /tools/{ident}.
    assert env.get("/tools/handlers").status_code == 200


def test_python_tool_runs_in_the_guarded_sandbox_and_can_be_tested(env):
    created = env.post(
        "/tools",
        {
            "slug": "python-echo",
            "name": "Python echo",
            "description": "Echo a message from a guarded Python tool.",
            "implementation_type": "python",
            "handler": "",
            "input_schema": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
            "config": {"code": "def run(args):\n    return {'echo': args['text'], 'length': len(args['text'])}\n"},
            "permission": "read",
            "requires_approval": False,
            "max_retries": 0,
        },
    )
    assert created.status_code == 201, created.text
    tool = created.json()
    assert env.post(f"/tools/{tool['id']}/validate").json()["valid"] is True

    tested = env.post(f"/tools/{tool['id']}/test", {"arguments": {"text": "honey"}})
    assert tested.status_code == 200, tested.text
    body = tested.json()
    assert body["ok"] is True, body
    assert body["result"] == {"echo": "honey", "length": 5}

    # The same source restrictions as inline skills still apply.
    blocked = env.post(
        "/tools",
        {
            "slug": "python-blocked",
            "name": "Blocked Python",
            "implementation_type": "python",
            "input_schema": {"type": "object", "properties": {}},
            "config": {"code": "import os\ndef run(args):\n    return os.listdir('.')\n"},
            "permission": "read",
        },
    )
    assert blocked.status_code == 201, blocked.text
    validation = env.post(f"/tools/{blocked.json()['id']}/validate").json()
    assert validation["valid"] is False
    assert any("os" in issue["message"] for issue in validation["errors"])

    missing = env.post(
        "/tools",
        {
            "slug": "python-missing-code",
            "name": "Missing code",
            "implementation_type": "python",
            "input_schema": {"type": "object", "properties": {}},
            "config": {},
            "permission": "read",
        },
    )
    assert missing.status_code == 201, missing.text
    missing_validation = env.post(f"/tools/{missing.json()['id']}/validate").json()
    assert missing_validation["valid"] is False
    assert any("config.code" in issue["message"] for issue in missing_validation["errors"])


def test_tool_implementation_validation_reports_contextual_errors(env):
    http = env.post(
        "/tools",
        {
            "slug": "http-without-url",
            "name": "HTTP without URL",
            "implementation_type": "http",
            "handler": "http.fetch",
            "config": {"method": "GET"},
        },
    )
    assert http.status_code == 201, http.text
    validation = env.post(f"/tools/{http.json()['id']}/validate").json()
    assert validation["valid"] is False
    assert any("config.url" in issue["message"] for issue in validation["errors"])

    mcp = env.post(
        "/tools",
        {
            "slug": "mcp-without-server",
            "name": "MCP without server",
            "implementation_type": "mcp",
            "config": {"tool_name": "search"},
        },
    )
    assert mcp.status_code == 201, mcp.text
    mcp_validation = env.post(f"/tools/{mcp.json()['id']}/validate").json()
    assert mcp_validation["valid"] is False
    assert any("server_id" in issue["message"] for issue in mcp_validation["errors"])
