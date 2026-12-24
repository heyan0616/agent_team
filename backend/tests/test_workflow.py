"""Workflow engine verification: event journal, branches, parallel/join,
human approval, retry, artifacts."""
from __future__ import annotations

import pytest
from conftest import edge, linear_workflow, node


def _branch_workflow(env, slug: str, subject: str = "{{ task }}") -> None:
    nodes = [
        node("start", "start"),
        node("check", "condition", "Check", config={"subject": subject, "operator": "contains", "value": "alpha"}),
        node("yes", "transform", "Yes branch", config={"template": "went-yes"}),
        node("no", "transform", "No branch", config={"template": "went-no"}),
        node("end", "end"),
    ]
    edges = [
        edge("start", "check"),
        edge("check", "yes", condition="true"),
        edge("check", "no", condition="false"),
        edge("yes", "end"),
        edge("no", "end"),
    ]
    env.workflow(slug, nodes, edges)


def test_workflow_completes_with_contiguous_ordered_event_sequence(env):
    linear_workflow(env, "greet")
    run = env.start_workflow("greet", task="world")
    assert run["id"]
    assert run["status"] in ("QUEUED", "RUNNING", "COMPLETED")

    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    assert snap["progress"] == 100
    assert snap["finished_at"] is not None
    assert snap["error"] in (None, "")
    assert snap["result"]["text"] == "hello world"
    assert snap["result"]["final_result"] == "hello world"

    page = env.events(run["id"])
    items = page["items"]
    seqs = [e["sequence"] for e in items]
    assert seqs == sorted(seqs), "events must be stored in ascending sequence order"
    assert seqs == list(range(1, len(items) + 1)), f"sequence must be contiguous from 1: {seqs}"
    assert all(e["run_id"] == run["id"] for e in items)
    assert page["last_sequence"] == seqs[-1]

    types = [e["event_type"] for e in items]
    assert types[0] == "run.created"
    assert types.index("run.queued") < types.index("run.started")
    assert types.index("run.started") < types.index("step.started") < types.index("step.completed")
    assert types[-1] == "run.completed"
    assert types.count("run.completed") == 1
    assert "run.failed" not in types
    assert "artifact.created" in types

    # The Greet step itself completed, with structured output.
    greet_steps = [e for e in items if e["event_type"] == "step.completed" and e["step"].get("name") == "Greet"]
    assert greet_steps, "no step.completed event for the Greet node"
    assert greet_steps[0]["summary"].startswith("Transformed data")

    # after_sequence / limit filters operate on sequence numbers.
    tail = env.events(run["id"], after_sequence=3)["items"]
    assert [e["sequence"] for e in tail] == [s for s in seqs if s > 3]
    limit_page = env.events(run["id"], after_sequence=0, limit=2)
    assert [e["sequence"] for e in limit_page["items"]] == [1, 2]
    assert env.events(run["id"], after_sequence=seqs[-1])["items"] == []


def test_user_task_overrides_workflow_default_input(env):
    linear_workflow(
        env,
        "greet-default-input",
        task_template="hello {{ task }} / {{ input.task }} / {{ input.topic }}",
        default_input={"task": "stale default", "topic": "kept"},
    )
    run = env.start_workflow("greet-default-input", task="fresh task")
    snap = env.wait_terminal(run["id"])

    assert snap["status"] == "COMPLETED"
    assert snap["task"] == "fresh task"
    assert snap["input"]["task"] == "fresh task"
    assert snap["input"]["topic"] == "kept"
    assert snap["result"]["text"] == "hello fresh task / fresh task / kept"


def test_workflow_run_is_listed_and_summary_fields_match(env):
    linear_workflow(env, "greet-list")
    run = env.start_workflow("greet-list", task="list")
    snap = env.wait_terminal(run["id"])

    page = env.get("/runs", params={"orchestration_type": "workflow"}).json()
    ids = [r["id"] for r in page["items"]]
    assert run["id"] in ids
    row = next(r for r in page["items"] if r["id"] == run["id"])
    assert row["status"] == "COMPLETED"
    assert row["is_terminal"] is True
    assert row["orchestration_type"] == "workflow"
    assert row["last_sequence"] == snap["last_sequence"]


def test_workflow_result_artifact_is_downloadable(env):
    linear_workflow(env, "greet-art")
    run = env.start_workflow("greet-art", task="artifact")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED"

    artifact_id = snap["result"]["artifact_id"]
    assert artifact_id
    assert [a["id"] for a in snap["artifacts"]] == [artifact_id]

    meta = env.get(f"/artifacts/{artifact_id}")
    assert meta.status_code == 200, meta.text
    body = meta.json()
    assert body["name"] == "workflow-result.md"
    assert body["run_id"] == run["id"]
    assert body["media_type"].startswith("text/markdown")

    content = env.get(f"/artifacts/{artifact_id}/content")
    assert content.status_code == 200
    assert "hello artifact" in content.text

    # Unknown artifact id is a clean 404, not a 500.
    missing = env.get("/artifacts/art_does_not_exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    "task, expected_text, skipped",
    [
        ("alpha launch", "went-yes", ["no"]),
        ("beta launch", "went-no", ["yes"]),
    ],
)
def test_condition_node_selects_one_branch(env, task, expected_text, skipped):
    _branch_workflow(env, f"branch-{expected_text}")
    run = env.start_workflow(f"branch-{expected_text}", task=task)
    snap = env.wait_terminal(run["id"])

    assert snap["status"] == "COMPLETED", snap
    assert snap["result"]["text"] == expected_text
    assert snap["result"]["skipped_nodes"] == skipped

    steps = {s["node_id"]: s for s in snap["steps"]}
    assert steps["check"]["status"] == "COMPLETED"
    chosen = "yes" if expected_text == "went-yes" else "no"
    assert steps[chosen]["status"] == "COMPLETED"
    assert steps[skipped[0]]["status"] == "SKIPPED"

    types = [e["event_type"] for e in env.events(run["id"])["items"]]
    assert types.count("step.skipped") == 1
    assert "workflow.node.skipped" in types
    assert types[-1] == "run.completed"

    # Only one of the two branch steps carries the branch text.
    branch_texts = [s.get("output") for s in snap["steps"] if s["node_id"] in ("yes", "no") and s["status"] == "COMPLETED"]
    assert len(branch_texts) == 1


def test_parallel_branches_are_joined(env):
    nodes = [
        node("start", "start"),
        node("fork", "parallel", "Fork"),
        node("a", "transform", "Branch A", config={"template": "branch-A-{{ task }}"}),
        node("b", "transform", "Branch B", config={"template": "branch-B-{{ task }}"}),
        node("join", "join", "Join"),
        node("end", "end"),
    ]
    edges = [
        edge("start", "fork"),
        edge("fork", "a"),
        edge("fork", "b"),
        edge("a", "join"),
        edge("b", "join"),
        edge("join", "end"),
    ]
    env.workflow("parallel-wf", nodes, edges)
    run = env.start_workflow("parallel-wf", task="x")
    snap = env.wait_terminal(run["id"])

    assert snap["status"] == "COMPLETED", snap
    text = snap["result"]["text"]
    assert "branch-A-x" in text and "branch-B-x" in text
    # join formats each upstream result under a heading keyed by the source node id
    assert "### a" in text and "### b" in text

    steps = {s["node_id"]: s for s in snap["steps"]}
    assert steps["fork"]["status"] == "COMPLETED"
    assert steps["a"]["status"] == "COMPLETED"
    assert steps["b"]["status"] == "COMPLETED"
    assert steps["join"]["status"] == "COMPLETED"
    # each branch step ran exactly once
    agent_ids = [s["node_id"] for s in snap["steps"] if s["node_id"] in ("a", "b")]
    assert sorted(agent_ids) == ["a", "b"]

    types = [e["event_type"] for e in env.events(run["id"])["items"]]
    assert types.count("run.completed") == 1
    assert "run.failed" not in types


def test_human_approval_approve_completes_run(env):
    nodes = [
        node("start", "start"),
        node("gate", "human_approval", "Review gate", config={"prompt": "Proceed with deploy?"}),
        node("after", "transform", "After gate", config={"template": "approved-and-done"}),
        node("end", "end"),
    ]
    edges = [edge("start", "gate"), edge("gate", "after"), edge("after", "end")]
    env.workflow("gate-wf", nodes, edges)

    run = env.start_workflow("gate-wf")
    snap = env.wait_waiting_approval(run["id"])
    assert snap["status"] == "WAITING_APPROVAL"

    waiting = snap["waiting_for"]
    approval_id = waiting["approval_id"]
    approvals = [a for a in snap["approvals"] if a["id"] == approval_id]
    assert len(approvals) == 1
    assert approvals[0]["status"] == "pending"
    assert "Proceed with deploy?" in approvals[0]["prompt"]
    gate_steps = [s for s in snap["steps"] if s["node_id"] == "gate"]
    assert gate_steps and gate_steps[-1]["status"] == "WAITING"
    assert snap["current_step_name"] == "Review gate"

    # A waiting run cannot be paused (409 run_waiting).
    refused = env.control(run["id"], "pause")
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "run_waiting"
    # ...and cannot be approved with an unknown approval id.
    bad = env.approve(run["id"], "approval_does_not_exist")
    assert bad.status_code == 404

    decided = env.approve(run["id"], approval_id, "approve", "looks good")
    assert decided.status_code == 200, decided.text

    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    assert snap["result"]["text"] == "approved-and-done"
    assert snap["waiting_for"] in (None, {})
    assert all(a["status"] != "pending" for a in snap["approvals"])
    approval = next(a for a in snap["approvals"] if a["id"] == approval_id)
    assert approval["status"] == "approved"
    assert approval["decision_note"] == "looks good"

    types = [e["event_type"] for e in env.events(run["id"])["items"]]
    for expected in ("approval.requested", "approval.approved", "run.resumed", "run.completed"):
        assert expected in types, f"missing event {expected} in {types}"
    assert types.index("approval.requested") < types.index("approval.approved") < types.index("run.completed")

    # Approving twice is a 409 conflict, not a silent no-op.
    again = env.approve(run["id"], approval_id, "approve")
    assert again.status_code == 409, again.text
    assert again.json()["error"]["code"] == "approval_already_decided"


def test_human_approval_reject_fails_run(env):
    nodes = [
        node("start", "start"),
        node("gate", "human_approval", "Review gate", config={"prompt": "Ship it?"}),
        node("after", "transform", "After gate", config={"template": "should-not-run"}),
        node("end", "end"),
    ]
    edges = [edge("start", "gate"), edge("gate", "after"), edge("after", "end")]
    env.workflow("gate-reject", nodes, edges)

    run = env.start_workflow("gate-reject")
    snap = env.wait_waiting_approval(run["id"])
    approval_id = snap["waiting_for"]["approval_id"]

    rejected = env.approve(run["id"], approval_id, "reject", "not now")
    assert rejected.status_code == 200, rejected.text

    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "FAILED", snap
    assert "rejected" in (snap["error"] or "").lower()
    assert snap["is_terminal"] is True
    assert not any(s["node_id"] == "after" and s["status"] == "COMPLETED" for s in snap["steps"])

    events = env.events(run["id"])["items"]
    types = [e["event_type"] for e in events]
    assert "approval.rejected" in types
    assert "run.completed" not in types
    failed = [e for e in events if e["event_type"] == "run.failed"]
    assert failed and failed[-1]["payload"]["code"] == "approval_rejected"

    approval = next(a for a in snap["approvals"] if a["id"] == approval_id)
    assert approval["status"] == "rejected"


def test_workflow_retry_succeeds_after_transient_tool_failure(env):
    env.tool("late-reader", "workspace.read", max_retries=0)
    nodes = [
        node("start", "start"),
        node(
            "read", "tool", "Read late", tool="late-reader",
            config={"arguments": {"path": "late.txt"}},
            retry_policy={"max_retries": 3, "backoff_seconds": 1.5},
        ),
        node("end", "end"),
    ]
    edges = [edge("start", "read"), edge("read", "end")]
    env.workflow("retry-wf", nodes, edges)

    run = env.start_workflow("retry-wf")
    retrying = env.wait_event(run["id"], "step.retrying", timeout=8.0)
    assert retrying["payload"]["attempt"] == 1
    assert retrying["payload"]["node_id"] == "read"
    assert "File not found" in retrying["payload"]["error"]

    # Fix the transient condition during the backoff window.
    (env.root / "late.txt").write_text("late content", encoding="utf-8")

    snap = env.wait_terminal(run["id"], timeout=15.0)
    assert snap["status"] == "COMPLETED", snap
    assert "late content" in snap["result"]["text"]

    events = env.events(run["id"])["items"]
    types = [e["event_type"] for e in events]
    assert types.count("step.retrying") == 1
    assert types[-1] == "run.completed"
    read_steps = [s for s in snap["steps"] if s["node_id"] == "read"]
    assert [s["status"] for s in read_steps] == ["FAILED", "COMPLETED"]
    assert "File not found" in (read_steps[0].get("error") or "")


def test_workflow_retry_exhausted_fails_run(env):
    env.tool("missing-reader", "workspace.read", max_retries=0)
    nodes = [
        node("start", "start"),
        node(
            "read", "tool", "Read missing", tool="missing-reader",
            config={"arguments": {"path": "never-there.txt"}},
            retry_policy={"max_retries": 1, "backoff_seconds": 0.1},
        ),
        node("end", "end"),
    ]
    edges = [edge("start", "read"), edge("read", "end")]
    env.workflow("retry-exhaust", nodes, edges)

    run = env.start_workflow("retry-exhaust")
    snap = env.wait_terminal(run["id"])

    assert snap["status"] == "FAILED", snap
    assert "File not found" in (snap["error"] or "")
    read_steps = [s for s in snap["steps"] if s["node_id"] == "read"]
    assert [s["status"] for s in read_steps] == ["FAILED", "FAILED"]

    events = env.events(run["id"])["items"]
    types = [e["event_type"] for e in events]
    assert types.count("step.retrying") == 1
    assert "run.completed" not in types
    assert types[-1] == "run.failed"
    failed = [e for e in events if e["event_type"] == "run.failed"][-1]
    assert failed["payload"]["code"] == "file_not_found"


def test_unknown_target_and_invalid_workflow_are_rejected(env):
    missing = env.post("/runs", {"orchestration_type": "workflow", "target_slug": "nope"})
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "not_found"

    # A workflow with a dangling edge must be refused at run start (422).
    bad_nodes = [node("start", "start"), node("t", "transform", "T", config={"template": "x"}), node("end", "end")]
    bad_edges = [edge("start", "t"), edge("t", "end"), edge("t", "ghost")]
    r = env.post("/workflows", {"slug": "bad-wf", "name": "Bad", "nodes": bad_nodes, "edges": bad_edges})
    assert r.status_code == 201, r.text
    r = env.get("/workflows/bad-wf/validate").__class__  # noqa: F841  (validate is POST-only)
    r = env.post("/workflows/bad-wf/validate")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("valid") is False
    assert body.get("errors")

    run = env.post("/runs", {"orchestration_type": "workflow", "target_slug": "bad-wf"})
    assert run.status_code == 422, run.text
    assert run.json()["error"]["code"] == "invalid_workflow"


def test_subflow_runs_child_snapshot_and_exposes_result(env):
    linear_workflow(env, "child-wf", task_template="child-{{ task }}")
    env.workflow(
        "parent-wf",
        [
            node("start", "start"),
            node("sub", "subflow", "Run child", config={"workflow": "child-wf"}),
            node("after", "transform", "After", config={"template": "parent[{{ nodes.sub.text }}]"}),
            node("end", "end"),
        ],
        [edge("start", "sub"), edge("sub", "after"), edge("after", "end")],
    )

    run = env.start_workflow("parent-wf", task="hi")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    assert snap["result"]["text"] == "parent[child-hi]"
    assert snap["result"]["completed_nodes"] == 2
    steps = {(s["node_id"], s["step_type"]) for s in snap["steps"]}
    assert ("sub", "subflow") in steps
    assert ("sub__t", "workflow") in steps
    assert all(s["status"] == "COMPLETED" for s in snap["steps"])

    types = [e["event_type"] for e in env.events(run["id"])["items"]]
    assert types.count("run.completed") == 1
    assert snap["artifacts"], "the subflow result should be persisted as an artifact"
