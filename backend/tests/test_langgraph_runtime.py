"""Runtime-level checks for the Phase 2A LangGraph workflow engine.

The behavioral suite in test_workflow/test_persistence already runs through
this engine.  These focused checks pin the acceptance gate that the scheduler
is a real compiled LangGraph graph and that checkpoints are written per run.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from app.main import create_app
from app.platform import Platform
from app.runtime.langgraph_engine import LangGraphWorkflowEngine
from app.services import bootstrap_services
from conftest import Env, edge, linear_workflow, node
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver


def test_default_workflow_runtime_is_langgraph_with_sqlite_checkpoints(env: Env):
    engine = env.platform.workflow_engine
    assert isinstance(engine, LangGraphWorkflowEngine)
    assert engine.runtime_name == "langgraph"
    assert engine.supports_resume is True

    linear_workflow(env, "lg-checkpoint")
    run = env.start_workflow("lg-checkpoint", task="durable")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap

    checkpoint = env.root / "checkpoints" / "langgraph.sqlite"
    assert checkpoint.is_file(), checkpoint
    with sqlite3.connect(checkpoint) as db:
        tables = {
            row[0] for row in db.execute("select name from sqlite_master where type = 'table'")
        }
        assert {"checkpoints", "writes"} <= tables
        thread_ids = {
            row[0] for row in db.execute("select distinct thread_id from checkpoints")
        }
    assert run["id"] in thread_ids


def test_langgraph_build_compiles_a_real_state_graph(env: Env):
    linear_workflow(env, "lg-compile")
    run = env.start_workflow("lg-compile", task="compiled")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap

    run_obj = env.platform.runs.get(run["id"])
    graph = env.platform.workflow_engine._build_graph(
        run_obj, run_obj.definition_snapshot, checkpointer=InMemorySaver()
    )
    graph_nodes = set(graph.get_graph().nodes)
    # route + one node per workflow node (start, transform, end) are compiled
    # into a real LangGraph Pregel graph driven by the graph runtime.
    assert "route" in graph_nodes
    assert len([name for name in graph_nodes if name.startswith("node_")]) == 3
    assert "__start__" in graph_nodes


def test_max_parallel_nodes_caps_langgraph_dispatch(tmp_path):
    """The route node must not dispatch more ready nodes than configured."""
    root = tmp_path.resolve()
    platform = Platform(
        workspace_dir=root,
        overrides={
            "runtime": {"demo_pacing_ms": 0, "max_parallel_nodes": 1},
            "safety": {"workspace_allowlist": [str(root)]},
        },
    )
    bootstrap_services(platform, seed=False)
    app = create_app(platform=platform, seeded=False, start_scheduler=False)
    with TestClient(app) as client:
        env = Env(root, platform, client)
        env.workflow(
            "serialized-wf",
            [
                node("start", "start"),
                node("fork", "parallel", "Fork"),
                node("a", "delay", "Wait A", config={"seconds": 0.12}),
                node("b", "delay", "Wait B", config={"seconds": 0.12}),
                node("join", "join", "Join"),
                node("end", "end"),
            ],
            [
                edge("start", "fork"),
                edge("fork", "a"),
                edge("fork", "b"),
                edge("a", "join"),
                edge("b", "join"),
                edge("join", "end"),
            ],
        )
        run = env.start_workflow("serialized-wf", task="serial")
        snap = env.wait_terminal(run["id"])
        assert snap["status"] == "COMPLETED", snap
        waits = [s for s in snap["steps"] if s["node_id"] in ("a", "b")]
        assert len(waits) == 2
        ranges = sorted(
            (
                datetime.fromisoformat(s["started_at"].replace("Z", "+00:00")),
                datetime.fromisoformat(s["finished_at"].replace("Z", "+00:00")),
            )
            for s in waits
        )
        # With a cap of one, the second branch cannot start before the first ends.
        assert ranges[0][1] <= ranges[1][0], ranges
