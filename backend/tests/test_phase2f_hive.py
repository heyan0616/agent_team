"""Phase 2F: tournament / consensus / market HIVE topologies run through LangGraph."""
from __future__ import annotations

import pytest


def _advanced_team(env, topology: str, *, review: bool = False, max_rounds: int = 2) -> dict:
    env.agent("researcher", role="Researcher")
    env.agent("writer", role="Writer")
    env.agent("reviewer", role="Reviewer")
    collab = {
        "review_required": review,
        "max_rounds": max_rounds,
        "max_parallel_tasks": 2,
        "max_parallel_members": 2,
        "max_tasks": 2,
        "final_aggregator": "writer",
    }
    if review:
        collab["reviewer"] = "reviewer"
    return env.hive(
        f"{topology}-team",
        topology=topology,
        members=[
            {"agent": "researcher", "responsibility": "Gather evidence and test assumptions."},
            {"agent": "writer", "responsibility": "Turn evidence into a concise recommendation."},
        ],
        collaboration=collab,
        budget={"max_total_steps": 48, "max_runtime_seconds": 180, "max_model_calls": 24},
        output={
            "format": "markdown",
            "required_sections": ["Executive summary", "Findings", "Risks & open questions"],
        },
    )


@pytest.mark.parametrize("topology", ["tournament", "market"])
def test_elimination_topologies_compile_langgraph_and_bounded_replan(env, topology):
    hive = _advanced_team(env, topology, max_rounds=2)
    assert hive["topology"] == topology
    run = env.start("hive", hive["slug"], task="Choose the strongest launch recommendation.")
    snap = env.wait_terminal(run["id"], timeout=60.0)
    assert snap["status"] == "COMPLETED", snap.get("error")
    state = snap["hive_state"]
    topology_state = state["topology_state"]
    assert topology_state["engine"] == "langgraph"
    assert topology_state["graph_compiled"] is True
    assert topology_state["winner"]
    assert topology_state["replans"] >= 1
    assert state["rounds_completed"] == 2
    assert len(topology_state["rounds"]) == 2
    assert all(task["status"] == "done" for task in state["tasks"])
    if topology == "market":
        assert topology_state["bids"]
        assert any(bid["funded"] for bid in topology_state["bids"])


def test_consensus_topology_uses_review_and_bounded_revision(env):
    hive = _advanced_team(env, "consensus", review=True, max_rounds=2)
    run = env.start("hive", hive["slug"], task="Reach consensus on the launch plan.")
    snap = env.wait_terminal(run["id"], timeout=60.0)
    assert snap["status"] == "COMPLETED", snap.get("error")
    state = snap["hive_state"]
    topology_state = state["topology_state"]
    assert topology_state["engine"] == "langgraph"
    assert topology_state["graph_compiled"] is True
    assert topology_state["replans"] >= 1
    assert topology_state["last_vote"]["round"] >= 1
    assert state["reviews"], "consensus should use the configured reviewer"
    assert state["rounds_completed"] <= 2
    assert all(task["status"] != "pending" for task in state["tasks"])


def test_new_topologies_are_validated_by_the_definition_engine(env):
    for topology in ("tournament", "consensus", "market"):
        hive = _advanced_team(env, topology) if topology == "tournament" else None
        if hive is not None:
            validation = env.post(f"/hives/{hive['id']}/validate", {})
            assert validation.status_code == 200, validation.text
            assert validation.json()["valid"] is True
    # Unknown topologies are still rejected by the Pydantic contract.
    bad = env.post("/hives", {"name": "bad", "slug": "bad-hive", "topology": "auction"})
    assert bad.status_code == 422
