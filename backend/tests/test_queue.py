"""Phase 2E: durable queue, lease recovery and live PostgreSQL backend checks."""
from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
import yaml
from app.main import create_app
from app.platform import Platform
from app.runtime.job_queue import SQLiteJobQueue
from app.services import bootstrap_services
from conftest import edge, node
from fastapi.testclient import TestClient


def _make_queue_platform(root: Path, *, backend: str = "sqlite", embedded: bool = False,
                         dsn: str | None = None) -> Platform:
    overrides: dict = {
        "runtime": {
            "demo_pacing_ms": 0,
            "queue": {
                "enabled": True,
                "backend": backend,
                "embedded_worker": embedded,
                "poll_interval_ms": 20,
                "lease_seconds": 1,
                "heartbeat_seconds": 0.2,
                "retry_delay_seconds": 0.05,
                "worker_concurrency": 2,
                "drain_timeout_seconds": 5,
            },
        },
        "safety": {"workspace_allowlist": [str(root)]},
    }
    if dsn:
        overrides["postgres"] = {"enabled": True, "dsn": dsn}
    platform = Platform(workspace_dir=root, overrides=overrides)
    bootstrap_services(platform, seed=False, start_scheduler=False)
    return platform


def _create_workflow(client: TestClient, slug: str, template: str = "queued {{ task }}") -> dict:
    payload = {
        "slug": slug,
        "name": slug,
        "nodes": [
            node("start", "start"),
            node("t", "transform", "Greet", config={"template": template}),
            node("end", "end"),
        ],
        "edges": [edge("start", "t"), edge("t", "end")],
    }
    response = client.post("/api/v1/workflows", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _drain_worker(platform: Platform, run_id: str | None = None, timeout: float = 15.0) -> None:
    """Run one worker loop in a temporary event loop and wait for its work."""

    async def main() -> None:
        worker = platform.queue_worker
        assert worker is not None
        await worker.start()
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if run_id is None:
                    jobs = await platform.queue.list_jobs()
                    if any(job.status == "completed" for job in jobs):
                        break
                else:
                    job = await platform.queue.get_by_run(run_id)
                    if job is not None and job.status in ("completed", "failed", "cancelled"):
                        break
                await asyncio.sleep(0.05)
            await worker.wait_idle(timeout=5)
        finally:
            await worker.stop(graceful=True)

    asyncio.run(main())


def test_sqlite_queue_runs_only_when_worker_starts(tmp_path: Path):
    root = tmp_path.resolve()
    platform = _make_queue_platform(root, embedded=False)
    app = create_app(platform=platform, seeded=False, start_scheduler=False)
    with TestClient(app) as client:
        _create_workflow(client, "queue-wf")
        response = client.post(
            "/api/v1/runs",
            json={"orchestration_type": "workflow", "target_slug": "queue-wf", "task": "hello"},
        )
        assert response.status_code == 201, response.text
        run_id = response.json()["id"]
        assert response.json()["status"] == "QUEUED"

        # No embedded worker: the job must remain pending.
        time.sleep(0.15)
        assert client.get(f"/api/v1/runs/{run_id}").json()["status"] == "QUEUED"
        pending = asyncio.run(platform.queue.get_by_run(run_id))
        assert pending is not None and pending.status == "queued" and pending.attempts == 0

        _drain_worker(platform, run_id)

        snapshot = client.get(f"/api/v1/runs/{run_id}").json()
        assert snapshot["status"] == "COMPLETED", snapshot
        assert snapshot["result"]["text"] == "queued hello"
        job = asyncio.run(platform.queue.get_by_run(run_id))
        assert job is not None and job.status == "completed" and job.attempts == 1

        # Enqueueing the same run again is an idempotent no-op.
        again, created = asyncio.run(
            platform.queue.enqueue("run", run_id, idempotency_key=run_id)
        )
        assert again.id == job.id and created is False


async def test_sqlite_lease_expiry_retries_then_dead_letters(tmp_path: Path):
    queue = SQLiteJobQueue(tmp_path / "jobs.sqlite3")
    job, created = await queue.enqueue(
        "run", "run_lease", idempotency_key="run_lease", max_attempts=2,
    )
    assert created is True
    duplicate, created_again = await queue.enqueue(
        "run", "run_lease", idempotency_key="run_lease", max_attempts=2,
    )
    assert duplicate.id == job.id and created_again is False

    first = await queue.claim("worker-a", limit=1, lease_seconds=0.05)
    assert [item.id for item in first] == [job.id]
    assert first[0].attempts == 1 and first[0].lease_owner == "worker-a"
    assert await queue.claim("worker-b", limit=1) == []
    assert await queue.heartbeat(job.id, "worker-b") is False

    await asyncio.sleep(0.08)
    second = await queue.claim("worker-b", limit=1, lease_seconds=0.05)
    assert [item.id for item in second] == [job.id]
    assert second[0].attempts == 2 and second[0].lease_owner == "worker-b"

    await asyncio.sleep(0.08)
    assert await queue.claim("worker-c", limit=1) == []
    dead = await queue.get(job.id)
    assert dead is not None and dead.status == "failed"
    assert dead.error and "Lease expired" in dead.error
    assert (await queue.stats())["counts"]["failed"] == 1


async def test_sqlite_global_concurrency_limit_spans_workers(tmp_path: Path):
    queue = SQLiteJobQueue(tmp_path / "jobs.sqlite3")
    await queue.enqueue("run", "run_a", idempotency_key="run_a")
    await queue.enqueue("run", "run_b", idempotency_key="run_b")
    first = await queue.claim("worker-a", limit=2, lease_seconds=30, concurrency_limit=1)
    assert len(first) == 1
    assert await queue.claim("worker-b", limit=2, lease_seconds=30, concurrency_limit=1) == []
    assert await queue.complete(first[0].id, "worker-a") is True
    second = await queue.claim("worker-b", limit=2, lease_seconds=30, concurrency_limit=1)
    assert len(second) == 1 and second[0].id != first[0].id


async def test_redis_queue_atomic_claim_and_lease_recovery():
    fake = pytest.importorskip("fakeredis.aioredis")
    sqlite = None  # make it obvious this test does not touch the local driver
    assert sqlite is None
    from app.runtime.redis_queue import RedisJobQueue

    client = fake.FakeRedis(decode_responses=True)
    queue = RedisJobQueue("", client=client)
    try:
        job, created = await queue.enqueue(
            "run", "run_redis", idempotency_key="run_redis", max_attempts=2,
        )
        assert created is True
        duplicate, created_again = await queue.enqueue(
            "run", "run_redis", idempotency_key="run_redis", max_attempts=2,
        )
        assert duplicate.id == job.id and created_again is False

        first = await queue.claim("worker-a", limit=1, lease_seconds=0.05)
        assert [item.id for item in first] == [job.id] and first[0].attempts == 1
        # A second worker cannot claim while the lease is live, including under
        # a global concurrency limit of one.
        assert await queue.claim("worker-b", limit=1, concurrency_limit=1) == []

        await asyncio.sleep(0.08)
        second = await queue.claim("worker-b", limit=1, lease_seconds=0.05)
        assert [item.id for item in second] == [job.id] and second[0].attempts == 2

        await asyncio.sleep(0.08)
        assert await queue.claim("worker-c", limit=1) == []
        dead = await queue.get(job.id)
        assert dead is not None and dead.status == "failed"
        assert dead.error and "Lease expired" in dead.error

        other, _ = await queue.enqueue("run", "run_redis_2", idempotency_key="run_redis_2")
        claimed = await queue.claim("worker-c", limit=1, lease_seconds=30)
        assert [item.id for item in claimed] == [other.id]
        assert await queue.heartbeat(other.id, "worker-c", 30) is True
        assert await queue.complete(other.id, "worker-c") is True
        done = await queue.get(other.id)
        assert done is not None and done.status == "completed"
    finally:
        await queue.close()


@pytest.mark.postgres
def test_postgres_definitions_runs_and_queue_live(tmp_path: Path):
    dsn = os.environ.get("NEXUS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("NEXUS_TEST_DATABASE_URL is not configured")
    pytest.importorskip("psycopg")

    root = tmp_path.resolve()
    platform = _make_queue_platform(root, backend="postgres", embedded=False, dsn=dsn)
    suffix = uuid.uuid4().hex[:8]
    slug = f"pg-queue-{suffix}"
    app = create_app(platform=platform, seeded=False, start_scheduler=False)
    with TestClient(app) as client:
        created_definition = _create_workflow(client, slug, template=f"pg {suffix} {{{{ task }}}}")
        assert platform.defs.get("workflows", created_definition["id"]) is not None

        response = client.post(
            "/api/v1/runs",
            json={"orchestration_type": "workflow", "target_slug": slug, "task": "hello"},
        )
        assert response.status_code == 201, response.text
        run_id = response.json()["id"]
        assert response.json()["status"] == "QUEUED"

        _drain_worker(platform, run_id)
        snapshot = client.get(f"/api/v1/runs/{run_id}").json()
        assert snapshot["status"] == "COMPLETED", snapshot
        assert snapshot["result"]["text"] == f"pg {suffix} hello"
        assert snapshot["result"]["artifact_id"]
        assert len(snapshot["artifacts"]) == 1
        events = client.get(f"/api/v1/runs/{run_id}/events").json()
        assert events["last_sequence"] == len(events["items"])
        assert events["items"][-1]["event_type"] == "run.completed"
        job = asyncio.run(platform.queue.get_by_run(run_id))
        assert job is not None and job.status == "completed" and job.attempts == 1


@pytest.mark.postgres
def test_worker_cli_process_picks_up_queued_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A real child worker process claims and completes a run created by the API process."""

    dsn = os.environ.get("NEXUS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("NEXUS_TEST_DATABASE_URL is not configured")
    pytest.importorskip("psycopg")

    root = (tmp_path / "workspace").resolve()
    config_dir = tmp_path / "configs"
    shutil.copytree(Path(__file__).resolve().parents[2] / "configs", config_dir)
    runtime_path = config_dir / "runtime.yaml"
    runtime_cfg = yaml.safe_load(runtime_path.read_text(encoding="utf-8"))
    runtime_cfg["runtime"]["demo_pacing_ms"] = 0
    runtime_cfg["runtime"]["queue"].update({
        "enabled": True,
        "backend": "sqlite",
        "poll_interval_ms": 20,
        "lease_seconds": 2,
        "heartbeat_seconds": 0.3,
        "retry_delay_seconds": 0.05,
        "embedded_worker": False,
        "drain_timeout_seconds": 5,
    })
    runtime_path.write_text(yaml.safe_dump(runtime_cfg, sort_keys=False), encoding="utf-8")
    storage_path = config_dir / "storage.yaml"
    storage_cfg = yaml.safe_load(storage_path.read_text(encoding="utf-8"))
    storage_cfg["storage"]["definitions"]["backend"] = "postgres"
    storage_cfg["storage"]["runtime_events"]["backend"] = "postgres"
    storage_cfg["postgres"]["enabled"] = True
    storage_path.write_text(yaml.safe_dump(storage_cfg, sort_keys=False), encoding="utf-8")

    job_env = os.environ.copy()
    job_env["AVT_CONFIG_DIR"] = str(config_dir)
    job_env["AVT_WORKSPACE_DIR"] = str(root)
    job_env["AVT_DEMO_PACING_MS"] = "0"
    job_env["AVT_SCHEDULER_ENABLED"] = "0"
    job_env["DATABASE_URL"] = dsn
    monkeypatch.setenv("DATABASE_URL", dsn)
    platform = Platform(workspace_dir=root, config_dir=config_dir, env=job_env)
    bootstrap_services(platform, seed=False, start_scheduler=False)
    app = create_app(platform=platform, seeded=False, start_scheduler=False)

    suffix = uuid.uuid4().hex[:8]
    slug = f"pg-cli-{suffix}"
    worker: subprocess.Popen[str] | None = None
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/workflows",
            json={
                "slug": slug,
                "name": slug,
                "nodes": [
                    node("start", "start"),
                    node("gate", "human_approval", "Gate", config={"prompt": "Proceed?"}),
                    node(
                        "after",
                        "transform",
                        "After",
                        config={"template": f"crossproc {suffix} {{{{ task }}}}"},
                    ),
                    node("end", "end"),
                ],
                "edges": [edge("start", "gate"), edge("gate", "after"), edge("after", "end")],
            },
        )
        assert created.status_code == 201, created.text
        response = client.post(
            "/api/v1/runs",
            json={"orchestration_type": "workflow", "target_slug": slug, "task": "hello"},
        )
        assert response.status_code == 201, response.text
        run_id = response.json()["id"]
        try:
            worker = subprocess.Popen(
                [sys.executable, "-m", "app.cli", "worker", "--workspace", str(root)],
                cwd=Path(__file__).resolve().parents[1],
                env=job_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            deadline = time.monotonic() + 25.0
            snapshot: dict = {}
            while time.monotonic() < deadline:
                snapshot = client.get(f"/api/v1/runs/{run_id}").json()
                if snapshot.get("status") == "WAITING_APPROVAL":
                    break
                if snapshot.get("is_terminal"):
                    pytest.fail(f"run ended before approval: {snapshot}")
                time.sleep(0.1)
            assert snapshot.get("status") == "WAITING_APPROVAL", snapshot
            approval = client.post(
                f"/api/v1/runs/{run_id}/approvals/{snapshot['waiting_for']['approval_id']}",
                json={"decision": "approve", "note": "cross-process approve"},
            )
            assert approval.status_code == 200, approval.text
            while time.monotonic() < deadline:
                snapshot = client.get(f"/api/v1/runs/{run_id}").json()
                if snapshot.get("is_terminal"):
                    break
                time.sleep(0.1)
            assert snapshot.get("status") == "COMPLETED", (
                f"cross-process worker did not complete run: {snapshot}; "
                f"worker state: {worker.poll()}"
            )
            assert snapshot["result"]["text"] == f"crossproc {suffix} hello"
            assert snapshot["result"]["artifact_id"]
        finally:
            if worker is not None:
                try:
                    worker.send_signal(signal.SIGTERM)
                    output, _ = worker.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    output, _ = worker.communicate(timeout=5)
                if worker.returncode not in (0, -signal.SIGTERM):
                    print(output)
    job = asyncio.run(platform.queue.get_by_run(run_id))
    assert job is not None and job.status == "completed" and job.attempts == 1


def test_queued_workflow_recovers_checkpoint_from_another_platform(tmp_path: Path):
    """Simulate losing a worker: a new Platform resumes from the durable checkpoint."""

    root = tmp_path.resolve()
    slug = f"gate-{uuid.uuid4().hex[:8]}"

    def build():
        platform = _make_queue_platform(root, embedded=False)
        app = create_app(platform=platform, seeded=False, start_scheduler=False)
        return platform, app

    first, first_app = build()
    with TestClient(first_app) as client:
        payload = {
            "slug": slug,
            "name": slug,
            "nodes": [
                node("start", "start"),
                node("gate", "human_approval", "Gate", config={"prompt": "Proceed?"}),
                node("after", "transform", "After", config={"template": "approved-and-done"}),
                node("end", "end"),
            ],
            "edges": [edge("start", "gate"), edge("gate", "after"), edge("after", "end")],
        }
        created = client.post("/api/v1/workflows", json=payload)
        assert created.status_code == 201, created.text
        created_run = client.post(
            "/api/v1/runs",
            json={"orchestration_type": "workflow", "target_slug": slug, "task": "hello"},
        )
        assert created_run.status_code == 201, created_run.text
        run_id = created_run.json()["id"]

        async def run_until_approval() -> None:
            worker = first.queue_worker
            assert worker is not None
            await worker.start()
            try:
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    events = client.get(f"/api/v1/runs/{run_id}/events").json()["items"]
                    if any(event["event_type"] == "approval.requested" for event in events):
                        break
                    await asyncio.sleep(0.05)
                else:
                    pytest.fail("workflow never reached its approval checkpoint")
            finally:
                # Abrupt stop: the run remains WAITING_APPROVAL with its checkpoint.
                await worker.stop(graceful=False)

        asyncio.run(run_until_approval())
        waiting = client.get(f"/api/v1/runs/{run_id}").json()
        assert waiting["status"] == "WAITING_APPROVAL"
        first_job = asyncio.run(first.queue.get_by_run(run_id))
        assert first_job is not None and first_job.status == "queued"

    second, second_app = build()
    with TestClient(second_app) as client:
        assert client.get(f"/api/v1/runs/{run_id}").json()["status"] == "WAITING_APPROVAL"

        async def recover_and_finish() -> None:
            worker = second.queue_worker
            assert worker is not None
            await worker.start()
            try:
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    events = client.get(f"/api/v1/runs/{run_id}/events").json()["items"]
                    types = [event["event_type"] for event in events]
                    if "run.recovered" in types and types[-1] == "approval.requested":
                        break
                    await asyncio.sleep(0.05)
                else:
                    pytest.fail("new worker did not recover the interrupted workflow")
                snapshot = client.get(f"/api/v1/runs/{run_id}").json()
                approval_id = snapshot["waiting_for"]["approval_id"]
                approved = client.post(
                    f"/api/v1/runs/{run_id}/approvals/{approval_id}",
                    json={"decision": "approve", "note": "recovered"},
                )
                assert approved.status_code == 200, approved.text
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    snapshot = client.get(f"/api/v1/runs/{run_id}").json()
                    if snapshot.get("is_terminal"):
                        break
                    await asyncio.sleep(0.05)
                assert snapshot["status"] == "COMPLETED", snapshot
                assert snapshot["result"]["text"] == "approved-and-done"
            finally:
                await worker.stop(graceful=False)

        asyncio.run(recover_and_finish())
        events = client.get(f"/api/v1/runs/{run_id}/events").json()["items"]
        types = [event["event_type"] for event in events]
        assert "run.recovered" in types
        assert types[-1] == "run.completed"
        job = asyncio.run(second.queue.get_by_run(run_id))
        assert job is not None and job.status == "completed" and job.attempts == 2


def test_queue_idempotency_key_reuses_existing_run(tmp_path: Path):
    platform = _make_queue_platform(tmp_path.resolve(), embedded=False)
    app = create_app(platform=platform, seeded=False, start_scheduler=False)
    key = f"request-{uuid.uuid4().hex}"
    with TestClient(app) as client:
        _create_workflow(client, "queue-idempotent")
        payload = {
            "orchestration_type": "workflow",
            "target_slug": "queue-idempotent",
            "task": "hello",
            "idempotency_key": key,
        }
        first = client.post("/api/v1/runs", json=payload)
        second = client.post("/api/v1/runs", json=payload)
        assert first.status_code == second.status_code == 201, (first.text, second.text)
        assert first.json()["id"] == second.json()["id"]
        job = asyncio.run(platform.queue.get_by_run(first.json()["id"]))
        assert job is not None
        assert job.idempotency_key == key
        assert job.status == "queued"
