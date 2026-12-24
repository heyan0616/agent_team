"""Run control verification: pause, resume, cancel, retry and their refusals."""
from __future__ import annotations

import time

from conftest import edge, linear_workflow, node


def _delay_workflow(env, slug: str, seconds: float = 4.0) -> None:
    nodes = [
        node("start", "start"),
        node("wait", "delay", "Wait a bit", config={"seconds": seconds}),
        node("after", "transform", "After wait", config={"template": "resumed-{{ task }}"}),
        node("end", "end"),
    ]
    edges = [edge("start", "wait"), edge("wait", "after"), edge("after", "end")]
    env.workflow(slug, nodes, edges)


def _failing_tool_workflow(env, slug: str) -> None:
    env.tool("missing-reader", "workspace.read", max_retries=0)
    nodes = [
        node("start", "start"),
        node("read", "tool", "Read missing", tool="missing-reader", config={"arguments": {"path": "never-there.txt"}}),
        node("end", "end"),
    ]
    edges = [edge("start", "read"), edge("read", "end")]
    env.workflow(slug, nodes, edges)


def test_pause_freezes_run_until_resumed(env):
    _delay_workflow(env, "pause-wf", seconds=3.0)
    run = env.start_workflow("pause-wf", task="p")
    run_id = run["id"]
    env.wait_running_step(run_id, "wait")

    paused = env.control(run_id, "pause")
    assert paused.status_code == 200, paused.text
    body = paused.json()
    assert body["status"] == "PAUSED"
    assert body["is_terminal"] is False
    assert body["finished_at"] is None

    # For a third of a second nothing may advance while the run is paused.
    time.sleep(0.35)
    frozen = env.run(run_id)
    assert frozen["status"] == "PAUSED", frozen["status"]
    wait_step = next(s for s in frozen["steps"] if s["node_id"] == "wait")
    assert wait_step["status"] == "RUNNING"
    assert not any(e["event_type"] == "run.completed" for e in env.events(run_id)["items"])

    types = [e["event_type"] for e in env.events(run_id)["items"]]
    assert "run.paused" in types

    # Pausing an already paused run is an idempotent 200 with the same state.
    again = env.control(run_id, "pause")
    assert again.status_code == 200
    assert again.json()["status"] == "PAUSED"
    assert [e["event_type"] for e in env.events(run_id)["items"]].count("run.paused") == 1

    resumed = env.control(run_id, "resume")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "RUNNING"

    snap = env.wait_terminal(run_id, timeout=12.0)
    assert snap["status"] == "COMPLETED", snap
    assert snap["result"]["text"] == "resumed-p"

    items = env.events(run_id)["items"]
    types = [e["event_type"] for e in items]
    assert types.index("run.paused") < types.index("run.resumed") < types.index("run.completed")
    assert [e["sequence"] for e in items] == list(range(1, len(items) + 1))


def test_resume_requires_paused_run_and_pause_requires_active_run(env):
    _delay_workflow(env, "errors-wf", seconds=2.0)
    run_id = env.start_workflow("errors-wf")["id"]
    env.wait_running_step(run_id, "wait")

    r = env.control(run_id, "resume")
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "run_not_paused"

    r = env.control(run_id, "retry")
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "run_not_terminal"

    assert env.control(run_id, "pause").status_code == 200
    assert env.control(run_id, "resume").status_code == 200

    snap = env.wait_terminal(run_id)
    assert snap["status"] == "COMPLETED"

    r = env.control(run_id, "pause")
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "run_terminal"

    r = env.get("/runs/run_does_not_exist")
    assert r.status_code == 404
    r = env.control("run_does_not_exist", "cancel")
    assert r.status_code == 404

    # Unknown control action is rejected by request validation.
    r = env.post(f"/runs/{run_id}/control", {"action": "explode", "note": ""})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "validation_error"


def test_cancel_running_run_marks_step_cancelled_and_stays_cancelled(env):
    _delay_workflow(env, "cancel-wf", seconds=5.0)
    run_id = env.start_workflow("cancel-wf", task="c")["id"]
    env.wait_running_step(run_id, "wait")

    r = env.control(run_id, "cancel")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "CANCELLED"
    assert body["is_terminal"] is True
    assert body["finished_at"] is not None

    snap = env.poll(run_id, until=lambda s: s.get("is_terminal"), timeout=5.0)
    assert snap["status"] == "CANCELLED"
    assert not any(s["status"] == "RUNNING" for s in snap["steps"])
    cancelled_steps = [s for s in snap["steps"] if s["status"] == "CANCELLED"]
    assert any(s["node_id"] == "wait" for s in cancelled_steps)
    assert not any(s["node_id"] == "after" and s["status"] == "COMPLETED" for s in snap["steps"])

    # Give the executor a moment to unwind: the event log must end at run.cancelled.
    time.sleep(0.3)
    items = env.events(run_id)["items"]
    types = [e["event_type"] for e in items]
    assert "run.cancelled" in types
    assert "step.cancelled" in types
    assert "run.completed" not in types
    assert "run.failed" not in types
    assert types[-1] == "run.cancelled", types[-5:]
    assert [e["sequence"] for e in items] == list(range(1, len(items) + 1))
    assert snap["result"] is None

    # Cancelling a finished run is idempotent and does not emit a second event.
    before = len(env.events(run_id)["items"])
    again = env.control(run_id, "cancel")
    assert again.status_code == 200
    assert again.json()["status"] == "CANCELLED"
    assert len(env.events(run_id)["items"]) == before

    # A cancelled run cannot be paused or resumed.
    assert env.control(run_id, "pause").json()["error"]["code"] == "run_terminal"
    assert env.control(run_id, "resume").json()["error"]["code"] == "run_not_paused"


def test_retry_terminal_failed_run_creates_linked_new_run(env):
    _failing_tool_workflow(env, "retry-control-wf")
    old = env.start_workflow("retry-control-wf")
    old_snap = env.wait_terminal(old["id"])
    assert old_snap["status"] == "FAILED"

    r = env.control(old["id"], "retry", note="try again")
    assert r.status_code == 200, r.text
    new_run = r.json()
    assert new_run["id"] != old["id"]
    assert new_run["retried_from"] == old["id"]
    assert new_run["status"] in ("QUEUED", "RUNNING", "COMPLETED", "FAILED")

    new_id = new_run["id"]
    snap = env.wait_terminal(new_id)
    assert snap["status"] == "FAILED", snap
    assert snap["retried_from"] == old["id"]

    items = env.events(new_id)["items"]
    assert items[0]["event_type"] == "run.retried"
    assert items[0]["payload"]["retried_from"] == old["id"]
    assert items[0]["payload"]["note"] == "try again"
    assert items[1]["event_type"] == "run.created"
    assert [e["sequence"] for e in items] == list(range(1, len(items) + 1))
    assert items[-1]["event_type"] == "run.failed"

    # The original run's history is untouched.
    old_items = env.events(old["id"])["items"]
    assert old_items[-1]["event_type"] == "run.failed"
    assert all(e["run_id"] == old["id"] for e in old_items)


def test_retry_completed_run_reruns_from_snapshot(env):
    linear_workflow(env, "retry-ok-wf")
    old = env.start_workflow("retry-ok-wf", task="again")
    old_snap = env.wait_terminal(old["id"])
    assert old_snap["status"] == "COMPLETED"

    r = env.control(old["id"], "retry")
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["id"] != old["id"]
    assert new["retried_from"] == old["id"]

    snap = env.wait_terminal(new["id"])
    assert snap["status"] == "COMPLETED", snap
    assert snap["result"]["text"] == "hello again"
    types = [e["event_type"] for e in env.events(new["id"])["items"]]
    assert types[0] == "run.retried"
    assert types[-1] == "run.completed"
