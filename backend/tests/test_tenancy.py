"""Multi-tenant / multi-App scope isolation (General + App overlay)."""
from __future__ import annotations

import asyncio
import time

from app.core.tenancy import Scope, current_scope, use_scope
from app.main import create_app
from app.platform import Platform
from app.runtime.queue_worker import QueueWorker
from app.services import bootstrap_services
from conftest import Env
from fastapi.testclient import TestClient

API = "/api/v1"


def _scope(ws: dict, app: dict) -> dict[str, str]:
    return {"X-Tenant-Id": ws["id"], "X-App-Id": app["id"]}


def _make_tenant(env, name: str, *, app_name: str = "Sales App"):
    r = env.post("/security/workspaces", {"name": name, "description": f"{name} tenant"})
    assert r.status_code == 201, r.text
    ws = r.json()
    apps = env.get("/security/apps", {"tenant_id": ws["id"]}).json()
    assert len(apps) == 1 and apps[0]["slug"] == "default"
    r = env.post("/security/apps", {"tenant_id": ws["id"], "name": app_name, "description": "A private product"})
    assert r.status_code == 201, r.text
    app = r.json()
    return ws, app


def test_tenant_app_management_and_scope_validation(env):
    ws, app = _make_tenant(env, "Acme")
    assert ws["slug"] == "acme" and app["tenant_id"] == ws["id"]
    assert app["app_id"] == app["id"] and app["enabled"] is True

    # Tenant rename works and is visible in listing.
    r = env.patch(f"/security/workspaces/{ws['id']}", {"name": "Acme Labs", "description": "Renamed"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Acme Labs"
    assert any(w["name"] == "Acme Labs" for w in env.get("/security/workspaces").json())

    h = _scope(ws, app)
    me = env.client.get(f"{API}/auth/me", headers=h)
    assert me.status_code == 200, me.text

    # Both headers are required, unknown ids are rejected, disabled apps are blocked.
    assert env.client.get(f"{API}/agents", headers={"X-Tenant-Id": ws["id"]}).status_code == 400
    assert env.client.get(f"{API}/agents", headers={"X-App-Id": app["id"]}).status_code == 400
    assert env.client.get(f"{API}/agents", headers={"X-Tenant-Id": "ws_other", "X-App-Id": app["id"]}).status_code == 403
    assert env.client.get(f"{API}/agents", headers={"X-Tenant-Id": ws["id"], "X-App-Id": "app_other"}).status_code == 404

    r = env.patch(f"/security/apps/{app['id']}", {"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    r = env.client.get(f"{API}/agents", headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "app_disabled"
    env.patch(f"/security/apps/{app['id']}", {"enabled": True})
    assert env.client.get(f"{API}/agents", headers=h).status_code == 200


def test_scope_definition_overlay_isolation_and_shared_read_only(env):
    ws, app = _make_tenant(env, "Orbit")
    h = _scope(ws, app)

    # General scope remains the shared catalog; the app sees it.
    shared = env.post("/agents", {"slug": "shared-agent", "name": "Shared Agent"}).json()
    assert shared["tenant_id"] == "general" and shared["app_id"] == "general"
    private = env.client.post(f"{API}/agents", headers=h, json={"slug": "private-agent", "name": "Private Agent"})
    assert private.status_code == 201, private.text
    private = private.json()
    assert private["tenant_id"] == ws["id"] and private["app_id"] == app["id"]

    app_slugs = {a["slug"] for a in env.client.get(f"{API}/agents", headers=h).json()["items"]}
    assert app_slugs == {"shared-agent", "private-agent"}
    general_slugs = {a["slug"] for a in env.get("/agents").json()["items"]}
    assert general_slugs == {"shared-agent"}

    # Shared ids read from inside an App are read-only. Private ids do not leak.
    r = env.client.put(f"{API}/agents/{shared['id']}", headers=h, json={"slug": "shared-agent", "name": "Hijacked"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "shared_definition_read_only"
    assert env.client.get(f"{API}/agents/{private['id']}").status_code == 404

    # A second App only sees the shared catalog.
    r = env.client.post(f"{API}/security/apps", json={"tenant_id": ws["id"], "name": "Second App"})
    assert r.status_code == 201, r.text
    app2 = r.json()
    h2 = _scope(ws, app2)
    slugs2 = {a["slug"] for a in env.client.get(f"{API}/agents", headers=h2).json()["items"]}
    assert slugs2 == {"shared-agent"}
    assert env.client.get(f"{API}/agents/{private['id']}", headers=h2).status_code == 404

    # The private write landed in the App folder, not the shared workspace root.
    root = env.platform.workspace
    private_dir = root / "tenants" / ws["id"] / "apps" / app["id"] / "agents"
    assert private_dir.is_dir()
    assert any(private_dir.rglob("*.yaml"))
    assert not list((root / "agents").glob("**/private-agent*")) if (root / "agents").exists() else True

    # Own definitions remain editable in their App scope.
    r = env.client.put(f"{API}/agents/{private['id']}", headers=h, json={"slug": "private-agent", "name": "Private Agent 2"})
    assert r.status_code == 200 and r.json()["name"] == "Private Agent 2"
    assert env.client.delete(f"{API}/agents/{private['id']}", headers=h).status_code == 200
    assert len(env.client.get(f"{API}/agents", headers=h).json()["items"]) == 1


def test_app_private_config_runs_and_conversations_do_not_cross(env):
    ws, app = _make_tenant(env, "Nova")
    h = _scope(ws, app)
    r = env.client.post(f"{API}/agents", headers=h, json={"slug": "nova-agent", "name": "Nova Agent"})
    assert r.status_code == 201, r.text
    assert r.json()["slug"] == "nova-agent"

    # Config preferences are scoped; the general value is untouched.
    # demo_pacing_ms is overridden to 0 by the test fixture (process override),
    # so use max_inline_payload_chars to verify the persisted preference layer.
    general_limit = env.get("/system/config").json()["config"]["runtime"]["max_inline_payload_chars"]
    env.put("/system/config", {"runtime": {"max_inline_payload_chars": 17000}})
    r = env.client.put(
        f"{API}/system/config", headers=h,
        json={"runtime": {"max_inline_payload_chars": 5000}},
    )
    assert r.status_code == 200, r.text
    assert env.client.get(f"{API}/system/config", headers=h).json()["config"]["runtime"]["max_inline_payload_chars"] == 5000
    assert env.get("/system/config").json()["config"]["runtime"]["max_inline_payload_chars"] == 17000
    assert general_limit != 0
    # Process overrides still win inside App scopes (test fixture pins pacing to 0).
    assert env.client.get(f"{API}/system/config", headers=h).json()["config"]["runtime"]["demo_pacing_ms"] == 0

    # Run idempotency and listing are partitioned by App.
    payload = {"orchestration_type": "agent", "target_slug": "nova-agent", "task": "tenant-scope check"}
    r = env.client.post(f"{API}/runs", headers=h, json={**payload, "idempotency_key": "same-key"})
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["tenant_id"] == ws["id"] and run["app_id"] == app["id"]
    same = env.client.post(f"{API}/runs", headers=h, json={**payload, "idempotency_key": "same-key"})
    assert same.status_code == 201 and same.json()["id"] == run["id"]
    assert [x["id"] for x in env.client.get(f"{API}/runs", headers=h).json()["items"]] == [run["id"]]
    assert env.get("/runs").json()["total"] == 0
    assert env.get(f"/runs/{run['id']}").status_code == 404
    assert env.client.get(f"{API}/runs/{run['id']}", headers=h).status_code == 200

    # Conversations, including messages, are private to the App.
    r = env.client.post(f"{API}/conversations", headers=h, json={"title": "Nova research", "conversation_type": "consultant"})
    assert r.status_code == 201, r.text
    conv = r.json()
    assert conv["tenant_id"] == ws["id"] and conv["app_id"] == app["id"]
    assert any(c["id"] == conv["id"] for c in env.client.get(f"{API}/conversations", headers=h).json()["items"])
    assert all(c["id"] != conv["id"] for c in env.get("/conversations").json()["items"])
    assert env.get(f"/conversations/{conv['id']}").status_code == 404
    conv_dir = env.platform.workspace / "tenants" / ws["id"] / "apps" / app["id"] / "conversations"
    assert conv_dir.is_dir() and any(conv_dir.rglob("*.json"))


def test_delete_tenant_is_guarded_and_cleans_memberships(env):
    # The bootstrap local tenant cannot be removed.
    r = env.delete("/security/workspaces/ws_default")
    assert r.status_code == 409 and r.json()["error"]["code"] == "workspace_protected"

    ws, app = _make_tenant(env, "Temporary Tenant")
    # Delete every App first; the API explains what blocks deletion.
    r = env.delete(f"/security/workspaces/{ws['id']}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "tenant_has_apps"
    assert len(r.json()["error"]["details"]["apps"]) == 2
    assert env.delete(f"/security/apps/{app['id']}").status_code == 200
    default_app = env.get("/security/apps", {"tenant_id": ws["id"]}).json()[0]
    assert env.delete(f"/security/apps/{default_app['id']}").status_code == 200

    r = env.delete(f"/security/workspaces/{ws['id']}")
    assert r.status_code == 200 and r.json()["id"] == ws["id"]
    assert all(w["id"] != ws["id"] for w in env.get("/security/workspaces").json())
    assert not any(m.workspace_id == ws["id"] for m in env.platform.security_service.state.memberships)


def test_app_private_mcp_webhooks_and_evaluations_do_not_cross(env):
    ws, app = _make_tenant(env, "Atlas")
    h = _scope(ws, app)
    r = env.client.post(f"{API}/agents", headers=h, json={"slug": "atlas-agent", "name": "Atlas Agent"})
    assert r.status_code == 201, r.text
    agent = r.json()

    # MCP servers and their state belong to the App.
    r = env.client.post(
        f"{API}/mcp/servers", headers=h,
        json={"name": "Atlas MCP", "transport": "stdio", "command": "echo"},
    )
    assert r.status_code == 201, r.text
    mcp = r.json()
    assert [s["id"] for s in env.client.get(f"{API}/mcp/servers", headers=h).json()] == [mcp["id"]]
    assert env.get("/mcp/servers").json() == []

    # Webhook triggers and signing secrets belong to the App.
    r = env.client.post(
        f"{API}/webhooks/triggers", headers=h,
        json={"name": "Atlas hook", "target_type": "agent", "target_id": agent["id"]},
    )
    assert r.status_code == 201, r.text
    trigger = r.json()["trigger"]
    assert [t["id"] for t in env.client.get(f"{API}/webhooks/triggers", headers=h).json()] == [trigger["id"]]
    assert env.get("/webhooks/triggers").json() == []

    # Evaluation runs/results are private too; the read-only corpus defaults are shared.
    r = env.client.post(
        f"{API}/evaluations/run", headers=h,
        json={"agent_id": agent["id"], "task_ids": ["market-entry-brief"]},
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["agent_id"] == agent["id"]
    assert [x["id"] for x in env.client.get(f"{API}/evaluations", headers=h).json()["items"]] == [result["id"]]
    assert env.get("/evaluations").json()["items"] == []

    private = env.platform.workspace / "tenants" / ws["id"] / "apps" / app["id"]
    assert (private / "mcp" / "state.json").is_file()
    assert (private / "webhooks" / "state.json").is_file()
    assert (private / "webhooks" / "secrets.json").is_file()
    assert any((private / "evaluations" / "runs").rglob("*.json"))


def test_scheduler_jobs_and_checkpoints_are_partitioned_by_scope(env):
    ws, app = _make_tenant(env, "Scheduled")
    h = _scope(ws, app)
    r = env.client.post(f"{API}/agents", headers=h, json={"slug": "cron-agent", "name": "Cron Agent"})
    assert r.status_code == 201, r.text
    agent = r.json()
    r = env.client.post(
        f"{API}/schedules", headers=h,
        json={
            "name": "App digest", "target_type": "agent", "target_id": agent["id"],
            "trigger_type": "interval", "trigger_config": {"minutes": 15}, "timezone": "UTC",
        },
    )
    assert r.status_code == 201, r.text
    schedule = r.json()
    assert schedule["tenant_id"] == ws["id"] and schedule["app_id"] == app["id"]
    assert env.get("/schedules").json()["total"] == 0
    assert [s["id"] for s in env.client.get(f"{API}/schedules", headers=h).json()["items"]] == [schedule["id"]]

    async def _scoped_jobs() -> list[str]:
        scheduler = env.platform.scheduler
        await scheduler.start()
        try:
            return [job.id for job in scheduler._scheduler.get_jobs()]
        finally:
            await scheduler.shutdown()

    job_ids = asyncio.run(_scoped_jobs())
    job_id = f"schedule:{ws['id']}:{app['id']}:{schedule['id']}"
    assert job_id in job_ids
    assert not any(jid.endswith(f":{schedule['id']}") and jid != job_id for jid in job_ids)

    # The LangGraph checkpoint path follows the same App scope, leaving General intact.
    engine = env.platform.workflow_engine
    scope = Scope(ws["id"], app["id"])
    with use_scope(scope):
        private_path = engine._checkpoint_path()
    with use_scope(None):
        general_path = engine._checkpoint_path()
    assert private_path == env.platform.workspace / "tenants" / ws["id"] / "apps" / app["id"] / "checkpoints" / "langgraph.sqlite"
    assert general_path == env.platform.workspace / "checkpoints" / "langgraph.sqlite"


def test_runtime_trace_journal_follows_app_scope(env):
    ws, app = _make_tenant(env, "Traced")
    h = _scope(ws, app)
    r = env.client.post(f"{API}/agents", headers=h, json={"slug": "trace-agent", "name": "Trace Agent"})
    assert r.status_code == 201, r.text
    env.platform.config._data.setdefault("storage", {}).setdefault("runtime_events", {})[
        "local_journal_enabled"
    ] = True
    r = env.client.post(
        f"{API}/runs", headers=h,
        json={"orchestration_type": "agent", "target_slug": "trace-agent", "task": "trace isolation"},
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    # Wait with the scoped client (the unscoped run view deliberately hides App runs).
    import time

    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        state = env.client.get(f"{API}/runs/{run_id}", headers=h).json()
        if state.get("is_terminal"):
            break
        time.sleep(0.02)
    assert state.get("is_terminal") is True, state

    private = env.platform.workspace / "tenants" / ws["id"] / "apps" / app["id"]
    assert (private / "traces" / f"{run_id}.jsonl").is_file()
    assert not (env.platform.workspace / "traces" / f"{run_id}.jsonl").exists()


def test_queue_worker_restores_app_scope(tmp_path):
    root = tmp_path.resolve()
    platform = Platform(
        workspace_dir=root,
        overrides={
            "runtime": {
                "demo_pacing_ms": 0,
                "queue": {
                    "enabled": True,
                    "embedded_worker": False,
                    "poll_interval_ms": 20,
                    "lease_seconds": 5,
                },
            },
            "safety": {"workspace_allowlist": [str(root)]},
        },
    )
    bootstrap_services(platform, seed=False, start_scheduler=False)
    app = create_app(platform=platform, seeded=False, start_scheduler=False)
    with TestClient(app) as client:
        env = Env(root, platform, client)
        ws, app_def = _make_tenant(env, "Queued Scope")
        h = _scope(ws, app_def)
        r = client.post(f"{API}/agents", headers=h, json={"slug": "queue-agent", "name": "Queue Agent"})
        assert r.status_code == 201, r.text
        r = client.post(
            f"{API}/runs", headers=h,
            json={"orchestration_type": "agent", "target_slug": "queue-agent", "task": "worker scope check"},
        )
        assert r.status_code == 201 and r.json()["status"] == "QUEUED", r.text
        run_id = r.json()["id"]

        seen = []

        async def handler(job):
            seen.append(current_scope())

        worker = QueueWorker(platform, handler=handler)

        async def drain():
            await worker.start()
            try:
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    job = await platform.queue.get_by_run(run_id)
                    if job is not None and job.status == "completed":
                        return
                    await asyncio.sleep(0.02)
                raise AssertionError("queue worker did not process the App run")
            finally:
                await worker.stop(graceful=True)

        asyncio.run(drain())

    assert seen == [Scope(ws["id"], app_def["id"])]
