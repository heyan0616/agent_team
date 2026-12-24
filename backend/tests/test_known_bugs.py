"""Regression tests for bugs found during Phase 1 backend verification."""
from __future__ import annotations

from conftest import edge, node


def test_workflow_result_completed_nodes_counts_done_nodes(env):
    env.workflow(
        "count-wf",
        [
            node("start", "start"),
            node("a", "transform", "A", config={"template": "alpha"}),
            node("b", "transform", "B", config={"template": "beta"}),
            node("end", "end"),
        ],
        [edge("start", "a"), edge("a", "b"), edge("b", "end")],
    )
    run = env.start_workflow("count-wf")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap

    completed_steps = [s for s in snap["steps"] if s["status"] == "COMPLETED"]
    assert len(completed_steps) == 2
    assert snap["result"]["completed_nodes"] == len(completed_steps)
    assert snap["result"]["completed_nodes"] == 2


def test_condition_subject_can_reference_a_previous_node_output(env):
    env.workflow(
        "cond-ref-wf",
        [
            node("start", "start"),
            node("a", "transform", "Produce", config={"template": "alpha value"}),
            node(
                "check", "condition", "Contains alpha",
                config={"subject": "{{ nodes.a.text }}", "operator": "contains", "value": "alpha"},
            ),
            node("yes", "transform", "Yes", config={"template": "TRUE branch"}),
            node("no", "transform", "No", config={"template": "FALSE branch"}),
            node("end", "end"),
        ],
        [
            edge("start", "a"), edge("a", "check"),
            edge("check", "yes", condition="true"),
            edge("check", "no", condition="false"),
            edge("yes", "end"), edge("no", "end"),
        ],
    )
    run = env.start_workflow("cond-ref-wf")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap

    cond_step = next(s for s in snap["steps"] if s["node_id"] == "check")
    assert cond_step["output"]["condition"] is True, cond_step["output"]
    assert "TRUE branch" in snap["result"]["text"]
    assert "no" in snap["result"]["skipped_nodes"]


def test_tool_node_arguments_can_reference_a_previous_node_output(env):
    env.tool("ws-write", "workspace.write", max_retries=0, permission="read")
    env.workflow(
        "tool-ref-wf",
        [
            node("start", "start"),
            node("a", "transform", "Produce", config={"template": "alpha value"}),
            node(
                "w", "tool", "Write echo", tool="ws-write",
                config={"arguments": {"path": "echo.txt", "content": "echo:{{ nodes.a.text }}"}},
            ),
            node("end", "end"),
        ],
        [edge("start", "a"), edge("a", "w"), edge("w", "end")],
    )
    run = env.start_workflow("tool-ref-wf")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    assert (env.root / "echo.txt").read_text(encoding="utf-8") == "echo:alpha value"
