"""Deep Agents harness integration.

These tests exercise the real optional `deepagents` runtime with Nexus'
deterministic Studio demo provider. They verify that the harness is not a
separate agent loop: model/tool budgets, tool policy, steps, events and
provider metadata still come from the platform runtime.
"""
from __future__ import annotations

from conftest import Env

QUERY_SCHEMA = {
    "type": "object",
    "properties": {"query": {"type": "string"}},
    "required": ["query"],
    "additionalProperties": False,
}


def _steps(snapshot: dict, step_type: str) -> list[dict]:
    return [step for step in snapshot["steps"] if step["step_type"] == step_type]


def test_native_agent_run_serializes_agent_snapshot(env: Env):
    """Direct agent runs must not build a circular definition snapshot."""
    env.agent("native-demo")
    run = env.start("agent", "native-demo", task="Give me a concise answer.")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    assert snap["definition_snapshot"]["_resolved"]["agents"]["native-demo"]["slug"] == "native-demo"
    agent_steps = _steps(snap, "agent")
    assert agent_steps and agent_steps[0]["status"] == "COMPLETED"
    assert not agent_steps[0].get("output", {}).get("harness")


def test_deep_agents_runs_through_platform_and_records_harness(env: Env):
    skill = env.post(
        "/skills",
        {
            "slug": "safe-brief",
            "name": "Safe brief",
            "instructions": "Name one measurable next action.",
        },
    )
    assert skill.status_code == 201, skill.text
    env.agent(
        "deep-demo",
        harness="deep_agents",
        system_prompt="Be practical and concise.",
        skills=["safe-brief"],
    )
    run = env.start("agent", "deep-demo", task="Suggest a first step for validating a risky idea.")
    snap = env.wait_terminal(run["id"])

    assert snap["status"] == "COMPLETED", snap
    assert snap["result"]["text"]
    assert snap["model_provider"] == "Studio Demo Engine"
    assert snap["budget_usage"]["model_calls"] == 1

    agent_steps = _steps(snap, "agent")
    model_steps = _steps(snap, "model")
    assert len(agent_steps) == 1 and agent_steps[0]["output"]["harness"] == "deep_agents"
    assert agent_steps[0]["input"]["skills"] == ["safe-brief"]
    assert len(model_steps) == 1 and model_steps[0]["output"]["harness"] == "deep_agents"
    assert model_steps[0]["parent_step_id"] == agent_steps[0]["id"]
    # Deep Agents' own filesystem/task tools are never exposed to Nexus agents.
    assert model_steps[0]["input"]["tools_offered"] == []
    assert "step.started" in [event["event_type"] for event in env.events(run["id"])["items"]]


def test_deep_agents_tool_bridge_uses_nexus_tool_runtime(env: Env):
    env.tool("team-lookup", "research.lookup", max_retries=0, input_schema=QUERY_SCHEMA)
    env.agent("deep-tools", harness="deep_agents", tools=["team-lookup"])
    run = env.start("agent", "deep-tools", task="Look up assumptions worth testing.")
    snap = env.wait_terminal(run["id"])

    assert snap["status"] == "COMPLETED", snap
    kinds = [step["step_type"] for step in snap["steps"]]
    assert kinds == ["agent", "model", "tool", "model"], kinds
    assert snap["budget_usage"]["model_calls"] == 2
    assert _steps(snap, "agent")[0]["output"]["tool_calls"] == 1

    first_model = _steps(snap, "model")[0]
    assert first_model["output"]["tool_calls"][0]["name"] == "team-lookup"
    assert first_model["input"]["tools_offered"] == ["team-lookup"]
    tool_step = _steps(snap, "tool")[0]
    assert tool_step["status"] == "COMPLETED"
    assert tool_step["parent_step_id"] == _steps(snap, "agent")[0]["id"]
    assert "summary" in tool_step["output"]["result"]

    events = env.events(run["id"])["items"]
    event_types = [event["event_type"] for event in events]
    assert event_types.count("step.started") == 4
    assert event_types[-1] == "run.completed"
    assert event_types.index("step.started") < event_types.index("step.completed")


def test_deep_agents_enforces_model_step_budget(env: Env):
    env.tool("team-lookup", "research.lookup", max_retries=0, input_schema=QUERY_SCHEMA)
    env.agent(
        "deep-budget",
        harness="deep_agents",
        tools=["team-lookup"],
        execution_policy={"max_steps": 1, "max_tool_calls": 6, "timeout_seconds": 60},
    )
    run = env.start("agent", "deep-budget", task="Look up assumptions worth testing.")
    snap = env.wait_terminal(run["id"])

    assert snap["status"] == "FAILED", snap
    assert "model-call limit" in (snap.get("error") or "")
    assert snap["budget_usage"]["model_calls"] == 1
    failed = [step for step in snap["steps"] if step["status"] == "FAILED"]
    assert failed and failed[-1]["step_type"] == "agent"
    assert "model-call limit" in (failed[-1].get("error") or "")


def test_deep_agents_validates_output_schema_and_fails_invalid_answer(env: Env):
    env.agent(
        "deep-schema",
        harness="deep_agents",
        output_schema={
            "type": "object",
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
        },
    )
    run = env.start("agent", "deep-schema", task="Answer with a JSON object.")
    snap = env.wait_terminal(run["id"])

    assert snap["status"] == "FAILED", snap
    assert "JSON that satisfies its output schema" in (snap.get("error") or "")
    assert snap["budget_usage"]["model_calls"] == 2
