"""Schedule CRUD, trigger validation and run-now."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from conftest import edge, node

TRIGGER_BAD_INTERVAL = {}
TRIGGER_INTERVAL = {"minutes": 15, "seconds": 30}


def _wf(env, slug: str = "sched-wf") -> None:
    env.workflow(
        slug,
        [
            node("start", "start"),
            node("t", "transform", "Echo", config={"template": "scheduled-{{ task }}"}),
            node("end", "end"),
        ],
        [edge("start", "t"), edge("t", "end")],
    )


def _create(env, **overrides):
    payload = {
        "name": "Hourly digest",
        "description": "Backend verification schedule",
        "target_type": "workflow",
        "target_id": "sched-wf",
        "trigger_type": "interval",
        "trigger_config": {"minutes": 15},
        "timezone": "UTC",
        "input_template": {"task": "digest this", "extra": "keep-me"},
    }
    payload.update(overrides)
    return env.post("/schedules", payload)


def test_schedule_create_defaults_and_get(env):
    _wf(env)
    r = _create(env)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"].startswith("sch")
    assert body["slug"] == "hourly-digest"
    assert body["name"] == "Hourly digest"
    assert body["target_type"] == "workflow"
    assert body["target_id"] == "sched-wf"
    assert body["trigger_type"] == "interval"
    assert body["trigger_config"] == {"minutes": 15}
    assert body["timezone"] == "UTC"
    assert body["enabled"] is True
    assert body["next_run_at"], "an enabled interval schedule must expose its next fire time"
    assert body["last_run_at"] is None and body["last_run_id"] is None and body["last_status"] is None
    assert body["misfire_policy"] == "skip"
    assert body["concurrency_policy"] == "skip"
    assert body["failure_policy"] == "notify"

    nxt = datetime.fromisoformat(body["next_run_at"].replace("Z", "+00:00"))
    assert nxt > datetime.now(timezone.utc) - timedelta(seconds=5)

    got = env.get(f"/schedules/{body['id']}")
    assert got.status_code == 200, got.text
    assert got.json()["id"] == body["id"]
    # next_run_at is recomputed on every read (so it can drift by microseconds).
    got_next = datetime.fromisoformat(got.json()["next_run_at"].replace("Z", "+00:00"))
    assert abs((got_next - nxt).total_seconds()) < 5

    # Duplicate names get a unique slug.
    second = _create(env)
    assert second.status_code == 201, second.text
    assert second.json()["slug"] == "hourly-digest-2"
    assert second.json()["id"] != body["id"]

    listing = env.get("/schedules").json()
    assert listing["total"] == 2
    assert {s["id"] for s in listing["items"]} == {body["id"], second.json()["id"]}

    # Filtering
    assert env.get("/schedules", params={"enabled": "true"}).json()["total"] == 2
    assert env.get("/schedules", params={"enabled": "false"}).json()["total"] == 0
    assert env.get("/schedules", params={"target_type": "workflow"}).json()["total"] == 2
    assert env.get("/schedules", params={"target_type": "hive"}).json()["total"] == 0
    assert env.get("/schedules", params={"search": "hourly"}).json()["total"] == 2
    assert env.get("/schedules", params={"search": "no-such-thing"}).json()["total"] == 0

    # Deleting removes it from get/list and is idempotent only for the first call.
    deleted = env.delete(f"/schedules/{body['id']}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True, "id": body["id"]}
    assert env.get(f"/schedules/{body['id']}").status_code == 404
    assert env.delete(f"/schedules/{body['id']}").status_code == 404
    assert env.get("/schedules").json()["total"] == 1


def test_schedule_update_reenables_and_recomputes_next_run(env):
    _wf(env)
    sid = _create(env).json()["id"]

    # PATCH merges; disabling clears next_run_at.
    r = env.patch(f"/schedules/{sid}", {"name": "Renamed digest", "enabled": False, "trigger_config": {"hours": 2}})
    assert r.status_code == 200, r.text
    updated = r.json()
    assert updated["name"] == "Renamed digest"
    assert updated["enabled"] is False
    assert updated["trigger_config"] == {"hours": 2}
    assert updated["next_run_at"] is None
    assert updated["slug"] == "hourly-digest", "slug is stable unless explicitly changed"
    # Trigger config replacement must not leave stale keys behind.
    assert "minutes" not in updated["trigger_config"]

    disabled_list = env.get("/schedules", params={"enabled": "false"}).json()
    assert [s["id"] for s in disabled_list["items"]] == [sid]
    assert disabled_list["items"][0]["next_run_at"] is None

    # PUT (full replace of provided fields) re-enables and recomputes next_run_at.
    r = env.put(f"/schedules/{sid}", {"enabled": True})
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is True
    assert r.json()["next_run_at"] is not None
    assert r.json()["name"] == "Renamed digest"

    # Server-managed fields cannot be forged via update.
    forged = env.patch(f"/schedules/{sid}", {
        "id": "sch-forged", "created_at": "2000-01-01T00:00:00Z",
        "last_status": "COMPLETED", "last_run_id": "run-forged", "slug": "",
    })
    assert forged.status_code == 200, forged.text
    f = forged.json()
    assert f["id"] == sid
    assert f["slug"] == "hourly-digest"
    assert f["created_at"] != "2000-01-01T00:00:00Z"
    assert f["last_status"] is None
    assert f["last_run_id"] is None
    assert env.get("/schedules/does-not-exist").status_code == 404
    assert env.patch("/schedules/does-not-exist", {"enabled": False}).status_code == 404


def test_schedule_trigger_and_target_validation(env):
    _wf(env)

    bad_target = _create(env, target_id="no-such-workflow")
    assert bad_target.status_code == 404, bad_target.text
    assert bad_target.json()["error"]["code"] == "not_found"
    assert "workflow" in bad_target.json()["error"]["message"].lower()

    empty_interval = _create(env, trigger_config={})
    assert empty_interval.status_code == 422, empty_interval.text
    assert empty_interval.json()["error"]["code"] == "validation_error"
    assert "interval trigger needs at least one" in empty_interval.json()["error"]["message"]

    negative = _create(env, trigger_config={"seconds": -5})
    assert negative.status_code == 422, negative.text

    bad_cron = _create(env, trigger_type="cron", trigger_config={"cron": "not a cron"})
    assert bad_cron.status_code == 422, bad_cron.text
    assert bad_cron.json()["error"]["code"] == "validation_error"
    assert "cron" in bad_cron.json()["error"]["message"].lower()

    missing_cron = _create(env, trigger_type="cron", trigger_config={})
    assert missing_cron.status_code == 422, missing_cron.text

    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    past_date = _create(env, trigger_type="date", trigger_config={"run_date": past})
    assert past_date.status_code == 422, past_date.text
    assert past_date.json()["error"]["code"] == "validation_error"
    assert "future" in past_date.json()["error"]["message"].lower()

    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    future_date = _create(env, trigger_type="date", trigger_config={"run_date": future})
    assert future_date.status_code == 201, future_date.text
    assert future_date.json()["next_run_at"] is not None

    bad_tz = _create(env, timezone="Mars/Olympus")
    assert bad_tz.status_code == 422, bad_tz.text

    # Invalid update payloads must not be persisted.
    sid = future_date.json()["id"]
    bad_update = env.patch(f"/schedules/{sid}", {"trigger_config": {}})
    assert bad_update.status_code == 422, bad_update.text
    assert env.get(f"/schedules/{sid}").json()["trigger_config"]["run_date"] == future

    bad_type = env.post("/schedules", {
        "name": "X", "target_type": "workflow", "target_id": "sched-wf",
        "trigger_type": "bogus", "trigger_config": {},
    })
    assert bad_type.status_code == 422, bad_type.text


def _wait_schedule_status(env, sid: str, wanted: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    last: dict | None = None
    while time.time() < deadline:
        r = env.get(f"/schedules/{sid}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last.get("last_status") == wanted:
            return last
        time.sleep(0.03)
    raise AssertionError(f"schedule {sid} last_status never became {wanted}; last={last}")


def test_schedule_run_now_starts_a_run_with_the_right_task_and_input(env):
    _wf(env)
    created = _create(env)
    assert created.status_code == 201, created.text
    sid = created.json()["id"]

    r = env.post(f"/schedules/{sid}/run-now")
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["id"].startswith("run")
    assert run["orchestration_type"] == "workflow"
    assert run["target_slug"] == "sched-wf"
    assert run["source"] == "schedule_manual"
    assert run["task"] == "digest this"
    assert run["title"].startswith("Hourly digest: digest this")
    assert run["input"]["schedule_id"] == sid
    assert run["input"]["scheduled_for"]
    assert run["input"]["extra"] == "keep-me"
    # RunManager copies the task into run.input (used by {{ task }}/{{ input.task }}).
    assert run["input"]["task"] == "digest this"
    assert run["definition_snapshot"]

    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    assert snap["result"]["text"] == "scheduled-digest this"

    # The watcher updates the schedule's last_* bookkeeping once the run ends.
    schedule = _wait_schedule_status(env, sid, "COMPLETED")
    assert schedule["last_run_id"] == run["id"]
    assert schedule["last_run_at"] is not None
    assert schedule["last_status"] == "COMPLETED"
    # An enabled interval schedule keeps advertising a future fire time after run-now.
    assert schedule["next_run_at"] is not None
    nxt = datetime.fromisoformat(schedule["next_run_at"].replace("Z", "+00:00"))
    assert nxt > datetime.now(timezone.utc) - timedelta(seconds=5)

    # Deleting the schedule does not delete already-created runs.
    assert env.delete(f"/schedules/{sid}").status_code == 200
    assert env.run(run["id"])["status"] == "COMPLETED"
    assert env.post(f"/schedules/{sid}/run-now").status_code == 404


def test_schedule_run_now_uses_prompt_fallback_and_default_task(env):
    _wf(env, "sched-wf-2")
    # input_template.prompt is accepted as the task; the template is passed as run input.
    r = _create(env, name="Prompt based", target_id="sched-wf-2",
                input_template={"prompt": "prompt task text", "topic": "verification"})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    run = env.post(f"/schedules/{sid}/run-now").json()
    assert run["task"] == "prompt task text"
    assert run["input"]["topic"] == "verification"
    assert "prompt" not in run["input"]
    assert run["input"]["task"] == "prompt task text"
    assert env.wait_terminal(run["id"])["status"] == "COMPLETED"
    _wait_schedule_status(env, sid, "COMPLETED")

    # Empty input_template falls back to a generated task.
    r = _create(env, name="Fallback task", target_id="sched-wf-2", input_template={})
    assert r.status_code == 201, r.text
    sid2 = r.json()["id"]
    run2 = env.post(f"/schedules/{sid2}/run-now").json()
    assert run2["task"] == "Scheduled run: Fallback task"
    assert run2["title"].startswith("Fallback task: Scheduled run: Fallback task")
    assert env.wait_terminal(run2["id"])["status"] == "COMPLETED"
