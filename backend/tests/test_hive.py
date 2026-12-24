"""HIVE verification: a full run completes, records its state, and saves a
downloadable final report artifact."""
from __future__ import annotations

REQUIRED_SECTIONS = ["Executive summary", "Findings", "Risks & open questions"]


def _make_team(env, slug: str = "launch-team") -> dict:
    env.agent("researcher", role="Researcher")
    env.agent("writer", role="Writer")
    return env.hive(
        slug,
        description="Two-specialist team used by the backend verification suite",
        topology="parallel_specialist",
        members=[
            {"agent": "researcher", "responsibility": "Gather the evidence and list what is unknown."},
            {"agent": "writer", "responsibility": "Turn the evidence into a concise launch brief."},
        ],
        collaboration={
            "review_required": False,
            "max_rounds": 1,
            "max_parallel_tasks": 2,
            "max_tasks": 4,
            "final_aggregator": "writer",
        },
        budget={"max_total_steps": 24, "max_runtime_seconds": 120, "max_model_calls": 16},
        output={"format": "markdown", "required_sections": REQUIRED_SECTIONS},
    )


def test_hive_run_completes_and_saves_state_and_report(env):
    hive = _make_team(env)
    assert hive["topology"] == "parallel_specialist"
    assert hive["members"][0]["agent"] == "researcher"

    run = env.start("hive", "launch-team", task="Prepare the Phase 1 launch brief.")
    assert run["orchestration_type"] == "hive"
    assert run["target_slug"] == "launch-team"

    snap = env.wait_terminal(run["id"], timeout=40.0)
    assert snap["status"] == "COMPLETED", snap
    assert snap["progress"] == 100
    assert snap["finished_at"] is not None
    assert snap["error"] in (None, "")

    state = snap["hive_state"]
    assert state, "completed HIVE run must expose its hive_state"
    assert state["phase"] == "complete"
    assert state["completed_at"]
    assert state["final_result"] == snap["result"]["text"]
    assert len(state["tasks"]) == 2
    assert all(t["status"] == "done" for t in state["tasks"]), [t["status"] for t in state["tasks"]]
    assert all(t.get("acceptance_criteria") for t in state["tasks"]), "tasks should carry acceptance criteria"
    assert state["messages"], "hive messages should be recorded"
    assert any(m.get("type") == "final" or m.get("mtype") == "final" for m in state["messages"]), (
        "a final message pointing at the report artifact should be recorded"
    )
    assert state["review_required"] is False

    result = snap["result"]
    assert result["format"] == "markdown"
    assert result["task_count"] == 2
    assert result["completed_task_count"] == 2
    assert result["blocked_task_count"] == 0
    assert result["rounds_completed"] == 1
    assert result["round_index"] == 1
    assert result["required_sections"] == REQUIRED_SECTIONS
    assert isinstance(result["unresolved_issues"], list)
    assert result["artifact_id"]
    assert result["text"] and result["text"] == result["final_result"]

    # The final report artifact is registered on the run and downloadable.
    final_artifact = next((a for a in snap["artifacts"] if a["id"] == result["artifact_id"]), None)
    assert final_artifact is not None, [a["name"] for a in snap["artifacts"]]
    assert final_artifact["name"] == "hive-final-result.md"
    assert final_artifact["media_type"] == "text/markdown"
    assert final_artifact["run_id"] == run["id"]
    assert len(snap["artifacts"]) >= 3, "2 member deliverables + the final report expected"

    art = env.get(f"/artifacts/{result['artifact_id']}")
    assert art.status_code == 200, art.text
    assert art.json()["name"] == "hive-final-result.md"
    content = env.get(f"/artifacts/{result['artifact_id']}/content")
    assert content.status_code == 200
    assert content.text == snap["result"]["text"]
    for section in REQUIRED_SECTIONS:
        assert section in content.text, f"required section {section!r} missing from final report"

    # Event journal: ordered, contiguous, and tells the HIVE story.
    items = env.events(run["id"])["items"]
    seqs = [e["sequence"] for e in items]
    assert seqs == list(range(1, len(items) + 1)), seqs
    types = [e["event_type"] for e in items]
    assert types[0] == "run.created"
    assert types[-1] == "run.completed"
    assert types.count("run.completed") == 1
    assert "hive.tasks.created" in types
    assert "hive.completed" in types
    assert types.index("hive.tasks.created") < types.index("hive.completed") < types.index("run.completed")
    created = [e for e in items if e["event_type"] == "hive.tasks.created"][-1]
    assert created["payload"]["count"] == 2

    # Run listing / detail agree.
    detail = env.get(f"/runs/{run['id']}").json()
    assert detail["status"] == "COMPLETED"
    assert detail["hive_state"]["phase"] == "complete"
    listing = env.get("/runs", params={"orchestration_type": "hive"}).json()
    ids = [r["id"] for r in listing["items"]]
    assert run["id"] in ids
    row = next(r for r in listing["items"] if r["id"] == run["id"])
    assert row["status"] == "COMPLETED"


def test_hive_validation_blocks_unknown_member(env):
    env.agent("researcher")
    r = env.post(
        "/hives",
        {
            "slug": "broken-hive",
            "name": "Broken",
            "topology": "parallel_specialist",
            "members": [{"agent": "ghost", "responsibility": "does not exist"}],
            "collaboration": {"review_required": False, "max_rounds": 1},
        },
    )
    assert r.status_code == 201, r.text
    validate = env.post("/hives/broken-hive/validate")
    assert validate.status_code == 200, validate.text
    body = validate.json()
    assert body["valid"] is False
    assert any("ghost" in (i.get("message") or "") for i in body["errors"])

    start = env.post("/runs", {"orchestration_type": "hive", "target_slug": "broken-hive", "task": "x"})
    assert start.status_code == 422, start.text
    assert start.json()["error"]["code"] == "invalid_hive"

    unknown = env.post("/runs", {"orchestration_type": "hive", "target_slug": "no-such-hive", "task": "x"})
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "not_found"


def test_hive_reports_required_sections_missing_as_validation_warning(env):
    """A hive without required sections still validates, with a warning."""
    env.agent("researcher")
    env.agent("writer")
    r = env.post(
        "/hives",
        {
            "slug": "no-sections",
            "name": "No sections",
            "topology": "parallel_specialist",
            "members": [{"agent": "researcher", "responsibility": "a"}, {"agent": "writer", "responsibility": "b"}],
            "collaboration": {"review_required": False, "max_rounds": 1, "max_tasks": 2},
            "output": {"required_sections": []},
        },
    )
    assert r.status_code == 201, r.text
    body = env.post("/hives/no-sections/validate").json()
    assert body["valid"] is True, body
    assert any("required_sections" in (w.get("message") or "") for w in body["warnings"]), body["warnings"]
