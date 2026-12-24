"""Persistence across a fresh Platform built on the same workspace directory."""
from __future__ import annotations

from conftest import Env, edge, new_platform_app, node
from fastapi.testclient import TestClient


def _simple_workflow(env: Env, slug: str = "persist-wf") -> None:
    env.workflow(
        slug,
        [
            node("start", "start"),
            node("t", "transform", "Echo", config={"template": "saved-{{ task }}"}),
            node("end", "end"),
        ],
        [edge("start", "t"), edge("t", "end")],
    )


def test_definitions_and_event_journal_survive_platform_reload(env):
    env.agent("persisted-agent", role="Researcher")
    _simple_workflow(env)

    run = env.start_workflow("persist-wf", task="state")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    items_before = env.events(run["id"])["items"]
    assert items_before[-1]["event_type"] == "run.completed"

    platform2, app2 = new_platform_app(env.root)
    with TestClient(app2) as client2:
        env2 = Env(env.root, platform2, client2)

        # Definitions are file-backed and must be listed and resolvable in the new process view.
        wf = env2.get("/workflows/persist-wf")
        assert wf.status_code == 200, wf.text
        assert wf.json()["slug"] == "persist-wf"
        listed = env2.get("/workflows").json()
        assert any(w["slug"] == "persist-wf" for w in listed["items"])
        agent = env2.get("/agents/persisted-agent")
        assert agent.status_code == 200, agent.text

        # The event journal is append-only JSONL and must reload verbatim.
        items_after = env2.events(run["id"])["items"]
        assert [(e["sequence"], e["event_type"]) for e in items_after] == [
            (e["sequence"], e["event_type"]) for e in items_before
        ]
        assert [e["sequence"] for e in items_after] == list(range(1, len(items_after) + 1))
        assert items_after[-1]["event_type"] == "run.completed"

        # A successfully completed run stays completed after a fresh Platform
        # loads the same workspace; its result is durable.
        reloaded = env2.run(run["id"])
        assert reloaded["is_terminal"] is True
        assert reloaded["status"] == "COMPLETED"
        assert reloaded["error"] is None
        assert reloaded["result"]["text"] == "saved-state"
        assert reloaded["finished_at"] is not None
        assert reloaded["current_step_id"] is None

        # Reads via the API still see the journal.
        page = env2.get(f"/runs/{run['id']}/events", params={"after_sequence": 2})
        assert page.status_code == 200, page.text
        assert [e["sequence"] for e in page.json()["items"]] == list(range(3, len(items_before) + 1))


def test_filesystem_run_repository_refreshes_when_another_process_writes(env):
    """A worker repository opened before a run exists must see API writes."""
    from app.repositories.filesystem import FilesystemRunRepository

    _simple_workflow(env)
    worker_repo = FilesystemRunRepository(env.root)
    assert worker_repo.list() == []

    run = env.start_workflow("persist-wf", task="cross-process")
    # The run was created after this repository was opened; the old in-memory-only
    # cache would raise "run not found" here (the Compose worker bug).
    assert worker_repo.require(run["id"]).id == run["id"]

    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED"
    assert worker_repo.require(run["id"]).status == "COMPLETED"
    worker_events = worker_repo.get_events(run["id"])
    api_events = env.events(run["id"])["items"]
    assert [e.sequence for e in worker_events] == [e["sequence"] for e in api_events]
    assert worker_events[-1].event_type == "run.completed"


def test_completed_run_result_steps_and_artifacts_survive_reload(env):
    _simple_workflow(env)
    run = env.start_workflow("persist-wf", task="durable")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    artifact_id = snap["result"]["artifact_id"]
    assert artifact_id
    assert env.get(f"/artifacts/{artifact_id}").status_code == 200

    platform2, app2 = new_platform_app(env.root)
    with TestClient(app2) as client2:
        env2 = Env(env.root, platform2, client2)
        reloaded = env2.run(run["id"])

        assert reloaded["status"] == "COMPLETED"
        assert reloaded["result"]["text"] == "saved-durable"
        assert reloaded["result"]["artifact_id"] == artifact_id
        assert [s["node_id"] for s in reloaded["steps"]] == [s["node_id"] for s in snap["steps"]]
        assert reloaded["artifacts"], "artifacts recorded on the run should survive reload"
        meta = env2.get(f"/artifacts/{artifact_id}")
        assert meta.status_code == 200, meta.text
        content = env2.get(f"/artifacts/{artifact_id}/content")
        assert content.status_code == 200
        assert content.text == "saved-durable"


def test_pending_approval_workflow_resumes_after_reload(tmp_path):
    root = tmp_path.resolve()
    platform, app = new_platform_app(root)
    with TestClient(app) as client:
        env = Env(root, platform, client)
        env.tool("ws-read", "workspace.read", max_retries=0)
        env.workflow(
            "approval-wf",
            [
                node("start", "start"),
                node("gate", "human_approval", "Gate", config={"prompt": "Waiting on a human"}),
                node("end", "end"),
            ],
            [edge("start", "gate"), edge("gate", "end")],
        )
        run = env.start_workflow("approval-wf")
        snap = env.wait_waiting_approval(run["id"])
        old_approval_id = snap["waiting_for"]["approval_id"]

    # A fresh Platform simulates a server restart.  LangGraph checkpointing
    # resumes the workflow and rebuilds the pending approval rather than
    # failing the run.
    platform2, app2 = new_platform_app(root)
    with TestClient(app2) as client2:
        env2 = Env(root, platform2, client2)
        reloaded = env2.wait_waiting_approval(run["id"])
        assert reloaded["is_terminal"] is False
        assert reloaded["waiting_for"]["type"] == "approval"
        assert reloaded["waiting_for"]["prompt"] == "Waiting on a human"
        new_approval_id = reloaded["waiting_for"]["approval_id"]
        assert new_approval_id != old_approval_id

        events = env2.events(run["id"])["items"]
        event_types = [ev["event_type"] for ev in events]
        assert "run.recovered" in event_types
        assert event_types.index("run.recovered") < len(event_types) - 1 - event_types[::-1].index(
            "approval.requested"
        )

        # A stale id from before the restart must not be approvable.
        stale = env2.post(
            f"/runs/{run['id']}/approvals/{old_approval_id}",
            {"decision": "approve", "note": "late"},
        )
        assert stale.status_code in (404, 409), stale.text

        approved = env2.post(
            f"/runs/{run['id']}/approvals/{new_approval_id}",
            {"decision": "approve", "note": "after restart"},
        )
        assert approved.status_code == 200, approved.text
        final = env2.wait_terminal(run["id"])
        assert final["status"] == "COMPLETED"
        assert final["result"]["text"] == "Approved"
        gate_steps = [s for s in final["steps"] if s["node_id"] == "gate"]
        assert [s["status"] for s in gate_steps] == ["FAILED", "COMPLETED"]


def test_running_workflow_resumes_after_reload(tmp_path):
    root = tmp_path.resolve()
    platform, app = new_platform_app(root)
    with TestClient(app) as client:
        env = Env(root, platform, client)
        env.workflow(
            "resume-wf",
            [
                node("start", "start"),
                node("wait", "delay", "Wait a bit", config={"seconds": 0.8}),
                node("after", "transform", "After wait", config={"template": "resumed-{{ task }}"}),
                node("end", "end"),
            ],
            [edge("start", "wait"), edge("wait", "after"), edge("after", "end")],
        )
        run = env.start_workflow("resume-wf", task="checkpoint")
        run_id = run["id"]
        env.wait_running_step(run_id, "wait")

    platform2, app2 = new_platform_app(root)
    with TestClient(app2) as client2:
        env2 = Env(root, platform2, client2)
        final = env2.wait_terminal(run_id)
        assert final["status"] == "COMPLETED", final
        assert final["result"]["text"] == "resumed-checkpoint"
        waited = [s for s in final["steps"] if s["node_id"] == "wait"]
        assert [s["status"] for s in waited] == ["FAILED", "COMPLETED"]
        typed = [ev["event_type"] for ev in env2.events(run_id)["items"]]
        assert typed.count("run.recovered") == 1
        assert typed.index("run.recovered") < len(typed) - 1
