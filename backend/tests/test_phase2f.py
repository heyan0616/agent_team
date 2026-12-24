"""Phase 2F: bounded agent memory, quality gates, fallback and evaluation harness."""
from __future__ import annotations

import json

from app.core.errors import AppError
from app.services.evaluation_service import EvaluationService


def test_memory_retains_and_bounds_recall(env):
    agent = env.agent(
        "memory-agent",
        role="Research Analyst",
        memory_policy={"namespace": "team/memory", "retention": 2, "max_chars": 400, "recall_limit": 5},
    )
    first = env.wait_terminal(env.start("agent", agent["slug"], "remember the first finding")["id"])
    assert first["status"] == "COMPLETED"
    items = env.get("/memory/items", {"namespace": "team/memory"}).json()
    assert items["count"] == 1
    assert items["total"] == 1
    assert items["items"][0]["run_id"] == first["id"]
    assert len(items["items"][0]["text"]) <= 400

    second = env.wait_terminal(env.start("agent", agent["slug"], "build on the first finding")["id"])
    assert second["status"] == "COMPLETED"
    usage = second.get("budget_usage") or {}
    assert usage.get("memory_recalls", 0) >= 1
    assert 0 < usage.get("memory_chars", 0) <= 400
    items2 = env.get("/memory/items", {"namespace": "team/memory"}).json()
    assert items2["total"] == 2

    third = env.wait_terminal(env.start("agent", agent["slug"], "third finding")["id"])
    assert third["status"] == "COMPLETED"
    items3 = env.get("/memory/items", {"namespace": "team/memory"}).json()
    assert items3["total"] == 2, "retention must trim the oldest record"
    assert items3["retention"] == 2 and items3["max_chars"] == 400

    recall = env.post("/memory/recall", {"namespace": "team/memory", "limit": 10, "max_chars": 300}).json()
    assert recall["count"] >= 1
    assert recall["chars"] <= 300
    stats = env.get("/memory/stats").json()
    assert stats["namespaces"] == 1
    assert "team/memory" in stats["names"]


def test_quality_gate_fails_after_retries(env):
    agent = env.agent(
        "gate-failing",
        role="Research Analyst",
        quality_gate={"required_terms": ["unobtainable-requirement-xyz"], "max_attempts": 2},
    )
    snap = env.wait_terminal(env.start("agent", agent["slug"], "produce a brief")["id"])
    assert snap["status"] == "FAILED"
    assert "did not meet the quality gate" in (snap.get("error") or "")
    assert (snap.get("budget_usage") or {}).get("model_calls") == 2
    failed = [e for e in env.events(snap["id"])["items"] if e["event_type"] == "run.failed"]
    assert failed[-1]["payload"]["code"] == "quality_gate_failed"


def test_quality_gate_passes_and_marks_result(env):
    agent = env.agent(
        "gate-passing",
        role="Research Analyst",
        quality_gate={"required_terms": ["brief"], "min_words": 5, "max_attempts": 2},
    )
    snap = env.wait_terminal(env.start("agent", agent["slug"], "produce a brief")["id"])
    assert snap["status"] == "COMPLETED"
    assert (snap.get("budget_usage") or {}).get("model_calls") == 1
    gate = (snap.get("result") or {}).get("quality_gate") or {}
    assert gate.get("status") == "passed"
    assert gate.get("attempts") == 1
    assert snap.get("cost_usd", 0) > 0
    assert snap.get("latency_ms", -1) >= 0


def test_model_fallback_records_event_and_cost(env, monkeypatch):
    router = env.platform.model_router
    original = router.complete
    calls: list[str] = []

    async def fake_complete(*, profile, messages, tools=None, demo_context=None):
        calls.append(profile)
        if profile == "broken_profile":
            raise AppError("model_unavailable", "primary profile is unavailable", 503)
        return await original(profile=profile, messages=messages, tools=tools, demo_context=demo_context)

    monkeypatch.setattr(router, "complete", fake_complete)
    agent = env.agent(
        "fallback-agent",
        role="Research Analyst",
        model_profile="broken_profile",
        fallback_profiles=["fast_worker"],
    )
    snap = env.wait_terminal(env.start("agent", agent["slug"], "fallback check")["id"])
    assert snap["status"] == "COMPLETED", snap.get("error")
    assert calls == ["broken_profile", "fast_worker"]
    usage = snap.get("budget_usage") or {}
    assert usage.get("last_profile") == "fast_worker"
    assert usage["fallbacks"][0]["from"] == "broken_profile"
    assert snap.get("cost_usd", 0) > 0
    seen = [e["event_type"] for e in env.events(snap["id"])["items"]]
    assert "model.fallback" in seen


def test_evaluation_api_scores_exports_and_tracks_baseline(env):
    agent = env.agent(
        "eval-agent",
        role="Research Analyst",
        memory_policy={"namespace": "eval/memory", "retention": 10, "max_chars": 700},
    )
    corpus = env.get("/evaluations/corpus")
    assert corpus.status_code == 200
    assert corpus.json()["task_count"] == 5
    assert corpus.json()["tasks"][0]["rubric"]["min_words"] > 0

    bad = env.post("/evaluations/run", {"agent_id": agent["id"], "task_ids": ["does-not-exist"]})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "unknown_evaluation_task"

    payload = {"agent_id": agent["id"], "task_ids": ["market-entry-brief", "launch-narrative"]}
    first = env.post("/evaluations/run", payload)
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["status"] == "completed"
    assert result["task_count"] == 2
    assert result["score"] > 0
    assert result["passed_count"] >= 0
    assert all(item["run_id"] for item in result["results"])
    assert result["avg_latency_ms"] >= 0
    assert result["total_cost_usd"] > 0
    assert result["total_tokens"] > 0
    assert result["baseline_score"] is None
    assert all("checks" in item for item in result["results"])

    second = env.post("/evaluations/run", payload)
    assert second.status_code == 200
    again = second.json()
    assert again["baseline_score"] == result["score"]
    assert again["delta"] == round(again["score"] - result["score"], 4)
    assert again["total_memory_recalls"] >= 1

    listing = env.get("/evaluations").json()
    assert listing["total"] >= 2
    assert listing["items"][0]["id"] == again["id"]

    got = env.get(f"/evaluations/{again['id']}")
    assert got.status_code == 200 and got.json()["id"] == again["id"]
    export = env.get(f"/evaluations/{again['id']}/export")
    assert export.status_code == 200
    lines = [json.loads(line) for line in export.text.splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["evaluation_id"] == again["id"]
    assert "rubric" in lines[0]["task"]
    assert lines[0]["result"]["task_id"] == "market-entry-brief"
    assert env.get("/evaluations/missing-id").status_code == 404


def test_score_text_partial_and_missing(env):
    good = EvaluationService.score_text(
        {"required_terms": ["alpha"], "required_any": ["beta", "gamma"], "min_words": 3, "must_not_contain": ["bad"]},
        "alpha gamma enough words here",
    )
    assert good[1] is True
    assert good[0] == 1.0
    assert not good[3]

    bad = EvaluationService.score_text(
        {"required_terms": ["alpha", "delta"], "required_any": ["beta", "gamma"], "min_words": 30},
        "alpha only",
    )
    assert bad[1] is False
    assert 0 < bad[0] < 1
    assert any("delta" in missing for missing in bad[3])
    assert any("words" in missing for missing in bad[3])
