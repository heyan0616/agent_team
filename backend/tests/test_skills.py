"""Rich skills: Agent Skills bundles, validation, sandbox runs and agent calls."""
from __future__ import annotations

import base64

from conftest import Env

INLINE_SOURCE = """\
def run(args):
    text = str(args.get("text") or "")
    return {"summary": text.upper(), "words": len(text.split()), "characters": len(text)}
"""

TEXT_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}


def _inline_skill(slug: str = "rich-brief", **extra) -> dict:
    payload = {
        "slug": slug,
        "name": "Rich brief",
        "description": "Turn a short brief into a tiny structured summary.",
        "category": "testing",
        "instructions": "Read the input, then call the bundled transform.",
        "license": "MIT",
        "compatibility": "Python 3.11+",
        "metadata": {"owner": "Nexus QA"},
        "allowed_tools": ["lookup.team"],
        "files": [
            {"path": "scripts/run.py", "content": INLINE_SOURCE},
            {"path": "references/guide.md", "content": "# Guide\n\nKeep it short.\n"},
            {"path": "assets/sample.json", "content": '{"text": "hello"}'},
        ],
        "execution": {
            "mode": "inline",
            "entrypoint": "scripts/run.py",
            "input_schema": TEXT_SCHEMA,
            "timeout_seconds": 4,
        },
    }
    payload.update(extra)
    return payload


def test_rich_skill_bundle_round_trips_through_filesystem(env: Env):
    registry = env.post("/skills", _inline_skill())
    assert registry.status_code == 201, registry.text
    created = registry.json()
    assert created["license"] == "MIT"
    assert created["metadata"] == {"owner": "Nexus QA"}
    assert created["execution"]["entrypoint"] == "scripts/run.py"
    assert {item["path"] for item in created["files"]} == {
        "scripts/run.py",
        "references/guide.md",
        "assets/sample.json",
    }

    folder = env.root / "skills" / "testing" / "rich-brief"
    markdown = (folder / "SKILL.md").read_text(encoding="utf-8")
    assert markdown.startswith("---\n")
    assert "name: rich-brief" in markdown
    assert "allowed-tools: lookup.team" in markdown
    assert "Read the input, then call the bundled transform." in markdown
    assert (folder / "scripts" / "run.py").read_text(encoding="utf-8") == INLINE_SOURCE
    assert (folder / "references" / "guide.md").is_file()
    assert (folder / "assets" / "sample.json").is_file()

    loaded = env.get("/skills/rich-brief").json()
    assert loaded["id"] == created["id"]
    assert {item["path"] for item in loaded["files"]} == {
        "scripts/run.py",
        "references/guide.md",
        "assets/sample.json",
    }

    updated = {
        **_inline_skill(),
        "instructions": "Updated playbook.",
        "files": [{"path": "scripts/run.py", "content": INLINE_SOURCE}],
    }
    replacement = env.put(f"/skills/{created['id']}", updated)
    assert replacement.status_code == 200, replacement.text
    assert [item["path"] for item in replacement.json()["files"]] == ["scripts/run.py"]
    assert not (folder / "references" / "guide.md").exists()
    assert (folder / "SKILL.md").read_text(encoding="utf-8").endswith("Updated playbook.\n")
    assert env.post(f"/skills/{created['id']}/validate").json()["valid"] is True


def test_skill_draft_validation_reports_actionable_errors(env: Env):
    valid = env.post("/skills/validate", {"skill": _inline_skill()})
    assert valid.status_code == 200, valid.text
    assert valid.json()["valid"] is True
    assert valid.json()["errors"] == []

    invalid_source = _inline_skill(
        files=[{"path": "scripts/run.py", "content": "import os\n\ndef run(args):\n    return {}\n"}]
    )
    response = env.post("/skills/validate", {"skill": invalid_source})
    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is False
    assert any("os" in issue["message"] and "not allowed" in issue["message"] for issue in body["errors"])

    missing_entrypoint = _inline_skill(
        files=[{"path": "references/guide.md", "content": "# Only a reference"}]
    )
    missing = env.post("/skills/validate", {"skill": missing_entrypoint}).json()
    assert missing["valid"] is False
    assert any("Entrypoint" in issue["message"] for issue in missing["errors"])

    bad_path = env.post(
        "/skills",
        _inline_skill(files=[{"path": "../escape.py", "content": "def run(args):\n    return {}\n"}]),
    )
    assert bad_path.status_code == 422, bad_path.text
    assert "may not contain" in bad_path.json()["error"]["message"]


def test_skill_test_endpoint_runs_inline_and_blocks_filesystem(env: Env):
    draft = _inline_skill()
    response = env.post("/skills/test", {"skill": draft, "arguments": {"text": "hello skill world"}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["mode"] == "inline"
    assert body["result"] == {
        "summary": "HELLO SKILL WORLD",
        "words": 3,
        "characters": 17,
    }

    blocked = _inline_skill(
        files=[{"path": "scripts/run.py", "content": "import os\n\ndef run(args):\n    return {}\n"}]
    )
    blocked_body = env.post("/skills/test", {"skill": blocked, "arguments": {"text": "x"}}).json()
    assert blocked_body["ok"] is False
    assert blocked_body["code"] == "invalid_source"
    assert "os" in blocked_body["error"]

    handlers = env.get("/skills/handlers").json()["items"]
    ids = {item["id"] for item in handlers}
    assert {"text.keyword_frequency", "text.markdown_outline", "data.csv_profile"} <= ids

    handler_skill = {
        "slug": "keyword-brief",
        "name": "Keyword brief",
        "description": "Count the most frequent terms in a passage.",
        "execution": {"mode": "handler", "handler": "text.keyword_frequency"},
    }
    handler_body = env.post(
        "/skills/test", {"skill": handler_skill, "arguments": {"text": "alpha beta beta"}}
    ).json()
    assert handler_body["ok"] is True
    assert handler_body["mode"] == "handler"
    assert handler_body["result"]["top_terms"][0] == {"term": "beta", "count": 2}


def test_agent_inline_skill_call_uses_runtime_and_records_step(env: Env):
    created = env.post("/skills", _inline_skill(slug="echo-skill", name="Echo skill"))
    assert created.status_code == 201, created.text
    env.agent("skill-user", skills=["echo-skill"])

    run = env.start("agent", "skill-user", task="hello from the task")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap

    kinds = [step["step_type"] for step in snap["steps"]]
    assert kinds == ["agent", "model", "tool", "model"], kinds
    agent_step = next(step for step in snap["steps"] if step["step_type"] == "agent")
    skill_step = next(step for step in snap["steps"] if step["step_type"] == "tool")
    assert skill_step["status"] == "COMPLETED"
    assert skill_step["name"] == "Skill · Echo skill"
    assert skill_step["parent_step_id"] == agent_step["id"]
    assert skill_step["input"] == {
        "skill": "echo-skill",
        "arguments": {"text": "hello from the task"},
    }
    assert skill_step["output"]["result"] == {
        "summary": "HELLO FROM THE TASK",
        "words": 4,
        "characters": 19,
    }
    assert agent_step["output"]["tool_calls"] == 1
    assert "step.started" in [event["event_type"] for event in env.events(run["id"])["items"]]


def test_deep_agents_skill_tool_bridge_records_tool_step(env: Env):
    created = env.post("/skills", _inline_skill(slug="deep-echo", name="Deep echo"))
    assert created.status_code == 201, created.text
    env.agent("deep-skill-user", harness="deep_agents", skills=["deep-echo"])

    run = env.start("agent", "deep-skill-user", task="skill via deep harness")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    kinds = [step["step_type"] for step in snap["steps"]]
    assert kinds == ["agent", "model", "tool", "model"], kinds

    skill_step = next(step for step in snap["steps"] if step["step_type"] == "tool")
    assert skill_step["status"] == "COMPLETED"
    assert skill_step["name"] == "Skill · Deep echo"
    assert skill_step["output"]["result"]["summary"] == "SKILL VIA DEEP HARNESS"
    agent_step = next(step for step in snap["steps"] if step["step_type"] == "agent")
    assert skill_step["parent_step_id"] == agent_step["id"]
    assert agent_step["output"]["harness"] == "deep_agents"


def test_builtin_skill_examples_cover_modes_and_validate(env: Env):
    env.platform.services.definitions.seed()
    items = env.get("/skills?limit=500").json()["items"]
    examples = [item for item in items if item["slug"].startswith("example-")]
    assert len(examples) == 5
    assert {item["category"] for item in examples} == {"examples"}
    assert {item["execution"]["mode"] for item in examples} == {
        "instructions",
        "inline",
        "handler",
    }
    handler_ids = {
        item["execution"].get("handler")
        for item in examples
        if item["execution"]["mode"] == "handler"
    }
    assert handler_ids == {
        "text.keyword_frequency",
        "text.markdown_outline",
        "data.csv_profile",
    }
    for item in examples:
        assert "Includes:" in item["description"]
        validation = env.post(f"/skills/{item['id']}/validate").json()
        assert validation["valid"] is True, validation

    inline = next(item for item in examples if item["slug"] == "example-inline-text-stats")
    assert {file["path"] for file in inline["files"]} == {
        "scripts/run.py",
        "references/guide.md",
        "assets/sample-input.json",
    }
    run = env.post(
        f"/skills/{inline['id']}/test",
        {"arguments": {"text": "Honeybees turn nectar into honey."}},
    ).json()
    assert run["ok"] is True
    assert run["result"]["words"] == 5


def test_binary_skill_assets_round_trip_and_validate(env: Env):
    raw = bytes(range(256)) + b"nexus-skill-asset"
    payload = _inline_skill(
        slug="rich-binary",
        files=[
            {"path": "scripts/run.py", "content": INLINE_SOURCE},
            {"path": "references/guide.md", "content": "# Binary guide\n\nRead the asset."},
            {
                "path": "assets/sample.xlsx",
                "content": base64.b64encode(raw).decode("ascii"),
                "encoding": "base64",
            },
        ],
    )
    created = env.post("/skills", payload)
    assert created.status_code == 201, created.text
    assert env.post(f"/skills/{created.json()['id']}/validate").json()["valid"] is True

    folder = env.root / "skills" / "testing" / "rich-binary"
    assert (folder / "assets" / "sample.xlsx").read_bytes() == raw
    loaded = env.get("/skills/rich-binary").json()
    by_path = {item["path"]: item for item in loaded["files"]}
    assert by_path["assets/sample.xlsx"]["encoding"] == "base64"
    assert base64.b64decode(by_path["assets/sample.xlsx"]["content"]) == raw
    assert by_path["references/guide.md"]["encoding"] == "utf-8"

    bad_png = _inline_skill(
        slug="rich-binary-bad",
        files=[
            {"path": "scripts/run.py", "content": INLINE_SOURCE},
            {"path": "assets/broken.png", "content": "not-base64!!", "encoding": "base64"},
        ],
    )
    bad = env.post("/skills/validate", {"skill": bad_png}).json()
    assert bad["valid"] is False
    assert any("not valid base64" in issue["message"] for issue in bad["errors"])

    script_binary = _inline_skill(
        files=[
            {
                "path": "scripts/run.py",
                "content": base64.b64encode(b"def run(args):\n    return {}\n").decode("ascii"),
                "encoding": "base64",
            }
        ],
    )
    script_issue = env.post("/skills/validate", {"skill": script_binary}).json()
    assert script_issue["valid"] is False
    assert any("Python scripts must be UTF-8 text" in issue["message"] for issue in script_issue["errors"])
