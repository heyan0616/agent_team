"""GitHub Copilot CLI engine: selection, options, validation and execution."""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest
from app.main import create_app
from app.platform import Platform
from app.runtime.copilot_engine import parse_copilot_jsonl
from app.services import bootstrap_services
from conftest import Env, edge, node
from fastapi.testclient import TestClient

FAKE_COPILOT = r'''#!/usr/bin/env python3
import json
import os
import sys

if "--version" in sys.argv:
    print("copilot 9.9.9")
    sys.exit(0)
if "--help" in sys.argv:
    print("GitHub Copilot CLI test double")
    sys.exit(0)

args = sys.argv[1:]


def value(flag):
    return args[args.index(flag) + 1] if flag in args else None


log = os.environ.get("COPILOT_TEST_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(args) + "\n")

model = value("--model")
effort = value("--reasoning-effort")
tier = value("--context")
prompt = value("-p") or ""
if os.environ.get("COPILOT_TEST_FAIL") == "1":
    print(json.dumps({"type": "result", "data": {"exitCode": 1, "error": "test failure"}}))
    sys.exit(1)

content = "COPILOT_FAKE|" + str(model) + "|" + str(effort) + "|" + str(tier) + "|" + prompt[-40:]
print(json.dumps({"type": "session.start", "data": {"sessionId": "t1", "selectedModel": model}}))
print(json.dumps({"type": "assistant.message", "data": {"messageId": "m1", "model": model, "content": content, "outputTokens": 7, "phase": "final_answer"}}))
print(json.dumps({"type": "session.usage_checkpoint", "data": {"totalPremiumRequests": 1, "prompt_tokens": 12}}))
print(json.dumps({"type": "result", "data": {"exitCode": 0, "usage": {"premiumRequests": 1, "totalApiDurationMs": 3, "sessionDurationMs": 4}}}))
'''


def _fake_cli(tmp_path: Path) -> Path:
    script = tmp_path / "fake-copilot"
    script.write_text(FAKE_COPILOT, encoding="utf-8")
    script.chmod(0o755)
    return script


def _copilot_env(root: Path, executable: Path):
    root.mkdir(parents=True, exist_ok=True)
    platform = Platform(
        workspace_dir=root,
        env={"AVT_AGENT_ENGINE": "copilot"},
        overrides={
            "runtime": {
                "demo_pacing_ms": 0,
                "copilot": {"executable": str(executable)},
            },
            "safety": {"workspace_allowlist": [str(root)]},
        },
    )
    bootstrap_services(platform, seed=False)
    app = create_app(platform=platform, seeded=False, start_scheduler=False)
    return platform, app


@contextmanager
def _env_for(tmp_path: Path, executable: Path):
    platform, app = _copilot_env(tmp_path / "workspace", executable)
    with TestClient(app) as client:
        yield Env(tmp_path / "workspace", platform, client)


def test_parse_copilot_jsonl_extracts_result_usage_and_error():
    stdout = "\n".join(
        [
            json.dumps({"type": "session.start", "data": {"sessionId": "s1"}}),
            json.dumps({"type": "model.call_start", "data": {}}),
            json.dumps(
                {
                    "type": "assistant.message",
                    "data": {"model": "test-model", "content": "Hello from CLI", "outputTokens": 4},
                }
            ),
            json.dumps({"type": "session.usage_checkpoint", "data": {"prompt_tokens": 21, "totalPremiumRequests": 1}}),
            json.dumps(
                {
                    "type": "result",
                    "data": {
                        "exitCode": 0,
                        "usage": {"premiumRequests": 1, "totalApiDurationMs": 10, "sessionDurationMs": 12},
                    },
                }
            ),
        ]
    )
    parsed = parse_copilot_jsonl(stdout)
    assert parsed["text"] == "Hello from CLI"
    assert parsed["model"] == "test-model"
    assert parsed["usage"]["completion_tokens"] == 4
    assert parsed["usage"]["prompt_tokens"] == 21
    assert parsed["usage"]["premium_requests"] == 1
    assert parsed["model_calls"] == 1
    assert parsed["exit_code"] == 0
    assert parsed["error"] == ""

    failed = parse_copilot_jsonl(
        json.dumps({"type": "result", "data": {"exitCode": 1, "error": "boom"}})
    )
    assert failed["exit_code"] == 1
    assert failed["error"] == "boom"


def test_engine_selection_and_status_from_environment(tmp_path: Path):
    script = _fake_cli(tmp_path)
    platform, _app = _copilot_env(tmp_path / "workspace", script)
    assert platform.agent_engine == "copilot"
    status = platform.copilot_engine.status()
    assert status["id"] == "copilot"
    assert status["label"] == "GitHub Copilot CLI"
    assert status["available"] is True
    assert status["version"] == "9.9.9"
    assert "auto" in status["model_options"]

    # The process-level engine selection is a real startup option, not just UI state.
    native = Platform(
        workspace_dir=tmp_path / "native-workspace",
        env={"AVT_AGENT_ENGINE": "native"},
        overrides={"runtime": {"demo_pacing_ms": 0}},
    )
    assert native.agent_engine == "native"
    assert native.copilot_engine.status()["id"] == "native"
    assert native.copilot_engine.status()["available"] is True


def test_copilot_option_resolution_defaults_overrides_and_validation(env: Env):
    env.platform.agent_engine = "copilot"
    engine = env.platform.copilot_engine
    agent = env.agent(
        "copilot-options",
        copilot_model="agent-model",
        copilot_reasoning_effort="medium",
        copilot_context_tier="long_context",
    )
    options = engine.resolve_options(agent, {})
    assert options["model"] == "agent-model"
    assert options["reasoning_effort"] == "medium"
    assert options["context_tier"] == "long_context"

    overridden = engine.resolve_options(
        agent,
        {
            "copilot_model": "node-model",
            "copilot_reasoning_effort": "high",
            "copilot_context_tier": "default",
        },
    )
    assert overridden["model"] == "node-model"
    assert overridden["reasoning_effort"] == "high"
    assert overridden["context_tier"] == "default"

    auto = engine.resolve_options({"copilot_model": "auto", "copilot_reasoning_effort": "high"}, {})
    assert auto["model"] == "auto"
    assert auto["reasoning_effort"] == ""

    with pytest.raises(Exception) as missing:
        engine.resolve_options({"copilot_model": ""}, {})
    assert missing.value.code == "copilot_model_required"

    with pytest.raises(Exception):
        engine.resolve_options(agent, {"copilot_reasoning_effort": "ultra"})
    with pytest.raises(Exception):
        engine.resolve_options(agent, {"copilot_context_tier": "huge"})


def test_workflow_validation_requires_copilot_model_and_accepts_node_override(env: Env):
    env.platform.agent_engine = "copilot"
    env.agent("copilot-worker")
    wf = env.workflow(
        "copilot-node-wf",
        [
            node("start", "start"),
            node("worker", "agent", agent="copilot-worker"),
            node("end", "end"),
        ],
        [edge("start", "worker"), edge("worker", "end")],
    )
    result = env.post(f"/workflows/{wf['slug']}/validate").json()
    assert result["valid"] is False
    assert any("Copilot engine needs a model" in str(item.get("message") or item) for item in result["errors"])

    env.workflow(
        "copilot-node-wf-override",
        [
            node("start", "start"),
            node(
                "worker",
                "agent",
                agent="copilot-worker",
                config={
                    "copilot_model": "node-model",
                    "copilot_reasoning_effort": "high",
                },
            ),
            node("end", "end"),
        ],
        [edge("start", "worker"), edge("worker", "end")],
    )
    result = env.post("/workflows/copilot-node-wf-override/validate").json()
    assert result["valid"] is True, result


def test_copilot_agent_run_passes_model_and_effort_to_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    script = _fake_cli(tmp_path)
    log = tmp_path / "copilot-args.log"
    monkeypatch.setenv("COPILOT_TEST_LOG", str(log))
    with _env_for(tmp_path, script) as env:
        env.agent(
            "copilot-runner",
            copilot_model="agent-model",
            copilot_reasoning_effort="high",
            copilot_context_tier="long_context",
            system_prompt="Answer briefly.",
        )
        run = env.start("agent", "copilot-runner", task="Say hello to Copilot")
        snap = env.wait_terminal(run["id"], timeout=20)
        assert snap["status"] == "COMPLETED", snap
        assert snap["result"]["text"].startswith("COPILOT_FAKE|agent-model|high|long_context|")
        assert snap["budget_usage"]["model_calls"] == 1
        assert snap["budget_usage"]["copilot_premium_requests"] == 1
        assert snap["model_provider"] == "GitHub Copilot CLI"
        assert next(s for s in snap["steps"] if s["step_type"] == "agent")["status"] == "COMPLETED"
        model_step = next(s for s in snap["steps"] if s["step_type"] == "model")
        assert model_step["input"]["model"] == "agent-model"
        assert model_step["input"]["reasoning_effort"] == "high"

    line = log.read_text(encoding="utf-8").splitlines()[0]
    args = json.loads(line)
    assert "--model" in args and args[args.index("--model") + 1] == "agent-model"
    assert args[args.index("--reasoning-effort") + 1] == "high"
    assert args[args.index("--context") + 1] == "long_context"
    assert "--output-format" in args and args[args.index("--output-format") + 1] == "json"


def test_copilot_workflow_agent_node_override_reaches_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    script = _fake_cli(tmp_path)
    log = tmp_path / "copilot-wf-args.log"
    monkeypatch.setenv("COPILOT_TEST_LOG", str(log))
    with _env_for(tmp_path, script) as env:
        env.agent("copilot-wf-worker")
        env.workflow(
            "copilot-wf-node-override",
            [
                node("start", "start"),
                node(
                    "worker",
                    "agent",
                    agent="copilot-wf-worker",
                    config={
                        "copilot_model": "node-model",
                        "copilot_reasoning_effort": "high",
                        "copilot_context_tier": "long_context",
                    },
                ),
                node("end", "end"),
            ],
            [edge("start", "worker"), edge("worker", "end")],
        )
        run = env.start("workflow", "copilot-wf-node-override", task="Run the Copilot node")
        snap = env.wait_terminal(run["id"], timeout=20)
        assert snap["status"] == "COMPLETED", snap
        assert "COPILOT_FAKE|node-model|high|long_context|" in json.dumps(snap["result"])

    line = log.read_text(encoding="utf-8").splitlines()[0]
    args = json.loads(line)
    assert args[args.index("--model") + 1] == "node-model"
    assert args[args.index("--reasoning-effort") + 1] == "high"
    assert args[args.index("--context") + 1] == "long_context"
